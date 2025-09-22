# apps/expensas/reportes.py
from datetime import date
from django.db.models import Sum, Count, Q, F, DecimalField, Case, When
from django.db.models.functions import TruncMonth, Coalesce
from rest_framework import viewsets, permissions, response
from django.utils import timezone
from .models import Cuota, CuotaItem, Pago

def _range(request):
    """Lee rango de fechas (periodo / vencimiento / fecha pago). Por simplicidad: por periodo."""
    from_str = request.query_params.get("from")
    to_str   = request.query_params.get("to")
    return (from_str or "2000-01-01", to_str or "2100-12-31")

def _apply_common_filters(qs, request):
    b = request.query_params.get("bloque")
    p = request.query_params.get("piso")
    u = request.query_params.get("unidad")
    if b: qs = qs.filter(bloque_id=b)
    if p: qs = qs.filter(piso_id=p)
    if u: qs = qs.filter(unidad_id=u)
    if request.query_params.get("mis") == "true" and not request.user.is_staff:
        qs = qs.filter(
            unidad__asignaciones_usuario__user=request.user,
            unidad__asignaciones_usuario__estado="ACT"
        ).distinct()
    return qs

class IsAdminOrSelf(permissions.BasePermission):
    def has_permission(self, request, view):
        return request.user.is_authenticated

class ReportesViewSet(viewsets.ViewSet):
    permission_classes = [IsAdminOrSelf]

    # 1) Overview rápido (KPI)
    def overview(self, request):
        f, t = _range(request)
        hoy = timezone.localdate()

        cuotas = _apply_common_filters(Cuota.objects.all(), request).filter(periodo__range=[f, t])
        pagos  = _apply_common_filters(Pago.objects.all(),  request).filter(fecha__date__range=[f, t])

        total_emitido = cuotas.aggregate(s=Coalesce(Sum("monto_total"), 0))["s"]
        total_saldo   = cuotas.aggregate(s=Coalesce(Sum("saldo"), 0))["s"]
        total_pagado  = cuotas.aggregate(s=Coalesce(Sum("monto_pagado_acum"), 0))["s"]
        pendientes    = cuotas.filter(estado="PEND").count()
        pagadas       = cuotas.filter(estado="PAG").count()
        vencidas      = cuotas.filter(estado="PEND", vencimiento__lt=hoy).count()

        cobertura = float(pagadas) / float(pagadas + pendientes) * 100 if (pagadas + pendientes) else 0.0
        recaudado_periodo = pagos.filter(estado__in=["REG","CONC"]).aggregate(s=Coalesce(Sum("monto"), 0))["s"]

        return response.Response({
            "total_emitido": str(total_emitido),
            "total_pagado": str(total_pagado),
            "total_saldo": str(total_saldo),
            "pendientes": pendientes,
            "pagadas": pagadas,
            "vencidas": vencidas,
            "cobertura_pct": round(cobertura, 2),
            "recaudado_periodo": str(recaudado_periodo),
        })

    # 2) Recaudación por mes y por método
    def recaudacion(self, request):
        f, t = _range(request)
        pagos = _apply_common_filters(Pago.objects.filter(fecha__date__range=[f, t]), request)
        q1 = (pagos.filter(estado__in=["REG","CONC"])
                    .annotate(month=TruncMonth("fecha"))
                    .values("month")
                    .annotate(total=Coalesce(Sum("monto"), 0))
                    .order_by("month"))
        por_mes = [{"month": r["month"].strftime("%Y-%m"), "total": str(r["total"])} for r in q1]

        q2 = (pagos.filter(estado__in=["REG","CONC"])
                    .values("metodo")
                    .annotate(total=Coalesce(Sum("monto"), 0))
                    .order_by("-total"))
        por_metodo = [{"metodo": r["metodo"], "total": str(r["total"])} for r in q2]
        return response.Response({"por_mes": por_mes, "por_metodo": por_metodo})

    # 3) Cartera y aging (0–30, 31–60, 61–90, 90+)
    def cartera(self, request):
        hoy = timezone.localdate()
        cuotas = _apply_common_filters(Cuota.objects.filter(estado="PEND"), request)
        # días de atraso
        qs = cuotas.annotate(dias=(hoy - F("vencimiento"))).values("id", "saldo", "dias")
        # bucketing
        bucket = Case(
            When(vencimiento__gte=hoy, then=models.Value("no_vencido")),
            When(vencimiento__lt=hoy,   then=models.Value("vencido")),
            output_field=models.CharField(),
        )
        # aging por rangos
        b0  = cuotas.filter(vencimiento__gte=hoy).aggregate(s=Coalesce(Sum("saldo"), 0))["s"]
        b30 = cuotas.filter(vencimiento__lt=hoy, vencimiento__gte=hoy.replace(day=hoy.day)-timezone.timedelta(days=30)).aggregate(s=Coalesce(Sum("saldo"), 0))["s"]
        b60 = cuotas.filter(vencimiento__lt=hoy-timezone.timedelta(days=30), vencimiento__gte=hoy-timezone.timedelta(days=60)).aggregate(s=Coalesce(Sum("saldo"), 0))["s"]
        b90 = cuotas.filter(vencimiento__lt=hoy-timezone.timedelta(days=60), vencimiento__gte=hoy-timezone.timedelta(days=90)).aggregate(s=Coalesce(Sum("saldo"), 0))["s"]
        b90p= cuotas.filter(vencimiento__lt=hoy-timezone.timedelta(days=90)).aggregate(s=Coalesce(Sum("saldo"), 0))["s"]

        return response.Response({
            "no_vencido": str(b0),
            "d0_30": str(b30),
            "d31_60": str(b60),
            "d61_90": str(b90),
            "d90_plus": str(b90p),
        })

    # 4) Mora y Multas (por mes / tipo)
    def mora_y_multas(self, request):
        f, t = _range(request)
        items = _apply_common_filters(
            CuotaItem.objects.filter(cuota__periodo__range=[f, t]),
            request
        ).select_related("tipo_multa")

        # Mora: usamos AJUSTE con concepto que contenga "Mora" (o marca si la agregaste)
        mora = (items.filter(tipo="AJUSTE", concepto__icontains="mora")
                      .annotate(month=TruncMonth("created_at"))
                      .values("month")
                      .annotate(total=Coalesce(Sum("monto"), 0))
                      .order_by("month"))
        mora_por_mes = [{"month": r["month"].strftime("%Y-%m"), "total": str(r["total"])} for r in mora]

        # Multas por tipo
        multas = (items.filter(tipo="MULTA")
                        .values("tipo_multa__id", "tipo_multa__nombre")
                        .annotate(total=Coalesce(Sum("monto"), 0), n=Count("id"))
                        .order_by("-total"))
        multas_por_tipo = [
            {"tipo_id": r["tipo_multa__id"], "tipo": r["tipo_multa__nombre"], "total": str(r["total"]), "count": r["n"]}
            for r in multas
        ]
        return response.Response({"mora_por_mes": mora_por_mes, "multas_por_tipo": multas_por_tipo})

    # 5) Top deudores
    def top_deudores(self, request):
        cuotas = _apply_common_filters(Cuota.objects.filter(estado="PEND"), request)
        agg = (cuotas.values("unidad_id", "bloque__nombre", "piso__nombre", "unidad__numero")
                     .annotate(saldo_total=Coalesce(Sum("saldo"), 0))
                     .order_by("-saldo_total")[:50])
        data = [{
            "unidad_id": r["unidad_id"],
            "unidad_label": " · ".join([x for x in [r["bloque__nombre"], r["piso__nombre"], r["unidad__numero"]] if x]),
            "saldo_total": str(r["saldo_total"]),
        } for r in agg]
        return response.Response({"results": data})
