# apps/comunicacion/models.py
from django.conf import settings
from django.db import models
from django.contrib.postgres.fields import ArrayField  # Postgres
from cloudinary.models import CloudinaryField

from estructura.models import Bloque, Piso, UnidadHabitacional

class Aviso(models.Model):
    PRIORIDAD = [
        ("LOW", "Baja"),
        ("MED", "Media"),
        ("HIGH","Alta"),
    ]
    ESTADO = [
        ("DRAFT", "Borrador"),
        ("SCHED", "Programado"),
        ("PUB",   "Publicado"),
        ("ARCH",  "Archivado"),
    ]
    # Contenido
    titulo   = models.CharField(max_length=160)
    mensaje  = models.TextField()
    adjunto  = CloudinaryField("file", folder="smartcondo/avisos", blank=True, null=True)

    # Ventana de vigencia
    vigente_desde = models.DateTimeField(null=True, blank=True)
    vigente_hasta = models.DateTimeField(null=True, blank=True)

    # Meta
    prioridad = models.CharField(max_length=5, choices=PRIORIDAD, default="MED")
    estado    = models.CharField(max_length=5, choices=ESTADO, default="DRAFT")
    canales   = ArrayField(models.CharField(max_length=10), default=list, help_text="Ej: ['web','push','email']")

    # Segmentación (cualquiera puede estar vacío; si todo vacío => todos)
    bloques  = models.ManyToManyField(Bloque, blank=True, related_name="avisos")
    pisos    = models.ManyToManyField(Piso, blank=True, related_name="avisos")
    unidades = models.ManyToManyField(UnidadHabitacional, blank=True, related_name="avisos")
    usuarios = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name="avisos_dirigidos")
    roles    = ArrayField(models.CharField(max_length=8), blank=True, default=list, help_text="Tus códigos de role: ADMIN, RESI, etc.")

    # Auditoría
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="avisos_creados")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["estado"]),
            models.Index(fields=["vigente_desde", "vigente_hasta"]),
            models.Index(fields=["prioridad"]),
        ]

    def __str__(self):
        return f"[{self.get_estado_display()}] {self.titulo}"
