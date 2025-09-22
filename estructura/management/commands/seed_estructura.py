# estructura/management/commands/seed_estructura.py
from django.core.management.base import BaseCommand
from estructura.models import Bloque, Piso, UnidadHabitacional

DEFAULT_BLOQUES = ["Torre A", "Torre B", "Torre C"]

class Command(BaseCommand):
    help = "Crea datos iniciales: bloques, pisos y unidades (por defecto 5 pisos x 4 unidades por piso en cada bloque)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--pisos",
            type=int,
            default=5,
            help="Cantidad de pisos por bloque (default: 5)",
        )
        parser.add_argument(
            "--unidades",
            type=int,
            default=4,
            help="Cantidad de unidades por piso (default: 4)",
        )
        parser.add_argument(
            "--bloques",
            nargs="*",
            default=DEFAULT_BLOQUES,
            help='Nombres de bloques a crear/sembrar (default: "Torre A" "Torre B" "Torre C")',
        )

    def handle(self, *args, **options):
        pisos_count = max(1, int(options["pisos"]))
        unidades_count = max(1, int(options["unidades"]))
        bloques = options["bloques"] or DEFAULT_BLOQUES

        self.stdout.write(self.style.WARNING(
            f"Iniciando seed con {pisos_count} pisos y {unidades_count} unidades/piso para {len(bloques)} bloques…"
        ))

        total_pisos = 0
        total_unidades = 0

        for nombre_bloque in bloques:
            bloque, creado_b = Bloque.objects.get_or_create(
                nombre=nombre_bloque,
                defaults={"descripcion": f"{nombre_bloque} del condominio demo"},
            )
            if creado_b:
                self.stdout.write(self.style.SUCCESS(f"✔ Creado bloque: {bloque.nombre}"))
            else:
                self.stdout.write(self.style.WARNING(f"≠ Bloque ya existía: {bloque.nombre}"))

            # Crear pisos 1..N (nombre = nivel como string)
            for nivel in range(1, pisos_count + 1):
                piso, creado_p = Piso.objects.get_or_create(
                    bloque=bloque,
                    nivel=nivel,
                    defaults={"nombre": str(nivel)},
                )
                if creado_p:
                    total_pisos += 1
                    self.stdout.write(f"  • Piso creado: {piso.bloque} · {piso.nombre} (nivel={piso.nivel})")
                else:
                    self.stdout.write(f"  • Piso ya existía: {piso.bloque} · {piso.nombre} (nivel={piso.nivel})")

                # Crear unidades 01..NN
                for i in range(1, unidades_count + 1):
                    num = f"{i:02d}"  # 01, 02, 03, 04…
                    unidad, creada_u = UnidadHabitacional.objects.get_or_create(
                        piso=piso,
                        numero=num,
                        defaults={
                            # Puedes setear más defaults si quieres:
                            # "estado": "DISP",
                            # "puerta": "",
                            # "area_m2": None,
                            # "dormitorios": None,
                            # "banos": None,
                        },
                    )
                    if creada_u:
                        total_unidades += 1
                        self.stdout.write(f"    → Unidad '{unidad.numero}' creada en {piso}")
                    else:
                        self.stdout.write(f"    → Unidad '{unidad.numero}' ya existía en {piso}")

        self.stdout.write(self.style.SUCCESS(
            f"Seed completado. Pisos nuevos: {total_pisos}, Unidades nuevas: {total_unidades}."
        ))
        self.stdout.write(self.style.SUCCESS(
            "Tip: puedes ajustar cantidades con --pisos N --unidades M y cambiar bloques con --bloques 'Torre X' 'Torre Y'"
        ))
