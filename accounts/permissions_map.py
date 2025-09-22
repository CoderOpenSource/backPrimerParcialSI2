# permissions.py
from django.contrib.auth import get_user_model

PERMISSIONS_BY_GROUP = {
    "Admin": {
        "ALL": True,   # Admin tiene control total
    },
    "Contabilidad": {
        "ALL": False,
        "users": {
            "user": ["view_user"],   # Puede ver usuarios (no crear/borrar)
            "auditlog": ["view_auditlog"],  # Puede revisar auditoría
        },
        "estructura": {
            "bloque": ["view_bloque"],
            "unidadhabitacional": ["view_unidadhabitacional"],
        },
    },
    "Residente": {
        "ALL": False,
        "estructura": {
            "unidadhabitacional": ["view_unidadhabitacional"],
        },
        # Aquí podrías meter modelos como "reservas", "pagos"
        # "reservas": {"reserva": ["add_reserva", "view_reserva"]},
    },
    "Guardia": {
        "ALL": False,
        "estructura": {
            "bloque": ["view_bloque"],
            "unidadhabitacional": ["view_unidadhabitacional"],
        },
        "users": {
            "user": ["view_user"],  # Ver residentes (para control de accesos)
        },
    },
    "Mantenimiento": {
        "ALL": False,
        "estructura": {
            "bloque": ["view_bloque"],
            "unidadhabitacional": ["view_unidadhabitacional"],
        },
        # "mantenimiento": {"orden": ["add_orden", "change_orden", "view_orden"]},
    },
}

ADMIN_FLAGS = {
    "is_staff": True,
    "is_superuser": True,
}

User = get_user_model()
