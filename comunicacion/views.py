# apps/comunicacion/views.py
from django.utils import timezone
from django.db.models import Q
from rest_framework import viewsets, permissions
from rest_framework.decorators import action
from rest_framework.response import Response
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters as drf_filters
from .services import publicar_y_enviar_push
from .models import Aviso
from .serializers import AvisoSerializer
from estructura.models import UsuarioUnidad
from rest_framework import status

class IsAdminOrReadOnly(permissions.BasePermission):
    def has_permission(self, request, view):
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return bool(request.user and request.user.is_authenticated)
        return bool(request.user and request.user.is_authenticated and getattr(request.user, "is_staff", False))

class AvisoViewSet(viewsets.ModelViewSet):  # 👈 antes: ReadOnlyModelViewSet
    queryset = Aviso.objects.all()
    serializer_class = AvisoSerializer
    permission_classes = [IsAdminOrReadOnly]  # 👈 staff puede crear/editar/borrar
    filter_backends = [DjangoFilterBackend, drf_filters.SearchFilter, drf_filters.OrderingFilter]

    # ⚠️ Campos reales del modelo (nada de publicado_at aquí)
    filterset_fields = ["prioridad", "estado", "vigente_desde"]
    search_fields = ["titulo", "mensaje"]  # 👈 antes tenías "contenido"
    ordering_fields = ["prioridad", "created_at", "vigente_desde"]
    ordering = ["-prioridad", "-created_at"]

    def perform_create(self, serializer):
        # requerido por tu modelo (ForeignKey PROTECT)
        serializer.save(creado_por=self.request.user)

    @action(methods=["get"], detail=False, url_path="mis")
    def mis_avisos(self, request):
        now = timezone.now()
        user = request.user

        unidades_ids = list(
            UsuarioUnidad.objects.filter(user=user, estado="ACT").values_list("unidad_id", flat=True)
        )
        user_role = getattr(user, "role", None)

        qs = (
            Aviso.objects
            .filter(
                Q(estado="PUB") &
                (Q(vigente_desde__isnull=True) | Q(vigente_desde__lte=now)) &
                (Q(vigente_hasta__isnull=True) | Q(vigente_hasta__gte=now))
            )
            .filter(
                (
                    Q(bloques__isnull=True) &
                    Q(pisos__isnull=True) &
                    Q(unidades__isnull=True) &
                    Q(usuarios__isnull=True) &
                    Q(roles=[])   # evita roles__len para no depender de versión
                )
                | Q(usuarios=user)
                | Q(unidades__in=unidades_ids)
                | (Q(roles__contains=[user_role]) if user_role else Q(pk__isnull=True))
            )
        ).distinct().order_by("-prioridad", "-vigente_desde", "-created_at")

        page = self.paginate_queryset(qs)
        if page is not None:
            ser = self.get_serializer(page, many=True)
            return self.get_paginated_response(ser.data)
        ser = self.get_serializer(qs, many=True)
        return Response(ser.data)

    @action(methods=["post"], detail=True, url_path="publicar")
    def publicar(self, request, pk=None):
        aviso = self.get_object()

        # Opcionales por querystring:
        # ?bg=1        -> envía en background (post-commit)
        # ?broadcast=1 -> si no hay segmentación, enviar a todos (cap <= 5000)
        # ?dry=1       -> dry-run (no envía, solo previsualiza destinatarios/tokens)
        def _as_bool(v: str | None) -> bool:
            return str(v).lower() in ("1", "true", "yes", "on")

        background = _as_bool(request.query_params.get("bg"))
        allow_broadcast = _as_bool(request.query_params.get("broadcast"))
        dry_run = _as_bool(request.query_params.get("dry"))

        try:
            data = publicar_y_enviar_push(
                aviso,
                actor=request.user,
                background=background and not dry_run,  # si dry-run, fuerza sync sin envío
                allow_broadcast=allow_broadcast,
                dry_run=dry_run,
            )
            # opcional: log rápido en server
            print("[AVISO publicar] resumen:", data)
            return Response(data, status=status.HTTP_200_OK)
        except Exception as e:
            return Response(
                {"detail": f"Error al publicar/enviar: {e!r}"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
