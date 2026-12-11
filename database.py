"""
Módulo Supabase - Base de datos en la nube para IAM.

Almacena datos básicos del adulto mayor (nombre, ciudad), historial de
conversaciones, recordatorios y mediciones caseras. No se almacenan datos
sensibles como claves, contraseñas ni números de tarjeta.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

import config

logger = logging.getLogger(__name__)

_supabase = None
_supabase_checked = False


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_supabase():
    """Obtiene cliente Supabase (singleton)."""
    global _supabase, _supabase_checked
    if _supabase_checked:
        return _supabase
    _supabase_checked = True

    if not config.SUPABASE_URL or not config.SUPABASE_KEY:
        logger.warning("SUPABASE_URL/SUPABASE_KEY no configuradas - modo sin BD")
        return None

    try:
        from supabase import create_client

        _supabase = create_client(config.SUPABASE_URL, config.SUPABASE_KEY)
        logger.info("Supabase conectado correctamente")
        return _supabase
    except Exception as exc:
        logger.error("Error conectando Supabase: %s", exc)
        return None


def guardar_usuario(datos):
    """Guarda o actualiza un adulto mayor. Retorna (True, id) o (False, error)."""
    sb = get_supabase()
    if sb is None:
        return False, "Supabase no disponible"

    try:
        registro = {
            "usuario_id": (datos.get("usuario_id") or "").strip(),
            "nombre": datos.get("nombre", ""),
            "email": (datos.get("email") or "").strip() or None,
            "telefono": datos.get("telefono", ""),
            "ciudad": datos.get("ciudad", ""),
            "preferencias": datos.get("preferencias", ""),
            "paso_actual": datos.get("paso_actual", ""),
            "updated_at": _now(),
        }
        uid = registro["usuario_id"]
        email = (registro.get("email") or "").strip()
        result = None

        if uid:
            existente = (
                sb.table("usuarios").select("id").eq("usuario_id", uid).limit(1).execute()
            )
            filas = getattr(existente, "data", None)
            if filas:
                user_id = filas[0]["id"]
                registro.pop("created_at", None)
                sb.table("usuarios").update(registro).eq("id", user_id).execute()
                logger.info("Usuario actualizado: %s", registro["nombre"])
                return True, user_id
            registro["created_at"] = _now()
            result = sb.table("usuarios").insert(registro).execute()
        elif email:
            # upsert requiere una restricción UNIQUE en email (ver migraciones).
            # Si no existe, hacemos el respaldo select/update/insert.
            try:
                result = sb.table("usuarios").upsert(registro, on_conflict="email").execute()
            except Exception as upsert_error:
                logger.warning(
                    "upsert por email falló (¿falta UNIQUE?): %s", upsert_error
                )
                existente = (
                    sb.table("usuarios").select("id").eq("email", email).limit(1).execute()
                )
                if getattr(existente, "data", None):
                    user_id = existente.data[0]["id"]
                    registro.pop("created_at", None)
                    sb.table("usuarios").update(registro).eq("id", user_id).execute()
                else:
                    registro["created_at"] = _now()
                    result = sb.table("usuarios").insert(registro).execute()
        else:
            registro["created_at"] = _now()
            result = sb.table("usuarios").insert(registro).execute()

        user_id = None
        if getattr(result, "data", None):
            user_id = result.data[0].get("id")

        logger.info("Usuario guardado: %s", registro["nombre"])
        return True, user_id
    except Exception as exc:
        logger.error("Error guardando usuario: %s", exc)
        return False, str(exc)


def guardar_recordatorio(datos):
    """Guarda un recordatorio (cita médica, cumpleaños, medicamento, etc.)."""
    sb = get_supabase()
    if sb is None:
        return False, "Supabase no disponible"

    try:
        registro = {
            "usuario_id": datos.get("usuario_id", ""),
            "usuario_nombre": datos.get("usuario_nombre", datos.get("nombre", "")),
            "usuario_email": datos.get("usuario_email", datos.get("email", "")),
            "titulo": datos.get("titulo", ""),
            "descripcion": datos.get("descripcion", ""),
            "fecha": datos.get("fecha", ""),
            "hora": datos.get("hora", ""),
            "tipo": datos.get("tipo", "otro"),
            "estado": datos.get("estado", "activo"),
            "created_at": _now(),
        }
        result = sb.table("recordatorios").insert(registro).execute()
        recordatorio_id = None
        if getattr(result, "data", None):
            recordatorio_id = result.data[0].get("id")
        logger.info("Recordatorio guardado: %s (%s)", registro["titulo"], registro["fecha"])
        return True, recordatorio_id
    except Exception as exc:
        logger.error("Error guardando recordatorio: %s", exc)
        return False, str(exc)


def obtener_recordatorios_usuario(usuario_id=None, nombre="", limite=20):
    """Obtiene los recordatorios activos de un adulto mayor.

    Filtra por `usuario_id` (identidad de sesión) y, por compatibilidad con
    datos antiguos, por nombre si no hay identificador.
    """
    sb = get_supabase()
    if sb is None:
        return []
    try:
        consulta = (
            sb.table("recordatorios")
            .select("*")
            .eq("estado", "activo")
        )
        if usuario_id:
            consulta = consulta.eq("usuario_id", usuario_id)
        else:
            consulta = consulta.eq("usuario_nombre", nombre)
        result = consulta.order("fecha", desc=False).limit(limite).execute()
        return getattr(result, "data", []) or []
    except Exception as exc:
        logger.error("Error obteniendo recordatorios: %s", exc)
        return []


def guardar_medicion(datos):
    """Guarda una medición casera (presión, glucosa, saturación, etc.)."""
    sb = get_supabase()
    if sb is None:
        return False, "Supabase no disponible"

    try:
        registro = {
            "usuario_id": datos.get("usuario_id", ""),
            "usuario_nombre": datos.get("usuario_nombre", datos.get("nombre", "")),
            "tipo": datos.get("tipo", "otro"),
            "valor": str(datos.get("valor", "")),
            "unidad": datos.get("unidad", ""),
            "notas": datos.get("notas", ""),
            "medido_en": datos.get("medido_en", _now()),
            "created_at": _now(),
        }
        result = sb.table("mediciones").insert(registro).execute()
        medicion_id = None
        if getattr(result, "data", None):
            medicion_id = result.data[0].get("id")
        return True, medicion_id
    except Exception as exc:
        logger.error("Error guardando medición: %s", exc)
        return False, str(exc)


def obtener_mediciones_usuario(usuario_id=None, nombre="", limite=20):
    """Devuelve las últimas mediciones de un adulto mayor.

    Filtra por `usuario_id` (identidad de sesión) y, por compatibilidad con
    datos antiguos, por nombre si no hay identificador.
    """
    sb = get_supabase()
    if sb is None:
        return []
    try:
        consulta = sb.table("mediciones").select("*")
        if usuario_id:
            consulta = consulta.eq("usuario_id", usuario_id)
        else:
            consulta = consulta.eq("usuario_nombre", nombre)
        result = (
            consulta.order("medido_en", desc=True).limit(limite).execute()
        )
        return getattr(result, "data", []) or []
    except Exception as exc:
        logger.error("Error obteniendo mediciones: %s", exc)
        return []


def guardar_conversacion(datos):
    """Guarda un turno de conversación con IAM."""
    sb = get_supabase()
    if sb is None:
        return False, "Supabase no disponible"

    try:
        registro = {
            "usuario_id": datos.get("usuario_id", ""),
            "usuario_nombre": datos.get("nombre", ""),
            "usuario_ciudad": datos.get("ciudad", ""),
            "mensaje_usuario": datos.get("mensaje_usuario", ""),
            "respuesta_agente": datos.get("respuesta_agente", ""),
            "paso": datos.get("paso", ""),
            "created_at": _now(),
        }
        result = sb.table("conversaciones").insert(registro).execute()
        conv_id = None
        if getattr(result, "data", None):
            conv_id = result.data[0].get("id")
        return True, conv_id
    except Exception as exc:
        logger.error("Error guardando conversación: %s", exc)
        return False, str(exc)


def guardar_consulta_adicional(datos):
    """Guarda una consulta adicional en 'consultas_adicionales'."""
    sb = get_supabase()
    if sb is None:
        return False, "Supabase no disponible"
    try:
        registro = {
            "usuario_nombre": datos.get("nombre", ""),
            "usuario_ciudad": datos.get("ciudad", ""),
            "consulta": datos.get("consulta", ""),
            "created_at": _now(),
        }
        result = sb.table("consultas_adicionales").insert(registro).execute()
        consulta_id = None
        if getattr(result, "data", None):
            consulta_id = result.data[0].get("id")
        return True, consulta_id
    except Exception as exc:
        logger.error("Error guardando consulta adicional: %s", exc)
        return False, str(exc)


def obtener_usuario(nombre_o_email):
    """Obtiene un adulto mayor por nombre o email."""
    sb = get_supabase()
    if sb is None:
        return None
    try:
        campo = "email" if "@" in nombre_o_email else "nombre"
        result = (
            sb.table("usuarios").select("*").eq(campo, nombre_o_email).limit(1).execute()
        )
        data = getattr(result, "data", None)
        return data[0] if data else None
    except Exception as exc:
        logger.error("Error obteniendo usuario: %s", exc)
        return None


def obtener_usuario_por_telefono(telefono):
    """Obtiene un adulto mayor por número de teléfono."""
    sb = get_supabase()
    if sb is None:
        return None
    try:
        result = (
            sb.table("usuarios").select("*").eq("telefono", telefono).limit(1).execute()
        )
        data = getattr(result, "data", None)
        return data[0] if data else None
    except Exception as exc:
        logger.error("Error obteniendo usuario por telefono: %s", exc)
        return None


def guardar_contacto(datos):
    """Guarda o reemplaza un contacto de confianza."""
    sb = get_supabase()
    if sb is None:
        return False, "Supabase no disponible"
    try:
        uid = datos.get("usuario_id", "")
        cid = datos.get("contacto_id", "")
        registro = {
            "usuario_id": uid,
            "contacto_id": cid,
            "nombre": datos.get("nombre", ""),
            "parentesco": datos.get("parentesco", ""),
            "telefono": datos.get("telefono", ""),
            "emergencia": bool(datos.get("emergencia", False)),
            "updated_at": _now(),
        }
        if uid and cid:
            sb.table("contactos").delete().eq("usuario_id", uid).eq(
                "contacto_id", cid
            ).execute()
        result = sb.table("contactos").insert(registro).execute()
        return True, (result.data[0].get("id") if getattr(result, "data", None) else None)
    except Exception as exc:
        logger.error("Error guardando contacto: %s", exc)
        return False, str(exc)


def obtener_contactos(usuario_id):
    """Devuelve los contactos guardados de una sesión."""
    sb = get_supabase()
    if sb is None or not usuario_id:
        return []
    try:
        result = (
            sb.table("contactos")
            .select("*")
            .eq("usuario_id", usuario_id)
            .order("nombre", desc=False)
            .execute()
        )
        return getattr(result, "data", []) or []
    except Exception as exc:
        logger.error("Error obteniendo contactos: %s", exc)
        return []


def eliminar_contacto(usuario_id, contacto_id):
    sb = get_supabase()
    if sb is None:
        return False, "Supabase no disponible"
    try:
        sb.table("contactos").delete().eq("usuario_id", usuario_id).eq(
            "contacto_id", contacto_id
        ).execute()
        return True, None
    except Exception as exc:
        logger.error("Error eliminando contacto: %s", exc)
        return False, str(exc)


def guardar_alerta(datos):
    """Registra una alerta de emergencia (solo auditoría)."""
    sb = get_supabase()
    if sb is None:
        return False, "Supabase no disponible"
    try:
        registro = {
            "usuario_id": datos.get("usuario_id", ""),
            "usuario_nombre": datos.get("usuario_nombre", ""),
            "contacto_nombre": datos.get("contacto_nombre", ""),
            "contacto_telefono": datos.get("contacto_telefono", ""),
            "motivo": datos.get("motivo", ""),
            "estado": datos.get("estado", ""),
            "twilio_sid": datos.get("twilio_sid", ""),
            "medios": int(datos.get("medios", 0) or 0),
            "created_at": _now(),
        }
        result = sb.table("alertas_emergencia").insert(registro).execute()
        alerta_id = None
        if getattr(result, "data", None):
            alerta_id = result.data[0].get("id")
        return True, alerta_id
    except Exception as exc:
        logger.error("Error guardando alerta de emergencia: %s", exc)
        return False, str(exc)


def guardar_llamada(datos):
    """Guarda un registro de sesión de voz con IAM."""
    sb = get_supabase()
    if sb is None:
        return False, "Supabase no disponible"
    try:
        registro = {
            "usuario_id": datos.get("usuario_id", ""),
            "usuario_nombre": datos.get("nombre", ""),
            "usuario_ciudad": datos.get("ciudad", ""),
            "duracion_segundos": datos.get("duracion_segundos", 0),
            "paso_final": datos.get("paso_final", ""),
            "estado": datos.get("estado", "completada"),
            "created_at": _now(),
        }
        result = sb.table("llamadas").insert(registro).execute()
        llamada_id = None
        if getattr(result, "data", None):
            llamada_id = result.data[0].get("id")
        logger.info(
            "Sesión de voz guardada: %s (%ss)",
            registro["usuario_nombre"],
            registro["duracion_segundos"],
        )
        return True, llamada_id
    except Exception as exc:
        logger.error("Error guardando sesion de voz: %s", exc)
        return False, str(exc)
