# estructura/models.py
from django.db import models
from cloudinary.models import CloudinaryField

class Bloque(models.Model):
    """
    Edificio/Torre. Ej: 'Torre A'
    """
    nombre = models.CharField(max_length=100, unique=True)
    descripcion = models.TextField(blank=True)
    portada = CloudinaryField(
        "image",
        folder="smartcondo/bloques",
        blank=True,
        null=True,
        help_text="Imagen representativa del edificio/torre."
    )

    class Meta:
        ordering = ["nombre"]

    def __str__(self):
        return self.nombre


class Piso(models.Model):
    """
    Un piso dentro de un bloque. 'nivel' numérico para orden y 'nombre' legible (PB, 1, SS, Ático…)
    """
    bloque = models.ForeignKey(Bloque, on_delete=models.PROTECT, related_name="pisos")
    nivel = models.IntegerField(help_text="Nivel para ordenar (PB=0, 1=1er piso, -1=subsuelo)")
    nombre = models.CharField(max_length=50, help_text="Etiqueta legible: 'PB', '1', 'SS', 'Ático'")
    uso = models.CharField(max_length=50, blank=True, help_text="Opcional: Residencial, Comercial, Amenidades…")
    descripcion = models.TextField(blank=True)
    portada = CloudinaryField(
        "image",
        folder="smartcondo/pisos",
        blank=True,
        null=True,
        help_text="Plano/imagen general del piso (opcional)."
    )

    class Meta:
        unique_together = ("bloque", "nivel")
        ordering = ["bloque_id", "nivel"]
        indexes = [models.Index(fields=["bloque", "nivel"])]

    def __str__(self):
        return f"{self.bloque} · {self.nombre}"


class UnidadHabitacional(models.Model):
    """
    Unidad/Habitación/Departamento dentro de un piso.
    """
    ESTADO_CHOICES = [
        ("DISP", "Disponible"),
        ("OCUP", "Ocupada"),
        ("MANT", "En mantenimiento"),
    ]

    piso = models.ForeignKey(Piso, on_delete=models.PROTECT, related_name="unidades")
    numero = models.CharField(max_length=50, help_text="Identificador único dentro del piso (ej: 301, A-12)")
    puerta = models.CharField(max_length=20, blank=True)
    estado = models.CharField(max_length=4, choices=ESTADO_CHOICES, default="DISP")

    # metadatos opcionales
    area_m2 = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    dormitorios = models.PositiveSmallIntegerField(null=True, blank=True)
    banos = models.PositiveSmallIntegerField(null=True, blank=True)

    # portada principal de la unidad
    portada = CloudinaryField(
        "image",
        folder="smartcondo/unidades/portadas",
        blank=True,
        null=True,
        help_text="Foto/portada principal de la unidad."
    )

    class Meta:
        unique_together = ("piso", "numero")
        ordering = ["piso_id", "numero"]
        indexes = [
            models.Index(fields=["piso"]),
            models.Index(fields=["estado"]),
        ]

    def __str__(self):
        return f"{self.piso} · {self.numero}"

    @property
    def bloque(self):
        return self.piso.bloque


class UnidadFoto(models.Model):
    """
    Galería de fotos por unidad con orden y caption.
    """
    unidad = models.ForeignKey(UnidadHabitacional, on_delete=models.CASCADE, related_name="fotos")
    imagen = CloudinaryField("image", folder="smartcondo/unidades/galeria")
    caption = models.CharField("Descripción", max_length=200, blank=True)
    orden = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["orden", "id"]
        indexes = [models.Index(fields=["unidad", "orden"])]

    def __str__(self):
        return f"Foto #{self.orden} · {self.unidad}"

# estructura/models.py (al final del archivo)
from django.conf import settings
from django.db import models
from django.db.models import Q
from django.core.exceptions import ValidationError

class UsuarioUnidad(models.Model):
    """
    Asignación Usuario–Unidad con historial, rol dentro de la unidad y 'principal'.
    Permite múltiples filas a lo largo del tiempo (cambios de rol, bajas, reingresos).
    """
    ROL_UNIDAD = [
        ('PROP', 'Propietario'),
        ('INQ',  'Inquilino'),
        ('HAB',  'Habitante/Residente'),
        ('AUT',  'Autorizado'),  # p.ej. familiar/empleado autorizado
    ]
    ESTADO = [
        ('ACT', 'Activo'),
        ('INA', 'Inactivo'),
    ]

    user   = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='asignaciones_unidad')
    unidad = models.ForeignKey('estructura.UnidadHabitacional', on_delete=models.CASCADE, related_name='asignaciones_usuario')

    rol_en_unidad = models.CharField(max_length=4, choices=ROL_UNIDAD, default='HAB')
    estado        = models.CharField(max_length=3, choices=ESTADO, default='ACT')

    fecha_inicio  = models.DateField(null=True, blank=True)
    fecha_fin     = models.DateField(null=True, blank=True)

    es_principal  = models.BooleanField(default=False, help_text="Marca la unidad principal del usuario (si aplica).")
    observacion   = models.CharField(max_length=255, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-estado', '-created_at', 'user_id']
        indexes = [
            models.Index(fields=['user', 'estado']),
            models.Index(fields=['unidad', 'estado']),
            models.Index(fields=['es_principal']),
        ]
        constraints = [
            # Evita duplicar una asignación ACTIVA del mismo user a la misma unidad
            models.UniqueConstraint(
                fields=['user', 'unidad'],
                condition=Q(estado='ACT'),
                name='uq_user_unidad_activa'
            ),
            # Solo UNA unidad principal ACTIVA por usuario
            models.UniqueConstraint(
                fields=['user'],
                condition=Q(estado='ACT', es_principal=True),
                name='uq_principal_por_usuario_activo'
            ),
        ]

    def clean(self):
        if self.fecha_inicio and self.fecha_fin and self.fecha_fin < self.fecha_inicio:
            raise ValidationError("fecha_fin no puede ser anterior a fecha_inicio.")
        # No permitir principal inactivo
        if self.es_principal and self.estado != 'ACT':
            raise ValidationError("No se puede marcar principal una asignación inactiva.")

    def __str__(self):
        return f'{self.user} ↔ {self.unidad} [{self.get_rol_en_unidad_display()} · {self.get_estado_display()}]'
