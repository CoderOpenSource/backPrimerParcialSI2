# apps/reports/views.py
from __future__ import annotations

from django.http import HttpResponse
from django.utils.encoding import smart_str
from rest_framework import viewsets, permissions, response
from rest_framework.decorators import action

from .services import (
    # JSON reports
    rpt_overview,
    rpt_recaudacion_por_mes_y_metodo,
    rpt_cartera_aging,
    rpt_mora_y_multas,
    rpt_top_deudores,
    rpt_detalle_cuotas,
    rpt_detalle_pagos,
    # exporters
    export_xlsx,
    export_docx,
    export_pdf,
)

PDF_CT  = "application/pdf"
DOCX_CT = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
XLSX_CT = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


# ---- Helpers para aplanar estructuras en export ----
def _rows_recaudacion(data: dict) -> list[dict]:
    rows: list[dict] = []
    for r in data.get("por_mes", []):
        rows.append({
            "seccion": "por_mes",
            "month": r.get("month"),
            "metodo": "",
            "total": r.get("total"),
        })
    for r in data.get("por_metodo", []):
        rows.append({
            "seccion": "por_metodo",
            "month": "",
            "metodo": r.get("metodo"),
            "total": r.get("total"),
        })
    return rows

def _rows_mora_multas(data: dict) -> list[dict]:
    rows: list[dict] = []
    for r in data.get("mora_por_mes", []):
        rows.append({
            "seccion": "mora_por_mes",
            "month": r.get("month"),
            "tipo_id": "",
            "tipo": "",
            "count": "",
            "total": r.get("total"),
        })
    for r in data.get("multas_por_tipo", []):
        rows.append({
            "seccion": "multas_por_tipo",
            "month": "",
            "tipo_id": r.get("tipo_id"),
            "tipo": r.get("tipo"),
            "count": r.get("count"),
            "total": r.get("total"),
        })
    return rows

def _rows_top_deudores(data: dict) -> list[dict]:
    base = data.get("results", data.get("rows", []))
    rows: list[dict] = []
    for r in base:
        rows.append({
            "unidad_id": r.get("unidad_id"),
            "unidad_label": r.get("unidad_label"),
            "bloque": r.get("bloque__nombre") or r.get("bloque") or "",
            "piso": r.get("piso__nombre") or r.get("piso") or "",
            "unidad": r.get("unidad__numero") or r.get("unidad") or "",
            "saldo_total": r.get("saldo_total") or r.get("saldo") or r.get("saldo_bs"),
        })
    return rows

def _rows_cartera(data: dict) -> list[dict]:
    # el aging es un snapshot; exportamos como una sola fila
    return [data] if data else []


class ReportsViewSet(viewsets.ViewSet):
    """
    Endpoints basados en modelos de finanzas (cuotas/pagos).

    JSON:
      GET /reports/overview/
      GET /reports/recaudacion/
      GET /reports/cartera/
      GET /reports/mora-multas/
      GET /reports/top-deudores/
      GET /reports/cuotas/
      GET /reports/pagos/

    Export:
      GET /reports/cuotas-xlsx/
      GET /reports/cuotas-docx/[?dl=1]
      GET /reports/cuotas-pdf/[?dl=1]

      GET /reports/pagos-xlsx/
      GET /reports/pagos-docx/[?dl=1]
      GET /reports/pagos-pdf/[?dl=1]

      GET /reports/top-deudores-xlsx/
      GET /reports/top-deudores-docx/[?dl=1]
      GET /reports/top-deudores-pdf/[?dl=1]

      GET /reports/recaudacion-xlsx/
      GET /reports/recaudacion-docx/[?dl=1]
      GET /reports/recaudacion-pdf/[?dl=1]

      GET /reports/cartera-xlsx/
      GET /reports/cartera-docx/[?dl=1]
      GET /reports/cartera-pdf/[?dl=1]

      GET /reports/mora-multas-xlsx/
      GET /reports/mora-multas-docx/[?dl=1]
      GET /reports/mora-multas-pdf/[?dl=1]

    Filtros comunes (via querystring, según corresponda):
      ?from=YYYY-MM-DD&to=YYYY-MM-DD
      &bloque=<id>&piso=<id>&unidad=<id>
      &estado=PEND|PAG|CANC (para cuotas) o REG|CONC|RECH|ANUL (para pagos)
      &metodo=EFECTIVO|QR|TARJETA|TRANSFER (pagos)
      &mis=true  (limita a unidades del usuario si no es staff)
    """
    permission_classes = [permissions.IsAuthenticated]

    # ---------- JSON ----------
    @action(detail=False, methods=["get"], url_path="overview")
    def overview(self, request):
        data = rpt_overview(request.query_params, request_user=request.user)
        return response.Response(data)

    @action(detail=False, methods=["get"], url_path="recaudacion")
    def recaudacion(self, request):
        data = rpt_recaudacion_por_mes_y_metodo(request.query_params, request_user=request.user)
        return response.Response(data)

    @action(detail=False, methods=["get"], url_path="cartera")
    def cartera(self, request):
        data = rpt_cartera_aging(request.query_params, request_user=request.user)
        return response.Response(data)

    @action(detail=False, methods=["get"], url_path="mora-multas")
    def mora_multas(self, request):
        data = rpt_mora_y_multas(request.query_params, request_user=request.user)
        return response.Response(data)

    @action(detail=False, methods=["get"], url_path="top-deudores")
    def top_deudores(self, request):
        data = rpt_top_deudores(request.query_params, request_user=request.user)
        return response.Response(data)

    @action(detail=False, methods=["get"], url_path="cuotas")
    def cuotas(self, request):
        rows = rpt_detalle_cuotas(request.query_params, request_user=request.user)
        return response.Response({"results": rows})

    @action(detail=False, methods=["get"], url_path="pagos")
    def pagos(self, request):
        rows = rpt_detalle_pagos(request.query_params, request_user=request.user)
        return response.Response({"results": rows})

    # ---------- EXPORT: CUOTAS ----------
    @action(detail=False, methods=["get"], url_path="cuotas-xlsx")
    def cuotas_xlsx(self, request):
        rows = rpt_detalle_cuotas(request.query_params, request_user=request.user)
        xbytes = export_xlsx(rows, title="Cuotas", sheet_name="Cuotas")
        resp = HttpResponse(xbytes, content_type=XLSX_CT)
        resp["Content-Disposition"] = f'attachment; filename="{smart_str("cuotas.xlsx")}"'
        resp["Content-Length"] = str(len(xbytes))
        return resp

    @action(detail=False, methods=["get"], url_path="cuotas-docx")
    def cuotas_docx(self, request):
        rows = rpt_detalle_cuotas(request.query_params, request_user=request.user)
        dbytes = export_docx(rows, title="Cuotas")
        disp = "attachment" if request.query_params.get("dl") == "1" else "inline"
        resp = HttpResponse(dbytes, content_type=DOCX_CT)
        resp["Content-Disposition"] = f'{disp}; filename="{smart_str("cuotas.docx")}"'
        resp["Content-Length"] = str(len(dbytes))
        return resp

    @action(detail=False, methods=["get"], url_path="cuotas-pdf")
    def cuotas_pdf(self, request):
        rows = rpt_detalle_cuotas(request.query_params, request_user=request.user)
        pbytes = export_pdf(rows, title="Cuotas")
        disp = "attachment" if request.query_params.get("dl") == "1" else "inline"
        resp = HttpResponse(pbytes, content_type=PDF_CT)
        resp["Content-Disposition"] = f'{disp}; filename="{smart_str("cuotas.pdf")}"'
        resp["Content-Length"] = str(len(pbytes))
        return resp

    # ---------- EXPORT: PAGOS ----------
    @action(detail=False, methods=["get"], url_path="pagos-xlsx")
    def pagos_xlsx(self, request):
        rows = rpt_detalle_pagos(request.query_params, request_user=request.user)
        xbytes = export_xlsx(rows, title="Pagos", sheet_name="Pagos")
        resp = HttpResponse(xbytes, content_type=XLSX_CT)
        resp["Content-Disposition"] = f'attachment; filename="{smart_str("pagos.xlsx")}"'
        resp["Content-Length"] = str(len(xbytes))
        return resp

    @action(detail=False, methods=["get"], url_path="pagos-docx")
    def pagos_docx(self, request):
        rows = rpt_detalle_pagos(request.query_params, request_user=request.user)
        dbytes = export_docx(rows, title="Pagos")
        disp = "attachment" if request.query_params.get("dl") == "1" else "inline"
        resp = HttpResponse(dbytes, content_type=DOCX_CT)
        resp["Content-Disposition"] = f'{disp}; filename="{smart_str("pagos.docx")}"'
        resp["Content-Length"] = str(len(dbytes))
        return resp

    @action(detail=False, methods=["get"], url_path="pagos-pdf")
    def pagos_pdf(self, request):
        rows = rpt_detalle_pagos(request.query_params, request_user=request.user)
        pbytes = export_pdf(rows, title="Pagos")
        disp = "attachment" if request.query_params.get("dl") == "1" else "inline"
        resp = HttpResponse(pbytes, content_type=PDF_CT)
        resp["Content-Disposition"] = f'{disp}; filename="{smart_str("pagos.pdf")}"'
        resp["Content-Length"] = str(len(pbytes))
        return resp

    # ---------- EXPORT: TOP DEUDORES ----------
    @action(detail=False, methods=["get"], url_path="top-deudores-xlsx")
    def top_deudores_xlsx(self, request):
        data = rpt_top_deudores(request.query_params, request_user=request.user)
        rows = _rows_top_deudores(data)
        xbytes = export_xlsx(rows, title="Top deudores", sheet_name="TopDeudores")
        resp = HttpResponse(xbytes, content_type=XLSX_CT)
        resp["Content-Disposition"] = f'attachment; filename="{smart_str("top-deudores.xlsx")}"'
        resp["Content-Length"] = str(len(xbytes))
        return resp

    @action(detail=False, methods=["get"], url_path="top-deudores-docx")
    def top_deudores_docx(self, request):
        data = rpt_top_deudores(request.query_params, request_user=request.user)
        rows = _rows_top_deudores(data)
        dbytes = export_docx(rows, title="Top deudores")
        disp = "attachment" if request.query_params.get("dl") == "1" else "inline"
        resp = HttpResponse(dbytes, content_type=DOCX_CT)
        resp["Content-Disposition"] = f'{disp}; filename="{smart_str("top-deudores.docx")}"'
        resp["Content-Length"] = str(len(dbytes))
        return resp

    @action(detail=False, methods=["get"], url_path="top-deudores-pdf")
    def top_deudores_pdf(self, request):
        data = rpt_top_deudores(request.query_params, request_user=request.user)
        rows = _rows_top_deudores(data)
        pbytes = export_pdf(rows, title="Top deudores")
        disp = "attachment" if request.query_params.get("dl") == "1" else "inline"
        resp = HttpResponse(pbytes, content_type=PDF_CT)
        resp["Content-Disposition"] = f'{disp}; filename="{smart_str("top-deudores.pdf")}"'
        resp["Content-Length"] = str(len(pbytes))
        return resp

    # ---------- EXPORT: RECAUDACIÓN ----------
    @action(detail=False, methods=["get"], url_path="recaudacion-xlsx")
    def recaudacion_xlsx(self, request):
        data = rpt_recaudacion_por_mes_y_metodo(request.query_params, request_user=request.user)
        rows = _rows_recaudacion(data)
        xbytes = export_xlsx(rows, title="Recaudación", sheet_name="Recaudacion")
        resp = HttpResponse(xbytes, content_type=XLSX_CT)
        resp["Content-Disposition"] = f'attachment; filename="{smart_str("recaudacion.xlsx")}"'
        resp["Content-Length"] = str(len(xbytes))
        return resp

    @action(detail=False, methods=["get"], url_path="recaudacion-docx")
    def recaudacion_docx(self, request):
        data = rpt_recaudacion_por_mes_y_metodo(request.query_params, request_user=request.user)
        rows = _rows_recaudacion(data)
        dbytes = export_docx(rows, title="Recaudación")
        disp = "attachment" if request.query_params.get("dl") == "1" else "inline"
        resp = HttpResponse(dbytes, content_type=DOCX_CT)
        resp["Content-Disposition"] = f'{disp}; filename="{smart_str("recaudacion.docx")}"'
        resp["Content-Length"] = str(len(dbytes))
        return resp

    @action(detail=False, methods=["get"], url_path="recaudacion-pdf")
    def recaudacion_pdf(self, request):
        data = rpt_recaudacion_por_mes_y_metodo(request.query_params, request_user=request.user)
        rows = _rows_recaudacion(data)
        pbytes = export_pdf(rows, title="Recaudación")
        disp = "attachment" if request.query_params.get("dl") == "1" else "inline"
        resp = HttpResponse(pbytes, content_type=PDF_CT)
        resp["Content-Disposition"] = f'{disp}; filename="{smart_str("recaudacion.pdf")}"'
        resp["Content-Length"] = str(len(pbytes))
        return resp

    # ---------- EXPORT: CARTERA (AGING) ----------
    @action(detail=False, methods=["get"], url_path="cartera-xlsx")
    def cartera_xlsx(self, request):
        data = rpt_cartera_aging(request.query_params, request_user=request.user)
        rows = _rows_cartera(data)
        xbytes = export_xlsx(rows, title="Cartera (aging)", sheet_name="Cartera")
        resp = HttpResponse(xbytes, content_type=XLSX_CT)
        resp["Content-Disposition"] = f'attachment; filename="{smart_str("cartera-aging.xlsx")}"'
        resp["Content-Length"] = str(len(xbytes))
        return resp

    @action(detail=False, methods=["get"], url_path="cartera-docx")
    def cartera_docx(self, request):
        data = rpt_cartera_aging(request.query_params, request_user=request.user)
        rows = _rows_cartera(data)
        dbytes = export_docx(rows, title="Cartera (aging)")
        disp = "attachment" if request.query_params.get("dl") == "1" else "inline"
        resp = HttpResponse(dbytes, content_type=DOCX_CT)
        resp["Content-Disposition"] = f'{disp}; filename="{smart_str("cartera-aging.docx")}"'
        resp["Content-Length"] = str(len(dbytes))
        return resp

    @action(detail=False, methods=["get"], url_path="cartera-pdf")
    def cartera_pdf(self, request):
        data = rpt_cartera_aging(request.query_params, request_user=request.user)
        rows = _rows_cartera(data)
        pbytes = export_pdf(rows, title="Cartera (aging)")
        disp = "attachment" if request.query_params.get("dl") == "1" else "inline"
        resp = HttpResponse(pbytes, content_type=PDF_CT)
        resp["Content-Disposition"] = f'{disp}; filename="{smart_str("cartera-aging.pdf")}"'
        resp["Content-Length"] = str(len(pbytes))
        return resp

    # ---------- EXPORT: MORA & MULTAS ----------
    @action(detail=False, methods=["get"], url_path="mora-multas-xlsx")
    def mora_multas_xlsx(self, request):
        data = rpt_mora_y_multas(request.query_params, request_user=request.user)
        rows = _rows_mora_multas(data)
        xbytes = export_xlsx(rows, title="Mora y Multas", sheet_name="MoraMultas")
        resp = HttpResponse(xbytes, content_type=XLSX_CT)
        resp["Content-Disposition"] = f'attachment; filename="{smart_str("mora-multas.xlsx")}"'
        resp["Content-Length"] = str(len(xbytes))
        return resp

    @action(detail=False, methods=["get"], url_path="mora-multas-docx")
    def mora_multas_docx(self, request):
        data = rpt_mora_y_multas(request.query_params, request_user=request.user)
        rows = _rows_mora_multas(data)
        dbytes = export_docx(rows, title="Mora y Multas")
        disp = "attachment" if request.query_params.get("dl") == "1" else "inline"
        resp = HttpResponse(dbytes, content_type=DOCX_CT)
        resp["Content-Disposition"] = f'{disp}; filename="{smart_str("mora-multas.docx")}"'
        resp["Content-Length"] = str(len(dbytes))
        return resp

    @action(detail=False, methods=["get"], url_path="mora-multas-pdf")
    def mora_multas_pdf(self, request):
        data = rpt_mora_y_multas(request.query_params, request_user=request.user)
        rows = _rows_mora_multas(data)
        pbytes = export_pdf(rows, title="Mora y Multas")
        disp = "attachment" if request.query_params.get("dl") == "1" else "inline"
        resp = HttpResponse(pbytes, content_type=PDF_CT)
        resp["Content-Disposition"] = f'{disp}; filename="{smart_str("mora-multas.pdf")}"'
        resp["Content-Length"] = str(len(pbytes))
        return resp
