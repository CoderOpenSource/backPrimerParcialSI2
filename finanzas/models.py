from decimal import Decimal
from datetime import date
from calendar import monthrange
from cloudinary.models import CloudinaryField

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

# ==========================================================
# 1) CONFIGURACIÓN DE EXPENSAS (GLOBAL / BLOQUE / UNIDAD)
# ==========================================================

class ConfiguracionExpensa(models.Model):
    ALCANCE = [
        ("GLOBAL", "Global (todas las torres y unidades)"),
        ("BLOQUE", "Por bloque/torre"),
        ("UNIDAD", "Por unidad"),
    ]
    PERIODICIDAD = [("MENSUAL", "Mensual")]

    # 🔗 Relaciones con estructura
    alcance = models.CharField(max_length=10, choices=ALCANCE, default="GLOBAL")
    bloque = models.ForeignKey(
        "estructura.Bloque", null=True, blank=True, on_delete=models.PROTECT,
        related_name="configs_expensa",
        help_text="Requerido si alcance=BLOQUE"
    )
    unidad = models.ForeignKey(
        "estructura.UnidadHabitacional", null=True, blank=True, on_delete=models.PROTECT,
        related_name="configs_expensa",
        help_text="Requerido si alcance=UNIDAD"
    )

    nombre = models.CharField(max_length=120, default="Expensa estándar")
    periodicidad = models.CharField(max_length=10, choices=PERIODICIDAD, default="MENSUAL")

    # reglas de cálculo
    monto_base = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    dia_vencimiento = models.PositiveSmallIntegerField(default=10)  # 1–28 recomendado
    dias_gracia = models.PositiveSmallIntegerField(default=0)
    recargo_mora_pct = models.DecimalField(max_digits=5, decimal_places=2, default=0)    # %
    recargo_mora_fijo = models.DecimalField(max_digits=12, decimal_places=2, default=0)  # Bs

    activo = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=["alcance", "bloque", "unidad", "activo"])]
        constraints = [
            models.CheckConstraint(
                check=~(models.Q(alcance="BLOQUE") & models.Q(bloque__isnull=True)),
                name="cfg_bloque_requerido_si_alcance_bloque",
            ),
            models.CheckConstraint(
                check=~(models.Q(alcance="UNIDAD") & models.Q(unidad__isnull=True)),
                name="cfg_unidad_requerida_si_alcance_unidad",
            ),
        ]
        verbose_name = "Configuración de Expensa"
        verbose_name_plural = "Configuraciones de Expensa"

    def clean(self):
        if self.alcance == "BLOQUE" and not self.bloque_id:
            raise ValidationError("Debe seleccionar un bloque si el alcance es BLOQUE.")
        if self.alcance == "UNIDAD" and not self.unidad_id:
            raise ValidationError("Debe seleccionar una unidad si el alcance es UNIDAD.")

    def __str__(self):
        scope = self.alcance
        if scope == "BLOQUE": scope += f"({self.bloque_id})"
        if scope == "UNIDAD": scope += f"({self.unidad_id})"
        return f"{self.nombre} [{scope}] base={self.monto_base}"


# =========================================
# 2) MULTAS (catálogo)
# =========================================
class TipoMulta(models.Model):
    nombre = models.CharField(max_length=120, unique=True)
    descripcion = models.TextField(blank=True)
    monto_fijo = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    porcentaje_sobre_expensa = models.DecimalField(max_digits=5, decimal_places=2, default=0)  # 0–100
    activo = models.BooleanField(default=True)

    class Meta:
        verbose_name = "Tipo de Multa"
        verbose_name_plural = "Tipos de Multa"

    def __str__(self):
        return f"{self.nombre} (Bs {self.monto_fijo} + {self.porcentaje_sobre_expensa}%)"


# ==========================================================
# 3) CUOTA (cabecera) + ITEMS (renglones)
#    🔗 Relaciona explícitamente con Unidad, Piso y Bloque
#    🧾 Guarda "titular_asignacion" (UsuarioUnidad ACTIVA y principal)
# ==========================================================
class Cuota(models.Model):
    ESTADO = [("PEND", "Pendiente"), ("PAG", "Pagada"), ("CANC", "Cancelada")]

    # 🔗 Relaciones “fuertes”
    unidad = models.ForeignKey(
        "estructura.UnidadHabitacional", on_delete=models.PROTECT, related_name="cuotas"
    )
    piso = models.ForeignKey(  # denormalización para reportes y filtros
        "estructura.Piso", on_delete=models.PROTECT, related_name="cuotas", editable=False
    )
    bloque = models.ForeignKey(  # denormalización para reportes y filtros
        "estructura.Bloque", on_delete=models.PROTECT, related_name="cuotas", editable=False
    )

    # 🔗 “Titular” de la unidad al generar la cuota (snapshot)
    titular_asignacion = models.ForeignKey(
        "estructura.UsuarioUnidad", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="cuotas_titularizadas",
        help_text="Asignación ACTIVA y principal del usuario a la unidad al momento de generar la cuota."
    )

    periodo = models.DateField(help_text="Convención: primer día del mes (YYYY-MM-01)")
    vencimiento = models.DateField()
    estado = models.CharField(max_length=4, choices=ESTADO, default="PEND")

    # totales
    monto_total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    monto_pagado_acum = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    saldo = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    # comprobante “rápido” (para compatibilidad); el formal vive en Comprobante
    serie = models.ForeignKey("SerieComprobante", null=True, blank=True, on_delete=models.SET_NULL)
    numero_comprobante = models.PositiveIntegerField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("unidad", "periodo")
        indexes = [
            models.Index(fields=["bloque", "piso", "unidad", "periodo"]),
            models.Index(fields=["estado"]),
        ]
        constraints = [
            models.CheckConstraint(check=models.Q(monto_total__gte=0), name="cuota_monto_total_gte_0"),
            models.CheckConstraint(check=models.Q(saldo__gte=0), name="cuota_saldo_gte_0"),
        ]
        ordering = ["-periodo", "unidad_id"]

    def __str__(self):
        return f"Cuota {self.periodo} U{self.unidad_id} {self.get_estado_display()}"

    @property
    def en_mora(self) -> bool:
        today = timezone.localdate()
        return self.estado == "PEND" and today > self.vencimiento

    def recomputar_totales(self):
        total_items = self.items.aggregate(s=models.Sum("monto"))["s"] or Decimal("0.00")
        self.monto_total = total_items.quantize(Decimal("0.01"))
        self.saldo = max(Decimal("0.00"), (self.monto_total - self.monto_pagado_acum)).quantize(Decimal("0.01"))

    def marcar_pagada_si_corresponde(self):
        if self.saldo == 0 and self.estado != "PAG":
            self.estado = "PAG"


class CuotaItem(models.Model):
    TIPO = [("EXPENSA", "Expensa/Precio base"), ("MULTA", "Multa"), ("AJUSTE", "Ajuste (±)")]
    cuota = models.ForeignKey(Cuota, on_delete=models.CASCADE, related_name="items")
    tipo = models.CharField(max_length=10, choices=TIPO)
    concepto = models.CharField(max_length=200, help_text="Ej: Expensa Sept 2025 / Multa por ruido")
    monto = models.DecimalField(max_digits=12, decimal_places=2)
    tipo_multa = models.ForeignKey(TipoMulta, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["tipo", "created_at"])]

    def __str__(self):
        return f"{self.tipo}: {self.concepto} = {self.monto}"

# models.py

class Pago(models.Model):
    METODOS = [("EFECTIVO", "Efectivo"), ("QR", "QR"), ("TARJETA", "Tarjeta"), ("TRANSFER", "Transferencia")]
    ESTADO = [("REG", "Registrado"), ("CONC", "Conciliado"), ("RECH", "Rechazado"), ("ANUL", "Anulado")]

    cuota = models.ForeignKey(Cuota, on_delete=models.PROTECT, related_name="pagos")
    pagador = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="pagos_realizados")

    # Denormalizaciones para reportes
    unidad = models.ForeignKey("estructura.UnidadHabitacional", on_delete=models.PROTECT, editable=False, related_name="pagos")
    piso   = models.ForeignKey("estructura.Piso", on_delete=models.PROTECT, editable=False, related_name="pagos")
    bloque = models.ForeignKey("estructura.Bloque", on_delete=models.PROTECT, editable=False, related_name="pagos")

    fecha = models.DateTimeField(default=timezone.now)
    monto = models.DecimalField(max_digits=12, decimal_places=2)
    metodo = models.CharField(max_length=10, choices=METODOS, default="EFECTIVO")
    referencia = models.CharField(max_length=120, blank=True)
    adjunto_voucher = models.FileField(upload_to="vouchers/", null=True, blank=True)

    # 👇 NUEVO: correo opcional para enviar recibo/comprobante
    email_recibo = models.EmailField(blank=True)

    estado = models.CharField(max_length=4, choices=ESTADO, default="REG")
    motivo_anulacion = models.CharField(max_length=200, blank=True)
    usuario_anula = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="pagos_anulados")
    fecha_anulacion = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-fecha"]
        indexes = [
            models.Index(fields=["bloque", "piso", "unidad", "fecha"]),
            models.Index(fields=["estado"]),
        ]
        constraints = [
            models.CheckConstraint(check=models.Q(monto__gt=0), name="pago_monto_gt_0"),
        ]

    def __str__(self):
        return f"Pago {self.monto} cuota {self.cuota_id} ({self.get_estado_display()})"

# =========================================
# 5) COMPROBANTES (Serie/Correlativo + PDF)
# =========================================
class SerieComprobante(models.Model):
    nombre = models.CharField(max_length=50, default="A", unique=True)
    secuencia = models.PositiveIntegerField(default=1)

    class Meta:
        verbose_name = "Serie de Comprobante"
        verbose_name_plural = "Series de Comprobante"

    def __str__(self):
        return f"Serie {self.nombre} · #{self.secuencia}"


class Comprobante(models.Model):
    cuota = models.OneToOneField(Cuota, on_delete=models.CASCADE, related_name="comprobante")
    serie = models.ForeignKey(SerieComprobante, on_delete=models.PROTECT)
    numero = models.PositiveIntegerField()
    emitido_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="comprobantes_emitidos"
    )
    emitido_en = models.DateTimeField(auto_now_add=True)
    archivo_pdf = CloudinaryField(
        resource_type='raw',
        folder='comprobantes',  # opcional: carpeta en tu Cloudinary
        blank=True, null=True
    )
    class Meta:
        unique_together = ("serie", "numero")
        indexes = [models.Index(fields=["serie", "numero"])]

    def __str__(self):
        return f"Comprobante {self.serie.nombre}-{self.numero} (cuota {self.cuota_id})"


# =========================================
# 6) HELPERS (fechas / mora)
# =========================================
def first_day(year: int, month: int) -> date:
    return date(year, month, 1)

def clamp_due_day(year: int, month: int, dia: int) -> date:
    last = monthrange(year, month)[1]
    return date(year, month, min(max(1, dia), last))

def calcular_mora(cuota: "Cuota", cfg: "ConfiguracionExpensa") -> Decimal:
    if not cfg:
        return Decimal("0.00")
    hoy = timezone.localdate()
    fecha_base = cuota.vencimiento
    if cfg.dias_gracia:
        from datetime import timedelta
        fecha_base = fecha_base + timedelta(days=int(cfg.dias_gracia))
    if hoy <= fecha_base:
        return Decimal("0.00")
    base = cuota.monto_total
    extra_pct = (base * (cfg.recargo_mora_pct or Decimal("0"))) / Decimal("100")
    extra_fijo = cfg.recargo_mora_fijo or Decimal("0")
    return (extra_pct + extra_fijo).quantize(Decimal("0.01"))
