"""
Configuración central de IAM.

Centraliza variables de entorno y valores seguros por defecto para que el
resto de módulos no dependa de `os.environ` disperso. No guardar secretos
aquí: todo se lee desde `.env` o del entorno del servidor.
"""

from __future__ import annotations

import logging
import os
import secrets

from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)


def _as_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "si", "sí", "on"}


def _as_float(value: str | None, default: float) -> float:
    try:
        return float(value) if value is not None else default
    except (TypeError, ValueError):
        return default


# ── Servidor ────────────────────────────────────────────────────────
DEBUG = _as_bool(os.environ.get("FLASK_DEBUG"), default=False)
PORT = int(os.environ.get("PORT", "5000"))

# La clave de sesión NUNCA debe ser fija en producción. Si no se configura,
# generamos una efímera (las sesiones se reinician al reiniciar el proceso)
# en lugar de usar una clave conocida por todos.
SECRET_KEY = os.environ.get("SECRET_KEY", "").strip()
if not SECRET_KEY:
    SECRET_KEY = secrets.token_hex(32)
    logger.warning(
        "SECRET_KEY no configurada: usando clave efímera. "
        "Configure SECRET_KEY en producción."
    )

# Cookies de sesión endurecidas. En local (http) Secure debe ir apagado.
SESSION_COOKIE_SECURE = _as_bool(
    os.environ.get("SESSION_COOKIE_SECURE"), default=not DEBUG
)
SESSION_COOKIE_SAMESITE = os.environ.get("SESSION_COOKIE_SAMESITE", "Lax")
SESSION_LIFETIME_HOURS = int(os.environ.get("SESSION_LIFETIME_HOURS", "12"))

# Orígenes permitidos para CORS. Vacío = solo mismo origen (recomendado).
ALLOWED_ORIGINS = [
    o.strip()
    for o in os.environ.get("ALLOWED_ORIGINS", "").split(",")
    if o.strip()
]

# ── Administración / endpoints sensibles ────────────────────────────
# Los endpoints de conocimiento (subir/borrar PDFs) requieren este token
# en la cabecera X-Admin-Token. Si no está configurado, se bloquean salvo
# que ALLOW_INSECURE_ADMIN=1 (solo para desarrollo local).
ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN", "").strip()
ALLOW_INSECURE_ADMIN = _as_bool(os.environ.get("ALLOW_INSECURE_ADMIN"), False)

# ── Rate limiting (en memoria, por proceso) ─────────────────────────
CHAT_RATE_LIMIT = int(os.environ.get("CHAT_RATE_LIMIT", "30"))
CHAT_RATE_WINDOW = int(os.environ.get("CHAT_RATE_WINDOW", "60"))
SPEAK_RATE_LIMIT = int(os.environ.get("SPEAK_RATE_LIMIT", "60"))
SPEAK_RATE_WINDOW = int(os.environ.get("SPEAK_RATE_WINDOW", "60"))

# ── LLM ─────────────────────────────────────────────────────────────
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "").strip()
OPENROUTER_MODEL = os.environ.get(
    "OPENROUTER_MODEL", os.environ.get("LLM_MODEL", "meta/muse-ember-1.1:free")
).strip()

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash").strip()

GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
GROQ_MODEL = os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile").strip()

# Orden de proveedores a intentar. Ej: "openrouter,gemini,groq"
LLM_PROVIDER_CHAIN = [
    p.strip().lower()
    for p in os.environ.get("LLM_PROVIDER_CHAIN", "openrouter,gemini,groq").split(",")
    if p.strip()
]
LLM_TEMPERATURE = _as_float(os.environ.get("LLM_TEMPERATURE"), 0.5)
LLM_MAX_TOKENS = int(os.environ.get("LLM_MAX_TOKENS", "300"))
LLM_TIMEOUT = int(os.environ.get("LLM_TIMEOUT", "25"))
LLM_HISTORY_TURNS = int(os.environ.get("LLM_HISTORY_TURNS", "3"))

# ── TTS ─────────────────────────────────────────────────────────────
TTS_VOICE = os.environ.get("TTS_VOICE", "es-CO-GonzaloNeural")
TTS_RATE = os.environ.get("TTS_RATE", "-5%")
TTS_PITCH = os.environ.get("TTS_PITCH", "+0Hz")
TTS_VOLUME = os.environ.get("TTS_VOLUME", "+0%")

# ── Datos externos ──────────────────────────────────────────────────
HTTP_TIMEOUT = int(os.environ.get("HTTP_TIMEOUT", "8"))
NEWS_CACHE_TTL = int(os.environ.get("NEWS_CACHE_TTL", "600"))
TOPIC_NEWS_CACHE_TTL = int(os.environ.get("TOPIC_NEWS_CACHE_TTL", "300"))
WEATHER_CACHE_TTL = int(os.environ.get("WEATHER_CACHE_TTL", "600"))
ECONOMY_CACHE_TTL = int(os.environ.get("ECONOMY_CACHE_TTL", "1800"))

# ── Base de datos / RAG ─────────────────────────────────────────────
SUPABASE_URL = os.environ.get("SUPABASE_URL", "").strip()
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "").strip()
PINECONE_API_KEY = os.environ.get("PINECONE_API_KEY", "").strip()

# ── Emergencias (Twilio: SMS o WhatsApp) ────────────────────────────
# Solo se envía cuando el adulto mayor o su cuidador confirman una
# emergencia. Sin credenciales, la app ofrece un enlace de WhatsApp/SMS
# para enviar manualmente.
EMERGENCY_ALERTS_ENABLED = _as_bool(
    os.environ.get("EMERGENCY_ALERTS_ENABLED"), default=True
)
TWILIO_ACCOUNT_SID = os.environ.get("TWILIO_ACCOUNT_SID", "").strip()
TWILIO_AUTH_TOKEN = os.environ.get("TWILIO_AUTH_TOKEN", "").strip()
TWILIO_FROM_NUMBER = os.environ.get("TWILIO_FROM_NUMBER", "").strip()
TWILIO_CHANNEL = os.environ.get("TWILIO_CHANNEL", "sms").strip().lower()
# Contacto por defecto si la sesión no tiene uno configurado.
EMERGENCY_CONTACT_NAME = os.environ.get("EMERGENCY_CONTACT_NAME", "").strip()
EMERGENCY_CONTACT_PHONE = os.environ.get("EMERGENCY_CONTACT_PHONE", "").strip()
# Dominio público (https://...) para que Twilio pueda descargar fotos/videos.
PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "").strip().rstrip("/")
EMERGENCY_MEDIA_DIR = os.environ.get(
    "EMERGENCY_MEDIA_DIR",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "instance", "emergency_media"),
)
EMERGENCY_MEDIA_MAX_MB = int(os.environ.get("EMERGENCY_MEDIA_MAX_MB", "12"))
EMERGENCY_RATE_LIMIT = int(os.environ.get("EMERGENCY_RATE_LIMIT", "3"))
EMERGENCY_RATE_WINDOW = int(os.environ.get("EMERGENCY_RATE_WINDOW", "3600"))
