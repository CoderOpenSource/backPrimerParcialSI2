from rest_framework import serializers
from .models import (
    ConfiguracionExpensa, TipoMulta, Cuota, CuotaItem, Pago, Comprobante, SerieComprobante
)



# ---------- Configuración / Multas ----------

class ConfiguracionExpensaSerializer(serializers.ModelSerializer):
    class Meta:
        model = ConfiguracionExpensa
        fields = "__all__"


class TipoMultaSerializer(serializers.ModelSerializer):
    class Meta:
        model = TipoMulta
        fields = "__all__"


# ---------- Cuotas / Items ----------

class CuotaItemSerializer(serializers.ModelSerializer):
    tipo_multa_detalle = TipoMultaSerializer(source="tipo_multa", read_only=True)

    class Meta:
        model = CuotaItem
        fields = ["id", "cuota", "tipo", "concepto", "monto", "tipo_multa", "tipo_multa_detalle", "created_at"]
        read_only_fields = ["id", "created_at"]

class CuotaSerializer(serializers.ModelSerializer):
    items = CuotaItemSerializer(many=True, read_only=True)
    en_mora = serializers.BooleanField(read_only=True)

    # 👇 Campos “solo lectura” con los nombres que usarás en el front
    bloque_nombre = serializers.CharField(source="bloque.nombre", read_only=True)
    piso_nombre   = serializers.CharField(source="piso.nombre", read_only=True)
    unidad_numero = serializers.CharField(source="unidad.numero", read_only=True)

    # (Opcional) etiqueta compuesta útil para mostrar
    unidad_label = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = Cuota
        fields = [
            "id", "unidad", "piso", "bloque", "titular_asignacion",
            "periodo", "vencimiento", "estado",
            "monto_total", "monto_pagado_acum", "saldo",
            "serie", "numero_comprobante", "en_mora",
            "items", "created_at",
            # 👇 añadidos
            "bloque_nombre", "piso_nombre", "unidad_numero", "unidad_label",
        ]
        read_only_fields = [
            "id", "piso", "bloque", "titular_asignacion",
            "estado", "monto_total", "monto_pagado_acum", "saldo",
            "serie", "numero_comprobante", "en_mora", "items", "created_at",
            "bloque_nombre", "piso_nombre", "unidad_numero", "unidad_label",
        ]

    def get_unidad_label(self, obj):
        # Ej: "Torre A · PB · 12"
        b = getattr(obj.bloque, "nombre", None)
        p = getattr(obj.piso, "nombre", None)
        u = getattr(obj.unidad, "numero", None)
        parts = [x for x in [b, p, u] if x]
        return " · ".join(parts) if parts else None

# ---------- Pagos / Comprobantes ----------

# apps/expensas/serializers.py
from rest_framework import serializers
from .models import Pago

class PagoSerializer(serializers.ModelSerializer):
    comprobante_pdf_url = serializers.SerializerMethodField(read_only=True)  # 👈 nuevo
    comprobante_numero  = serializers.SerializerMethodField(read_only=True)  # opcional
    comprobante_serie   = serializers.SerializerMethodField(read_only=True)  # opcional

    class Meta:
        model = Pago
        fields = [
            "id", "cuota", "pagador", "unidad", "piso", "bloque",
            "fecha", "monto", "metodo", "referencia", "adjunto_voucher",
            "estado", "motivo_anulacion", "usuario_anula", "fecha_anulacion",
            "email_recibo",
            # 👇 añadidos
            "comprobante_pdf_url", "comprobante_serie", "comprobante_numero",
        ]
        read_only_fields = ["id", "unidad", "piso", "bloque", "fecha_anulacion", "usuario_anula"]

    def get_comprobante_pdf_url(self, obj) -> str | None:
        comp = getattr(getattr(obj, "cuota", None), "comprobante", None)
        if not comp:
            return None
        try:
            return comp.archivo_pdf.url if comp.archivo_pdf else None
        except Exception:
            return None

    def get_comprobante_numero(self, obj) -> int | None:
        comp = getattr(getattr(obj, "cuota", None), "comprobante", None)
        return getattr(comp, "numero", None) if comp else None

    def get_comprobante_serie(self, obj) -> str | None:
        comp = getattr(getattr(obj, "cuota", None), "comprobante", None)
        serie = getattr(comp, "serie", None) if comp else None
        return getattr(serie, "nombre", None) if serie else None


class ComprobanteSerializer(serializers.ModelSerializer):
    class Meta:
        model = Comprobante
        fields = ["id", "cuota", "serie", "numero", "emitido_por", "emitido_en", "archivo_pdf"]
        read_only_fields = ["id", "emitido_en"]


# ---------- Inputs para acciones ----------

class GenerarCuotasInput(serializers.Serializer):
    year = serializers.IntegerField(min_value=2000, max_value=2100)
    month = serializers.IntegerField(min_value=1, max_value=12)


class AgregarItemInput(serializers.Serializer):
    tipo = serializers.ChoiceField(choices=[c[0] for c in CuotaItem.TIPO])
    concepto = serializers.CharField()
    monto = serializers.DecimalField(max_digits=12, decimal_places=2)
    tipo_multa = serializers.PrimaryKeyRelatedField(
        queryset=TipoMulta.objects.all(), required=False, allow_null=True
    )


class AplicarMultaInput(serializers.Serializer):
    tipo_multa = serializers.PrimaryKeyRelatedField(queryset=TipoMulta.objects.all())
    concepto = serializers.CharField(required=False, allow_blank=True)


class PagarCuotaInput(serializers.Serializer):
    monto = serializers.DecimalField(max_digits=12, decimal_places=2)
    metodo = serializers.ChoiceField(choices=[m[0] for m in Pago.METODOS], default="EFECTIVO")
    referencia = serializers.CharField(required=False, allow_blank=True)
    email_recibo = serializers.EmailField(required=False, allow_blank=True)  # 👈 nuevo
