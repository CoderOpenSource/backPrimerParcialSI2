from datetime import timedelta
from django.utils import timezone
from django.conf import settings
from django.contrib.auth import get_user_model

from django.utils.dateparse import parse_datetime
from django.db.models import Q

from rest_framework import views, viewsets, permissions, response, status
from rest_framework.decorators import action
from rest_framework_simplejwt.tokens import RefreshToken

from .serializers import (
    LoginSerializer,
    UserSerializer,
    AuditLogSerializer,
)
from .models import AuditLog
from .utils import audit

User = get_user_model()

PASSWORD_MAX_AGE_DAYS = getattr(settings, "PASSWORD_MAX_AGE_DAYS", 90)
REQUIRE_FIRST_LOGIN_CHANGE = getattr(settings, "REQUIRE_FIRST_LOGIN_CHANGE", False)


# ---------- AUTH ----------
class LoginView(views.APIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        s = LoginSerializer(data=request.data, context={"request": request})
        s.is_valid(raise_exception=True)
        user = s.validated_data["user"]

        # Caducidad / primera vez
        now = timezone.now()
        must_change = False
        update_fields = []

        if user.last_password_change is None:
            if REQUIRE_FIRST_LOGIN_CHANGE:
                must_change = True
            else:
                user.last_password_change = now
                update_fields.append("last_password_change")
        else:
            max_age = timedelta(days=PASSWORD_MAX_AGE_DAYS)
            if now - user.last_password_change > max_age:
                must_change = True

        if user.must_change_password != must_change:
            user.must_change_password = must_change
            update_fields.append("must_change_password")

        if update_fields:
            user.save(update_fields=update_fields)

        refresh = RefreshToken.for_user(user)

        # Auditoría
        audit(request, action="LOGIN", entity="Auth", record_id=user.id, user=user)

        return response.Response({
            "access": str(refresh.access_token),
            "refresh": str(refresh),
            "user": {
                "id": user.id,
                "username": user.username,
                "email": user.email,
                "role": user.role,
                "is_active": user.is_active,
                "must_change_password": user.must_change_password,
            },
        })


# ---------- USERS ----------
class IsAdminOrReadSelf(permissions.BasePermission):
    """
    Admin: acceso total.
    No admin: /me, /me/fcm-token, /me/change-password; y retrieve de sí mismo.
    """
    def has_permission(self, request, view):
        if request.user and request.user.is_staff:
            return True
        if view.action in ["me", "set_fcm_token", "change_my_password"] and request.user.is_authenticated:
            return True
        return view.action in ["retrieve"] and request.user.is_authenticated

    def has_object_permission(self, request, view, obj):
        if request.user and request.user.is_staff:
            return True
        return obj.pk == request.user.pk

# users/views.py
from rest_framework import views, viewsets, permissions, response, status, filters
from rest_framework.pagination import PageNumberPagination
# ... (resto de imports)

class DefaultPagination(PageNumberPagination):
    page_size = 10                     # ← 10 por página por defecto
    page_size_query_param = "page_size"  # ← permite override: ?page_size=50
    max_page_size = 100

class UserViewSet(viewsets.ModelViewSet):
    """
    CRUD de usuarios.
    - Admin: listar/crear/editar/bloquear, reset de password.
    - Usuario: /me, cambio de password propio y set de FCM.
    """
    queryset = User.objects.exclude(role="ADMIN").order_by("id")
    serializer_class = UserSerializer
    permission_classes = [IsAdminOrReadSelf]

    # 🔎 filtros y orden (para que funcione ?search= y ?ordering=)
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["username", "email", "first_name", "last_name"]
    ordering_fields = ["id", "username", "email", "date_joined", "is_active", "role"]
    ordering = ["id"]

    # 📄 paginación local (10 por página + ?page_size=)
    pagination_class = DefaultPagination

    # --- acciones del propio usuario ---
    @action(detail=False, methods=["get"], url_path="me", permission_classes=[permissions.IsAuthenticated])
    def me(self, request):
        ser = self.get_serializer(request.user)
        return response.Response(ser.data)

    @action(detail=False, methods=["post"], url_path="me/fcm-token", permission_classes=[permissions.IsAuthenticated])
    def set_fcm_token(self, request):
        token = (request.data.get("fcm_token") or "").strip()
        if not token:
            return response.Response({"detail": "fcm_token requerido."}, status=status.HTTP_400_BAD_REQUEST)
        request.user.fcm_token = token
        request.user.save(update_fields=["fcm_token"])
        return response.Response({"detail": "Token actualizado."})

    @action(detail=False, methods=["post"], url_path="me/change-password", permission_classes=[permissions.IsAuthenticated])
    def change_my_password(self, request):
        old = request.data.get("old_password")
        new = request.data.get("new_password")
        if not old or not new:
            return response.Response({"detail": "old_password y new_password son requeridos."}, status=400)
        if not request.user.check_password(old):
            return response.Response({"detail": "Contraseña actual incorrecta."}, status=400)
        request.user.set_password(new)
        request.user.must_change_password = False
        request.user.save(update_fields=["password", "must_change_password"])
        return response.Response({"detail": "Contraseña actualizada."})

    # --- acciones administrativas ---
    @action(detail=True, methods=["post"], url_path="reset-password", permission_classes=[permissions.IsAdminUser])
    def reset_password(self, request, pk=None):
        temp = request.data.get("temp_password")
        if not temp:
            return response.Response({"detail": "temp_password requerido."}, status=400)
        user = self.get_object()
        user.set_password(temp)
        user.must_change_password = True
        user.save(update_fields=["password", "must_change_password"])
        return response.Response({"detail": "Password temporal asignado y flag de cambio activado."})

    @action(detail=True, methods=["post"], url_path="activate", permission_classes=[permissions.IsAdminUser])
    def activate(self, request, pk=None):
        user = self.get_object()
        user.is_active = True
        user.save(update_fields=["is_active"])
        return response.Response({"detail": "Usuario activado."})

    @action(detail=True, methods=["post"], url_path="deactivate", permission_classes=[permissions.IsAdminUser])
    def deactivate(self, request, pk=None):
        user = self.get_object()
        user.is_active = False
        user.save(update_fields=["is_active"])
        return response.Response({"detail": "Usuario desactivado."})


# ---------- AUDIT (solo lectura) ----------
class CanViewAudit(permissions.BasePermission):
    """
    Permite listar/ver logs a:
    - admins (is_staff) o superusers
    - usuarios con permiso 'users.view_auditlog'
    """
    def has_permission(self, request, view):
        u = request.user
        return bool(
            u and u.is_authenticated and (
                u.is_staff or u.is_superuser or u.has_perm("users.view_auditlog")
            )
        )


class AuditLogViewSet(viewsets.ReadOnlyModelViewSet):
    """
    Auditoría (solo lectura).
    Filtros por query params:
      ?action=CREATE|UPDATE|DELETE|LOGIN|LOGOUT
      ?user=<id>
      ?entity=UnidadHabitacional
      ?q=<texto> (entity/record_id/extra)
      ?date_from=YYYY-MM-DDTHH:MM:SS
      ?date_to=YYYY-MM-DDTHH:MM:SS
      ?ordering=-created_at (default)
    """
    serializer_class = AuditLogSerializer
    permission_classes = [CanViewAudit]

    def get_queryset(self):
        qs = AuditLog.objects.select_related("user").all()

        action = self.request.query_params.get("action")
        user_id = self.request.query_params.get("user")
        entity = self.request.query_params.get("entity")
        q = self.request.query_params.get("q")
        date_from = self.request.query_params.get("date_from")
        date_to = self.request.query_params.get("date_to")

        if action:
            qs = qs.filter(action=action)
        if user_id:
            qs = qs.filter(user_id=user_id)
        if entity:
            qs = qs.filter(entity__iexact=entity)
        if q:
            qs = qs.filter(
                Q(entity__icontains=q) |
                Q(record_id__icontains=q) |
                Q(extra__icontains=q)
            )
        if date_from:
            df = parse_datetime(date_from)
            if df:
                qs = qs.filter(created_at__gte=df)
        if date_to:
            dt = parse_datetime(date_to)
            if dt:
                qs = qs.filter(created_at__lte=dt)

        ordering = self.request.query_params.get("ordering") or "-created_at"
        allowed = {"created_at", "-created_at", "action", "-action", "user", "-user"}
        if ordering in allowed:
            qs = qs.order_by(ordering)
        else:
            qs = qs.order_by("-created_at")

        return qs

# users/views.py
from django.contrib.auth.models import Group, Permission
from rest_framework import viewsets, permissions, response, status
from rest_framework.decorators import action
from django.db.models import Q

from .serializers import (
    LoginSerializer,
    UserSerializer,
    AuditLogSerializer,
    PermissionSerializer,   # NUEVO
    GroupSerializer,        # NUEVO
)
from .utils import audit

# --- NUEVO: Listado de permisos (solo lectura) ---
class PermissionViewSet(viewsets.ReadOnlyModelViewSet):
    """
    Lista y retrieve de permisos para construir el selector en UI.
    Filtros útiles:
      ?q=texto (name/codename/app_label)
      ?app=users (filtra por app_label)
    """
    serializer_class = PermissionSerializer
    permission_classes = [permissions.IsAdminUser]

    def get_queryset(self):
        qs = Permission.objects.select_related("content_type").all().order_by("content_type__app_label", "codename")
        q = self.request.query_params.get("q")
        app = self.request.query_params.get("app")
        if q:
            qs = qs.filter(
                Q(name__icontains=q) |
                Q(codename__icontains=q) |
                Q(content_type__app_label__icontains=q)
            )
        if app:
            qs = qs.filter(content_type__app_label=app)
        return qs


# --- NUEVO: CRUD de Roles (Groups) con permisos ---
class GroupViewSet(viewsets.ModelViewSet):
    """
    CRUD de Roles.
    - Crea/edita roles enviando 'name' y 'permissions': [ids].
    - Auditoría en create/update/destroy.
    Filtros:
      ?q=texto (name)
    """
    queryset = Group.objects.prefetch_related("permissions").all().order_by("name")
    serializer_class = GroupSerializer
    permission_classes = [permissions.IsAdminUser]

    def get_queryset(self):
        qs = super().get_queryset()
        q = self.request.query_params.get("q")
        if q:
            qs = qs.filter(name__icontains=q)
        return qs

    def perform_create(self, serializer):
        group = serializer.save()
        # auditoría
        audit(self.request, action="CREATE", entity="Group", record_id=group.id, user=self.request.user,
              extra={"name": group.name, "permissions": list(group.permissions.values_list("id", flat=True))})

    def perform_update(self, serializer):
        group = serializer.save()
        audit(self.request, action="UPDATE", entity="Group", record_id=group.id, user=self.request.user,
              extra={"name": group.name, "permissions": list(group.permissions.values_list("id", flat=True))})

    def perform_destroy(self, instance):
        gid = instance.id
        name = instance.name
        pks = list(instance.permissions.values_list("id", flat=True))
        super().perform_destroy(instance)
        audit(self.request, action="DELETE", entity="Group", record_id=gid, user=self.request.user,
              extra={"name": name, "permissions": pks})
