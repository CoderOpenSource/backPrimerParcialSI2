# users/models.py
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone
from django.conf import settings
from django.db.models import Q
from cloudinary.models import CloudinaryField

class User(AbstractUser):
    ROLE_CHOICES = [
        ('ADMIN', 'Administrador'),
        ('CONT',  'Contabilidad'),
        ('RESI',  'Residente'),
        ('GUAR',  'Guardia'),
        ('MANT',  'Mantenimiento'),
    ]

    email = models.EmailField(unique=True, blank=True, null=True)
    role = models.CharField(max_length=5, choices=ROLE_CHOICES, default='RESI')

    # Foto/Avatar en Cloudinary
    avatar = CloudinaryField(
        "avatar",
        folder="users/avatars",
        blank=True,
        null=True,
        overwrite=True,
        resource_type="image",
    )

    # Relación n:n con historial y rol en la unidad
    # (ver modelo UsuarioUnidad en estructura/models.py)
    unidades = models.ManyToManyField(
        'estructura.UnidadHabitacional',
        through='estructura.UsuarioUnidad',
        related_name='usuarios'
    )

    # Notificaciones push
    fcm_token = models.CharField(max_length=512, blank=True)

    # Seguridad
    last_password_change = models.DateTimeField(null=True, blank=True)
    must_change_password = models.BooleanField(default=False)

    class Meta:
        ordering = ['id']

    def __str__(self):
        return f'{self.username} ({self.get_role_display()})'

    def mark_password_changed(self):
        self.last_password_change = timezone.now()
        self.must_change_password = False
        self.save(update_fields=['last_password_change', 'must_change_password'])

    @property
    def avatar_url(self) -> str | None:
        try:
            return self.avatar.url if self.avatar else None
        except Exception:
            return None

    @property
    def default_unit(self):
        """
        Unidad principal activa (si existe), tomada de UsuarioUnidad.es_principal=True.
        Evita inconsistencias al no duplicar ese dato en el propio User.
        """
        from estructura.models import UsuarioUnidad
        rel = (UsuarioUnidad.objects
               .filter(user=self, estado='ACT', es_principal=True)
               .select_related('unidad')
               .first())
        return rel.unidad if rel else None


class AuditLog(models.Model):
    ACTION_CHOICES = [
        ('CREATE', 'CREATE'),
        ('UPDATE', 'UPDATE'),
        ('DELETE', 'DELETE'),
        ('LOGIN',  'LOGIN'),
        ('LOGOUT', 'LOGOUT'),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True, blank=True,
        on_delete=models.SET_NULL,
        help_text='Usuario que originó la acción (si aplica).'
    )
    action = models.CharField(max_length=12, choices=ACTION_CHOICES)
    entity = models.CharField(max_length=100, help_text='Entidad afectada, p.ej. "UnidadHabitacional".')
    record_id = models.CharField(max_length=64, help_text='ID del registro afectado en esa entidad.')
    extra = models.JSONField(default=dict, blank=True, help_text='Datos extra: antes/después, IP, user-agent, etc.')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        u = self.user.username if self.user else 'anon'
        return f'[{self.created_at:%Y-%m-%d %H:%M}] {u} {self.action} {self.entity}#{self.record_id}'
