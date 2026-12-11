"""Alertas de emergencia por Twilio (SMS/WhatsApp) y medios adjuntos.

Este módulo solo se usa cuando el usuario confirma una emergencia. No se
envían mensajes en conversación normal. Si Twilio no está configurado, la
aplicación devuelve enlaces `wa.me`/`sms:` para que el cuidador envíe el
aviso manualmente.
"""

from __future__ import annotations

import logging
import os
import re
import secrets
import time
from pathlib import Path

import requests
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from werkzeug.utils import secure_filename

import config

logger = logging.getLogger(__name__)

_TWILIO_URL = (
    "https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"
)
_IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
_VIDEO_EXT = {".mp4", ".mov", ".webm", ".3gp"}
ALLOWED_MEDIA_EXT = _IMAGE_EXT | _VIDEO_EXT
MEDIA_MAX_AGE = 24 * 60 * 60


def alerts_configured() -> bool:
    return bool(
        config.EMERGENCY_ALERTS_ENABLED
        and config.TWILIO_ACCOUNT_SID
        and config.TWILIO_AUTH_TOKEN
        and config.TWILIO_FROM_NUMBER
    )


def normalize_phone(value: str) -> str:
    """Normaliza a formato E.164. Si son 10 dígitos, asume Colombia (+57)."""
    raw = re.sub(r"[^\d+]", "", str(value or ""))
    if not raw:
        return ""
    if raw.startswith("00"):
        raw = "+" + raw[2:]
    if raw.startswith("+"):
        digits = re.sub(r"\D", "", raw[1:])
    else:
        digits = re.sub(r"\D", "", raw)
        if len(digits) == 10:
            digits = "57" + digits
    if not (8 <= len(digits) <= 15):
        return ""
    return "+" + digits


def _from_address() -> str:
    number = config.TWILIO_FROM_NUMBER
    if config.TWILIO_CHANNEL == "whatsapp" and not number.startswith("whatsapp:"):
        number = f"whatsapp:{number}"
    return number


def _to_address(phone: str) -> str:
    if config.TWILIO_CHANNEL == "whatsapp":
        return f"whatsapp:{phone}"
    return phone


def build_message(
    person_name: str,
    contact_name: str,
    reason: str,
    city: str = "",
    location: dict | None = None,
) -> str:
    quien = person_name.strip() or "El adulto mayor"
    lineas = [
        f"ALERTA DE EMERGENCIA - IAM",
        f"{quien} activó una alerta.",
    ]
    if city:
        lineas.append(f"Ciudad: {city}")
    if reason:
        lineas.append(f"Motivo: {reason}")
    if location and location.get("lat") and location.get("lng"):
        lineas.append(
            f"Ubicación: https://maps.google.com/?q={location['lat']},{location['lng']}"
        )
    lineas.append(
        "Por favor comuníquese de inmediato. Si es una emergencia grave, llame al 123."
    )
    return "\n".join(lineas)


def send_text(phone: str, body: str, media_urls: list[str] | None = None) -> tuple[bool, str]:
    """Envía un SMS/WhatsApp de texto (o multimedia) por Twilio."""
    if not alerts_configured():
        return False, "Twilio no configurado"
    phone = normalize_phone(phone)
    if not phone:
        return False, "Teléfono inválido"

    data: list[tuple[str, str]] = [
        ("To", _to_address(phone)),
        ("From", _from_address()),
        ("Body", body[:1500]),
    ]
    for url in media_urls or []:
        data.append(("MediaUrl", url))
    try:
        resp = requests.post(
            _TWILIO_URL.format(sid=config.TWILIO_ACCOUNT_SID),
            data=data,
            auth=(config.TWILIO_ACCOUNT_SID, config.TWILIO_AUTH_TOKEN),
            timeout=config.HTTP_TIMEOUT,
        )
        if resp.status_code >= 300:
            logger.error("Twilio rechazó el mensaje (%s): %s", resp.status_code, resp.text[:300])
            return False, f"Twilio respondió {resp.status_code}"
        sid = ""
        try:
            sid = resp.json().get("sid", "")
        except Exception:
            pass
        logger.info("Mensaje enviado a %s (sid=%s)", phone[-4:], sid)
        return True, sid
    except Exception as exc:
        logger.error("Error enviando mensaje Twilio: %s", exc)
        return False, "Error de conexión con Twilio"


def send_alert(
    contact_phone: str,
    person_name: str,
    reason: str,
    city: str = "",
    location: dict | None = None,
    media_urls: list[str] | None = None,
) -> tuple[bool, str]:
    """Envía el aviso de emergencia a través de Twilio. Devuelve (ok, detalle)."""
    if not alerts_configured():
        return False, "Twilio no configurado"
    return send_text(
        contact_phone,
        build_message(person_name, "", reason, city, location),
        media_urls,
    )


def send_alert_to_contacts(
    contacts: list[dict],
    person_name: str,
    reason: str,
    city: str = "",
    location: dict | None = None,
    media_urls: list[str] | None = None,
) -> list[dict]:
    """Envía la alerta de emergencia a TODOS los contactos autorizados.

    Devuelve una lista de resultados, uno por contacto:
    [{"contacto": {...}, "enviado": bool, "detalle": str, "manual": {...}}]
    """
    resultados = []
    if not contacts:
        return resultados

    for contacto in contacts:
        telefono = normalize_phone(contacto.get("telefono", ""))
        if not telefono:
            resultados.append(
                {
                    "contacto": contacto,
                    "enviado": False,
                    "detalle": "Teléfono inválido",
                    "manual": {},
                }
            )
            continue

        enviado, detalle = send_alert(
            telefono,
            person_name,
            reason,
            city,
            location,
            media_urls,
        )
        resultados.append(
            {
                "contacto": contacto,
                "enviado": enviado,
                "detalle": detalle,
                "manual": {} if enviado else manual_links(telefono, build_message(person_name, contacto.get("nombre", ""), reason, city, location)),
            }
        )

    return resultados


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(config.SECRET_KEY, salt="iam-emergency-media")


def save_media(file_storage) -> str:
    """Guarda una foto/video con nombre aleatorio. Devuelve el nombre."""
    filename = secure_filename(file_storage.filename or "")
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_MEDIA_EXT:
        raise ValueError("Formato no permitido. Use JPG, PNG, WEBP, MP4, MOV o WEBM.")

    file_storage.seek(0, os.SEEK_END)
    size = file_storage.tell()
    file_storage.seek(0)
    limite = config.EMERGENCY_MEDIA_MAX_MB * 1024 * 1024
    if size <= 0 or size > limite:
        raise ValueError(f"El archivo debe pesar menos de {config.EMERGENCY_MEDIA_MAX_MB} MB.")

    Path(config.EMERGENCY_MEDIA_DIR).mkdir(parents=True, exist_ok=True)
    stored = f"{int(time.time())}_{secrets.token_urlsafe(12)}{ext}"
    file_storage.save(os.path.join(config.EMERGENCY_MEDIA_DIR, stored))
    return stored


def media_token(stored: str) -> str:
    return _serializer().dumps({"f": stored})


def resolve_media_token(token: str) -> str | None:
    try:
        data = _serializer().loads(token, max_age=MEDIA_MAX_AGE)
    except (BadSignature, SignatureExpired):
        return None
    stored = data.get("f") if isinstance(data, dict) else None
    if not stored or os.path.basename(stored) != stored:
        return None
    if not os.path.exists(os.path.join(config.EMERGENCY_MEDIA_DIR, stored)):
        return None
    return stored


def media_url(stored: str) -> str | None:
    if not config.PUBLIC_BASE_URL:
        return None
    return f"{config.PUBLIC_BASE_URL}/media/emergency/{media_token(stored)}"


def manual_links(phone: str, message: str) -> dict:
    """Enlaces de respaldo si Twilio no está configurado."""
    phone = normalize_phone(phone)
    if not phone:
        return {}
    from urllib.parse import quote

    texto = quote(message, safe="")
    return {
        "whatsapp": f"https://wa.me/{phone.lstrip('+')}?text={texto}",
        "sms": f"sms:{phone}?&body={texto}",
    }
