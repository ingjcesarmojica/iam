"""Utilidades de seguridad: autenticación de administración y rate limit."""

from __future__ import annotations

import functools
import hmac
import logging
import threading
import time

from flask import jsonify, request

import config

logger = logging.getLogger(__name__)


def _supplied_token() -> str:
    return (
        request.headers.get("X-Admin-Token")
        or request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
        or request.args.get("token", "")
    )


def require_admin(view):
    """Protege endpoints sensibles (subir/borrar conocimiento).

    Si `ADMIN_TOKEN` no está configurado, se bloquea el endpoint (503) salvo
    que `ALLOW_INSECURE_ADMIN=1` (solo desarrollo local).
    """

    @functools.wraps(view)
    def wrapper(*args, **kwargs):
        if not config.ADMIN_TOKEN:
            if config.ALLOW_INSECURE_ADMIN:
                return view(*args, **kwargs)
            logger.error("Endpoint administrativo sin ADMIN_TOKEN configurado")
            return (
                jsonify(
                    {
                        "error": "Administración no configurada. "
                        "Defina ADMIN_TOKEN en el servidor."
                    }
                ),
                503,
            )

        token = _supplied_token()
        if not token or not hmac.compare_digest(token, config.ADMIN_TOKEN):
            logger.warning("Intento de acceso administrativo no autorizado")
            return jsonify({"error": "No autorizado."}), 401
        return view(*args, **kwargs)

    return wrapper


class RateLimiter:
    """Limitador de ventana deslizante en memoria, por cliente y ruta."""

    def __init__(self) -> None:
        self._hits: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str, max_calls: int, window: int) -> tuple[bool, int]:
        now = time.time()
        with self._lock:
            timestamps = [t for t in self._hits.get(key, []) if now - t < window]
            if len(timestamps) >= max_calls:
                retry_after = max(1, int(window - (now - timestamps[0])))
                self._hits[key] = timestamps
                return False, retry_after
            timestamps.append(now)
            self._hits[key] = timestamps
            return True, 0

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()


_limiter = RateLimiter()


def rate_limit(max_calls: int, window: int):
    """Decorador de rate limit usando la IP del cliente."""

    def decorator(view):
        @functools.wraps(view)
        def wrapper(*args, **kwargs):
            client = request.headers.get("X-Forwarded-For", request.remote_addr or "?").split(",")[0].strip()
            key = f"{view.__name__}:{client}"
            allowed, retry_after = _limiter.allow(key, max_calls, window)
            if not allowed:
                resp = jsonify({"error": "Demasiadas solicitudes. Intente de nuevo en un momento."})
                resp.headers["Retry-After"] = str(retry_after)
                return resp, 429
            return view(*args, **kwargs)

        return wrapper

    return decorator
