# apps/reports/services.py
from __future__ import annotations

from datetime import date as _date, datetime
from decimal import Decimal
from typing import Any, Dict, Iterable, List, Optional, Tuple

from django.core.exceptions import ValidationError
from django.db.models import (
    Sum, Count, Q, F, Value, DecimalField, CharField,
)
from django.db.models.functions import TruncMonth, Coalesce
from django.utils import timezone

# ====== MODELOS DE TU DOMINIO (expensas) ======
from finanzas.models import (
    ConfiguracionExpensa, TipoMulta,
    Cuota, CuotaItem, Pago, Comprobante
)
from django.db.models import (
    Sum, Count, Q, F, Value, DecimalField, CharField,
)
from django.db.models.functions import TruncMonth, Coalesce

# Campo decimal reutilizable
DEC2 = DecimalField(max_digits=12, decimal_places=2)


# =============================================================================
# Helpers de fechas / parseo / filtros comunes
# =============================================================================

def _to_date(d) -> _date:
    """Acepta str 'YYYY-MM-DD' o date; devuelve date o levanta ValidationError."""
    if isinstance(d, _date):
        return d
    if not d:
        raise ValidationError("Debe proporcionar una fecha (YYYY-MM-DD).")
    try:
        y, m, dd = map(int, str(d).split("-"))
        return _date(y, m, dd)
    except Exception:
        raise ValidationError("Formato de fecha inválido. Use YYYY-MM-DD.")


def _range_or_default(params: Dict[str, Any]) -> Tuple[_date, _date]:
    """
    Lee ?from=YYYY-MM-DD&to=YYYY-MM-DD. Si falta, usa [2000-01-01, 2100-12-31].
    Para Cuotas filtra por 'periodo', para Pagos por 'fecha' (en cada servicio).
    """
    f = params.get("from") or "2000-01-01"
    t = params.get("to") or "2100-12-31"
    return _to_date(f), _to_date(t)


def _apply_common_filters_qs(qs, params: Dict[str, Any], *, request_user=None):
    """
    Filtros básicos compartidos:
      - bloque, piso, unidad
      - estado (para cuotas/pagos según corresponda)
      - metodo (para pagos)
      - mis=true (si user no es staff → limita a sus unidades activas)
    """
    bloque = params.get("bloque")
    piso   = params.get("piso")
    unidad = params.get("unidad")
    estado = params.get("estado")
    metodo = params.get("metodo")
    mis    = str(params.get("mis", "")).lower() == "true"

    if bloque:
        qs = qs.filter(bloque_id=bloque)
    if piso:
        qs = qs.filter(piso_id=piso)
    if unidad:
        qs = qs.filter(unidad_id=unidad)

    # estado: aplica a Cuota (estado) o a Pago (estado)
    if estado:
        if qs.model is Cuota:
            qs = qs.filter(estado=estado)
        elif qs.model is Pago:
            qs = qs.filter(estado=estado)

    if metodo and qs.model is Pago:
        qs = qs.filter(metodo=metodo)

    if mis and request_user and not getattr(request_user, "is_staff", False):
        qs = qs.filter(
            unidad__asignaciones_usuario__user=request_user,
            unidad__asignaciones_usuario__estado="ACT",
        ).distinct()

    return qs


def _str_money(x: Decimal | None) -> str:
    return str(x or Decimal("0.00"))


def _unidad_label(row: Dict[str, Any]) -> str:
    parts = [row.get("bloque__nombre"), row.get("piso__nombre"), row.get("unidad__numero")]
    return " · ".join([p for p in parts if p])


# =============================================================================
# 1) OVERVIEW (KPI rápidos)
# =============================================================================

def rpt_overview(params: Dict[str, Any], *, request_user=None) -> Dict[str, Any]:
    """
    KPIs rápidos del periodo:
      - total_emitido (monto_total)
      - total_pagado (monto_pagado_acum)
      - total_saldo
      - pendientes / pagadas / vencidas
      - cobertura_pct
      - recaudado_periodo (pagos REG/CONC en rango)
    """
    f, t = _range_or_default(params)
    hoy = timezone.localdate()

    cuotas = _apply_common_filters_qs(
        Cuota.objects.all(), params, request_user=request_user
    ).filter(periodo__range=[f, t])

    pagos = _apply_common_filters_qs(
        Pago.objects.all(), params, request_user=request_user
    ).filter(fecha__date__range=[f, t])

    total_emitido = cuotas.aggregate(
        s=Coalesce(Sum("monto_total", output_field=DEC2), Value(Decimal("0.00"), output_field=DEC2), output_field=DEC2)
    )["s"]
    total_pagado = cuotas.aggregate(
        s=Coalesce(Sum("monto_pagado_acum", output_field=DEC2), Value(Decimal("0.00"), output_field=DEC2),
                   output_field=DEC2)
    )["s"]
    total_saldo = cuotas.aggregate(
        s=Coalesce(Sum("saldo", output_field=DEC2), Value(Decimal("0.00"), output_field=DEC2), output_field=DEC2)
    )["s"]

    pendientes = cuotas.filter(estado="PEND").count()
    pagadas    = cuotas.filter(estado="PAG").count()
    vencidas   = cuotas.filter(estado="PEND", vencimiento__lt=hoy).count()

    cobertura = (float(pagadas) / float(pagadas + pendientes) * 100.0) if (pagadas + pendientes) else 0.0

    recaudado_periodo = pagos.filter(estado__in=["REG", "CONC"]).aggregate(
        s=Coalesce(Sum("monto", output_field=DEC2), Value(Decimal("0.00"), output_field=DEC2), output_field=DEC2)
    )["s"]

    return {
        "total_emitido": _str_money(total_emitido),
        "total_pagado": _str_money(total_pagado),
        "total_saldo": _str_money(total_saldo),
        "pendientes": pendientes,
        "pagadas": pagadas,
        "vencidas": vencidas,
        "cobertura_pct": round(cobertura, 2),
        "recaudado_periodo": _str_money(recaudado_periodo),
    }

# =============================================================================
# 2) Recaudación por mes, método, bloque y piso
# =============================================================================

def rpt_recaudacion_por_mes_y_metodo(params: Dict[str, Any], *, request_user=None) -> Dict[str, Any]:
    """
    Retorna:
      - por_mes:    [{month: 'YYYY-MM', total: '...'}]
      - por_metodo: [{metodo: 'EFECTIVO', total: '...'}]
      - por_bloque: [{bloque: 'A', total: '...'}]                          # NUEVO
      - por_piso:   [{bloque: 'A', piso: 'PB', total: '...'}]              # NUEVO
    """
    f, t = _range_or_default(params)

    pagos = _apply_common_filters_qs(
        Pago.objects.filter(fecha__date__range=[f, t]).select_related("bloque", "piso", "unidad"),
        params, request_user=request_user
    ).filter(estado__in=["REG", "CONC"])

    # --- por mes ---
    q_mes = (
        pagos.annotate(month=TruncMonth("fecha"))
             .values("month")
             .annotate(
                 total=Coalesce(Sum("monto", output_field=DEC2), Value(Decimal("0.00"), output_field=DEC2), output_field=DEC2)
             ).order_by("month")
    )
    por_mes = [
        {"month": (r["month"].strftime("%Y-%m") if r["month"] else ""), "total": _str_money(r["total"])}
        for r in q_mes
    ]

    # --- por método ---
    q_metodo = (
        pagos.values("metodo")
             .annotate(
                 total=Coalesce(Sum("monto", output_field=DEC2), Value(Decimal("0.00"), output_field=DEC2), output_field=DEC2)
             ).order_by("-total")
    )
    por_metodo = [{"metodo": r["metodo"], "total": _str_money(r["total"])} for r in q_metodo]

    # --- por bloque (NUEVO) ---
    q_bloque = (
        pagos.values("bloque__nombre")
             .annotate(
                 total=Coalesce(Sum("monto", output_field=DEC2), Value(Decimal("0.00"), output_field=DEC2), output_field=DEC2)
             ).order_by("-total")
    )
    por_bloque = [{"bloque": r["bloque__nombre"], "total": _str_money(r["total"])} for r in q_bloque]

    # --- por piso (NUEVO) ---
    q_piso = (
        pagos.values("bloque__nombre", "piso__nombre")
             .annotate(
                 total=Coalesce(Sum("monto", output_field=DEC2), Value(Decimal("0.00"), output_field=DEC2), output_field=DEC2)
             ).order_by("bloque__nombre", "piso__nombre")
    )
    por_piso = [
        {"bloque": r["bloque__nombre"], "piso": r["piso__nombre"], "total": _str_money(r["total"])}
        for r in q_piso
    ]

    return {"por_mes": por_mes, "por_metodo": por_metodo, "por_bloque": por_bloque, "por_piso": por_piso}


# =============================================================================
# 3) Cartera vencida y aging (rangos) — con breakdown y top vencidas
# =============================================================================

def rpt_cartera_aging(params: Dict[str, Any], *, request_user=None) -> Dict[str, Any]:
    """
    Buckets de saldo de cuotas pendientes por vencimiento:
      - no_vencido, d0_30, d31_60, d61_90, d90_plus
    Además (NUEVO):
      - resumen_por_bloque: [{bloque: 'A', total_saldo: '...'}]
      - top_vencidas:       [{unidad_label, vencimiento, saldo}] (orden desc por saldo, limit param)
    """
    hoy = timezone.localdate()
    limit = int(params.get("limit", 20) or 20)

    cuotas = _apply_common_filters_qs(
        Cuota.objects.filter(estado="PEND").select_related("bloque", "piso", "unidad"),
        params, request_user=request_user
    )

    b0   = cuotas.filter(vencimiento__gte=hoy).aggregate(
        s=Coalesce(Sum("saldo", output_field=DEC2), Value(Decimal("0.00"), output_field=DEC2), output_field=DEC2)
    )["s"]
    b30  = cuotas.filter(vencimiento__lt=hoy, vencimiento__gte=hoy - timezone.timedelta(days=30)).aggregate(
        s=Coalesce(Sum("saldo", output_field=DEC2), Value(Decimal("0.00"), output_field=DEC2), output_field=DEC2)
    )["s"]
    b60  = cuotas.filter(vencimiento__lt=hoy - timezone.timedelta(days=30), vencimiento__gte=hoy - timezone.timedelta(days=60)).aggregate(
        s=Coalesce(Sum("saldo", output_field=DEC2), Value(Decimal("0.00"), output_field=DEC2), output_field=DEC2)
    )["s"]
    b90  = cuotas.filter(vencimiento__lt=hoy - timezone.timedelta(days=60), vencimiento__gte=hoy - timezone.timedelta(days=90)).aggregate(
        s=Coalesce(Sum("saldo", output_field=DEC2), Value(Decimal("0.00"), output_field=DEC2), output_field=DEC2)
    )["s"]
    b90p = cuotas.filter(vencimiento__lt=hoy - timezone.timedelta(days=90)).aggregate(
        s=Coalesce(Sum("saldo", output_field=DEC2), Value(Decimal("0.00"), output_field=DEC2), output_field=DEC2)
    )["s"]

    # --- resumen por bloque (NUEVO) ---
    q_res_bloque = (
        cuotas.values("bloque__nombre")
              .annotate(
                  total_saldo=Coalesce(Sum("saldo", output_field=DEC2), Value(Decimal("0.00"), output_field=DEC2), output_field=DEC2)
              ).order_by("-total_saldo")
    )
    resumen_por_bloque = [
        {"bloque": r["bloque__nombre"], "total_saldo": _str_money(r["total_saldo"])}
        for r in q_res_bloque
    ]

    # --- top vencidas (NUEVO) ---
    vencidas_qs = cuotas.filter(vencimiento__lt=hoy).order_by("-saldo")[:limit]
    top_vencidas = [{
        "cuota_id": c.id,
        "unidad_id": c.unidad_id,
        "unidad_label": _unidad_label({"bloque__nombre": getattr(c.bloque, "nombre", None),
                                       "piso__nombre": getattr(c.piso, "nombre", None),
                                       "unidad__numero": getattr(c.unidad, "numero", None)}),
        "vencimiento": c.vencimiento.isoformat(),
        "saldo": _str_money(c.saldo),
    } for c in vencidas_qs]

    return {
        "no_vencido": _str_money(b0),
        "d0_30": _str_money(b30),
        "d31_60": _str_money(b60),
        "d61_90": _str_money(b90),
        "d90_plus": _str_money(b90p),
        "resumen_por_bloque": resumen_por_bloque,   # NUEVO
        "top_vencidas": top_vencidas,               # NUEVO
    }


# =============================================================================
# 4) Mora y Multas (agregados) — con unidad/piso y detalle opcional
# =============================================================================

def rpt_mora_y_multas(params: Dict[str, Any], *, request_user=None) -> Dict[str, Any]:
    """
    - mora_por_mes: suma de AJUSTE cuyo concepto contiene 'mora' por mes (created_at).
    - multas_por_tipo: suma y cantidad por TipoMulta.
    Filtra por periodo de la CUOTA (no por created_at).

    NUEVO:
    - multas_por_unidad: [{unidad_id, unidad_label, count, total}]
    - multas_por_piso:   [{bloque, piso, count, total}]
    - detalle_mora:      lines AJUSTE 'mora' (si detalle=1, limitado por ?limit=)
    """
    f, t = _range_or_default(params)
    want_detalle = str(params.get("detalle", "")).lower() in {"1", "true", "yes"}
    limit = int(params.get("limit", 50) or 50)

    items = _apply_common_filters_qs(
        CuotaItem.objects.filter(cuota__periodo__range=[f, t])
                         .select_related("tipo_multa", "cuota", "cuota__bloque", "cuota__piso", "cuota__unidad"),
        params, request_user=request_user
    )

    # --- Mora por mes ---
    mora_qs = (
        items.filter(tipo="AJUSTE", concepto__icontains="mora")
             .annotate(month=TruncMonth("created_at"))
             .values("month")
             .annotate(
                 total=Coalesce(Sum("monto", output_field=DEC2), Value(Decimal("0.00"), output_field=DEC2), output_field=DEC2)
             ).order_by("month")
    )
    mora_por_mes = [{"month": r["month"].strftime("%Y-%m"), "total": _str_money(r["total"])} for r in mora_qs]

    # --- Multas por tipo ---
    multas_qs = (
        items.filter(tipo="MULTA")
             .values("tipo_multa__id", "tipo_multa__nombre")
             .annotate(
                 total=Coalesce(Sum("monto", output_field=DEC2), Value(Decimal("0.00"), output_field=DEC2), output_field=DEC2),
                 n=Count("id"),
             ).order_by("-total")
    )
    multas_por_tipo = [
        {"tipo_id": r["tipo_multa__id"], "tipo": r["tipo_multa__nombre"], "total": _str_money(r["total"]), "count": r["n"]}
        for r in multas_qs
    ]

    # --- Multas por unidad (NUEVO) ---
    multas_unidad_qs = (
        items.filter(tipo="MULTA")
             .values("cuota__unidad_id", "cuota__bloque__nombre", "cuota__piso__nombre", "cuota__unidad__numero")
             .annotate(
                 total=Coalesce(Sum("monto", output_field=DEC2), Value(Decimal("0.00"), output_field=DEC2), output_field=DEC2),
                 n=Count("id"),
             ).order_by("-total")[:limit]
    )
    multas_por_unidad = [{
        "unidad_id": r["cuota__unidad_id"],
        "unidad_label": _unidad_label({
            "bloque__nombre": r["cuota__bloque__nombre"],
            "piso__nombre": r["cuota__piso__nombre"],
            "unidad__numero": r["cuota__unidad__numero"],
        }),
        "total": _str_money(r["total"]),
        "count": r["n"],
    } for r in multas_unidad_qs]

    # --- Multas por piso (NUEVO) ---
    multas_piso_qs = (
        items.filter(tipo="MULTA")
             .values("cuota__bloque__nombre", "cuota__piso__nombre")
             .annotate(
                 total=Coalesce(Sum("monto", output_field=DEC2), Value(Decimal("0.00"), output_field=DEC2), output_field=DEC2),
                 n=Count("id"),
             ).order_by("cuota__bloque__nombre", "cuota__piso__nombre")
    )
    multas_por_piso = [{
        "bloque": r["cuota__bloque__nombre"],
        "piso": r["cuota__piso__nombre"],
        "total": _str_money(r["total"]),
        "count": r["n"],
    } for r in multas_piso_qs]

    # --- Detalle de mora (opcional, NUEVO) ---
    detalle_mora = []
    if want_detalle:
        mora_items = (items.filter(tipo="AJUSTE", concepto__icontains="mora")
                           .order_by("-created_at")[:limit])
        for it in mora_items:
            detalle_mora.append({
                "id": it.id,
                "created_at": it.created_at.isoformat(),
                "unidad_id": it.cuota.unidad_id if it.cuota else None,
                "unidad_label": _unidad_label({
                    "bloque__nombre": getattr(getattr(it.cuota, "bloque", None), "nombre", None),
                    "piso__nombre": getattr(getattr(it.cuota, "piso", None), "nombre", None),
                    "unidad__numero": getattr(getattr(it.cuota, "unidad", None), "numero", None),
                }),
                "monto": _str_money(it.monto),
                "concepto": it.concepto,
            })

    data = {
        "mora_por_mes": mora_por_mes,
        "multas_por_tipo": multas_por_tipo,
        "multas_por_unidad": multas_por_unidad,   # NUEVO
        "multas_por_piso": multas_por_piso,       # NUEVO
    }
    if want_detalle:
        data["detalle_mora"] = detalle_mora      # NUEVO opcional
    return data


# =============================================================================
# 5) Top deudores
# =============================================================================

def rpt_top_deudores(params: Dict[str, Any], *, request_user=None, limit: int = 50) -> Dict[str, Any]:
    """
    Retorna top unidades deudoras (saldo acumulado) en cuotas PENDIENTES.
    """
    cuotas = _apply_common_filters_qs(
        Cuota.objects.filter(estado="PEND")
             .select_related("bloque", "piso", "unidad"),
        params, request_user=request_user
    )

    agg = (cuotas.values("unidad_id", "bloque__nombre", "piso__nombre", "unidad__numero")
    .annotate(
        saldo_total=Coalesce(Sum("saldo", output_field=DEC2), Value(Decimal("0.00"), output_field=DEC2),
                             output_field=DEC2)
    )

    .order_by("-saldo_total")[:limit])

    results = [{
        "unidad_id": r["unidad_id"],
        "unidad_label": _unidad_label(r),
        "saldo_total": _str_money(r["saldo_total"]),
    } for r in agg]

    return {"results": results}


# =============================================================================
# 6) Detalle de cuotas (para tablas/export)
# =============================================================================

def rpt_detalle_cuotas(params: Dict[str, Any], *, request_user=None) -> List[Dict[str, Any]]:
    """
    Lista de cuotas (con filtros básicos) para tablar/exportar.
    Rango por 'periodo'.
    """
    f, t = _range_or_default(params)

    qs = _apply_common_filters_qs(
        Cuota.objects.select_related("bloque", "piso", "unidad")
             .filter(periodo__range=[f, t]),
        params, request_user=request_user
    ).order_by("-periodo", "unidad_id")

    rows: List[Dict[str, Any]] = []
    for c in qs:
        rows.append({
            "cuota_id": c.id,
            "unidad_id": c.unidad_id,
            "bloque": getattr(c.bloque, "nombre", None),
            "piso": getattr(c.piso, "nombre", None),
            "unidad": getattr(c.unidad, "numero", None),
            "periodo": c.periodo.strftime("%Y-%m"),
            "vencimiento": c.vencimiento.isoformat(),
            "estado": c.estado,
            "monto_total": _str_money(c.monto_total),
            "monto_pagado_acum": _str_money(c.monto_pagado_acum),
            "saldo": _str_money(c.saldo),
        })
    return rows


# =============================================================================
# 7) Detalle de pagos (para tablas/export)
# =============================================================================

def rpt_detalle_pagos(params: Dict[str, Any], *, request_user=None) -> List[Dict[str, Any]]:
    """
    Lista de pagos con filtros básicos (rango por 'fecha').
    """
    f, t = _range_or_default(params)

    qs = _apply_common_filters_qs(
        Pago.objects.select_related("bloque", "piso", "unidad", "cuota", "pagador")
            .filter(fecha__date__range=[f, t]),
        params, request_user=request_user
    ).order_by("-fecha")

    rows: List[Dict[str, Any]] = []
    for p in qs:
        rows.append({
            "pago_id": p.id,
            "cuota_id": p.cuota_id,
            "fecha": p.fecha.isoformat(timespec="seconds"),
            "monto": _str_money(p.monto),
            "metodo": p.metodo,
            "estado": p.estado,
            "referencia": p.referencia or "",
            "bloque": getattr(p.bloque, "nombre", None),
            "piso": getattr(p.piso, "nombre", None),
            "unidad": getattr(p.unidad, "numero", None),
            "pagador": getattr(p.pagador, "get_full_name", lambda: str(p.pagador))(),
        })
    return rows

# =============================================================================
# Export helpers (XLSX / DOCX / PDF) — versión estilizada
# =============================================================================

def _is_number_like(v):
    try:
        float(str(v).replace(",", "").replace(" ", ""))
        return True
    except Exception:
        return False

def _is_date_like(v):
    # asume ISO o datetime/date
    from datetime import date, datetime
    if isinstance(v, (date, datetime)):
        return True
    s = str(v)
    return len(s) in (10, 16, 19) and s[4] == "-" and s[7] == "-"

# ----------------------------- XLSX ------------------------------------------
def export_xlsx(rows: list[dict], *, title: str = "Reporte", sheet_name: str = "Datos") -> bytes:
    """
    XLSX con:
    - Título grande (merge A1:Z1), subtítulo con fecha de generación
    - Header con fondo, negrita y autofiltro
    - Zebra striping, bordes suaves, ajuste de ancho de columnas
    - Freeze panes (fila debajo del header)
    - Formato numérico para columnas numéricas; fechas centradas
    """
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill, Border, Side, NamedStyle
        from openpyxl.utils import get_column_letter
    except Exception as e:
        raise RuntimeError("Falta instalar openpyxl para exportar a XLSX.") from e

    import io
    from datetime import datetime as _dt

    wb = Workbook()
    ws = wb.active
    ws.title = sheet_name[:31] or "Datos"

    headers = list(rows[0].keys()) if rows else []
    if not headers:
        headers = ["(sin datos)"]
        rows = []

    # colores / estilos
    COLOR_BG = "F5F7FB"
    COLOR_HEADER = "1F5BFF"
    COLOR_HEADER_TEXT = "FFFFFF"
    COLOR_ZEBRA = "F9FAFC"
    thin = Side(style="thin", color="DDDDDD")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    ws.sheet_view.showGridLines = False

    # Título
    max_col = len(headers) if headers else 1
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max_col)
    cell_title = ws.cell(row=1, column=1, value=title)
    cell_title.font = Font(bold=True, size=16)
    cell_title.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[1].height = 28

    # Subtítulo (fecha)
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=max_col)
    cell_sub = ws.cell(row=2, column=1, value=f"Generado: {_dt.now():%Y-%m-%d %H:%M}")
    cell_sub.font = Font(size=10, color="666666")
    cell_sub.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[2].height = 18

    start_row = 4

    # Header
    for j, h in enumerate(headers, start=1):
        c = ws.cell(row=start_row, column=j, value=str(h))
        c.font = Font(bold=True, color=COLOR_HEADER_TEXT)
        c.fill = PatternFill("solid", fgColor=COLOR_HEADER)
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = border
    ws.auto_filter.ref = f"A{start_row}:{get_column_letter(max_col)}{start_row}"

    # Datos
    for i, r in enumerate(rows, start=start_row + 1):
        zebra = (i % 2 == 0)
        for j, h in enumerate(headers, start=1):
            v = r.get(h, "")
            c = ws.cell(row=i, column=j, value=v)
            # estilo base
            c.border = border
            c.fill = PatternFill("solid", fgColor=(COLOR_ZEBRA if zebra else COLOR_BG))
            # alineación y formatos
            if _is_number_like(v):
                try:
                    c.value = float(str(v).replace(",", ""))
                except Exception:
                    pass
                c.number_format = "#,##0.00"
                c.alignment = Alignment(horizontal="right", vertical="center")
            elif _is_date_like(v):
                c.alignment = Alignment(horizontal="center", vertical="center")
            else:
                c.alignment = Alignment(horizontal="left", vertical="center")

    # Ajuste de ancho
    for j, h in enumerate(headers, start=1):
        values = [str(h)] + [str(r.get(h, "")) for r in rows]
        max_len = min(max(len(x) for x in values) + 2, 60)
        ws.column_dimensions[get_column_letter(j)].width = max(10, max_len)

    # Encabezado más alto
    ws.row_dimensions[start_row].height = 22
    # Freeze panes (debajo del header)
    ws.freeze_panes = ws.cell(row=start_row + 1, column=1)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()

# ----------------------------- DOCX ------------------------------------------
def export_docx(rows: list[dict], *, title: str = "Reporte") -> bytes:
    """
    DOCX con:
    - Título H1
    - Tabla con header estilizado y filas zebra
    - Header repetible al partir en varias páginas
    """
    try:
        from docx import Document
        from docx.shared import Pt, Inches
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
    except Exception as e:
        raise RuntimeError("Falta instalar python-docx para exportar a DOCX.") from e

    import io

    doc = Document()
    doc.add_heading(title, level=1)

    headers = list(rows[0].keys()) if rows else []
    if not headers:
        doc.add_paragraph("Sin datos para mostrar.")
        buf = io.BytesIO()
        doc.save(buf)
        return buf.getvalue()

    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"

    # Header row
    hdr = table.rows[0].cells
    for i, h in enumerate(headers):
        run = hdr[i].paragraphs[0].add_run(str(h))
        run.bold = True
        hdr[i].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
        shading = OxmlElement('w:shd')
        shading.set(qn('w:fill'), "1F5BFF")
        shading.set(qn('w:color'), "FFFFFF")
        shading.set(qn('w:val'), 'clear')
        hdr[i]._tc.get_or_add_tcPr().append(shading)

    # Body rows (zebra)
    for idx, r in enumerate(rows, start=1):
        row_cells = table.add_row().cells
        zebra = (idx % 2 == 0)
        for i, h in enumerate(headers):
            txt = str(r.get(h, ""))
            p = row_cells[i].paragraphs[0]
            p.text = txt
            # align heuristic
            if _is_number_like(txt):
                p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            elif _is_date_like(txt):
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            else:
                p.alignment = WD_ALIGN_PARAGRAPH.LEFT

            if zebra:
                sh = OxmlElement('w:shd')
                sh.set(qn('w:fill'), "F9FAFC")
                sh.set(qn('w:val'), 'clear')
                row_cells[i]._tc.get_or_add_tcPr().append(sh)

    # Repetir header en cada página
    tblPr = table._tbl.tblPr
    tblH = OxmlElement('w:tblHeader')
    tblH.set(qn('w:val'), "true")
    table.rows[0]._tr.get_or_add_trPr().append(tblH)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()

# ----------------------------- PDF -------------------------------------------
def export_pdf(rows: list[dict], *, title: str = "Reporte", subtitle: str | None = None) -> bytes:
    """
    PDF con ReportLab:
    - Título y subtítulo
    - Tabla con header sticky (repite), zebra, bordes suaves
    - Paginación en footer
    - Auto-anchos relativos
    """
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib import colors
        from reportlab.platypus import (
            SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, PageBreak
        )
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.units import mm
    except Exception as e:
        raise RuntimeError("Falta instalar reportlab para exportar a PDF.") from e

    import io
    from datetime import datetime as _dt

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=title,
    )

    styles = getSampleStyleSheet()
    style_title = ParagraphStyle(
        "TitleX",
        parent=styles["Title"],
        fontSize=18, leading=22, textColor=colors.HexColor("#111111")
    )
    style_sub = ParagraphStyle(
        "SubX",
        parent=styles["Normal"],
        fontSize=9, textColor=colors.HexColor("#666666")
    )

    headers = list(rows[0].keys()) if rows else []
    data = [headers] + [[str(r.get(h, "")) for h in headers] for r in rows] if headers else [["Sin datos"]]

    # Calcular anchos proporcionales (heurística simple)
    if headers:
        col_weights = []
        for idx, h in enumerate(headers):
            sample = [len(str(h))] + [len(str(r.get(h, ""))) for r in rows[:100]]
            col_weights.append(max(sample))
        total = sum(col_weights) or 1
        page_width = A4[0] - (doc.leftMargin + doc.rightMargin)
        col_widths = [max(40, (w / total) * page_width) for w in col_weights]
    else:
        col_widths = None

    table = Table(data, repeatRows=1, colWidths=col_widths)

    # Colores
    BLUE = colors.HexColor("#1F5BFF")
    ZEBRA = colors.HexColor("#F9FAFC")
    GRID  = colors.HexColor("#DDDDDD")

    # Estilos de tabla
    ts = TableStyle([
        ("BACKGROUND", (0,0), (-1,0), BLUE),
        ("TEXTCOLOR", (0,0), (-1,0), colors.white),
        ("FONTNAME", (0,0), (-1,0), "Helvetica-Bold"),
        ("FONTSIZE",  (0,0), (-1,0), 9),
        ("ALIGN", (0,0), (-1,0), "CENTER"),
        ("BOTTOMPADDING", (0,0), (-1,0), 8),
        ("TOPPADDING", (0,0), (-1,0), 6),

        ("GRID", (0,0), (-1,-1), 0.25, GRID),
        ("FONTSIZE", (0,1), (-1,-1), 8),
        ("VALIGN", (0,1), (-1,-1), "MIDDLE"),
    ])

    # Zebra
    if len(data) > 1:
        for r in range(1, len(data)):
            if r % 2 == 0:
                ts.add("BACKGROUND", (0, r), (-1, r), ZEBRA)

    table.setStyle(ts)

    # Header + subtítulo + generado
    story = []
    story.append(Paragraph(title, style_title))
    story.append(Spacer(1, 6))
    sub = subtitle or f"Generado: {_dt.now():%Y-%m-%d %H:%M}"
    story.append(Paragraph(sub, style_sub))
    story.append(Spacer(1, 12))
    story.append(table)

    # Footer con paginación
    def _footer(canvas, doc_):
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        page = f"Página {doc_.page}"
        canvas.drawRightString(A4[0] - doc_.rightMargin, 10 * mm, page)
        canvas.restoreState()

    doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
    return buf.getvalue()
