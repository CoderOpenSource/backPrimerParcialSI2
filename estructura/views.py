# apps/estructura/views.py
from django.db.models import Count
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import viewsets, permissions
from rest_framework.filters import SearchFilter, OrderingFilter
from rest_framework.parsers import JSONParser, MultiPartParser, FormParser
from rest_framework.pagination import PageNumberPagination

from .models import Bloque, Piso, UnidadHabitacional, UnidadFoto
from .serializers import (
    BloqueSerializer, PisoSerializer,
    UnidadHabitacionalSerializer, UnidadFotoSerializer
)

# ------- Permisos: lectura para autenticados, escritura solo admin (ajústalo a tu app) -------
class IsAdmin(permissions.BasePermission):
    def has_permission(self, request, view):
        # Ajusta esta lógica a tu sistema de roles
        return bool(request.user and request.user.is_authenticated and getattr(request.user, "is_staff", False))

class AdminWriteAuthenticatedReadMixin:
    permission_classes = [permissions.IsAuthenticated]

    def get_permissions(self):
        if self.action in ["list", "retrieve"]:
            return [permissions.IsAuthenticated()]
        return [IsAdmin()]

# ------- Paginación 10 por página -------
class PageTenPagination(PageNumberPagination):
    page_size = 10
    page_size_query_param = "page_size"   # por si quieres permitir cambiarlo
    max_page_size = 100


# ================== BLOQUES ==================
class BloqueViewSet(AdminWriteAuthenticatedReadMixin, viewsets.ModelViewSet):
    """
    CRUD de Bloques.
    - Subida de portada con multipart/form-data usando el alias `cover`.
    - Filtros básicos, búsqueda y orden.
    """
    serializer_class = BloqueSerializer
    pagination_class = PageTenPagination
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    queryset = (
        Bloque.objects
        .all()
        .annotate(pisos_count=Count("pisos"))
        .order_by("nombre")
    )

    filter_backends = [DjangoFilterBackend, SearchFilter, OrderingFilter]
    filterset_fields = {
        "nombre": ["exact", "icontains"],
    }
    search_fields = ["nombre", "descripcion"]
    ordering_fields = ["nombre", "id"]
    ordering = ["nombre"]


# ================== PISOS ==================
class PisoViewSet(AdminWriteAuthenticatedReadMixin, viewsets.ModelViewSet):
    """
    CRUD de Pisos.
    - `cover` alias para portada (multipart compatible).
    - Filtros: por bloque y nivel.
    """
    serializer_class = PisoSerializer
    pagination_class = PageTenPagination
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    queryset = (
        Piso.objects
        .select_related("bloque")
        .all()
        .annotate(unidades_count=Count("unidades"))
        .order_by("bloque_id", "nivel")
    )

    filter_backends = [DjangoFilterBackend, SearchFilter, OrderingFilter]
    filterset_fields = {
        "bloque": ["exact"],
        "nivel": ["exact", "gte", "lte"],
        "nombre": ["exact", "icontains"],
    }
    search_fields = ["nombre", "uso", "descripcion", "bloque__nombre"]
    ordering_fields = ["bloque", "nivel", "nombre", "id"]
    ordering = ["bloque", "nivel"]


# ================== UNIDADES ==================
class UnidadHabitacionalViewSet(AdminWriteAuthenticatedReadMixin, viewsets.ModelViewSet):
    """
    CRUD de Unidades.
    - `cover` alias para portada (multipart compatible).
    - Galería `fotos` se expone solo-lectura; su CRUD va en UnidadFotoViewSet.
    """
    serializer_class = UnidadHabitacionalSerializer
    pagination_class = PageTenPagination
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    queryset = (
        UnidadHabitacional.objects
        .select_related("piso", "piso__bloque")
        .prefetch_related("fotos")
        .all()
        .order_by("piso_id", "numero")
    )

    filter_backends = [DjangoFilterBackend, SearchFilter, OrderingFilter]
    filterset_fields = {
        "piso": ["exact"],
        "estado": ["exact"],
        "dormitorios": ["exact", "gte", "lte"],
        "banos": ["exact", "gte", "lte"],
    }
    search_fields = [
        "numero", "puerta",
        "piso__nombre", "piso__bloque__nombre",
    ]
    ordering_fields = ["piso", "numero", "estado", "dormitorios", "banos", "id"]
    ordering = ["piso", "numero"]


# ================== FOTOS DE UNIDAD ==================
class UnidadFotoViewSet(AdminWriteAuthenticatedReadMixin, viewsets.ModelViewSet):
    """
    CRUD de fotos de una unidad.
    - Subida de imagen con alias `image` (multipart/form-data).
    - Filtra por `unidad` y permite ordenar por `orden`.
    """
    serializer_class = UnidadFotoSerializer
    pagination_class = PageTenPagination
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    queryset = (
        UnidadFoto.objects
        .select_related("unidad", "unidad__piso", "unidad__piso__bloque")
        .all()
        .order_by("unidad_id", "orden", "id")
    )

    filter_backends = [DjangoFilterBackend, SearchFilter, OrderingFilter]
    filterset_fields = {
        "unidad": ["exact"],
    }
    search_fields = ["caption", "unidad__numero", "unidad__piso__nombre", "unidad__piso__bloque__nombre"]
    ordering_fields = ["orden", "id", "unidad"]
    ordering = ["unidad", "orden", "id"]

# +++ en imports de views.py
from django.db import IntegrityError
from rest_framework.exceptions import ValidationError
from .models import Bloque, Piso, UnidadHabitacional, UnidadFoto, UsuarioUnidad
from .serializers import (
    BloqueSerializer, PisoSerializer,
    UnidadHabitacionalSerializer, UnidadFotoSerializer,
    UsuarioUnidadSerializer,
)

# +++ al final del archivo (debajo de UnidadFotoViewSet)
class UsuarioUnidadViewSet(AdminWriteAuthenticatedReadMixin, viewsets.ModelViewSet):
    """
    CRUD de asignaciones Usuario–Unidad con historial.
    Reglas de unicidad se refuerzan en DB; aquí se capturan para error legible.
    """
    serializer_class = UsuarioUnidadSerializer
    pagination_class = PageTenPagination
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    queryset = (
        UsuarioUnidad.objects
        .select_related("user", "unidad", "unidad__piso", "unidad__piso__bloque")
        .all()
        .order_by("-estado", "-created_at", "user_id")
    )

    filter_backends = [DjangoFilterBackend, SearchFilter, OrderingFilter]
    filterset_fields = {
        "user": ["exact"],
        "unidad": ["exact"],
        "rol_en_unidad": ["exact"],
        "estado": ["exact"],
        "es_principal": ["exact"],
    }
    search_fields = [
        "user__username", "user__email",
        "unidad__numero", "unidad__piso__nombre", "unidad__piso__bloque__nombre",
    ]
    ordering_fields = ["created_at", "updated_at", "estado", "rol_en_unidad", "user", "unidad"]
    ordering = ["-estado", "-created_at", "user"]

    def perform_create(self, serializer):
        try:
            serializer.save()
        except IntegrityError as e:
            msg = str(e)
            if "uq_user_unidad_activa" in msg:
                raise ValidationError({"non_field_errors": ["El usuario ya tiene una asignación ACTIVA para esa unidad."]})
            if "uq_principal_por_usuario_activo" in msg:
                raise ValidationError({"es_principal": ["Solo puede existir una unidad principal ACTIVA por usuario."]})
            raise

    def perform_update(self, serializer):
        try:
            serializer.save()
        except IntegrityError as e:
            msg = str(e)
            if "uq_user_unidad_activa" in msg:
                raise ValidationError({"non_field_errors": ["El usuario ya tiene una asignación ACTIVA para esa unidad."]})
            if "uq_principal_por_usuario_activo" in msg:
                raise ValidationError({"es_principal": ["Solo puede existir una unidad principal ACTIVA por usuario."]})
            raise
