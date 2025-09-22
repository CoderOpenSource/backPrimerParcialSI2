# finanzas/mora.py  (o donde prefieras)
from decimal import Decimal
from django.db import transaction
from ..models import CuotaItem
from ..models import calcular_mora
from .services import resolve_config

@transaction.atomic
def aplicar_o_actualizar_mora(cuota) -> Decimal:
    cfg = resolve_config(cuota.unidad)
    mora_hoy = calcular_mora(cuota, cfg) if cfg else Decimal("0.00")

    concepto = f"Mora por atraso {cuota.periodo.strftime('%Y-%m')}"
    it = cuota.items.filter(tipo="AJUSTE", concepto=concepto).first()

    # si no corresponde mora hoy, elimina item (si existía)
    if mora_hoy <= 0:
        if it:
            it.delete()
            cuota.recomputar_totales()
            cuota.marcar_pagada_si_corresponde()
            cuota.save(update_fields=["monto_total", "saldo", "estado"])
        return Decimal("0.00")

    if it:
        if it.monto != mora_hoy:
            it.monto = mora_hoy
            it.save(update_fields=["monto"])
    else:
        CuotaItem.objects.create(
            cuota=cuota, tipo="AJUSTE", concepto=concepto, monto=mora_hoy
        )

    cuota.recomputar_totales()
    cuota.marcar_pagada_si_corresponde()
    cuota.save(update_fields=["monto_total", "saldo", "estado"])
    return mora_hoy
