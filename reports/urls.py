# apps/reports/urls.py
from django.urls import path
from .views import ReportsViewSet

reports = ReportsViewSet.as_view

urlpatterns = [
    # JSON
    path("overview/",        reports({"get": "overview"})),
    path("recaudacion/",     reports({"get": "recaudacion"})),
    path("cartera/",         reports({"get": "cartera"})),
    path("mora-multas/",     reports({"get": "mora_multas"})),
    path("top-deudores/",    reports({"get": "top_deudores"})),
    path("cuotas/",          reports({"get": "cuotas"})),
    path("pagos/",           reports({"get": "pagos"})),

    # Export: Cuotas / Pagos
    path("cuotas-xlsx/",     reports({"get": "cuotas_xlsx"})),
    path("cuotas-docx/",     reports({"get": "cuotas_docx"})),
    path("cuotas-pdf/",      reports({"get": "cuotas_pdf"})),

    path("pagos-xlsx/",      reports({"get": "pagos_xlsx"})),
    path("pagos-docx/",      reports({"get": "pagos_docx"})),
    path("pagos-pdf/",       reports({"get": "pagos_pdf"})),

    # Export: Top Deudores
    path("top-deudores-xlsx/", reports({"get": "top_deudores_xlsx"})),
    path("top-deudores-docx/", reports({"get": "top_deudores_docx"})),
    path("top-deudores-pdf/",  reports({"get": "top_deudores_pdf"})),

    # Export: Recaudación
    path("recaudacion-xlsx/",  reports({"get": "recaudacion_xlsx"})),
    path("recaudacion-docx/",  reports({"get": "recaudacion_docx"})),
    path("recaudacion-pdf/",   reports({"get": "recaudacion_pdf"})),

    # Export: Cartera (aging)
    path("cartera-xlsx/",      reports({"get": "cartera_xlsx"})),
    path("cartera-docx/",      reports({"get": "cartera_docx"})),
    path("cartera-pdf/",       reports({"get": "cartera_pdf"})),

    # Export: Mora & Multas
    path("mora-multas-xlsx/",  reports({"get": "mora_multas_xlsx"})),
    path("mora-multas-docx/",  reports({"get": "mora_multas_docx"})),
    path("mora-multas-pdf/",   reports({"get": "mora_multas_pdf"})),
]
