# users/urls.py (o donde definas estas rutas)
from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import (
    UserViewSet,
    AuditLogViewSet,
    LoginView,
    PermissionViewSet,  # <-- NUEVO
    GroupViewSet,       # <-- NUEVO
)

router = DefaultRouter()
router.register(r"users", UserViewSet, basename="user")
router.register(r"audit-logs", AuditLogViewSet, basename="auditlog")
router.register(r"permissions", PermissionViewSet, basename="permission")  # <-- NUEVO
router.register(r"roles", GroupViewSet, basename="role")                   # <-- NUEVO

urlpatterns = [
    path("", include(router.urls)),
    path("auth/login", LoginView.as_view()),
]
