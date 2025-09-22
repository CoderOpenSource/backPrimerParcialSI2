import django_filters as df
from .models import Cuota, Pago

class CuotaFilter(df.FilterSet):
    # rangos de fechas
    periodo = df.DateFromToRangeFilter(field_name="periodo")       # ?periodo_after=YYYY-MM-DD&periodo_before=YYYY-MM-DD
    vencimiento = df.DateFromToRangeFilter(field_name="vencimiento")

    # exactos / foreign keys
    bloque = df.NumberFilter(field_name="bloque_id")
    piso = df.NumberFilter(field_name="piso_id")
    unidad = df.NumberFilter(field_name="unidad_id")
    estado = df.CharFilter(field_name="estado")

    class Meta:
        model = Cuota
        fields = ["bloque", "piso", "unidad", "estado", "periodo", "vencimiento"]


class PagoFilter(df.FilterSet):
    # rangos
    fecha = df.DateTimeFromToRangeFilter(field_name="fecha")       # ?fecha_after=2025-09-01T00:00&fecha_before=2025-09-30T23:59
    # exactos
    bloque = df.NumberFilter(field_name="bloque_id")
    piso = df.NumberFilter(field_name="piso_id")
    unidad = df.NumberFilter(field_name="unidad_id")
    metodo = df.CharFilter(field_name="metodo")
    estado = df.CharFilter(field_name="estado")
    pagador = df.NumberFilter(field_name="pagador_id")

    class Meta:
        model = Pago
        fields = ["bloque", "piso", "unidad", "metodo", "estado", "pagador", "fecha"]
