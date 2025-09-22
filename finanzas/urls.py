from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import ConfiguracionExpensaViewSet, TipoMultaViewSet, CuotaViewSet, PagoViewSet

router = DefaultRouter()
router.register(r"config", ConfiguracionExpensaViewSet, basename="config-expensa")
router.register(r"multas", TipoMultaViewSet, basename="tipo-multa")
router.register(r"cuotas", CuotaViewSet, basename="cuotas")
router.register(r"pagos", PagoViewSet, basename="pagos")

urlpatterns = [
    path("", include(router.urls)),
]
