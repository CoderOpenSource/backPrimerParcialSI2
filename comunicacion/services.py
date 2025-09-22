# apps/comunicacion/services.py
from __future__ import annotations
from typing import Iterable, Dict, Any, List, Tuple, Set
from concurrent.futures import ThreadPoolExecutor

import requests

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from google.oauth2 import service_account
from google.auth.transport.requests import Request

from .models import Aviso
from estructura.models import UnidadHabitacional, UsuarioUnidad
from accounts.models import User
from finanzas.models import Cuota, CuotaItem, TipoMulta  # <- necesarios para multas

# =========================================================
# FCM helpers
# =========================================================

_SCOPES = ["https://www.googleapis.com/auth/firebase.messaging"]

def _get_access_token() -> str:
    creds = service_account.Credentials.from_service_account_file(
        str(settings.FCM_SERVICE_ACCOUNT_FILE),
        scopes=_SCOPES,
    )
    creds.refresh(Request())
    return creds.token

def _fcm_send_to_token(*, token: str, title: str, body: str, data: Dict[str, str] | None = None) -> Dict[str, Any]:
    """Envía push a un token y retorna un dict con el resultado."""
    if not token:
        return {"ok": False, "reason": "empty token"}

    url = f"https://fcm.googleapis.com/v1/projects/{settings.FCM_PROJECT_ID}/messages:send"
    payload = {
        "message": {
            "token": token,
            "notification": {"title": title, "body": body[:1024]},
            "data": data or {},
        }
    }
    try:
        r = requests.post(
            url,
            json=payload,
            headers={
                "Authorization": f"Bearer {_get_access_token()}",
                "Content-Type": "application/json",
            },
            timeout=10,
        )
        ok = 200 <= (r.status_code or 500) < 300
        return {"ok": ok, "status": r.status_code, "resp": (r.json() if r.content else None)}
    except Exception as e:
        return {"ok": False, "error": repr(e)}

# =========================================================
# Destinatarios
# =========================================================

def _users_de_unidades(unidades: Iterable[UnidadHabitacional]) -> Set[User]:
    """
    Regla:
      1) Si la unidad tiene titular principal ACTIVO -> solo ese usuario.
      2) Si no hay principal, todos los usuarios con asignación ACTIVA.
    """
    out: dict[int, User] = {}
    unidad_ids = [u.id for u in unidades]
    if not unidad_ids:
        return set()

    # Principales por unidad
    titulares = (
        UsuarioUnidad.objects
        .filter(unidad_id__in=unidad_ids, estado="ACT", es_principal=True)
        .select_related("user")
    )
    principal_por_unidad: dict[int, User] = {r.unidad_id: r.user for r in titulares if r.user_id}

    # Todos los activos
    activos = (
        UsuarioUnidad.objects
        .filter(unidad_id__in=unidad_ids, estado="ACT")
        .select_related("user")
    )

    for rel in activos:
        if rel.user_id is None:
            continue
        if rel.unidad_id in principal_por_unidad:
            u = principal_por_unidad[rel.unidad_id]
            out[u.id] = u
        else:
            out[rel.user.id] = rel.user

    return set(out.values())

def _destinatarios_para_unidad(unidad: UnidadHabitacional) -> Set[User]:
    """Convenience para una sola unidad (usa la misma regla de principal/activos)."""
    return _users_de_unidades([unidad])
def destinatarios_para_aviso(aviso: Aviso, *, allow_broadcast: bool = False) -> Set[User]:
    """
    Combina segmentación de usuarios/unidades/pisos/bloques/roles.
    Si allow_broadcast=True y no hay segmentación -> toma TODAS las unidades (cap de seguridad).
    """
    users: dict[int, User] = {}

    # Usuarios explícitos
    for u in aviso.usuarios.all():
        users[u.id] = u

    # Unidades directas
    units: List[UnidadHabitacional] = list(aviso.unidades.all())

    # Por pisos
    if aviso.pisos.exists():
        units += list(UnidadHabitacional.objects.filter(piso__in=aviso.pisos.all()))

    # Por bloques
    if aviso.bloques.exists():
        units += list(UnidadHabitacional.objects.filter(piso__bloque__in=aviso.bloques.all()))

    # Broadcast opcional si no hay segmentación
    if allow_broadcast and not (
        aviso.unidades.exists() or aviso.pisos.exists() or aviso.bloques.exists()
        or aviso.usuarios.exists() or (aviso.roles or [])
    ):
        units += list(UnidadHabitacional.objects.all()[:5000])  # límite de seguridad

    for u in _users_de_unidades(units):
        users[u.id] = u

    # Filtra por roles (si corresponde)
    if aviso.roles:
        wanted = set(aviso.roles)
        users = {uid: u for uid, u in users.items() if getattr(u, "role", None) in wanted}

    return set(users.values())

# =========================================================
# Envío en background (sin Celery)
# =========================================================

def _send_pushes(payloads: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for p in payloads:
        token = (p.get("token") or "").strip()
        if not token:
            out.append({"user_id": p.get("user_id"), "ok": False, "reason": "no fcm_token"})
            continue
        r = _fcm_send_to_token(
            token=token,
            title=p["title"],
            body=p["body"],
            data=p.get("data") or {},
        )
        r["user_id"] = p.get("user_id")
        out.append(r)
    return out

def launch_pushes_in_background(payloads: List[Dict[str, Any]]) -> None:
    """Lanza el envío en hilos (no bloquea la request)."""
    def _runner():
        try:
            _send_pushes(payloads)
        except Exception:
            # aquí podrías loguear errores
            pass

    ThreadPoolExecutor(max_workers=4).submit(_runner)

# =========================================================
# Publicar + enviar push (avisos generales)
# =========================================================
from django.db import transaction

def publicar_y_enviar_push(
    aviso: Aviso,
    *,
    actor: User | None = None,
    background: bool = True,          # True = hilos post-commit; False = síncrono (útil para debug)
    allow_broadcast: bool = False,     # True = si no hay segmentación, envía a todos (cap)
    dry_run: bool = False,             # True = no envía, solo lista destinatarios y tokens
) -> Dict[str, Any]:
    """
    Publica el aviso (si no lo estaba) y envía push a usuarios con fcm_token.
    - background: usa ThreadPoolExecutor post-commit (no bloquea la request).
    - allow_broadcast: si no hay segmentación, envía a todas las unidades (hasta 5000).
    - dry_run: no envía, sólo devuelve a quién se enviaría.
    Retorna un resumen con detalle por usuario (en sync/dry-run) o conteos (en background).
    """
    # 1) Publicar si hace falta
    updated = []
    if aviso.estado != "PUB":
        aviso.estado = "PUB"; updated.append("estado")
    if not aviso.vigente_desde:
        aviso.vigente_desde = timezone.now(); updated.append("vigente_desde")
    # Asegura que 'push' esté presente (para no perder envíos por canales vacíos)
    canales = set(aviso.canales or [])
    if "push" not in canales:
        canales.add("push")
        aviso.canales = list(canales)
        updated.append("canales")
    if updated:
        aviso.save(update_fields=updated + ["updated_at"])

    # 2) Resolver destinatarios
    dests = list(destinatarios_para_aviso(aviso, allow_broadcast=allow_broadcast))

    # Construir payloads (solo con token)
    payloads: List[Dict[str, Any]] = []
    vistos: List[Dict[str, Any]] = []
    for u in dests:
        token = (getattr(u, "fcm_token", "") or "").strip()
        row = {
            "user_id": u.id,
            "username": getattr(u, "username", ""),
            "has_token": bool(token),
            "token_last8": token[-8:] if token else "",
        }
        vistos.append(row)
        if token:
            payloads.append({
                "user_id": u.id,
                "token": token,
                "title": aviso.titulo,
                "body": aviso.mensaje,
                "data": {"kind": "AVISO", "aviso_id": str(aviso.id)},
            })

    # 3) Dry-run: no enviamos, solo devolvemos preflight
    if dry_run:
        return {
            "mode": "dry_run",
            "total": len(dests),
            "con_token": len(payloads),
            "vistos": vistos,  # a quién iría
        }

    # 4) Envío real
    if background:
        # post-commit para no notificar si el DB write falla
        transaction.on_commit(lambda: launch_pushes_in_background(payloads))
        return {
            "mode": "background",
            "total": len(dests),
            "con_token": len(payloads),
            "queued": len(payloads),
        }
    else:
        # síncrono: devuelve detalle por usuario (ideal para depurar)
        results = _send_pushes(payloads)
        ok = sum(1 for r in results if r.get("ok"))
        err = len(results) - ok
        # Adjuntamos “vistos” para ver también los que no tenían token
        return {
            "mode": "sync",
            "total": len(dests),
            "con_token": len(payloads),
            "enviados_ok": ok,
            "enviados_err": err,
            "results": results,
            "vistos": vistos,
        }

# =========================================================
# Caso especial: crear aviso + notificar multa (síncrono, con data custom)
# =========================================================

def crear_aviso_y_notificar_multa(
    *,
    actor: User | None,          # quien aplicó la multa (request.user)
    cuota: Cuota,
    item_multa: CuotaItem,       # el item creado (tipo MULTA)
    tipo_multa: TipoMulta | None # puede venir de item_multa.tipo_multa
) -> Tuple[Aviso, List[Dict[str, Any]]]:
    """
    Crea un Aviso en PUB, lo segmenta a la unidad afectada y envía push con payload
    específico de MULTA (síncrono). Retorna (aviso, resultados_por_usuario).
    """
    unidad = cuota.unidad
    periodo = getattr(cuota, "periodo", None)
    periodo_str = periodo.strftime("%B %Y") if periodo else "Periodo"

    titulo = "Multa aplicada a su unidad"
    mensaje = (
        f"Se registró una multa en la Unidad {unidad.numero} "
        f"({unidad.piso.bloque.nombre}) por: {item_multa.concepto}. "
        f"Monto: Bs {item_multa.monto}. "
        f"Periodo: {periodo_str}."
    )

    # Crear aviso ya publicado (incluye canal push)
    aviso = Aviso.objects.create(
        titulo=titulo,
        mensaje=mensaje,
        prioridad="HIGH",
        estado="PUB",
        canales=["web", "push"],
        creado_por=actor or None,
    )
    aviso.unidades.add(unidad)

    # Destinatarios por unidad (regla del principal)
    users = _destinatarios_para_unidad(unidad)
    if users:
        aviso.usuarios.add(*users)

    # Enviar push a cada usuario con fcm_token (síncrono)
    results: List[Dict[str, Any]] = []
    data_payload = {
        "kind": "MULTA",
        "unidad_id": str(unidad.id),
        "cuota_id": str(cuota.id),
        "cuota_periodo": periodo.isoformat() if periodo else "",
        "cuota_saldo": str(cuota.saldo),
        "item_id": str(item_multa.id),
        "tipo_multa_id": str(tipo_multa.id) if tipo_multa else "",
    }
    for u in users:
        token = (getattr(u, "fcm_token", "") or "").strip()
        if not token:
            results.append({"user_id": u.id, "ok": False, "reason": "no fcm_token"})
            continue
        r = _fcm_send_to_token(
            token=token,
            title=titulo,
            body=mensaje,
            data=data_payload,
        )
        r["user_id"] = u.id
        results.append(r)

    return aviso, results
