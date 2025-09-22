# ai/views.py
from rest_framework import viewsets, permissions
from rest_framework.decorators import action
from rest_framework.response import Response
from django.conf import settings
from .utils_forecast import predict_next_days, predict_route_for_dates

class ForecastViewSet(viewsets.ViewSet):
    permission_classes = [permissions.IsAuthenticated]

    @action(detail=False, methods=["get"], url_path="next-days")
    def next_days(self, request):
        """
        Predice ocupación de todas las rutas para los próximos N días.
        Uso: GET /api/ai/forecast/next-days/?days=14
        """
        days = int(request.query_params.get("days", 14))
        pred = predict_next_days(days=days)
        return Response(pred.to_dict(orient="records"))

    @action(detail=False, methods=["get"], url_path="route")
    def route_forecast(self, request):
        """
        Predice ocupación para una ruta y fechas específicas.
        Uso: GET /api/ai/forecast/route/?route=SCZ-LPZ&dates=2025-09-10,2025-09-11
        """
        route = request.query_params.get("route")
        dates = request.query_params.get("dates")  # fechas separadas por coma
        if not route or not dates:
            return Response({"detail": "Se requieren 'route' y 'dates'"}, status=400)

        date_list = [d.strip() for d in dates.split(",")]
        pred = predict_route_for_dates(route, date_list)
        return Response(pred.to_dict(orient="records"))
