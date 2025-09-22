# apps/estructura/serializers.py
from rest_framework import serializers
from .models import Bloque, Piso, UnidadHabitacional, UnidadFoto


# ============== Helpers ==============

def build_abs_url(request, url: str | None) -> str | None:
    if not url:
        return None
    if request and not str(url).startswith(("http://", "https://")):
        return request.build_absolute_uri(url)
    return url


# ============== BLOQUE ==============

class BloqueSerializer(serializers.ModelSerializer):
    # Alias “cover” para la portada (CloudinaryField)
    cover = serializers.ImageField(source="portada", required=False, allow_null=True, use_url=True)

    pisos_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Bloque
        fields = ("id", "nombre", "descripcion", "cover", "pisos_count")
        read_only_fields = ("pisos_count",)

    # Normalizar "" -> None para borrar portada
    def validate(self, attrs):
        initial = self.initial_data or {}
        if "cover" in initial and initial.get("cover") == "":
            attrs["portada"] = None
        if "portada" in initial and initial.get("portada") == "":
            attrs["portada"] = None
        return attrs

    # URLs absolutas
    def to_representation(self, instance):
        data = super().to_representation(instance)
        req = self.context.get("request")
        # re-mapea cover con URL absoluta de Cloudinary si existe
        portada = getattr(instance, "portada", None)
        data["cover"] = build_abs_url(req, getattr(portada, "url", None)) if portada else None
        return data


# ============== PISO ==============

class PisoSerializer(serializers.ModelSerializer):
    cover = serializers.ImageField(source="portada", required=False, allow_null=True, use_url=True)
    bloque_nombre = serializers.CharField(source="bloque.nombre", read_only=True)
    unidades_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Piso
        fields = (
            "id", "bloque", "bloque_nombre",
            "nivel", "nombre", "uso", "descripcion",
            "cover", "unidades_count",
        )
        read_only_fields = ("bloque_nombre", "unidades_count")

    def validate(self, attrs):
        initial = self.initial_data or {}
        if "cover" in initial and initial.get("cover") == "":
            attrs["portada"] = None
        if "portada" in initial and initial.get("portada") == "":
            attrs["portada"] = None
        return attrs

    def to_representation(self, instance):
        data = super().to_representation(instance)
        req = self.context.get("request")
        portada = getattr(instance, "portada", None)
        data["cover"] = build_abs_url(req, getattr(portada, "url", None)) if portada else None
        return data


# ============== UNIDAD FOTO (galería) ==============

class UnidadFotoSerializer(serializers.ModelSerializer):
    # Alias “image” para la imagen de Cloudinary
    image = serializers.ImageField(source="imagen", required=False, allow_null=True, use_url=True)

    class Meta:
        model = UnidadFoto
        fields = ("id", "unidad", "image", "caption", "orden")

    def validate(self, attrs):
        initial = self.initial_data or {}
        if "image" in initial and initial.get("image") == "":
            attrs["imagen"] = None
        if "imagen" in initial and initial.get("imagen") == "":
            attrs["imagen"] = None
        return attrs

    def to_representation(self, instance):
        data = super().to_representation(instance)
        req = self.context.get("request")
        imagen = getattr(instance, "imagen", None)
        data["image"] = build_abs_url(req, getattr(imagen, "url", None)) if imagen else None
        return data


# ============== UNIDAD HABITACIONAL ==============

class UnidadHabitacionalSerializer(serializers.ModelSerializer):
    # Alias para portada
    cover = serializers.ImageField(source="portada", required=False, allow_null=True, use_url=True)

    # Lectura enriquecida
    piso_nombre = serializers.CharField(source="piso.nombre", read_only=True)
    bloque_id = serializers.IntegerField(source="piso.bloque_id", read_only=True)
    bloque_nombre = serializers.CharField(source="piso.bloque.nombre", read_only=True)

    # Galería: solo lectura embebida (escrituras via UnidadFotoViewSet)
    fotos = UnidadFotoSerializer(many=True, read_only=True)

    class Meta:
        model = UnidadHabitacional
        fields = (
            "id",
            "piso", "piso_nombre", "bloque_id", "bloque_nombre",
            "numero", "puerta", "estado",
            "area_m2", "dormitorios", "banos",
            "cover",
            "fotos",
        )

    # Normaliza borrado "" -> None y valores numéricos opcionales
    def validate(self, attrs):
        initial = self.initial_data or {}

        # portada
        if "cover" in initial and initial.get("cover") == "":
            attrs["portada"] = None
        if "portada" in initial and initial.get("portada") == "":
            attrs["portada"] = None

        # area_m2 podría venir vacía
        for k in ("area_m2", "dormitorios", "banos"):
            if k in initial and initial.get(k) in ("", None):
                attrs[k] = None
        return attrs

    def to_representation(self, instance):
        data = super().to_representation(instance)
        req = self.context.get("request")
        portada = getattr(instance, "portada", None)
        data["cover"] = build_abs_url(req, getattr(portada, "url", None)) if portada else None
        return data

# +++ al inicio de serializers.py (sumar al bloque de imports)
from .models import Bloque, Piso, UnidadHabitacional, UnidadFoto, UsuarioUnidad
from django.utils.translation import gettext_lazy as _

# +++ al final del archivo (debajo de UnidadHabitacionalSerializer)
class UsuarioUnidadSerializer(serializers.ModelSerializer):
    # Lectura enriquecida (solo-lectura)
    user_username = serializers.CharField(source="user.username", read_only=True)
    unidad_numero = serializers.CharField(source="unidad.numero", read_only=True)
    piso_nombre = serializers.CharField(source="unidad.piso.nombre", read_only=True)
    bloque_nombre = serializers.CharField(source="unidad.piso.bloque.nombre", read_only=True)
    rol_en_unidad_display = serializers.CharField(source="get_rol_en_unidad_display", read_only=True)
    estado_display = serializers.CharField(source="get_estado_display", read_only=True)

    class Meta:
        model = UsuarioUnidad
        fields = (
            "id",
            "user", "user_username",
            "unidad", "unidad_numero", "piso_nombre", "bloque_nombre",
            "rol_en_unidad", "rol_en_unidad_display",
            "estado", "estado_display",
            "fecha_inicio", "fecha_fin",
            "es_principal", "observacion",
            "created_at", "updated_at",
        )
        read_only_fields = (
            "user_username", "unidad_numero", "piso_nombre", "bloque_nombre",
            "rol_en_unidad_display", "estado_display",
            "created_at", "updated_at",
        )

    def validate(self, attrs):
        # Fechas coherentes
        fi = attrs.get("fecha_inicio") or getattr(self.instance, "fecha_inicio", None)
        ff = attrs.get("fecha_fin") or getattr(self.instance, "fecha_fin", None)
        if fi and ff and ff < fi:
            raise serializers.ValidationError({"fecha_fin": _("No puede ser anterior a fecha_inicio.")})
        # Principal solo si ACT
        es_principal = attrs.get("es_principal", getattr(self.instance, "es_principal", False))
        estado = attrs.get("estado", getattr(self.instance, "estado", "ACT"))
        if es_principal and estado != "ACT":
            raise serializers.ValidationError({"es_principal": _("No se puede marcar principal una asignación inactiva.")})
        return attrs
