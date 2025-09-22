# apps/expensas/services.py
from __future__ import annotations

import uuid
from decimal import Decimal
from datetime import date
from django.db import transaction
from django.utils import timezone
from django.db.models import Q

from cloudinary import uploader as cl_uploader

# Utils propios
from ..utils.pdf import build_comprobante_expensa_pdf_bytes
from ..utils.email_utils import enviar_comprobante_expensa

# Modelos
from estructura.models import UnidadHabitacional, UsuarioUnidad
from ..models import (
    ConfiguracionExpensa, Cuota, CuotaItem, TipoMulta,
    Pago, SerieComprobante, Comprobante, clamp_due_day, first_day
)

# =========================================================
# Configuración / generación de cuotas
# =========================================================

def resolve_config(unidad: UnidadHabitacional) -> ConfiguracionExpensa | None:
    cfg = (ConfiguracionExpensa.objects
           .filter(activo=True)
           .filter(
               Q(alcance="UNIDAD", unidad=unidad) |
               Q(alcance="BLOQUE", bloque=unidad.piso.bloque) |
               Q(alcance="GLOBAL")
           )
           .order_by("-alcance")  # UNIDAD > BLOQUE > GLOBAL
           .first())
    return cfg


@transaction.atomic
def generar_cuota_unidad(unidad: UnidadHabitacional, year: int, month: int) -> Cuota:
    periodo = first_day(year, month)
    if Cuota.objects.filter(unidad=unidad, periodo=periodo).exists():
        return Cuota.objects.get(unidad=unidad, periodo=periodo)

    cfg = resolve_config(unidad)
    if not cfg:
        raise ValueError(f"No hay Configuración de Expensa activa para la unidad {unidad.id}")

    venc = clamp_due_day(year, month, cfg.dia_vencimiento)

    titular = (UsuarioUnidad.objects
               .filter(unidad=unidad, estado="ACT")
               .order_by("-es_principal", "-created_at")
               .first())

    cuota = Cuota.objects.create(
        unidad=unidad,
        piso=unidad.piso,
        bloque=unidad.piso.bloque,
        titular_asignacion=titular,
        periodo=periodo,
        vencimiento=venc,
        estado="PEND",
        monto_total=Decimal("0.00"),
        monto_pagado_acum=Decimal("0.00"),
        saldo=Decimal("0.00"),
    )

    CuotaItem.objects.create(
        cuota=cuota,
        tipo="EXPENSA",
        concepto=f"Expensa {periodo:%B %Y}",
        monto=Decimal(cfg.monto_base),
    )

    cuota.recomputar_totales()
    cuota.save(update_fields=["monto_total", "saldo"])
    return cuota


@transaction.atomic
def generar_cuotas_periodo(year: int, month: int) -> dict:
    unidades = UnidadHabitacional.objects.all().select_related("piso", "piso__bloque")
    creadas = 0
    omitidas = 0
    periodo = first_day(year, month)
    for u in unidades:
        existed = Cuota.objects.filter(unidad=u, periodo=periodo).exists()
        generar_cuota_unidad(u, year, month)
        omitidas += 1 if existed else 0
        creadas  += 0 if existed else 1
    return {"creadas": creadas, "omitidas": omitidas, "periodo": f"{year}-{month:02d}-01"}

# =========================================================
# Items / Multas
# =========================================================

@transaction.atomic
def agregar_item(cuota: Cuota, tipo: str, concepto: str, monto: Decimal, tipo_multa: TipoMulta | None = None) -> CuotaItem:
    if cuota.estado == "CANC":
        raise ValueError("No se pueden agregar items a una cuota cancelada.")
    item = CuotaItem.objects.create(
        cuota=cuota, tipo=tipo, concepto=concepto, monto=monto, tipo_multa=tipo_multa
    )
    cuota.recomputar_totales()
    cuota.marcar_pagada_si_corresponde()
    cuota.save(update_fields=["monto_total", "saldo", "estado"])
    return item


@transaction.atomic
def aplicar_multa(cuota: Cuota, tipo_multa: TipoMulta, concepto: str | None = None) -> CuotaItem:
    concepto = concepto or f"Multa: {tipo_multa.nombre}"
    monto = (tipo_multa.monto_fijo or Decimal("0.00"))
    if tipo_multa.porcentaje_sobre_expensa:
        monto += (cuota.monto_total * tipo_multa.porcentaje_sobre_expensa / Decimal("100"))
    return agregar_item(cuota, "MULTA", concepto, monto.quantize(Decimal("0.01")), tipo_multa)

# =========================================================
# Comprobantes / Pagos
# =========================================================

def _tomar_serie_y_numero() -> tuple[SerieComprobante, int]:
    serie = SerieComprobante.objects.first() or SerieComprobante.objects.create(nombre="A", secuencia=1)
    nro = serie.secuencia
    serie.secuencia = nro + 1
    serie.save(update_fields=["secuencia"])
    return serie, nro


@transaction.atomic
def emitir_comprobante(cuota: Cuota, emitido_por) -> Comprobante:
    if cuota.saldo != 0 or cuota.estado != "PAG":
        raise ValueError("La cuota debe estar pagada para emitir comprobante.")
    serie, numero = _tomar_serie_y_numero()
    cuota.serie = serie
    cuota.numero_comprobante = numero
    cuota.save(update_fields=["serie", "numero_comprobante"])
    comp, _ = Comprobante.objects.get_or_create(
        cuota=cuota,
        defaults={"serie": serie, "numero": numero, "emitido_por": emitido_por}
    )
    return comp

# ---------- helpers PDF/Email ----------

def _resolver_correo_para_pago(pago: Pago) -> str | None:
    # usa el campo real que tienes en tu serializer: email_recibo
    email = (getattr(pago, "email_recibo", None) or "").strip()
    if email:
        return email

    cuota = pago.cuota
    titular = getattr(cuota, "titular_asignacion", None)
    titular_user = getattr(titular, "usuario", None) if titular else None
    titular_email = getattr(titular_user, "email", None)
    if titular_email:
        return titular_email.strip()

    pagador = getattr(pago, "pagador", None)
    pagador_email = getattr(pagador, "email", None)
    if pagador_email:
        return str(pagador_email).strip()

    return None


def _upload_pdf_cloudinary(*, pdf_bytes: bytes, public_id: str | None = None) -> dict:
    public_id = public_id or f"comprobantes/{uuid.uuid4()}"
    return cl_uploader.upload(
        pdf_bytes,
        resource_type="raw",     # PDFs
        public_id=public_id,
        overwrite=True,
        folder="comprobantes",
        filename_override=f"{public_id.split('/')[-1]}.pdf",
        format="pdf",
    )

@transaction.atomic
def procesar_envio_comprobante_por_pago(*, pago: Pago, forzar_regenerar_pdf: bool = False) -> dict:
    cuota = pago.cuota
    if cuota.estado != "PAG":
        return {"ok": False, "reason": "La cuota aún no está PAG; no se emite comprobante.", "cuota_estado": cuota.estado}

    comp = getattr(cuota, "comprobante", None)
    if not comp:
        comp = emitir_comprobante(cuota, pago.pagador)

    # 1) leer URL actual (usar archivo_pdf)
    pdf_url_actual = None
    try:
        pdf_url_actual = comp.archivo_pdf.url if comp.archivo_pdf and hasattr(comp.archivo_pdf, "url") else None
    except Exception:
        pdf_url_actual = None

    # 2) decidir si hay que generar
    debe_generar = forzar_regenerar_pdf or not getattr(comp, "archivo_pdf", None)

    if debe_generar:
        pdf_bytes = build_comprobante_expensa_pdf_bytes(comprobante=comp)

        bloque_id = getattr(cuota.bloque, "id", "B")
        unidad_id = getattr(cuota.unidad, "id", "U")
        numero = getattr(comp, "numero", getattr(cuota, "numero_comprobante", 0)) or 0
        periodo = getattr(cuota, "periodo", None)
        yyyymm = periodo.strftime("%Y%m") if periodo else timezone.now().strftime("%Y%m")
        base_pid = f"comprobantes/{bloque_id}-{unidad_id}-{numero}-{yyyymm}-{uuid.uuid4().hex[:8]}"

        up_res = _upload_pdf_cloudinary(pdf_bytes=pdf_bytes, public_id=base_pid)
        public_id = up_res.get("public_id")
        secure_url = up_res.get("secure_url")

        # 3) guardar public_id en el CloudinaryField correcto
        comp.archivo_pdf = public_id
        comp.save(update_fields=["archivo_pdf"])
        pdf_url_actual = secure_url

    correo = _resolver_correo_para_pago(pago)
    if not correo:
        return {"ok": False, "reason": "No se encontró correo para el destinatario.", "comprobante_id": comp.id, "pdf_url": pdf_url_actual}

    enviar_comprobante_expensa(correo=correo, receipt_url=pdf_url_actual)

    return {
        "ok": True,
        "correo": correo,
        "comprobante_id": comp.id,
        "pdf_url": pdf_url_actual,
        "regenerado": bool(debe_generar),
    }

# ---------- registrar / conciliar / anular ----------

@transaction.atomic
def registrar_pago(
    cuota: Cuota,
    pagador,
    monto: Decimal,
    metodo: str = "EFECTIVO",
    referencia: str = "",
    email_recibo: str | None = None,
) -> Pago:
    if cuota.estado == "CANC":
        raise ValueError("No se pueden pagar cuotas canceladas.")
    if monto <= 0:
        raise ValueError("Monto inválido.")

    pago = Pago.objects.create(
        cuota=cuota,
        pagador=pagador,
        monto=monto,
        metodo=metodo,
        referencia=(referencia or ""),
        unidad=cuota.unidad,
        piso=cuota.piso,
        bloque=cuota.bloque,
        estado="REG",
        email_recibo=(email_recibo or "").strip() or None,
    )

    cuota.monto_pagado_acum += monto
    cuota.saldo = max(Decimal("0.00"), cuota.saldo - monto)

    if cuota.saldo == 0:
        cuota.estado = "PAG"
        cuota.save(update_fields=["monto_pagado_acum", "saldo", "estado"])

        emitir_comprobante(cuota, pagador)

        try:
            res = procesar_envio_comprobante_por_pago(pago=pago)
            print("[registrar_pago] resultado envio comprobante:", res)
        except Exception as e:
            print("[registrar_pago][ERROR] procesar_envio_comprobante_por_pago:", repr(e))
    else:
        cuota.save(update_fields=["monto_pagado_acum", "saldo"])

    return pago


@transaction.atomic
def conciliar_pago(pago: Pago, usuario) -> Pago:
    if pago.estado in ("CONC", "RECH", "ANUL"):
        return pago
    pago.estado = "CONC"
    pago.save(update_fields=["estado"])
    return pago


@transaction.atomic
def anular_pago(pago: Pago, usuario, motivo: str) -> Pago:
    if pago.estado == "ANUL":
        return pago
    pago.estado = "ANUL"
    pago.usuario_anula = usuario
    pago.motivo_anulacion = motivo or "Anulado"
    pago.fecha_anulacion = timezone.now()
    pago.save(update_fields=["estado", "usuario_anula", "motivo_anulacion", "fecha_anulacion"])

    cuota = pago.cuota
    cuota.monto_pagado_acum = max(Decimal("0.00"), cuota.monto_pagado_acum - pago.monto)
    cuota.saldo = (cuota.monto_total - cuota.monto_pagado_acum).quantize(Decimal("0.01"))
    if cuota.estado == "PAG":
        cuota.estado = "PEND"
    cuota.save(update_fields=["monto_pagado_acum", "saldo", "estado"])

    if cuota.comprobante_id and cuota.estado != "PAG":
        cuota.comprobante.delete()
        cuota.serie = None
        cuota.numero_comprobante = None
        cuota.save(update_fields=["serie", "numero_comprobante"])

    return pago
