# apps/comunicacion/serializers.py
from rest_framework import serializers
from .models import Aviso

def _clean_text(v: str | None):
    v = (v or "").strip()
    return v or None

class AvisoSerializer(serializers.ModelSerializer):
    adjunto_url = serializers.SerializerMethodField(read_only=True)
    bloques = serializers.PrimaryKeyRelatedField(many=True, read_only=False, required=False, queryset=Aviso._meta.get_field("bloques").remote_field.model.objects.all())
    pisos   = serializers.PrimaryKeyRelatedField(many=True, read_only=False, required=False, queryset=Aviso._meta.get_field("pisos").remote_field.model.objects.all())
    unidades= serializers.PrimaryKeyRelatedField(many=True, read_only=False, required=False, queryset=Aviso._meta.get_field("unidades").remote_field.model.objects.all())
    usuarios= serializers.PrimaryKeyRelatedField(many=True, read_only=False, required=False, queryset=Aviso._meta.get_field("usuarios").remote_field.model.objects.all())

    class Meta:
        model = Aviso
        fields = (
            "id",
            "titulo", "mensaje", "adjunto", "adjunto_url",
            "vigente_desde", "vigente_hasta",
            "prioridad", "estado", "canales",
            "bloques", "pisos", "unidades", "usuarios", "roles",
            "creado_por", "created_at", "updated_at",
        )
        read_only_fields = ("creado_por", "created_at", "updated_at")

    def get_adjunto_url(self, obj):
        f = getattr(obj, "adjunto", None)
        return getattr(f, "url", None) if f else None

    def validate(self, attrs):
        # strings
        if "titulo" in attrs:  attrs["titulo"]  = _clean_text(attrs["titulo"]) or ""
        if "mensaje" in attrs: attrs["mensaje"] = _clean_text(attrs["mensaje"]) or ""
        # ventana de tiempo
        vd = attrs.get("vigente_desde") or getattr(self.instance, "vigente_desde", None)
        vh = attrs.get("vigente_hasta") or getattr(self.instance, "vigente_hasta", None)
        if vd and vh and vh < vd:
            raise serializers.ValidationError({"vigente_hasta":"No puede ser anterior a 'vigente_desde'."})
        return attrs

    def create(self, validated_data):
        validated_data["creado_por"] = self.context["request"].user
        return super().create(validated_data)
