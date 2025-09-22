from rest_framework.routers import DefaultRouter
from .views import BloqueViewSet, PisoViewSet, UnidadHabitacionalViewSet, UnidadFotoViewSet, UsuarioUnidadViewSet

router = DefaultRouter()
router.register(r"bloques", BloqueViewSet, basename="bloque")
router.register(r"pisos", PisoViewSet, basename="piso")
router.register(r"unidades", UnidadHabitacionalViewSet, basename="unidad")
router.register(r"unidad-fotos", UnidadFotoViewSet, basename="unidad-foto")
router.register(r"usuario-unidades", UsuarioUnidadViewSet, basename="usuario-unidad")
urlpatterns = router.urls
