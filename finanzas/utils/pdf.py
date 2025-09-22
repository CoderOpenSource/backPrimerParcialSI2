# apps/reports/utils/pdf.py
from __future__ import annotations

import io
from decimal import Decimal
from typing import Iterable
from django.conf import settings
from django.template import engines
from django.utils import timezone
from xhtml2pdf import pisa

# ====== Branding / Estilos (ajusta a gusto) ======
BRAND_NAME   = getattr(settings, "SITE_BRAND", "Condominio – Expensas")
BRAND_COLOR  = "#0a5c0a"
TEXT_COLOR   = "#111111"
MUTED_COLOR  = "#666666"
BORDER_COLOR = "#dddddd"


def _money(value: Decimal | None) -> str:
    try:
        return f"{Decimal(value or 0).quantize(Decimal('0.01')):.2f}"
    except Exception:
        return "0.00"


def _fmt_dt(dt) -> str:
    """Fecha/hora local legible para datetimes."""
    if not dt:
        return "—"
    try:
        return timezone.localtime(dt).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return dt.strftime("%Y-%m-%d %H:%M")


def _fmt_date(d) -> str:
    """Fecha (date) sin hora."""
    if not d:
        return "—"
    try:
        return d.strftime("%Y-%m-%d")
    except Exception:
        return str(d)


def _fmt_periodo(d) -> str:
    try:
        return d.strftime("%B %Y").capitalize()
    except Exception:
        return str(d)


def _render_html_receipt(
    *,
    serie: str,
    numero: int,
    emitido_en: str,
    unidad_label: str,
    bloque_label: str,
    piso_label: str,
    titular_label: str,
    periodo_label: str,
    vencimiento_label: str,
    items: list[dict],
    pagos: list[dict],
    totales: dict,
    notas: str = "",
) -> str:
    """
    HTML compatible con xhtml2pdf (tablas, sin flex/grid).
    """
    tpl = engines["django"].from_string(
        """
<!doctype html>
<html>
<head>
  <meta charset="utf-8" />
  <style>
    @page { size: A4; margin: 14mm; }
    body { font-family: Helvetica, Arial, sans-serif; color: {{TEXT}}; font-size: 11pt; }
    .header { border: 1pt solid {{BORDER}}; padding: 10pt; border-radius: 6pt; }
    .brand { font-size: 16pt; font-weight: bold; color: {{BRAND}}; }
    .muted { color: {{MUTED}}; font-size: 9pt; }
    .title { font-size: 14pt; margin-top: 2pt; }
    .badge { display: inline-block; padding: 2pt 6pt; border: 1pt solid {{BORDER}}; border-radius: 4pt; font-size: 9pt; }
    .pair { margin: 2pt 0; }
    .pair b { display: inline-block; width: 120pt; }
    .section { margin-top: 12pt; }
    table { width: 100%; border-collapse: collapse; }
    th, td { border-bottom: 1pt solid {{BORDER}}; padding: 6pt 4pt; font-size: 10pt; }
    th { background: #f7f7f7; text-align: left; }
    .right { text-align: right; }
    .totals td { font-weight: bold; }
    .footer { margin-top: 10pt; font-size: 9pt; color: {{MUTED}}; }
  </style>
</head>
<body>

  <div class="header">
    <div class="brand">{{brand}}</div>
    <div class="title">Comprobante de Pago de Expensa</div>
    <div class="muted">Emitido: {{emitido_en}}</div>
    <div style="margin-top:4pt">
      <span class="badge">Serie: {{serie}}</span>
      <span class="badge">Número: {{numero}}</span>
    </div>
  </div>

  <div class="section">
    <div class="pair"><b>Unidad:</b> {{unidad_label}}</div>
    <div class="pair"><b>Bloque:</b> {{bloque_label}}</div>
    <div class="pair"><b>Piso:</b> {{piso_label}}</div>
    <div class="pair"><b>Titular:</b> {{titular_label}}</div>
    <div class="pair"><b>Periodo:</b> {{periodo_label}}</div>
    <div class="pair"><b>Vencimiento:</b> {{vencimiento_label}}</div>
  </div>

  <div class="section">
    <h3 style="margin:6pt 0">Detalle</h3>
    <table>
      <thead>
        <tr>
          <th>Tipo</th>
          <th>Concepto</th>
          <th class="right">Monto (Bs)</th>
        </tr>
      </thead>
      <tbody>
        {% for it in items %}
        <tr>
          <td>{{ it.tipo }}</td>
          <td>{{ it.concepto }}</td>
          <td class="right">{{ it.monto }}</td>
        </tr>
        {% endfor %}
      </tbody>
      <tfoot>
        <tr class="totals">
          <td colspan="2" class="right">Total</td>
          <td class="right">{{ totales.total }}</td>
        </tr>
        <tr>
          <td colspan="2" class="right">Pagado</td>
          <td class="right">{{ totales.pagado }}</td>
        </tr>
        <tr>
          <td colspan="2" class="right">Saldo</td>
          <td class="right">{{ totales.saldo }}</td>
        </tr>
      </tfoot>
    </table>
  </div>

  <div class="section">
    <h3 style="margin:6pt 0">Pagos aplicados</h3>
    <table>
      <thead>
        <tr>
          <th>Fecha</th>
          <th>Método</th>
          <th>Referencia</th>
          <th class="right">Monto (Bs)</th>
        </tr>
      </thead>
      <tbody>
        {% for p in pagos %}
        <tr>
          <td>{{ p.fecha }}</td>
          <td>{{ p.metodo }}</td>
          <td>{{ p.referencia }}</td>
          <td class="right">{{ p.monto }}</td>
        </tr>
        {% empty %}
        <tr><td colspan="4" class="muted">Sin pagos registrados</td></tr>
        {% endfor %}
      </tbody>
    </table>
  </div>

  {% if notas %}
  <div class="section">
    <div class="muted">{{notas}}</div>
  </div>
  {% endif %}

  <div class="footer">
    Generado automáticamente por el sistema. {{brand}}.
  </div>

</body>
</html>
        """
    )
    return tpl.render(
        dict(
            brand=BRAND_NAME,
            serie=serie,
            numero=numero,
            emitido_en=emitido_en,
            unidad_label=unidad_label,
            bloque_label=bloque_label,
            piso_label=piso_label,
            titular_label=titular_label,
            periodo_label=periodo_label,
            vencimiento_label=vencimiento_label,
            items=items,
            pagos=pagos,
            totales=totales,
            notas=notas or "",
            BRAND=BRAND_COLOR,
            TEXT=TEXT_COLOR,
            MUTED=MUTED_COLOR,
            BORDER=BORDER_COLOR,
        )
    )


def build_comprobante_expensa_pdf_bytes(*, comprobante) -> bytes:
    """
    Genera los bytes PDF del comprobante de una cuota de expensa ya pagada.
    - `comprobante` es instancia de tu modelo Comprobante (con .cuota).
    - Devuelve bytes del PDF (empieza con b'%PDF-').
    """
    # Usa IMPORT ABSOLUTO a tus modelos reales
    from ..models import CuotaItem, Pago

    cuota = comprobante.cuota

    # ====== Datos seguros / labels ======
    serie = getattr(comprobante, "serie", None)
    serie_nombre = getattr(serie, "nombre", "") if serie else ""
    numero = getattr(comprobante, "numero", getattr(cuota, "numero_comprobante", 0)) or 0

    # Comprobante tiene 'emitido_en' (auto_now_add=True)
    emitido_dt = getattr(comprobante, "emitido_en", None) or timezone.now()
    emitido_en = _fmt_dt(emitido_dt)

    unidad = getattr(cuota, "unidad", None)
    piso   = getattr(cuota, "piso", None)
    bloque = getattr(cuota, "bloque", None)

    unidad_label = getattr(unidad, "numero", None) or getattr(unidad, "id", "—")
    bloque_label = getattr(bloque, "nombre", None) or getattr(bloque, "id", "—")
    piso_label   = getattr(piso, "numero", None) or getattr(piso, "id", "—")

    titular_asignacion = getattr(cuota, "titular_asignacion", None)
    titular_label = str(titular_asignacion) if titular_asignacion else "—"

    periodo = getattr(cuota, "periodo", None)
    venc    = getattr(cuota, "vencimiento", None)
    periodo_label = _fmt_periodo(periodo) if periodo else "—"
    vencimiento_label = _fmt_date(venc) if venc else "—"

    # ====== Ítems de la cuota ======
    qs_items: Iterable[CuotaItem] = CuotaItem.objects.filter(cuota=cuota).order_by("id")
    items = [
        dict(
            tipo=getattr(it, "tipo", "ITEM"),
            concepto=getattr(it, "concepto", "") or "",
            monto=_money(getattr(it, "monto", Decimal("0.00"))),
        )
        for it in qs_items
    ]

    total = getattr(cuota, "monto_total", Decimal("0.00"))
    pagado = getattr(cuota, "monto_pagado_acum", Decimal("0.00"))
    saldo = getattr(cuota, "saldo", Decimal("0.00"))
    totales = dict(total=_money(total), pagado=_money(pagado), saldo=_money(saldo))

    # ====== Pagos aplicados ======
    # Pago usa 'fecha' (no created_at)
    qs_pagos: Iterable[Pago] = (
        Pago.objects.filter(cuota=cuota)
        .exclude(estado="ANUL")
        .order_by("fecha", "id")
    )
    pagos = [
        dict(
            fecha=_fmt_dt(getattr(p, "fecha", None)),
            metodo=getattr(p, "metodo", "—"),
            referencia=(getattr(p, "referencia", "") or "—"),
            monto=_money(getattr(p, "monto", Decimal("0.00"))),
        )
        for p in qs_pagos
    ]

    # ====== Render HTML ======
    html = _render_html_receipt(
        serie=serie_nombre,
        numero=numero,
        emitido_en=emitido_en,
        unidad_label=str(unidad_label),
        bloque_label=str(bloque_label),
        piso_label=str(piso_label),
        titular_label=titular_label,
        periodo_label=periodo_label,
        vencimiento_label=vencimiento_label,
        items=items,
        pagos=pagos,
        totales=totales,
        notas="Gracias por su pago. Conserve este comprobante.",
    )

    # ====== HTML → PDF ======
    src = io.StringIO(html)
    out = io.BytesIO()
    result: pisa.pisaDocument = pisa.CreatePDF(src, dest=out, encoding="utf-8")

    if getattr(result, "err", 0):
        raise RuntimeError("No se pudo generar el PDF del comprobante (xhtml2pdf err).")

    pdf = out.getvalue()
    if not pdf.startswith(b"%PDF-"):
        raise RuntimeError("El renderer no devolvió un PDF válido.")

    return pdf
