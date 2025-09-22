# users/management/commands/seed_usuarios_demo.py
from django.core.management.base import BaseCommand
from django.contrib.auth.models import Group
from django.contrib.auth import get_user_model
from django.utils.text import slugify
from django.db import transaction

from django.utils import timezone

from estructura.models import UnidadHabitacional, UsuarioUnidad  # 👈 usamos la intermedia

User = get_user_model()

ROLE_GROUPS = [
    ("Admin", "ADMIN"),
    ("Contabilidad", "CONT"),
    ("Residente", "RESI"),
    ("Guardia", "GUAR"),
    ("Mantenimiento", "MANT"),
]

DEFAULT_PASS = "123456"  # ⚠️ solo para DEMO


class Command(BaseCommand):
    help = (
        "Crea grupos (roles) y usuarios demo: 1 residente por unidad + "
        "cuentas base (admin/cont/guar/mant), usando la tabla intermedia UsuarioUnidad."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--skip-residents",
            action="store_true",
            default=False,
            help="No crear residentes por unidad (solo grupos y usuarios base).",
        )
        parser.add_argument(
            "--only-residents",
            action="store_true",
            default=False,
            help="Crear solo residentes por unidad (no crea/ajusta cuentas base).",
        )
        parser.add_argument(
            "--rol-unidad",
            default="HAB",
            choices=["PROP", "INQ", "HAB", "AUT"],
            help="Rol dentro de la unidad para el residente demo (default: HAB).",
        )

    def handle(self, *args, **opts):
        skip_res = opts["skip_residents"]
        only_res = opts["only_residents"]
        rol_unidad = opts["rol_unidad"]

        # --- 1) Grupos (roles) ---
        created_groups = 0
        name_to_group = {}
        for group_name, _role_code in ROLE_GROUPS:
            group, created = Group.objects.get_or_create(name=group_name)
            name_to_group[group_name] = group
            if created:
                created_groups += 1
            self.stdout.write(f"✓ Grupo verificado/creado: {group_name}")
        self.stdout.write(self.style.SUCCESS(f"Grupos listos (nuevos: {created_groups})"))

        # --- 2) Usuarios base (admin/cont/guar/mant) ---
        if not only_res:
            base_accounts = [
                # username, role, group_name, is_staff, is_superuser
                ("admin", "ADMIN", "Admin", True, True),
                ("cont",  "CONT",  "Contabilidad", True, False),
                ("guar",  "GUAR",  "Guardia", False, False),
                ("mant",  "MANT",  "Mantenimiento", False, False),
            ]
            for username, role_code, group_name, is_staff, is_superuser in base_accounts:
                email = f"{username}@demo.com"
                user, created = User.objects.get_or_create(
                    username=username,
                    defaults={
                        "email": email,
                        "role": role_code,
                        "is_active": True,
                    },
                )
                if created:
                    user.set_password(DEFAULT_PASS)
                    user.is_staff = is_staff
                    user.is_superuser = is_superuser
                    user.save()
                    user.groups.add(name_to_group[group_name])
                    self.stdout.write(self.style.SUCCESS(f"✓ Usuario base creado: {username} / {DEFAULT_PASS}"))
                else:
                    user.groups.add(name_to_group[group_name])
                    if user.role != role_code:
                        user.role = role_code
                        user.save(update_fields=["role"])
                    self.stdout.write(f"• Usuario base ya existía: {username}")

        # --- 3) Un residente por unidad (vinculado vía UsuarioUnidad) ---
        if not skip_res:
            unidades = (
                UnidadHabitacional.objects
                .select_related("piso", "piso__bloque")
                .order_by("piso__bloque__nombre", "piso__nivel", "numero")
            )

            total_users_created = 0
            total_users_existing = 0
            total_links_created = 0
            total_links_existing = 0
            today = timezone.now().date()

            for u in unidades:
                bloque = u.piso.bloque
                bloque_slug = slugify(bloque.nombre)  # ej: 'torre-a'
                nivel = u.piso.nivel                   # ej: 2
                numero = u.numero                      # ej: '03'

                # username/email legibles y reproducibles
                username = f"resi_{bloque_slug}_{nivel}_{numero}".replace("__", "_").lower()
                email = f"{username}@demo.com"

                # Crea/Asegura el usuario tipo "Residente"
                user, created_user = User.objects.get_or_create(
                    username=username,
                    defaults={
                        "email": email,
                        "role": "RESI",
                        "is_active": True,
                        "first_name": "Residente",
                        "last_name": f"{bloque.nombre}-{nivel}-{numero}",
                    },
                )
                if created_user:
                    user.set_password(DEFAULT_PASS)
                    user.save()
                    total_users_created += 1
                    self.stdout.write(self.style.SUCCESS(
                        f"→ Residente creado: {username} ({bloque.nombre} · {u.piso.nombre} · {u.numero})"
                    ))
                else:
                    # Garantiza rol y activación
                    changed = False
                    if user.role != "RESI":
                        user.role = "RESI"; changed = True
                    if not user.is_active:
                        user.is_active = True; changed = True
                    if changed:
                        user.save(update_fields=["role", "is_active"])
                    total_users_existing += 1
                    self.stdout.write(
                        f"• Residente ya existía: {username} ({bloque.nombre} · {u.piso.nombre} · {u.numero})"
                    )

                # Asegura que pertenezca al grupo "Residente"
                user.groups.add(name_to_group["Residente"])

                # Vinculación via UsuarioUnidad (ACT + principal)
                with transaction.atomic():
                    link = UsuarioUnidad.objects.filter(user=user, unidad=u, estado="ACT").first()
                    if link is None:
                        # Creamos asignación activa
                        link = UsuarioUnidad.objects.create(
                            user=user,
                            unidad=u,
                            rol_en_unidad=rol_unidad,  # HAB por defecto (o lo que pases por --rol-unidad)
                            estado="ACT",
                            fecha_inicio=today,
                            es_principal=False,  # lo ajustamos abajo
                            observacion="Seeder DEMO",
                        )
                        total_links_created += 1
                        self.stdout.write(f"   + Asignación ACT creada (rol={rol_unidad})")
                    else:
                        # Ya tenía asignación ACT a esa unidad: actualiza rol si cambió
                        if link.rol_en_unidad != rol_unidad:
                            link.rol_en_unidad = rol_unidad
                            link.save(update_fields=["rol_en_unidad"])
                        total_links_existing += 1
                        self.stdout.write("   • Asignación ACT ya existía")

                    # Marca esta asignación como principal del usuario:
                    #  - apaga otras principales ACT del mismo user
                    #  - enciende principal en la link actual
                    UsuarioUnidad.objects.filter(
                        user=user, estado="ACT", es_principal=True
                    ).exclude(pk=link.pk).update(es_principal=False)

                    if not link.es_principal:
                        link.es_principal = True
                        link.save(update_fields=["es_principal"])
                        self.stdout.write("   ☆ Marcada como PRINCIPAL")

            self.stdout.write(self.style.SUCCESS(
                f"Residentes por unidad OK "
                f"(usuarios nuevos: {total_users_created}, existentes: {total_users_existing}; "
                f"asignaciones nuevas: {total_links_created}, existentes: {total_links_existing})"
            ))

        self.stdout.write(self.style.SUCCESS("Seeder de usuarios completado ✅"))
