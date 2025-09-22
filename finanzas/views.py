from rest_framework import viewsets, permissions, response, status, filters as drf_filters
from rest_framework.decorators import action
from django.shortcuts import get_object_or_404
from django_filters.rest_framework import DjangoFilterBackend
from django.db.models import Sum
from django.utils import timezone
from rest_framework.decorators import action
from rest_framework import response
from .models import ConfiguracionExpensa, TipoMulta, Cuota, Pago, Comprobante
from .serializers import (
    ConfiguracionExpensaSerializer, TipoMultaSerializer,
    CuotaSerializer, CuotaItemSerializer, PagoSerializer, ComprobanteSerializer,
    GenerarCuotasInput, AgregarItemInput, AplicarMultaInput, PagarCuotaInput
)
from .permissions import IsAdminOrReadOnly, IsOwnerUnidadOrAdmin
from .pagination import TenPerPagePagination
from .filters import CuotaFilter, PagoFilter
from .services import services
from .services.mora import aplicar_o_actualizar_mora
from comunicacion.services import crear_aviso_y_notificar_multa
import logging
logger = logging.getLogger(__name__)
# -------- Configuración / Multas --------

class ConfiguracionExpensaViewSet(viewsets.ModelViewSet):
    queryset = ConfiguracionExpensa.objects.all().order_by("-id")
    serializer_class = ConfiguracionExpensaSerializer
    permission_classes = [IsAdminOrReadOnly]
    pagination_class = TenPerPagePagination
    filter_backends = [DjangoFilterBackend, drf_filters.OrderingFilter, drf_filters.SearchFilter]
    # búsqueda por nombre
    search_fields = ["nombre"]
    ordering_fields = ["created_at", "updated_at", "monto_base", "dia_vencimiento"]
    ordering = ["-created_at"]


class TipoMultaViewSet(viewsets.ModelViewSet):
    queryset = TipoMulta.objects.all().order_by("nombre")
    serializer_class = TipoMultaSerializer
    permission_classes = [IsAdminOrReadOnly]
    pagination_class = TenPerPagePagination
    filter_backends = [DjangoFilterBackend, drf_filters.OrderingFilter, drf_filters.SearchFilter]
    search_fields = ["nombre", "descripcion"]
    ordering_fields = ["nombre", "monto_fijo", "porcentaje_sobre_expensa", "activo"]
    ordering = ["nombre"]


# -------- Cuotas --------

class CuotaViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = CuotaSerializer
    permission_classes = [IsOwnerUnidadOrAdmin]
    pagination_class = TenPerPagePagination
    filter_backends = [DjangoFilterBackend, drf_filters.OrderingFilter]
    filterset_class = CuotaFilter
    ordering_fields = ["periodo", "vencimiento", "monto_total", "saldo", "estado", "unidad_id", "bloque_id", "piso_id"]
    ordering = ["-periodo", "unidad_id"]

    def list(self, request, *args, **kwargs):
        """
        Aplica/actualiza mora en las cuotas de ESTA página antes de serializar.
        Desactiva con ?auto_mora=false si lo necesitas.
        """
        auto = (request.query_params.get("auto_mora", "true").lower() != "false")

        queryset = self.filter_queryset(self.get_queryset())
        page = self.paginate_queryset(queryset)

        if page is not None:
            if auto:
                for c in page:
                    try:
                        aplicar_o_actualizar_mora(c)
                        c.refresh_from_db()
                    except Exception as e:
                        # No romper la respuesta por un caso puntual
                        print("[CuotaViewSet.list][auto_mora][WARN]", c.id, repr(e))
            serializer = self.get_serializer(page, many=True)
            return self.get_paginated_response(serializer.data)

        objetos = list(queryset)
        if auto:
            for c in objetos:
                try:
                    aplicar_o_actualizar_mora(c)
                    c.refresh_from_db()
                except Exception as e:
                    print("[CuotaViewSet.list][auto_mora][WARN]", c.id, repr(e))

        serializer = self.get_serializer(objetos, many=True)
        return response.Response(serializer.data)

    def retrieve(self, request, *args, **kwargs):
        """
        Aplica/actualiza mora en la cuota antes de devolverla.
        Desactiva con ?auto_mora=false si lo necesitas.
        """
        auto = (request.query_params.get("auto_mora", "true").lower() != "false")
        instance = self.get_object()

        if auto:
            try:
                aplicar_o_actualizar_mora(instance)
                instance.refresh_from_db()
            except Exception as e:
                print("[CuotaViewSet.retrieve][auto_mora][WARN]", instance.id, repr(e))

        serializer = self.get_serializer(instance)
        return response.Response(serializer.data)

    def get_queryset(self):
        qs = (Cuota.objects
              .select_related("unidad", "piso", "bloque", "titular_asignacion")
              .prefetch_related("items"))
        # 🔧 Filtro "mis=true"
        if self.request.query_params.get("mis") == "true" and not self.request.user.is_staff:
            qs = qs.filter(
                unidad__asignaciones_usuario__user=self.request.user,
                unidad__asignaciones_usuario__estado="ACT"
            ).distinct()
        return qs

    @action(detail=False, methods=["get"], url_path="resumen")
    def resumen(self, request):
        qs = self.get_queryset()

        # si no es staff y pide mis=true → limita a sus unidades activas
        if request.query_params.get("mis") == "true" and not request.user.is_staff:
            qs = qs.filter(
                unidad__asignaciones_usuario__user=request.user,
                unidad__asignaciones_usuario__estado="ACT"
            ).distinct()

        hoy = timezone.localdate()
        proxima = (qs.filter(estado="PEND")
                   .order_by("vencimiento")
                   .values("id", "periodo", "vencimiento", "monto_total", "saldo")
                   .first())

        pendientes = qs.filter(estado="PEND").count()
        en_mora = qs.filter(estado="PEND", vencimiento__lt=hoy).count()
        pagadas_este_anio = qs.filter(estado="PAG", periodo__year=hoy.year).count()
        saldo_total = qs.filter(estado="PEND").aggregate(s=Sum("saldo"))["s"] or 0

        return response.Response({
            "proxima": proxima,
            "pendientes": pendientes,
            "en_mora": en_mora,
            "pagadas_este_anio": pagadas_este_anio,
            "saldo_total": str(saldo_total),
        })

    @action(detail=False, methods=["post"], permission_classes=[permissions.IsAdminUser])
    def generar(self, request):
        inp = GenerarCuotasInput(data=request.data)
        inp.is_valid(raise_exception=True)
        res = services.generar_cuotas_periodo(inp.validated_data["year"], inp.validated_data["month"])
        return response.Response(res)

    @action(detail=True, methods=["post"], url_path="items/agregar")
    def agregar_item(self, request, pk=None):
        cuota = self.get_object()
        inp = AgregarItemInput(data=request.data)
        inp.is_valid(raise_exception=True)
        data = inp.validated_data
        item = services.agregar_item(
            cuota, data["tipo"], data["concepto"], data["monto"], data.get("tipo_multa")
        )
        return response.Response(CuotaItemSerializer(item).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path="aplicar-multa")
    def aplicar_multa(self, request, pk=None):
        cuota = self.get_object()
        inp = AplicarMultaInput(data=request.data)
        inp.is_valid(raise_exception=True)

        item = services.aplicar_multa(
            cuota,
            inp.validated_data["tipo_multa"],
            inp.validated_data.get("concepto")
        )

        # 🚀 Crear Aviso + notificar
        try:
            aviso, push_res = crear_aviso_y_notificar_multa(
                actor=request.user if request and request.user.is_authenticated else None,
                cuota=cuota,
                item_multa=item,
                tipo_multa=inp.validated_data["tipo_multa"],
            )
            logger.info("[View.aplicar_multa] aviso_id=%s push_ok=%s/%s",
                        getattr(aviso, "id", None),
                        sum(1 for r in push_res if r.get("ok")),
                        len(push_res))
            # 👇 prints opcionales
            print("[View.aplicar_multa] aviso_id:", getattr(aviso, "id", None))
            print("[View.aplicar_multa] push_results:", push_res)
        except Exception as e:
            logger.exception("[View.aplicar_multa] error creando aviso/notificando")
            # No romper la API si falla la notificación
            aviso, push_res = None, [{"ok": False, "error": repr(e)}]
            print("[View.aplicar_multa][ERROR] notificación:", repr(e))

        payload = {
            "item": CuotaItemSerializer(item).data,
            "aviso_id": aviso.id if aviso else None,
            "push_results": push_res,
        }
        return response.Response(payload, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path="pagar")
    def pagar(self, request, pk=None):
        cuota = self.get_object()

        # 👇 asegura que el saldo ya incluya mora vigente
        try:
            aplicar_o_actualizar_mora(cuota)
            cuota.refresh_from_db()
        except Exception as e:
            print("[pagar][auto_mora][WARN]", cuota.id, repr(e))

        inp = PagarCuotaInput(data=request.data)
        inp.is_valid(raise_exception=True)

        email_dbg = inp.validated_data.get("email_recibo", "")
        print("[DEBUG pagar] email_recibo recibido:", repr(email_dbg))

        p = services.registrar_pago(
            cuota=cuota,
            pagador=request.user,
            monto=inp.validated_data["monto"],
            metodo=inp.validated_data.get("metodo", "EFECTIVO"),
            referencia=inp.validated_data.get("referencia", ""),
            email_recibo=email_dbg,
        )
        return response.Response(PagoSerializer(p).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["get"], url_path="recibo")
    def recibo(self, request, pk=None):
        cuota = self.get_object()
        if cuota.estado != "PAG" or not cuota.numero_comprobante:
            return response.Response({"detail": "La cuota no tiene comprobante."}, status=400)
        comp = get_object_or_404(Comprobante, cuota=cuota)
        return response.Response(ComprobanteSerializer(comp).data)


# -------- Pagos --------

class PagoViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = PagoSerializer
    permission_classes = [IsOwnerUnidadOrAdmin]
    pagination_class = TenPerPagePagination
    filter_backends = [DjangoFilterBackend, drf_filters.OrderingFilter, drf_filters.SearchFilter]
    filterset_class = PagoFilter
    ordering_fields = ["fecha", "monto", "metodo", "estado", "unidad_id", "bloque_id", "piso_id"]
    ordering = ["-fecha"]
    search_fields = ["referencia"]

    def get_queryset(self):
        qs = (
            Pago.objects
            .select_related(
                "cuota",
                "cuota__comprobante",
                "cuota__comprobante__serie",
                "unidad",
                "piso",
                "bloque",
                "pagador",
            )
        )

        if self.request.query_params.get("mis") == "true" and not self.request.user.is_staff:
            qs = qs.filter(
                unidad__asignaciones_usuario__user=self.request.user,
                unidad__asignaciones_usuario__estado="ACT",
            ).distinct()

        return qs

    @action(detail=True, methods=["post"], permission_classes=[permissions.IsAdminUser])
    def conciliar(self, request, pk=None):
        pago = self.get_object()
        p = services.conciliar_pago(pago, request.user)
        return response.Response(PagoSerializer(p).data)

    @action(detail=True, methods=["post"], permission_classes=[permissions.IsAdminUser])
    def anular(self, request, pk=None):
        pago = self.get_object()
        motivo = request.data.get("motivo", "")
        p = services.anular_pago(pago, request.user, motivo)
        return response.Response(PagoSerializer(p).data)
