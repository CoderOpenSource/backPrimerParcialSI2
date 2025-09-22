# utils/email_utils.py
from __future__ import annotations

import requests
from django.conf import settings

BREVO_API_URL = "https://api.brevo.com/v3/smtp/email"

def enviar_comprobante_expensa(correo: str, receipt_url: str) -> dict:
    """
    Envía un correo de confirmación con el enlace al PDF del comprobante.
    - correo: destinatario
    - receipt_url: URL absoluta al PDF ya hospedado (no se modifica ni se agrega .pdf)
    """
    brand = getattr(settings, "SITE_BRAND", "Condominio – Expensas")
    sender_name = settings.BREVO.get("SENDER_NAME", brand)
    sender_email = settings.BREVO["SENDER_EMAIL"]

    subject = f"{brand} – Comprobante de pago"

    # HTML con CTA + fallback de texto
    html = f"""
    <div style="font-family:system-ui,Segoe UI,Arial; color:#333; max-width:640px; margin:auto;">
      <h2 style="margin:0 0 10px; color:#0a5c0a;">{brand}</h2>
      <p>Estimad@,</p>
      <p>Tu pago fue procesado correctamente. Puedes descargar tu comprobante en PDF aquí:</p>
      <p style="margin:16px 0">
        <a href="{receipt_url}" target="_blank"
           style="background:#0a5c0a;color:#fff;text-decoration:none;padding:10px 14px;border-radius:6px;display:inline-block">
          Descargar comprobante (PDF)
        </a>
      </p>
      <p style="font-size:13px;color:#666;word-break:break-all;">
        Si el botón no funciona, copia y pega este enlace en tu navegador:<br>
        <a href="{receipt_url}">{receipt_url}</a>
      </p>
      <hr style="margin:20px 0;border:none;border-top:1px solid #ddd" />
      <p style="font-size:12px;color:#666;">Este correo fue generado automáticamente. Por favor, no responder.</p>
    </div>
    """

    text = (
        f"{brand} - Comprobante de pago\n\n"
        f"Tu pago fue procesado correctamente.\n"
        f"Descarga tu comprobante (PDF): {receipt_url}\n\n"
        "Este correo fue generado automáticamente. No responder."
    )

    payload = {
        "sender": {"name": sender_name, "email": sender_email},
        "to": [{"email": correo}],
        "subject": subject,
        "htmlContent": html,
        "textContent": text,
    }
    headers = {
        "api-key": settings.BREVO["API_KEY"],
        "accept": "application/json",
        "content-type": "application/json",
    }

    r = requests.post(BREVO_API_URL, json=payload, headers=headers, timeout=15)
    r.raise_for_status()
    return r.json()
