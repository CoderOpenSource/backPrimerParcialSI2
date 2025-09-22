# finanzas/management/commands/seed_finanzas.py
from datetime import date
from calendar import monthrange
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from estructura.models import Bloque, Piso, UnidadHabitacional, UsuarioUnidad
from finanzas.models import (
    ConfiguracionExpensa, TipoMulta, SerieComprobante, Cuota, CuotaItem
)
from finanzas.models import clamp_due_day  # ya lo tienes en tus helpers


def first_day(year: int, month: int) -> date:
    return date(year, month, 1)


def applicable_config(unidad: UnidadHabitacional):
    """
    Devuelve la configuración aplicable con prioridad:
    UNIDAD > BLOQUE > GLOBAL (activo=True).
    """
    # Unidad
    cfg_u = (ConfiguracionExpensa.objects
             .filter(activo=True, alcance="UNIDAD", unidad=unidad)
             .order_by("-updated_at").first())
    if cfg_u:
        return cfg_u
    # Bloque
    cfg_b = (ConfiguracionExpensa.objects
             .filter(activo=True, alcance="BLOQUE", bloque=unidad.piso.bloque)
             .order_by("-updated_at").first())
    if cfg_b:
        return cfg_b
    # Global
    cfg_g = (ConfiguracionExpensa.objects
             .filter(activo=True, alcance="GLOBAL")
             .order_by("-updated_at").first())
    return cfg_g


def ensure_sample_estructura():
    """
    Crea datos mínimos de estructura si no existen:
    Bloques A/B, pisos 1/2, unidades 101/102 por piso.
    """
    torre_a, _ = Bloque.objects.get_or_create(nombre="Torre A", defaults={"descripcion": "Bloque principal"})
    torre_b, _ = Bloque.objects.get_or_create(nombre="Torre B", defaults={"descripcion": "Bloque secundario"})

    items = []
    for torre in (torre_a, torre_b):
        for nivel, nombre in [(1, "1"), (2, "2")]:
            piso, _ = Piso.objects.get_or_create(
                bloque=torre, nivel=nivel,
                defaults={"nombre": nombre, "uso": "Residencial"}
            )
            for numero in ("101", "102") if nivel == 1 else ("201", "202"):
                uni, _ = UnidadHabitacional.objects.get_or_create(
                    piso=piso, numero=numero,
                    defaults={"estado": "OCUP"}
                )
                items.append(uni)
    return torre_a, torre_b, items


def seed_configuraciones(torre_a, sample_unidad):
    """
    Crea 3 configuraciones: GLOBAL, BLOQUE(Torre A) y UNIDAD(sample_unidad).
    """
    cfg_g, _ = ConfiguracionExpensa.objects.get_or_create(
        alcance="GLOBAL", nombre="Expensa Global estándar",
        defaults=dict(
            periodicidad="MENSUAL",
            monto_base=Decimal("300.00"),
            dia_vencimiento=10,
            dias_gracia=3,
            recargo_mora_pct=Decimal("2.50"),
            recargo_mora_fijo=Decimal("5.00"),
            activo=True,
        )
    )

    cfg_b, _ = ConfiguracionExpensa.objects.get_or_create(
        alcance="BLOQUE", bloque=torre_a, nombre="Expensa Torre A",
        defaults=dict(
            periodicidad="MENSUAL",
            monto_base=Decimal("350.00"),
            dia_vencimiento=8,
            dias_gracia=2,
            recargo_mora_pct=Decimal("3.00"),
            recargo_mora_fijo=Decimal("0.00"),
            activo=True,
        )
    )

    cfg_u, _ = ConfiguracionExpensa.objects.get_or_create(
        alcance="UNIDAD", unidad=sample_unidad, nombre=f"Expensa preferencial U{sample_unidad.numero}",
        defaults=dict(
            periodicidad="MENSUAL",
            monto_base=Decimal("500.00"),
            dia_vencimiento=5,
            dias_gracia=0,
            recargo_mora_pct=Decimal("0.00"),
            recargo_mora_fijo=Decimal("10.00"),
            activo=True,
        )
    )
    return cfg_g, cfg_b, cfg_u


def seed_multas():
    data = [
        dict(nombre="Ruido nocturno", descripcion="Incumplimiento de normas de convivencia", monto_fijo=Decimal("80.00")),
        dict(nombre="Daño en áreas comunes", descripcion="Reparación por daños", monto_fijo=Decimal("150.00")),
        dict(nombre="Basura fuera de horario", descripcion="Sanción por sacar residuos fuera de horario", monto_fijo=Decimal("50.00")),
        dict(nombre="Uso indebido de parqueo", descripcion="Estacionamiento no autorizado", monto_fijo=Decimal("100.00")),
    ]
    for d in data:
        TipoMulta.objects.get_or_create(nombre=d["nombre"], defaults=d)


def seed_series():
    SerieComprobante.objects.get_or_create(nombre="A", defaults={"secuencia": 1})


@transaction.atomic
def generate_cuotas_for_period(year: int, month: int):
    """
    Genera cuotas para TODAS las unidades visibles, creando un item EXPENSA
    según la configuración aplicable. Si ya existe la cuota (unidad+periodo), la omite.
    """
    periodo = first_day(year, month)

    unidades = (UnidadHabitacional.objects
                .select_related("piso", "piso__bloque")
                .all())

    created = 0
    for u in unidades:
        cfg = applicable_config(u)
        if not cfg:
            # si no hay config activa, saltamos
            continue

        cuota, created_flag = Cuota.objects.get_or_create(
            unidad=u, periodo=periodo,
            defaults=dict(
                vencimiento=clamp_due_day(year, month, cfg.dia_vencimiento),
                estado="PEND",
                monto_total=Decimal("0.00"),
                monto_pagado_acum=Decimal("0.00"),
                saldo=Decimal("0.00"),
                piso=u.piso,
                bloque=u.piso.bloque,
                titular_asignacion=UsuarioUnidad.objects
                    .filter(unidad=u, estado="ACT", es_principal=True)
                    .order_by("-created_at").first()
            )
        )
        if not created_flag:
            continue

        # Item EXPENSA base
        CuotaItem.objects.create(
            cuota=cuota,
            tipo="EXPENSA",
            concepto=f"Expensa {periodo:%B %Y}".capitalize(),
            monto=cfg.monto_base
        )

        # Recalcular totales
        cuota.recomputar_totales()
        cuota.marcar_pagada_si_corresponde()
        cuota.save(update_fields=["monto_total", "saldo", "estado"])

        created += 1

    return created


class Command(BaseCommand):
    help = "Seed de datos de Finanzas: estructura mínima, configuraciones, multas, series y (opcional) cuotas."

    def add_arguments(self, parser):
        parser.add_argument("--generate-cuotas", action="store_true", help="Genera cuotas para el periodo indicado.")
        parser.add_argument("--year", type=int, default=timezone.now().year, help="Año del periodo (por defecto: año actual).")
        parser.add_argument("--month", type=int, default=timezone.now().month, help="Mes (1-12) del periodo (por defecto: mes actual).")

    def handle(self, *args, **opts):
        self.stdout.write(self.style.NOTICE("→ Seeding estructura mínima (si no existe)…"))
        torre_a, torre_b, unidades = ensure_sample_estructura()

        self.stdout.write(self.style.NOTICE("→ Seeding configuraciones de expensa…"))
        sample_unidad = unidades[0]
        cfgs = seed_configuraciones(torre_a, sample_unidad)

        self.stdout.write(self.style.NOTICE("→ Seeding tipos de multa…"))
        seed_multas()

        self.stdout.write(self.style.NOTICE("→ Seeding series de comprobantes…"))
        seed_series()

        if opts["generate_cuotas"]:
            y, m = int(opts["year"]), int(opts["month"])
            self.stdout.write(self.style.NOTICE(f"→ Generando cuotas para {y}-{m:02d}…"))
            created = generate_cuotas_for_period(y, m)
            self.stdout.write(self.style.SUCCESS(f"✔ Cuotas creadas: {created}"))
        else:
            self.stdout.write(self.style.WARNING("↷ Omitida generación de cuotas (usa --generate-cuotas para crear)."))

        self.stdout.write(self.style.SUCCESS("✔ Seed de Finanzas completado."))
