from django.contrib.auth import get_user_model
from rest_framework import serializers
from .models import AuditLog
from django.contrib.auth import authenticate

User = get_user_model()

# users/serializers.py
from rest_framework import serializers
from .models import User

from rest_framework import serializers
from .models import User
from rest_framework import serializers
from .models import User


class UserSerializer(serializers.ModelSerializer):
    """
    - 'avatar': ImageField directo al modelo (sin source).
    - 'photo': alias write_only que escribe en 'avatar'.
    - Soporta borrar enviando avatar="" o photo="".
    - Devuelve 'avatar_url' y normaliza URL absoluta en representación.
    """
    password = serializers.CharField(write_only=True, required=False, allow_blank=False)

    # ✅ NO uses source aquí, porque el field_name == model field
    avatar = serializers.ImageField(required=False, allow_null=True, use_url=True)

    # Alias opcional para escribir (p. ej. si el front manda "photo")
    photo = serializers.ImageField(source="avatar", required=False, allow_null=True, write_only=True)

    avatar_url = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = User
        fields = [
            "id", "username", "email", "role",
            "first_name", "last_name",
            "fcm_token",
            "is_active", "must_change_password", "last_password_change",
            "date_joined",
            # fotos
            "avatar",       # read/write (archivo)
            "photo",        # write-only alias hacia 'avatar'
            "avatar_url",   # read-only: URL absoluta
            # seguridad
            "password",
        ]
        read_only_fields = ["id", "date_joined", "last_password_change", "avatar_url"]

    # --- normaliza borrado "" -> None ---
    def validate(self, attrs):
        initial = self.initial_data or {}
        # si llegan como "" en multipart o JSON, interpretamos como borrar
        for key in ("avatar", "photo"):
            if key in initial and initial.get(key) == "":
                # 'photo' escribe en 'avatar' por el source
                attrs["avatar"] = None
        return attrs

    def get_avatar_url(self, obj):
        try:
            return obj.avatar.url if obj.avatar else None
        except Exception:
            return None

    # --- representación con URLs absolutas ---
    def to_representation(self, instance):
        data = super().to_representation(instance)
        req = self.context.get("request")

        def absurl(url):
            if not url:
                return None
            if req and not str(url).startswith(("http://", "https://")):
                return req.build_absolute_uri(url)
            return url

        # si DRF devolvió relativa, normalizamos
        data["avatar"] = absurl(data.get("avatar"))
        data["avatar_url"] = absurl(self.get_avatar_url(instance))
        return data

    # --- create ---
    def create(self, validated_data):
        password = validated_data.pop("password", None)
        user = User(**validated_data)
        if password:
            user.set_password(password)
            user.must_change_password = True
        else:
            user.set_unusable_password()
            user.must_change_password = True
        user.save()
        return user

    # --- update ---
    def update(self, instance, validated_data):
        password = validated_data.pop("password", None)
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        if password:
            instance.set_password(password)
            instance.must_change_password = False
        instance.save()
        return instance

class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True)

    def validate(self, attrs):
        email = attrs.get("email")
        password = attrs.get("password")

        # Autenticación por email o username (cae a username si no hay email)
        user = authenticate(
            request=self.context.get("request"),
            username=email,  # si tu AUTH usa username=email, queda OK
            password=password,
        )
        if not user:
            # fallback: buscar por email -> username
            try:
                u = User.objects.get(email=email)
                user = authenticate(
                    request=self.context.get("request"),
                    username=u.username,
                    password=password,
                )
            except User.DoesNotExist:
                pass

        if not user:
            raise serializers.ValidationError("Credenciales inválidas.")

        if not user.is_active:
            raise serializers.ValidationError("Usuario desactivado.")

        attrs["user"] = user
        return attrs
class AuditLogSerializer(serializers.ModelSerializer):
    user_username = serializers.SerializerMethodField()

    class Meta:
        model = AuditLog
        fields = [
            "id",
            "created_at",
            "action",
            "entity",
            "record_id",
            "extra",
            "user",
            "user_username",
        ]
        read_only_fields = fields  # todo read-only

    def get_user_username(self, obj):
        return obj.user.username if obj.user else None

# users/serializers.py
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from rest_framework import serializers

from .models import AuditLog
from django.contrib.auth import authenticate  # ya lo usas arriba

User = get_user_model()

# --- NUEVO: Permisos ---
class PermissionSerializer(serializers.ModelSerializer):
    """
    Solo lectura. Sirve para poblar el selector de permisos en el front.
    """
    app_label = serializers.SerializerMethodField()

    class Meta:
        model = Permission
        fields = ["id", "name", "codename", "content_type", "app_label"]
        read_only_fields = fields

    def get_app_label(self, obj):
        return obj.content_type.app_label


class GroupSerializer(serializers.ModelSerializer):
    """
    CRUD de Roles (Groups) + asignación de permisos.
    - Enviar 'permissions': [ids] para setear el rol.
    - 'permissions_detail' viene de solo lectura para UI.
    """
    permissions = serializers.PrimaryKeyRelatedField(
        many=True, queryset=Permission.objects.all(), required=False
    )
    permissions_detail = PermissionSerializer(source="permissions", many=True, read_only=True)

    class Meta:
        model = Group
        fields = ["id", "name", "permissions", "permissions_detail"]
        extra_kwargs = {
            "name": {"required": True}
        }

    def create(self, validated_data):
        perms = validated_data.pop("permissions", [])
        group = Group.objects.create(**validated_data)
        if perms:
            group.permissions.set(perms)
        return group

    def update(self, instance, validated_data):
        perms = validated_data.pop("permissions", None)
        for k, v in validated_data.items():
            setattr(instance, k, v)
        instance.save()
        if perms is not None:
            instance.permissions.set(perms)
        return instance
