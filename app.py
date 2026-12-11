"""IAM — Asistente Integral para el Adulto Mayor (aplicación Flask).

Punto de entrada. La lógica de voz, LLM, datos externos y prompts vive en
módulos separados (services, llm, prompts, guion, database). Aquí solo se
orquesta el flujo conversacional y se exponen las rutas HTTP.
"""

from __future__ import annotations

import logging
import os
import tempfile
import uuid
from datetime import date, timedelta

from flask import Flask, jsonify, render_template, request, send_from_directory, session
from flask_cors import CORS
from werkzeug.utils import secure_filename

import config
import contacts as contactos_lib
import emergency
import services
import vision

try:
    import face_recognition_module as face_rec
    FACE_REC_AVAILABLE = face_rec.disponible()
except ImportError:
    FACE_REC_AVAILABLE = False

try:
    import fall_detection as fall_det
    FALL_DET_AVAILABLE = fall_det.disponible()
except ImportError:
    FALL_DET_AVAILABLE = False
from database import (
    eliminar_contacto,
    guardar_alerta,
    guardar_conversacion,
    guardar_contacto,
    guardar_llamada,
    guardar_medicion,
    guardar_recordatorio,
    guardar_usuario,
    obtener_contactos,
    obtener_mediciones_usuario,
    obtener_recordatorios_usuario,
)
from emergency import send_alert_to_contacts
from extras import describir_medicion, extraer_medicion, extraer_recordatorio
from guion import (
    clasificar_intencion,
    detectar_ciudad_en_texto,
    detectar_nombre_en_texto,
    formatear_mensaje,
    obtener_fecha_completa,
    obtener_hora_actual,
    obtener_momento_del_dia,
    obtener_paso,
)
from llm import build_context, generate_reply, provider_status
from security import rate_limit, require_admin

try:
    from rag import add_pdf, delete_document, list_documents, search_knowledge

    RAG_AVAILABLE = True
except ImportError:  # pragma: no cover
    RAG_AVAILABLE = False

logging.basicConfig(
    level=logging.DEBUG if config.DEBUG else logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("iam")

app = Flask(__name__, static_folder="static", static_url_path="/static")
app.secret_key = config.SECRET_KEY
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE=config.SESSION_COOKIE_SAMESITE,
    SESSION_COOKIE_SECURE=config.SESSION_COOKIE_SECURE,
    PERMANENT_SESSION_LIFETIME=timedelta(hours=config.SESSION_LIFETIME_HOURS),
    MAX_CONTENT_LENGTH=6 * 1024 * 1024,
)

_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com data:; "
    "img-src 'self' data:; "
    "media-src 'self' data: blob:; "
    "connect-src 'self'; "
    "worker-src 'self'; "
    "object-src 'none'; base-uri 'self'; frame-ancestors 'none'"
)


@app.after_request
def _security_headers(resp):
    resp.headers.setdefault("Content-Security-Policy", _CSP)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    resp.headers.setdefault(
        "Permissions-Policy",
        "geolocation=(self), camera=(self), microphone=(self)",
    )
    return resp

# CORS solo si se configuran orígenes explícitos. El frontend se sirve desde
# el mismo dominio, así que por defecto no hace falta CORS abierto.
if config.ALLOWED_ORIGINS:
    CORS(app, resources={r"/api/*": {"origins": config.ALLOWED_ORIGINS}})

logger.info("Proveedores LLM configurados: %s", provider_status())


# ── Estado de la conversación ───────────────────────────────────────
def _default_call_state() -> dict:
    return {
        "user_id": uuid.uuid4().hex,
        "caller_name": "",
        "caller_ciudad": "Bogotá",
        "contacto_nombre": "",
        "contacto_telefono": "",
        "contactos": [],
        "paso_actual": "saludo_inicial",
        "history": [],
        "pending": "",
    }


def get_call_state() -> dict:
    state = session.get("call_state")
    if not isinstance(state, dict) or "history" not in state:
        state = _default_call_state()
        session["call_state"] = state
    elif not state.get("user_id"):
        state["user_id"] = uuid.uuid4().hex
        session["call_state"] = state
    session.permanent = True
    return state


def save_call_state(state: dict) -> None:
    session["call_state"] = state


def limpiar_estado_chat() -> None:
    anterior = session.get("call_state")
    state = _default_call_state()
    if isinstance(anterior, dict) and anterior.get("user_id"):
        state["user_id"] = anterior["user_id"]
    session["call_state"] = state


def _user_id(state: dict) -> str:
    uid = state.get("user_id")
    if not uid:
        uid = uuid.uuid4().hex
        state["user_id"] = uid
        save_call_state(state)
    return uid


def _record_turn(state: dict, user_message: str, assistant_message: str) -> None:
    if not user_message or not assistant_message:
        return
    history = state.setdefault("history", [])
    # Se recorta el texto para no exceder el tamaño de la cookie de sesión.
    history.append({"role": "user", "content": user_message[:400]})
    history.append({"role": "assistant", "content": assistant_message[:400]})
    max_len = max(0, config.LLM_HISTORY_TURNS * 2)
    if max_len and len(history) > max_len:
        del history[:-max_len]
    save_call_state(state)


def save_conversation(response: str, paso_actual: str, user_message: str = "") -> None:
    """Persiste un turno en Supabase sin romper la conversación si falla."""
    try:
        state = get_call_state()
        guardar_conversacion(
            {
                "usuario_id": _user_id(state),
                "nombre": state.get("caller_name", ""),
                "ciudad": state.get("caller_ciudad", ""),
                "mensaje_usuario": user_message or "",
                "respuesta_agente": response,
                "paso": paso_actual,
            }
        )
    except Exception as exc:
        logger.error("Error guardando conversación: %s", exc)


def _chat_response(
    state, response, user_message, paso="conversacion_libre", end_call=False, extra=None
):
    _record_turn(state, user_message, response)
    save_conversation(response, paso, user_message)
    payload = {
        "response": response,
        "end_call": end_call,
        "buttons": None,
        "step": paso,
        "show_upload": False,
    }
    if extra:
        payload.update(extra)
    return jsonify(payload)


def _contacto_emergencia(state):
    nombre = state.get("contacto_nombre") or config.EMERGENCY_CONTACT_NAME
    telefono = state.get("contacto_telefono") or config.EMERGENCY_CONTACT_PHONE
    lista = state.get("contactos") or []
    if not telefono and lista:
        elegido = next((c for c in lista if c.get("emergencia")), None) or lista[0]
        nombre = elegido.get("nombre", "")
        telefono = elegido.get("telefono", "")
    return {
        "nombre": nombre,
        "telefono": telefono,
        "configurado": bool(telefono),
    }


def _respuesta_emergencia(state, message):
    nombre = state.get("caller_name") or ""
    state["pending"] = ""
    contacto = _contacto_emergencia(state)
    nombre_call = f", {nombre}" if nombre else ""
    response = (
        f"Cuente conmigo{nombre_call}. Estoy activando la sirena y preparando "
        "el aviso a su contacto. Si es algo urgente, llame ahora mismo a la "
        "línea 123 o pida a alguien de confianza que se acerque. "
        "¿Está en un lugar seguro?"
    )
    _record_turn(state, message, response)
    save_conversation(response, "emergencia", message)
    return jsonify(
        {
            "response": response,
            "end_call": False,
            "buttons": None,
            "step": "emergencia",
            "show_upload": False,
            "emergency": True,
            "siren": True,
            "contact": contacto,
            "can_alert": bool(contacto.get("telefono")),
            "twilio": emergency.alerts_configured(),
        }
    )


def _respuesta_sirena_off(state, message):
    response = (
        "Listo, apagué la sirena. Si sigue sintiéndose mal, dígamelo ahora o "
        "llame al 123. No se quede solo si necesita ayuda."
    )
    _record_turn(state, message, response)
    save_conversation(response, "emergencia", message)
    return jsonify(
        {
            "response": response,
            "end_call": False,
            "buttons": None,
            "step": "conversacion_libre",
            "show_upload": False,
            "emergency": False,
            "siren": False,
            "stop_siren": True,
        }
    )


# ── Rutas de interfaz ───────────────────────────────────────────────
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/panel")
def panel_cuidador():
    return render_template("panel_cuidador.html")


@app.route("/interfaz.gif")
def interfaz_gif():
    base = os.path.dirname(os.path.abspath(__file__))
    if os.path.exists(os.path.join(base, "interfaz.gif")):
        return send_from_directory(base, "interfaz.gif", mimetype="image/gif", max_age=3600)
    return jsonify({"error": "Recurso no disponible"}), 404


@app.route("/manifest.webmanifest")
def manifest():
    return send_from_directory(
        app.static_folder, "manifest.webmanifest", mimetype="application/manifest+json"
    )


@app.route("/sw.js")
def service_worker():
    resp = send_from_directory(
        app.static_folder, "sw.js", mimetype="application/javascript"
    )
    resp.headers["Service-Worker-Allowed"] = "/"
    resp.headers["Cache-Control"] = "no-cache"
    return resp


# ── Voz ─────────────────────────────────────────────────────────────
@app.route("/api/speak", methods=["POST"])
@rate_limit(config.SPEAK_RATE_LIMIT, config.SPEAK_RATE_WINDOW)
def speak_text():
    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()
    if not text:
        return jsonify({"error": "No text provided"}), 400
    if len(text) > 1500:
        text = text[:1500]

    try:
        audio_content = services.generate_tts_base64(text)
        return jsonify(
            {
                "audioContent": audio_content,
                "audioUrl": f"data:audio/mp3;base64,{audio_content}",
                "useBrowserTTS": False,
                "engine": "edge-tts",
            }
        )
    except Exception as exc:
        logger.error("Error en edge-tts: %s", exc)
        return jsonify(
            {
                "audioContent": None,
                "audioUrl": None,
                "useBrowserTTS": True,
                "text": text,
                "error": "No se pudo generar la voz.",
            }
        )


# ── Conversación ────────────────────────────────────────────────────
@app.route("/api/chat", methods=["POST"])
@rate_limit(config.CHAT_RATE_LIMIT, config.CHAT_RATE_WINDOW)
def chat():
    try:
        data = request.get_json(silent=True) or {}
        message = (data.get("message") or "").strip()
        accion_boton = data.get("action")

        if accion_boton == "nueva_llamada":
            limpiar_estado_chat()
            state = get_call_state()
            nombre = state.get("caller_name")
            saludo = "Hola"
            if nombre:
                saludo += f", {nombre}"
            saludo += ". ¿En qué le puedo ayudar hoy?"
            save_conversation(saludo, "saludo_inicial", "")
            return jsonify(
                {
                    "response": saludo,
                    "end_call": False,
                    "buttons": None,
                    "step": "saludo_inicial",
                    "show_upload": False,
                }
            )

        state = get_call_state()
        paso_actual_id = state.get("paso_actual", "saludo_inicial")
        paso_actual = obtener_paso(paso_actual_id)

        if not paso_actual:
            limpiar_estado_chat()
            state = get_call_state()
            momento = obtener_momento_del_dia()
            saludo = formatear_mensaje(obtener_paso("saludo_inicial"), {"momento_del_dia": momento})
            return jsonify(
                {
                    "response": saludo,
                    "end_call": False,
                    "buttons": None,
                    "step": "saludo_inicial",
                    "show_upload": False,
                }
            )

        # Nombre y ciudad mencionados explícitamente por el usuario.
        nombre_detectado = detectar_nombre_en_texto(message)
        if nombre_detectado and nombre_detectado != state.get("caller_name"):
            state["caller_name"] = nombre_detectado
            save_call_state(state)
        ciudad_detectada = detectar_ciudad_en_texto(message)
        if ciudad_detectada and ciudad_detectada != state.get("caller_ciudad"):
            state["caller_ciudad"] = ciudad_detectada
            save_call_state(state)

        # Emergencia y apagado de sirena tienen prioridad en cualquier punto.
        intencion = clasificar_intencion(message)
        if intencion == "sirena_off":
            return _respuesta_sirena_off(state, message)
        if intencion == "emergencia":
            return _respuesta_emergencia(state, message)

        # Despedida después del saludo inicial.
        if paso_actual_id not in ("saludo_inicial", "despedida"):
            if intencion == "despedida":
                nombre = state.get("caller_name") or ""
                response = formatear_mensaje(obtener_paso("despedida"), {"nombre": nombre})
                _record_turn(state, message, response)
                save_conversation(response, "despedida", message)
                limpiar_estado_chat()
                return jsonify(
                    {
                        "response": response,
                        "end_call": True,
                        "buttons": None,
                        "step": "despedida",
                        "show_upload": False,
                    }
                )

        if paso_actual_id == "saludo_inicial":
            state["paso_actual"] = "conversacion_libre"
            save_call_state(state)
            return _responder_conversacion_libre(state, message)

        if paso_actual_id in ("conversacion_libre", "consulta_legal", "ofrecer_ayuda"):
            return _responder_conversacion_libre(state, message)

        if paso_actual_id == "despedida":
            limpiar_estado_chat()
            return jsonify(
                {
                    "response": "Ha sido un gusto acompañarle. Que tenga un día muy bonito.",
                    "end_call": True,
                    "buttons": None,
                    "step": "despedida",
                    "show_upload": False,
                }
            )

        return jsonify(
            {
                "response": "Disculpe, no entendí bien. ¿Podría repetirlo con calma, por favor?",
                "end_call": False,
                "buttons": None,
                "step": paso_actual_id,
                "show_upload": False,
            }
        )
    except Exception as exc:
        logger.error("Error en chat: %s", exc, exc_info=True)
        return jsonify(
            {
                "response": "Disculpe, tuve un problema técnico. ¿Podría repetir su mensaje?",
                "end_call": False,
                "buttons": None,
                "step": "error",
                "show_upload": False,
            }
        )


_MESES_ES = [
    "", "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
]


def _fecha_bonita(valor) -> str:
    try:
        d = date.fromisoformat(str(valor)[:10])
        return f"{d.day} de {_MESES_ES[d.month]} de {d.year}"
    except Exception:
        return str(valor or "")


def _guardar_medicion_y_responder(state, medicion, message):
    nombre = state.get("caller_name", "")
    tipo = medicion.get("tipo", "medicion")
    valor = medicion.get("valor", "")
    unidad = medicion.get("unidad", "")
    ok, _ = guardar_medicion(
        {
            "usuario_id": _user_id(state),
            "usuario_nombre": nombre,
            "tipo": tipo,
            "valor": valor,
            "unidad": unidad,
        }
    )
    if ok:
        response = (
            f"Listo, anoté su medición {describir_medicion(tipo)}: {valor} {unidad}. "
            "Recuerde que es orientativa y no reemplaza a su médico. "
            "Si se siente mal, llame al 123 o avise a un familiar."
        )
    else:
        response = (
            f"Anoté su medición {describir_medicion(tipo)}: {valor} {unidad}, "
            "aunque no pude guardarla en el sistema. Le recomiendo anotarla también "
            "en su cuaderno. Si se siente mal, llame al 123."
        )
    return _chat_response(state, response, message)


def _guardar_recordatorio_y_responder(state, recordatorio, message):
    nombre = state.get("caller_name", "")
    titulo = recordatorio.get("titulo", "Recordatorio")
    fecha = recordatorio.get("fecha", "")
    hora = recordatorio.get("hora", "")
    ok, _ = guardar_recordatorio(
        {
            "usuario_id": _user_id(state),
            "usuario_nombre": nombre,
            "titulo": titulo,
            "fecha": fecha,
            "hora": hora,
            "tipo": recordatorio.get("tipo", "otro"),
        }
    )
    cuando = _fecha_bonita(fecha)
    if hora:
        cuando += f" a las {hora}"
    if ok:
        response = (
            f"Listo, anoté su recordatorio: {titulo}, {cuando}. "
            "Cuando me pregunte por sus recordatorios se lo diré."
        )
    else:
        response = (
            f"Anoté el recordatorio: {titulo}, {cuando}, pero no pude guardarlo "
            "en el sistema. Le recomiendo anotarlo también en su cuaderno."
        )
    return _chat_response(state, response, message)


def _buscar_rag(message: str):
    if not RAG_AVAILABLE or not config.PINECONE_API_KEY:
        return []
    try:
        snippets = search_knowledge(message, n_results=3)
        if snippets:
            logger.info("RAG: %s fragmentos encontrados", len(snippets))
        return snippets
    except Exception as exc:
        logger.error("RAG error: %s", exc)
        return []


def _delegar_al_llm(message, state, contexto_adicional="", rag_snippets=None):
    nombre = state.get("caller_name") or ""
    ciudad = state.get("caller_ciudad") or ""
    contexto = build_context(nombre, ciudad)
    if contexto_adicional:
        contexto += "\n" + contexto_adicional

    respuesta = generate_reply(
        message,
        context=contexto,
        history=state.get("history") or [],
        rag_snippets=rag_snippets,
    )
    if not respuesta:
        return _respuesta_amable_fallback(message, contexto_adicional)
    return respuesta.strip()


def _respuesta_amable_fallback(message, contexto_adicional=""):
    ctx = (contexto_adicional or "").lower()
    temas = {
        "clima": "el clima",
        "dólar": "el precio del dólar",
        "dolar": "el precio del dólar",
        "euro": "el precio del euro",
        "café": "el precio del café",
        "cafe": "el precio del café",
        "noticias": "las noticias",
        "música": "la música",
        "musica": "la música",
        "radio": "la radio",
        "televisión": "la televisión",
    }
    for clave, tema in temas.items():
        if clave in ctx:
            return (
                f"Disculpe, no alcancé a consultar {tema} en este momento. "
                "Puedo intentarlo de nuevo en un rato o usted puede preguntarle "
                "a un familiar de confianza. ¿Le ayudo con algo más?"
            )
    return (
        "No estoy seguro de tener una respuesta exacta para eso en este momento. "
        "¿Quiere que lo intentemos de otra forma o lo hablamos con calma?"
    )


_TOPIC_HINTS = {
    "salud": (
        "La persona pregunta sobre salud. Orienta como un enfermero prudente: "
        "explica de forma sencilla, no diagnostiques y no ajustes medicamentos."
    ),
    "brigadista": (
        "La persona pregunta sobre emergencias o seguridad. Prioriza su seguridad "
        "y recuérdale la línea 123 cuando aplique."
    ),
    "hogar": (
        "La persona pregunta sobre mantenimiento del hogar. Guía con cuidado y "
        "deriva a un profesional ante gas, electricidad de alto riesgo o estructuras."
    ),
    "musica": "La persona quiere hablar de música. Conversa con naturalidad y calidez.",
    "radio": "La persona quiere hablar de radio o emisoras. Conversa con naturalidad.",
    "tv": "La persona quiere hablar de televisión o canales. Conversa con naturalidad.",
    "conversacion": "La persona busca compañía. Escucha y conversa con calidez y respeto.",
    "recetas": (
        "La persona quiere una receta de cocina. Da ingredientes y pasos sencillos, "
        "con sustituciones si faltan ingredientes, tiempos y una advertencia de "
        "seguridad alimentaria. Pregunta por alergias si aplica."
    ),
    "recetas_tradicionales": (
        "La persona quiere una receta tradicional colombiana o de la abuela. "
        "Eres experto en cocina colombiana: sancocho, ajiaco, bandeja paisa, lechona, "
        "tamales, empanadas, arepas, mazamorra, natilla, buñuelos, arroz con leche, "
        "chocolate santafereño, caldo de costilla, mute santandereano, cuchuco, envueltos. "
        "Da ingredientes exactos, cantidades, pasos claros, tiempos de cocción, trucos "
        "de la abuela y sustituciones económicas. Pregunta por alergias si aplica."
    ),
    "cortes_servicios": (
        "La persona pregunta sobre cortes de energía, agua o gas, racionamiento o "
        "suspensión de servicios. Usa los datos de noticias que se te entregan. "
        "Aconseja cómo prepararse: cargar el celular, tener velas y linterna, "
        "almacenar agua, desconectar electrodomésticos. Si no hay datos, dilo con "
        "honestidad y sugiere consultar con la empresa de servicios."
    ),
    "precios_alimentos": (
        "La persona pregunta por precios de alimentos, gasolina o canasta familiar. "
        "Usa los datos de precios que se te entregan. Da el precio en pesos colombianos "
        "y consejos para ahorrar en el mercado. Si no hay datos exactos, da un precio "
        "de referencia y sugiere confirmar en el supermercado o la estación más cercana."
    ),
    "alertas_tempranas": (
        "La persona quiere anticiparse a lluvias, tormentas, paros, cortes de servicios "
        "o alzas de precios. Usa los datos de alertas que se te entregan. Advierte con "
        "anticipación y da consejos prácticos para prepararse: cargar el celular, tener "
        "velas y linterna, almacenar agua, hacer mercado antes del alza, evitar salir "
        "en horas de bloqueo. Si no hay datos, dilo con honestidad."
    ),
    "remedios": (
        "La persona pregunta por un remedio o truco casero. Responde solo con medidas "
        "seguras (hidratación, descanso, compresas tibias, limpieza del hogar). No "
        "recomiendes sustancias tóxicas ni dosis de medicamentos; aclara que no "
        "sustituye al médico y que ante síntomas de alarma debe llamar al 123."
    ),
    "cultura": (
        "La persona pregunta cultura general o un dato curioso. Responde con datos "
        "verificables y en lenguaje sencillo; si no estás seguro, dilo con honestidad."
    ),
}


def _responder_conversacion_libre(state, message):
    ciudad = state.get("caller_ciudad") or ""

    # Si estábamos esperando la ciudad para el clima, tómala de este turno.
    if state.get("pending") == "ciudad_clima":
        if not ciudad:
            palabras = message.strip().split()
            if 1 <= len(palabras) <= 4:
                ciudad = message.strip().title()
                state["caller_ciudad"] = ciudad
        state["pending"] = ""
        save_call_state(state)
        if ciudad:
            clima = services.obtener_clima(ciudad)
            if clima:
                return _chat_response(state, clima, message)

    # Si faltaba el nombre para guardar una medición o recordatorio, ya llegó.
    pending = state.get("pending")
    if pending in ("nombre_medicion", "nombre_recordatorio") and state.get("caller_name"):
        medicion = state.pop("pending_medicion", None)
        recordatorio = state.pop("pending_recordatorio", None)
        state["pending"] = ""
        save_call_state(state)
        if pending == "nombre_medicion" and medicion:
            return _guardar_medicion_y_responder(state, medicion, message)
        if pending == "nombre_recordatorio" and recordatorio:
            return _guardar_recordatorio_y_responder(state, recordatorio, message)

    if pending and pending.startswith("contacto_"):
        if message.strip().lower() in ("cancela", "cancelar", "ninguno", "nadie", "olvídalo", "olvidalo"):
            state["pending"] = ""
            save_call_state(state)
            return _chat_response(
                state, "Está bien, no llamé ni avisé a nadie. ¿Le ayudo en algo más?", message
            )
        contacto = contactos_lib.resolver(message, state.get("contactos") or [])
        if contacto:
            accion = pending.removeprefix("contacto_")
            state["pending"] = ""
            save_call_state(state)
            return _accion_contacto(state, contacto, accion, message)

    # Registro de mediciones y recordatorios dichos en lenguaje natural.
    medicion = extraer_medicion(message)
    if medicion:
        if not state.get("caller_name"):
            state["pending"] = "nombre_medicion"
            state["pending_medicion"] = medicion
            save_call_state(state)
            return _chat_response(
                state,
                "Con gusto. Para guardarla, ¿me dice su nombre? Puede decir: me llamo Ana.",
                message,
            )
        return _guardar_medicion_y_responder(state, medicion, message)

    recordatorio = extraer_recordatorio(message)
    if recordatorio:
        if not state.get("caller_name"):
            state["pending"] = "nombre_recordatorio"
            state["pending_recordatorio"] = recordatorio
            save_call_state(state)
            return _chat_response(
                state,
                "Con gusto. Para anotar el recordatorio, ¿me dice su nombre? "
                "Puede decir: me llamo Ana.",
                message,
            )
        return _guardar_recordatorio_y_responder(state, recordatorio, message)

    intencion = clasificar_intencion(message)

    if intencion == "fecha_hora":
        response = f"Hoy es {obtener_fecha_completa()}. {obtener_hora_actual()}"
        return _chat_response(state, response, message)

    if intencion == "saludo":
        nombre = state.get("caller_name")
        if nombre:
            response = f"Hola de nuevo, {nombre}. ¿En qué le puedo ayudar?"
        else:
            response = (
                "Hola, gusto en saludarle. Soy IAM. ¿Cómo se llama? "
                "Puede decir: me llamo Ana."
            )
        return _chat_response(state, response, message)

    if intencion == "contactos":
        lista = state.get("contactos") or []
        if not lista:
            response = (
                "Todavía no tengo contactos guardados. Toque el botón Contactos "
                "para agregar a su familia con su número de teléfono."
            )
        else:
            partes = [
                f"{c.get('nombre')} ({c.get('parentesco') or 'contacto'})"
                for c in lista[:6]
            ]
            response = "Estos son sus contactos: " + ", ".join(partes) + "."
        return _chat_response(
            state, response, message, extra={"contactos": _contactos_publicos(state)}
        )

    if intencion in ("llamar_contacto", "avisar_bien", "avisar_ayuda"):
        lista = state.get("contactos") or []
        if not lista:
            response = (
                "Todavía no tengo contactos guardados. Toque el botón Contactos "
                "para agregar a su familia y luego podré llamarlos o avisarles."
            )
            return _chat_response(state, response, message)

        if intencion == "avisar_ayuda" and contactos_lib.es_plural(message):
            elegidos = [c for c in lista if c.get("emergencia")] or lista[:3]
            resultados = [
                _notificar_contacto(state, c, "ayuda") for c in elegidos[:3]
            ]
            enviados = sum(1 for r in resultados if r["enviado"])
            if enviados:
                response = (
                    f"Listo, avisé a {enviados} contacto"
                    f"{'s' if enviados != 1 else ''} que necesita ayuda."
                )
            else:
                response = (
                    "No pude enviar los avisos automáticamente. "
                    "Use los botones de WhatsApp o SMS para pedir ayuda."
                )
            manual = {}
            for r in resultados:
                manual.update(r.get("manual") or {})
            return _chat_response(
                state,
                response,
                message,
                extra={"avisos": resultados, "manual": manual},
            )

        contacto = contactos_lib.resolver(message, lista)
        if not contacto:
            state["pending"] = f"contacto_{intencion}"
            save_call_state(state)
            if intencion == "llamar_contacto":
                pregunta = "¿A quién quiere llamar? Diga el nombre o el parentesco."
            else:
                pregunta = "¿A quién le aviso? Diga el nombre o el parentesco."
            return _chat_response(state, pregunta, message)
        return _accion_contacto(state, contacto, intencion, message)

    if intencion == "mediciones":
        if not state.get("caller_name"):
            return _chat_response(
                state, "Primero dígame su nombre, por favor: me llamo...", message
            )
        mediciones = obtener_mediciones_usuario(
            _user_id(state), state["caller_name"], limite=3
        )
        if not mediciones:
            response = (
                "No tengo mediciones guardadas todavía. Puede decirme, por ejemplo: "
                "mi presión está en 120 sobre 80."
            )
        else:
            partes = []
            for m in mediciones:
                fecha = _fecha_bonita(m.get("medido_en", ""))
                partes.append(
                    f"{m.get('tipo', 'medición')} {m.get('valor', '')} "
                    f"{m.get('unidad', '')} el {fecha}"
                )
            response = "Sus últimas mediciones son: " + "; ".join(partes) + "."
        return _chat_response(state, response, message)

    if intencion == "recordatorios":
        if not state.get("caller_name"):
            return _chat_response(
                state, "Primero dígame su nombre, por favor: me llamo...", message
            )
        recordatorios = obtener_recordatorios_usuario(
            _user_id(state), state["caller_name"]
        )
        if not recordatorios:
            response = (
                "No tengo recordatorios guardados. Puede decirme, por ejemplo: "
                "recuérdame la cita del médico el 20 de diciembre a las 3 de la tarde."
            )
        else:
            partes = []
            for r in recordatorios[:3]:
                cuando = _fecha_bonita(r.get("fecha", ""))
                if r.get("hora"):
                    cuando += f" a las {r['hora']}"
                partes.append(f"{r.get('titulo', 'recordatorio')} el {cuando}")
            response = "Sus recordatorios son: " + "; ".join(partes) + "."
        return _chat_response(state, response, message)

    if intencion == "briefing":
        resumen = services.obtener_resumen_dia(ciudad, state.get("caller_name", ""))
        if resumen:
            return _chat_response(state, resumen, message)
        return _chat_response(
            state,
            _delegar_al_llm(
                message,
                state,
                contexto_adicional=(
                    "No fue posible consultar clima o noticias en este momento. "
                    "Ofrece un saludo cálido y sugiere intentar de nuevo en un rato."
                ),
            ),
            message,
        )

    if intencion in ("trafico", "paro"):
        tema = (
            "tráfico, trancones y vías cerradas"
            if intencion == "trafico"
            else "paro, huelga, manifestación o bloqueo"
        )
        consulta = f"{tema} {ciudad}".strip()
        reportes = services.obtener_noticias_tema(consulta, 3)
        if reportes:
            lugar = ciudad or "Colombia"
            response = (
                f"Estos son reportes recientes de {tema} en {lugar}: "
                + "; ".join(reportes)
                + ". Son titulares de noticias, no un reporte oficial en vivo. "
                "Antes de salir, confirme con las autoridades o con un familiar."
            )
            return _chat_response(state, response, message)
        return _chat_response(
            state,
            _delegar_al_llm(
                message,
                state,
                contexto_adicional=(
                    f"No hay reportes recientes disponibles sobre {tema} en {ciudad or 'la zona'}. "
                    "Explica que no tienes datos en vivo y recomienda confirmar con la "
                    "secretaría de movilidad, la emisora local o la línea 123."
                ),
            ),
            message,
        )

    if intencion == "clima":
        if not ciudad:
            state["pending"] = "ciudad_clima"
            save_call_state(state)
            response = (
                "Con gusto. ¿En qué ciudad o municipio se encuentra para consultarle el clima?"
            )
            return _chat_response(state, response, message)
        clima = services.obtener_clima(ciudad)
        if clima:
            return _chat_response(state, clima, message)
        return _chat_response(
            state,
            _delegar_al_llm(
                message,
                state,
                contexto_adicional=(
                    "No fue posible consultar el clima en este momento. Responde con "
                    "amabilidad y sugiere asomarse a la ventana o escuchar el noticiero."
                ),
            ),
            message,
        )

    if intencion in ("dolar", "euro"):
        data = services.obtener_indicadores_economicos()
        if data:
            if intencion == "dolar":
                valor = round(data["usd_cop"])
                response = (
                    f"El dólar hoy está en {valor:,.0f} pesos colombianos. "
                    "Es la tasa de referencia del mercado."
                ).replace(",", ".")
            else:
                eur = data.get("eur_cop")
                if eur:
                    valor = round(eur)
                    response = (
                        f"El euro hoy está en {valor:,.0f} pesos colombianos."
                    ).replace(",", ".")
                else:
                    response = "En este momento no pude consultar el precio del euro."
            return _chat_response(state, response, message)
        return _chat_response(state, _delegar_al_llm(message, state), message)

    if intencion == "cafe":
        data = services.obtener_precio_cafe()
        if data:
            response = (
                "El precio interno de referencia del café en Colombia está en "
                f"{data['precio']} pesos por kilo. Lo publica la Federación Nacional "
                "de Cafeteros."
            )
            if data.get("fecha"):
                response += f" Dato del {data['fecha']}."
            return _chat_response(state, response, message)
        return _chat_response(state, _delegar_al_llm(message, state), message)

    if intencion == "noticias":
        titulares = services.obtener_noticias_colombia(max_items=3)
        if titulares:
            response = "Estas son las noticias más importantes de hoy en Colombia. "
            response += ". ".join(
                f"{'Primero' if i == 0 else 'También' if i == 1 else 'Y por último'}, {t}"
                for i, t in enumerate(titulares)
            )
            response += "."
            return _chat_response(state, response, message)
        return _chat_response(state, _delegar_al_llm(message, state), message)

    # ── Recetas tradicionales colombianas ────────────────────────────
    if intencion == "recetas_tradicionales":
        return _chat_response(
            state,
            _delegar_al_llm(
                message,
                state,
                contexto_adicional=_TOPIC_HINTS["recetas_tradicionales"],
            ),
            message,
        )

    # ── Cortes de servicios (energía, agua, gas) ─────────────────────
    if intencion == "cortes_servicios":
        reportes = services.obtener_cortes_servicios(ciudad)
        if reportes:
            lugar = ciudad or "Colombia"
            response = (
                f"Estos son reportes recientes sobre cortes de servicios en {lugar}: "
                + "; ".join(reportes)
                + ". Le recomiendo cargar el celular, tener velas y linterna a la mano, "
                "y almacenar agua potable. Si el corte es prolongado, desconecte "
                "electrodomésticos para protegerlos."
            )
            return _chat_response(state, response, message)
        return _chat_response(
            state,
            _delegar_al_llm(
                message,
                state,
                contexto_adicional=_TOPIC_HINTS["cortes_servicios"],
            ),
            message,
        )

    # ── Precios de alimentos y gasolina ──────────────────────────────
    if intencion == "precios_alimentos":
        # Detectar si pregunta por gasolina
        if any(p in message.lower() for p in ["gasolina", "combustible", "acpm", "diésel", "diesel"]):
            data = services.obtener_precio_gasolina()
            if data:
                response = (
                    f"El precio de la gasolina en {data.get('ciudad', 'Colombia')} "
                    f"está en {data.get('precio', '')} pesos por galón."
                )
                if data.get("fecha"):
                    response += f" Dato del {data['fecha']}."
                response += " Le recomiendo comparar precios en su estación más cercana."
                return _chat_response(state, response, message)
        else:
            # Buscar alimento específico
            alimento = None
            for nombre in ["arroz", "leche", "huevo", "carne", "pan", "papa", "tomate",
                           "cebolla", "aceite", "azúcar", "azucar", "café", "cafe",
                           "arepa", "plátano", "platano", "pollo", "yuca", "frijol",
                           "lenteja"]:
                if nombre in message.lower():
                    alimento = nombre
                    break
            if alimento:
                data = services.obtener_precio_alimento(alimento)
                if data:
                    response = (
                        f"El precio de referencia del {data.get('producto', alimento)} "
                        f"está en {data.get('precio', '')} pesos. "
                        f"{data.get('nota', '')}"
                    )
                    return _chat_response(state, response, message)
            # Precios generales de la canasta
            data = services.obtener_precios_alimentos()
            if data and data.get("precios"):
                precios = data["precios"]
                response = (
                    "Estos son precios de referencia del mercado colombiano: "
                    f"arroz {precios.get('arroz', '')} pesos, "
                    f"leche {precios.get('leche', '')} pesos, "
                    f"huevo {precios.get('huevo', '')} pesos, "
                    f"carne {precios.get('carne', '')} pesos por kilo, "
                    f"papa {precios.get('papa', '')} pesos, "
                    f"tomate {precios.get('tomate', '')} pesos. "
                    "Le recomiendo comparar en su supermercado de confianza."
                )
                return _chat_response(state, response, message)
        return _chat_response(
            state,
            _delegar_al_llm(
                message,
                state,
                contexto_adicional=_TOPIC_HINTS["precios_alimentos"],
            ),
            message,
        )

    # ── Alertas tempranas (anticipación) ─────────────────────────────
    if intencion == "alertas_tempranas":
        resumen = services.obtener_resumen_prevencion(ciudad)
        if resumen:
            return _chat_response(state, resumen, message)
        return _chat_response(
            state,
            _delegar_al_llm(
                message,
                state,
                contexto_adicional=_TOPIC_HINTS["alertas_tempranas"],
            ),
            message,
        )

    # ── Tomar foto por comando de voz ────────────────────────────────
    if intencion == "tomar_foto":
        # Detectar temporizador (5 o 10 segundos)
        temporizador = 5
        if "10" in message or "diez" in message:
            temporizador = 10
        response = (
            f"Claro, voy a tomar una foto en {temporizador} segundos. "
            "¡Sonrían para la cámara!"
        )
        return _chat_response(
            state,
            response,
            message,
            extra={"take_photo": True, "timer": temporizador},
        )

    # ── Grabar video por comando de voz ──────────────────────────────
    if intencion == "grabar_video":
        # Detectar duración (5 o 10 segundos)
        duracion = 5
        if "10" in message or "diez" in message:
            duracion = 10
        response = (
            f"Claro, voy a grabar un video de {duracion} segundos. "
            "¡Preparen la cámara!"
        )
        return _chat_response(
            state,
            response,
            message,
            extra={"record_video": True, "duration": duracion},
        )

    # ── Reconocimiento facial por comando de voz ─────────────────────
    if intencion == "reconocer_persona":
        if not FACE_REC_AVAILABLE:
            return _chat_response(
                state,
                "El reconocimiento facial no está disponible en este momento. "
                "Asegúrese de que la cámara esté conectada.",
                message,
            )
        response = (
            "Claro, voy a mirar con mi cámara para reconocer quién está conmigo. "
            "Por favor, miren hacia la cámara."
        )
        return _chat_response(
            state,
            response,
            message,
            extra={"recognize_face": True},
        )

    # Temas que se responden con el LLM (con o sin RAG).
    rag_snippets = _buscar_rag(message)
    hint = _TOPIC_HINTS.get(intencion or "", "")
    response = _delegar_al_llm(
        message, state, contexto_adicional=hint, rag_snippets=rag_snippets
    )
    return _chat_response(state, response, message)


# ── Resumen del día (clima + noticias + movilidad) ──────────────────
@app.route("/api/briefing", methods=["GET"])
@rate_limit(10, 60)
def briefing():
    state = get_call_state()
    texto = services.obtener_resumen_dia(
        state.get("caller_ciudad", ""), state.get("caller_name", "")
    )
    if not texto:
        return (
            jsonify(
                {
                    "ok": False,
                    "error": "No pude consultar clima o noticias en este momento.",
                }
            ),
            503,
        )
    return jsonify({"ok": True, "texto": texto})


# ── Perfil del usuario ──────────────────────────────────────────────
@app.route("/api/profile", methods=["GET", "POST"])
def profile():
    state = get_call_state()
    if request.method == "GET":
        return jsonify(
            {
                "nombre": state.get("caller_name", ""),
                "ciudad": state.get("caller_ciudad", ""),
                "contacto": _contacto_emergencia(state),
            }
        )

    data = request.get_json(silent=True) or {}
    nombre = (data.get("nombre") or "").strip()[:80]
    ciudad = (data.get("ciudad") or "").strip()[:80]
    contacto_nombre = (data.get("contacto_nombre") or "").strip()[:80]
    contacto_telefono = emergency.normalize_phone(data.get("contacto_telefono") or "")
    if (data.get("contacto_telefono") or "").strip() and not contacto_telefono:
        return jsonify({"error": "Teléfono de emergencia inválido."}), 400
    if nombre:
        state["caller_name"] = nombre
    if ciudad:
        state["caller_ciudad"] = ciudad
    if contacto_nombre:
        state["contacto_nombre"] = contacto_nombre
    if contacto_telefono:
        state["contacto_telefono"] = contacto_telefono
    save_call_state(state)
    if nombre:
        guardar_usuario(
            {
                "usuario_id": _user_id(state),
                "nombre": nombre,
                "ciudad": ciudad,
                "contacto_emergencia_nombre": state.get("contacto_nombre", ""),
                "contacto_emergencia_telefono": state.get("contacto_telefono", ""),
                "paso_actual": "conversacion_libre",
            }
        )
    return jsonify(
        {
            "ok": True,
            "nombre": state.get("caller_name", ""),
            "ciudad": state.get("caller_ciudad", ""),
            "contacto": _contacto_emergencia(state),
        }
    )


# ── Mediciones y recordatorios ──────────────────────────────────────
@app.route("/api/measurements", methods=["GET", "POST"])
@rate_limit(30, 60)
def measurements():
    state = get_call_state()
    nombre = state.get("caller_name", "")
    uid = _user_id(state)
    if not nombre:
        return jsonify({"error": "Primero indique su nombre en el perfil."}), 400

    if request.method == "GET":
        return jsonify({"mediciones": obtener_mediciones_usuario(uid, nombre)})

    data = request.get_json(silent=True) or {}
    tipo = (data.get("tipo") or "").strip().lower()
    valor = (data.get("valor") or "").strip()
    if not tipo or not valor:
        return jsonify({"error": "Se requieren 'tipo' y 'valor'."}), 400
    ok, resultado = guardar_medicion(
        {
            "usuario_id": uid,
            "usuario_nombre": nombre,
            "tipo": tipo,
            "valor": valor,
            "unidad": (data.get("unidad") or "").strip(),
            "notas": (data.get("notas") or "").strip(),
        }
    )
    if not ok:
        return jsonify({"error": "No se pudo guardar la medición."}), 500
    return jsonify({"ok": True, "id": resultado})


@app.route("/api/reminders", methods=["GET", "POST"])
@rate_limit(30, 60)
def reminders():
    state = get_call_state()
    nombre = state.get("caller_name", "")
    uid = _user_id(state)
    if not nombre:
        return jsonify({"error": "Primero indique su nombre en el perfil."}), 400

    if request.method == "GET":
        return jsonify({"recordatorios": obtener_recordatorios_usuario(uid, nombre)})

    data = request.get_json(silent=True) or {}
    titulo = (data.get("titulo") or "").strip()
    fecha = (data.get("fecha") or "").strip()
    if not titulo or not fecha:
        return jsonify({"error": "Se requieren 'titulo' y 'fecha'."}), 400
    ok, resultado = guardar_recordatorio(
        {
            "usuario_id": uid,
            "usuario_nombre": nombre,
            "titulo": titulo,
            "fecha": fecha,
            "hora": (data.get("hora") or "").strip(),
            "descripcion": (data.get("descripcion") or "").strip(),
            "tipo": (data.get("tipo") or "otro").strip(),
        }
    )
    if not ok:
        return jsonify({"error": "No se pudo guardar el recordatorio."}), 500
    return jsonify({"ok": True, "id": resultado})


# ── Registro de sesión de voz ───────────────────────────────────────
@app.route("/api/log-call", methods=["POST"])
@rate_limit(30, 60)
def log_call():
    try:
        data = request.get_json(silent=True) or {}
        state = get_call_state()
        guardar_llamada(
            {
                "usuario_id": _user_id(state),
                "nombre": data.get("nombre") or state.get("caller_name", ""),
                "ciudad": data.get("ciudad") or state.get("caller_ciudad", ""),
                "duracion_segundos": data.get("duracion_segundos", 0),
                "paso_final": data.get("paso_final", ""),
                "estado": data.get("estado", "completada"),
            }
        )
        return jsonify({"ok": True})
    except Exception as exc:
        logger.error("Error logging call: %s", exc)
        return jsonify({"ok": False, "error": "No se pudo registrar la sesión."}), 500


def _notificar_contacto(state, contacto, tipo="bien"):
    persona = state.get("caller_name") or "El adulto mayor"
    nombre = contacto.get("nombre", "")
    if tipo == "ayuda":
        texto = (
            f"Hola {nombre}, {persona} le pide ayuda. "
            "Por favor comuníquese lo antes posible. — IAM"
        )
    else:
        texto = f"Hola {nombre}, {persona} le avisa que está bien. — IAM"
    enviado, detalle = emergency.send_text(contacto.get("telefono", ""), texto)
    estado = "enviado" if enviado else (
        "sin_twilio" if not emergency.alerts_configured() else "fallido"
    )
    guardar_alerta(
        {
            "usuario_id": _user_id(state),
            "usuario_nombre": persona,
            "contacto_nombre": nombre,
            "contacto_telefono": contacto.get("telefono", ""),
            "motivo": f"aviso_{tipo}",
            "estado": estado,
            "twilio_sid": detalle if enviado else "",
        }
    )
    return {
        "ok": enviado,
        "enviado": enviado,
        "estado": estado,
        "detalle": detalle,
        "contacto": contacto,
        "manual": {} if enviado else emergency.manual_links(
            contacto.get("telefono", ""), texto
        ),
    }


def _accion_contacto(state, contacto, accion, message):
    nombre = contacto.get("nombre", "")
    if accion == "llamar_contacto":
        telefono = contacto.get("telefono", "")
        response = (
            f"Voy a abrir el marcador de su teléfono para llamar a {nombre} al "
            f"{telefono}. Si no se abre, toque el número o pídale a alguien que le ayude."
        )
        return _chat_response(
            state,
            response,
            message,
            extra={"dial": {"nombre": nombre, "telefono": telefono}},
        )

    tipo = "ayuda" if accion == "avisar_ayuda" else "bien"
    resultado = _notificar_contacto(state, contacto, tipo)
    if resultado["enviado"]:
        verbo = "que necesita ayuda" if tipo == "ayuda" else "que está bien"
        response = f"Listo, le avisé a {nombre} {verbo}."
    else:
        response = (
            f"No pude enviar el mensaje a {nombre} automáticamente. "
            "Puede usar los botones de WhatsApp o SMS para avisarle."
        )
    return _chat_response(
        state,
        response,
        message,
        extra={
            "contacto": contacto,
            "aviso": resultado,
            "manual": resultado.get("manual", {}),
        },
    )


# ── Contactos de confianza ──────────────────────────────────────────
def _contactos_publicos(state):
    return [
        {
            "id": c.get("id", ""),
            "nombre": c.get("nombre", ""),
            "parentesco": c.get("parentesco", ""),
            "telefono": c.get("telefono", ""),
            "emergencia": bool(c.get("emergencia")),
        }
        for c in state.get("contactos", [])
    ]


@app.route("/api/contacts", methods=["GET", "POST", "DELETE"])
def contacts_api():
    state = get_call_state()
    if request.method == "GET":
        if not state.get("contactos") and state.get("caller_name"):
            remotos = obtener_contactos(_user_id(state))
            state["contactos"] = [
                {
                    "id": r.get("contacto_id") or uuid.uuid4().hex[:10],
                    "nombre": r.get("nombre", ""),
                    "parentesco": r.get("parentesco", ""),
                    "telefono": r.get("telefono", ""),
                    "emergencia": bool(r.get("emergencia")),
                }
                for r in remotos
            ]
            save_call_state(state)
        return jsonify({"contactos": _contactos_publicos(state)})

    data = request.get_json(silent=True) or {}
    lista = list(state.get("contactos") or [])

    if request.method == "DELETE":
        cid = (data.get("id") or request.args.get("id") or "").strip()
        if not cid:
            return jsonify({"error": "Falta el id del contacto."}), 400
        lista = [c for c in lista if c.get("id") != cid]
        state["contactos"] = lista
        save_call_state(state)
        eliminar_contacto(_user_id(state), cid)
        return jsonify({"ok": True, "contactos": _contactos_publicos(state)})

    nombre = (data.get("nombre") or "").strip()[:60]
    parentesco = (data.get("parentesco") or "").strip().lower()[:40]
    telefono = emergency.normalize_phone(data.get("telefono") or "")
    if not nombre or not telefono:
        return jsonify({"error": "Se requieren nombre y teléfono válido."}), 400
    if len(lista) >= 8 and not data.get("id"):
        return jsonify({"error": "Puede guardar hasta 8 contactos."}), 400

    cid = (data.get("id") or "").strip() or uuid.uuid4().hex[:10]
    emergencia = bool(data.get("emergencia"))
    if emergencia:
        for c in lista:
            c["emergencia"] = False
    nuevo = {
        "id": cid,
        "nombre": nombre,
        "parentesco": parentesco,
        "telefono": telefono,
        "emergencia": emergencia,
    }
    lista = [c for c in lista if c.get("id") != cid]
    lista.append(nuevo)
    estado = state
    estado["contactos"] = lista
    if emergencia:
        estado["contacto_nombre"] = nombre
        estado["contacto_telefono"] = telefono
    save_call_state(estado)
    guardar_contacto(
        {
            "usuario_id": _user_id(estado),
            "contacto_id": cid,
            "nombre": nombre,
            "parentesco": parentesco,
            "telefono": telefono,
            "emergencia": emergencia,
        }
    )
    if estado.get("caller_name"):
        guardar_usuario(
            {
                "usuario_id": _user_id(estado),
                "nombre": estado.get("caller_name", ""),
                "ciudad": estado.get("caller_ciudad", ""),
                "contacto_emergencia_nombre": estado.get("contacto_nombre", ""),
                "contacto_emergencia_telefono": estado.get("contacto_telefono", ""),
            }
        )
    return jsonify({"ok": True, "contacto": nuevo, "contactos": _contactos_publicos(estado)})


@app.route("/api/notify", methods=["POST"])
@rate_limit(10, 60)
def notify_contact():
    data = request.get_json(silent=True) or {}
    state = get_call_state()
    lista = state.get("contactos") or []
    cid = (data.get("contacto_id") or "").strip()
    contacto = next((c for c in lista if c.get("id") == cid), None)
    if not contacto:
        return jsonify({"error": "Contacto no encontrado."}), 404
    tipo = "ayuda" if data.get("tipo") == "ayuda" else "bien"
    resultado = _notificar_contacto(state, contacto, tipo)
    return jsonify(resultado), (200 if resultado["enviado"] else 502)


# ── Visión (leer etiquetas, documentos y describir) ─────────────────
@app.route("/api/vision", methods=["POST"])
@rate_limit(10, 60)
def vision_api():
    if not vision.disponible():
        return (
            jsonify(
                {
                    "ok": False,
                    "error": "La visión no está configurada. Defina GEMINI_API_KEY.",
                }
            ),
            503,
        )
    archivo = request.files.get("image") or request.files.get("file")
    if not archivo or not archivo.filename:
        return jsonify({"ok": False, "error": "No se recibió ninguna imagen."}), 400

    datos = archivo.read()
    if len(datos) > 6 * 1024 * 1024:
        return jsonify({"ok": False, "error": "La imagen supera los 6 MB."}), 413
    mime = (archivo.mimetype or "").lower()
    if not mime or mime == "application/octet-stream":
        nombre = (archivo.filename or "").lower()
        if nombre.endswith(".png"):
            mime = "image/png"
        elif nombre.endswith(".webp"):
            mime = "image/webp"
        elif nombre.endswith((".heic", ".heif")):
            mime = "image/heic"
        else:
            mime = "image/jpeg"

    modo = (request.form.get("modo") or "auto").strip().lower()
    pregunta = (request.form.get("pregunta") or "").strip()[:300]
    texto, error = vision.analizar(datos, mime, modo, pregunta)
    if error:
        return jsonify({"ok": False, "error": error}), 502
    return jsonify({"ok": True, "texto": texto, "modo": modo})


# ── Reconocimiento Facial ───────────────────────────────────────────
@app.route("/api/faces/register", methods=["POST"])
@rate_limit(10, 60)
def face_register():
    """Registra un rostro con nombre y parentesco."""
    if not FACE_REC_AVAILABLE:
        return jsonify({"ok": False, "error": "Reconocimiento facial no disponible."}), 503

    archivo = request.files.get("image") or request.files.get("file")
    if not archivo or not archivo.filename:
        return jsonify({"ok": False, "error": "No se recibió ninguna imagen."}), 400

    nombre = (request.form.get("nombre") or "").strip()[:60]
    parentesco = (request.form.get("parentesco") or "").strip()[:40]
    telefono = (request.form.get("telefono") or "").strip()[:20]

    if not nombre:
        return jsonify({"ok": False, "error": "El nombre es obligatorio."}), 400

    datos = archivo.read()
    if len(datos) > 6 * 1024 * 1024:
        return jsonify({"ok": False, "error": "La imagen supera los 6 MB."}), 413

    ok, resultado = face_rec.registrar_rostro(datos, nombre, parentesco, telefono)
    if not ok:
        return jsonify({"ok": False, "error": resultado}), 400

    return jsonify({"ok": True, "id": resultado, "nombre": nombre})


@app.route("/api/faces/recognize", methods=["POST"])
@rate_limit(10, 60)
def face_recognize():
    """Reconoce a una persona en una imagen."""
    if not FACE_REC_AVAILABLE:
        return jsonify({"ok": False, "error": "Reconocimiento facial no disponible."}), 503

    archivo = request.files.get("image") or request.files.get("file")
    if not archivo or not archivo.filename:
        return jsonify({"ok": False, "error": "No se recibió ninguna imagen."}), 400

    datos = archivo.read()
    if len(datos) > 6 * 1024 * 1024:
        return jsonify({"ok": False, "error": "La imagen supera los 6 MB."}), 413

    reconocido, persona = face_rec.reconocer_rostro(datos)
    if reconocido and persona:
        return jsonify({"ok": True, "reconocido": True, "persona": persona})

    return jsonify({"ok": True, "reconocido": False, "persona": None})


@app.route("/api/faces", methods=["GET"])
def face_list():
    """Lista todas las personas registradas."""
    if not FACE_REC_AVAILABLE:
        return jsonify({"personas": [], "disponible": False})
    return jsonify({"personas": face_rec.listar_personas(), "disponible": True})


@app.route("/api/faces/delete", methods=["POST"])
def face_delete():
    """Elimina un registro facial."""
    if not FACE_REC_AVAILABLE:
        return jsonify({"ok": False, "error": "Reconocimiento facial no disponible."}), 503

    data = request.get_json(silent=True) or {}
    persona_id = (data.get("id") or "").strip()
    if not persona_id:
        return jsonify({"ok": False, "error": "Falta el id de la persona."}), 400

    ok, msg = face_rec.eliminar_persona(persona_id)
    if not ok:
        return jsonify({"ok": False, "error": msg}), 400
    return jsonify({"ok": True, "message": msg})


# ── Detección de Caídas ─────────────────────────────────────────────
@app.route("/api/fall/detect", methods=["POST"])
@rate_limit(30, 60)
def fall_detect():
    """Detecta una caída en un frame de video."""
    if not FALL_DET_AVAILABLE:
        return jsonify({"ok": False, "error": "Detección de caídas no disponible."}), 503

    archivo = request.files.get("frame") or request.files.get("image")
    if not archivo or not archivo.filename:
        return jsonify({"ok": False, "error": "No se recibió ningún frame."}), 400

    datos = archivo.read()
    if len(datos) > 6 * 1024 * 1024:
        return jsonify({"ok": False, "error": "El frame supera los 6 MB."}), 413

    caida, info = fall_det.detectar_caida(datos)
    if caida:
        # Enviar alerta a todos los contactos
        state = get_call_state()
        contactos_autorizados = state.get("contactos") or []
        persona = state.get("caller_name") or "El adulto mayor"
        motivo = "Posible caída detectada por IAM"

        resultados = send_alert_to_contacts(
            contactos_autorizados,
            persona,
            motivo,
            state.get("caller_ciudad", ""),
            None,
            [],
        )
        return jsonify({
            "ok": True,
            "caida": True,
            "info": info,
            "alertas_enviadas": sum(1 for r in resultados if r["enviado"]),
        })

    return jsonify({"ok": True, "caida": False, "info": info})


@app.route("/api/fall/cancel", methods=["POST"])
def fall_cancel():
    """Cancela la alerta de caída (cuando el usuario dice 'Estoy bien')."""
    if not FALL_DET_AVAILABLE:
        return jsonify({"ok": False, "error": "Detección de caídas no disponible."}), 503

    fall_det.cancelar_alerta()
    return jsonify({"ok": True, "message": "Alerta de caída cancelada."})


@app.route("/api/fall/status", methods=["GET"])
def fall_status():
    """Estado del detector de caídas."""
    return jsonify({
        "disponible": FALL_DET_AVAILABLE,
        "monitoreo": FALL_DET_AVAILABLE,
    })


# ── Emergencias (Twilio SMS/WhatsApp) ────────────────────────────────
@app.route("/api/emergency/contact", methods=["GET", "POST"])
def emergency_contact():
    state = get_call_state()
    if request.method == "GET":
        return jsonify(
            {
                "contacto": _contacto_emergencia(state),
                "twilio": emergency.alerts_configured(),
                "alertas_activas": config.EMERGENCY_ALERTS_ENABLED,
            }
        )

    data = request.get_json(silent=True) or {}
    nombre = (data.get("nombre") or "").strip()[:80]
    telefono = emergency.normalize_phone(data.get("telefono") or "")
    if (data.get("telefono") or "").strip() and not telefono:
        return jsonify({"error": "Teléfono inválido. Use formato internacional."}), 400
    if nombre:
        state["contacto_nombre"] = nombre
    if telefono:
        state["contacto_telefono"] = telefono
    save_call_state(state)
    if state.get("caller_name"):
        guardar_usuario(
            {
                "usuario_id": _user_id(state),
                "nombre": state.get("caller_name", ""),
                "ciudad": state.get("caller_ciudad", ""),
                "contacto_emergencia_nombre": state.get("contacto_nombre", ""),
                "contacto_emergencia_telefono": state.get("contacto_telefono", ""),
            }
        )
    return jsonify({"ok": True, "contacto": _contacto_emergencia(state)})


@app.route("/api/emergency", methods=["POST"])
@rate_limit(config.EMERGENCY_RATE_LIMIT, config.EMERGENCY_RATE_WINDOW)
def emergency_alert():
    if not config.EMERGENCY_ALERTS_ENABLED:
        return jsonify({"error": "Las alertas de emergencia están desactivadas."}), 503

    state = get_call_state()
    contacto_nombre = (request.form.get("contacto_nombre") or "").strip()[:80]
    contacto_telefono = emergency.normalize_phone(
        request.form.get("contacto_telefono") or ""
    )
    if contacto_nombre:
        state["contacto_nombre"] = contacto_nombre
    if contacto_telefono:
        state["contacto_telefono"] = contacto_telefono
    save_call_state(state)

    contacto = _contacto_emergencia(state)
    if not contacto.get("telefono"):
        return (
            jsonify(
                {
                    "ok": False,
                    "error": "Configure un contacto de emergencia con nombre y teléfono.",
                    "contacto": contacto,
                }
            ),
            400,
        )

    motivo = (request.form.get("motivo") or "").strip()[:300]
    if not motivo:
        motivo = "El adulto mayor pidió ayuda desde IAM."

    location = None
    try:
        lat = float(request.form.get("lat"))
        lng = float(request.form.get("lng"))
        if -90 <= lat <= 90 and -180 <= lng <= 180:
            location = {"lat": lat, "lng": lng}
    except (TypeError, ValueError):
        location = None

    stored = []
    for archivo in request.files.getlist("media")[:3]:
        if not archivo or not archivo.filename:
            continue
        try:
            stored.append(emergency.save_media(archivo))
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400

    media_urls = [url for url in (emergency.media_url(n) for n in stored) if url]
    persona = state.get("caller_name") or "El adulto mayor"

    # Enviar a TODOS los contactos autorizados (no solo al de emergencia).
    contactos_autorizados = state.get("contactos") or []
    # Si no hay contactos guardados, usar el contacto de emergencia configurado.
    if not contactos_autorizados and contacto.get("telefono"):
        contactos_autorizados = [contacto]

    resultados = send_alert_to_contacts(
        contactos_autorizados,
        persona,
        motivo,
        state.get("caller_ciudad", ""),
        location,
        media_urls,
    )

    enviados = sum(1 for r in resultados if r["enviado"])
    total = len(resultados)
    enviado = enviados > 0

    # Guardar alerta para cada contacto
    for r in resultados:
        guardar_alerta(
            {
                "usuario_id": _user_id(state),
                "usuario_nombre": persona,
                "contacto_nombre": r.get("contacto", {}).get("nombre", ""),
                "contacto_telefono": r.get("contacto", {}).get("telefono", ""),
                "motivo": motivo,
                "estado": "enviado" if r["enviado"] else (
                    "sin_twilio" if not emergency.alerts_configured() else "fallido"
                ),
                "twilio_sid": r.get("detalle", "") if r["enviado"] else "",
                "medios": len(stored),
            }
        )

    if total == 0:
        mensaje = "No hay contactos configurados para enviar la alerta."
    elif enviados == total:
        mensaje = f"Aviso enviado a {enviados} contacto{'s' if enviados != 1 else ''}."
    elif enviados > 0:
        mensaje = f"Aviso enviado a {enviados} de {total} contactos."
    else:
        mensaje = "No se pudo enviar con Twilio. Puede avisar manualmente con estos enlaces."

    manual = {}
    for r in resultados:
        manual.update(r.get("manual") or {})

    return (
        jsonify(
            {
                "ok": enviado,
                "enviado": enviado,
                "enviados": enviados,
                "total_contactos": total,
                "resultados": resultados,
                "mensaje": mensaje,
                "contacto": contacto,
                "medios_guardados": len(stored),
                "medios_enviados": len(media_urls),
                "manual": manual,
            }
        ),
        200 if enviado or not contactos_autorizados else 502,
    )


@app.route("/media/emergency/<token>")
def emergency_media(token):
    stored = emergency.resolve_media_token(token)
    if not stored:
        return jsonify({"error": "Archivo no disponible o expirado."}), 404
    resp = send_from_directory(config.EMERGENCY_MEDIA_DIR, stored)
    resp.headers["X-Robots-Tag"] = "noindex, nofollow"
    resp.headers["Cache-Control"] = "private, max-age=3600"
    return resp


# ── Base de conocimiento (protegida) ────────────────────────────────
@app.route("/api/knowledge/upload", methods=["POST"])
@require_admin
def upload_knowledge():
    if not RAG_AVAILABLE:
        return jsonify({"error": "Módulo RAG no disponible."}), 503
    if "file" not in request.files:
        return jsonify({"error": "No se envió ningún archivo."}), 400

    file = request.files["file"]
    filename = secure_filename(file.filename or "")
    if not filename.lower().endswith(".pdf"):
        return jsonify({"error": "Solo se permiten archivos PDF."}), 400

    file.seek(0, os.SEEK_END)
    file_size = file.tell()
    file.seek(0)
    if file_size > 5 * 1024 * 1024:
        return jsonify({"error": "El archivo excede el límite de 5 MB."}), 413

    tmp_dir = tempfile.mkdtemp()
    tmp_path = os.path.join(tmp_dir, filename)
    try:
        file.save(tmp_path)
        num_chunks, msg = add_pdf(tmp_path)
        if num_chunks == 0:
            return jsonify({"error": msg}), 400
        return jsonify({"message": msg, "chunks": num_chunks})
    except Exception as exc:
        logger.error("Error uploading PDF: %s", exc, exc_info=True)
        return jsonify({"error": "Error al procesar el PDF."}), 500
    finally:
        try:
            os.remove(tmp_path)
            os.rmdir(tmp_dir)
        except OSError:
            pass


@app.route("/api/knowledge/documents", methods=["GET"])
@require_admin
def list_knowledge():
    if not RAG_AVAILABLE:
        return jsonify({"documents": [], "rag_available": False})
    return jsonify({"documents": list_documents(), "rag_available": True})


@app.route("/api/knowledge/delete", methods=["POST"])
@require_admin
def delete_knowledge():
    if not RAG_AVAILABLE:
        return jsonify({"error": "Módulo RAG no disponible."}), 503
    data = request.get_json(silent=True) or {}
    source = (data.get("source") or "").strip()
    if not source:
        return jsonify({"error": "Nombre del documento no proporcionado."}), 400
    success, msg = delete_document(source)
    if success:
        return jsonify({"message": msg})
    return jsonify({"error": msg}), 404


# ── Estado y voces ──────────────────────────────────────────────────
@app.route("/api/health", methods=["GET"])
def health_check():
    providers = provider_status()
    return jsonify(
        {
            "status": "healthy",
            "llm_providers": providers,
            "llm_configured": any(providers.values()),
            "rag_available": RAG_AVAILABLE,
            "tts_voice": config.TTS_VOICE,
        }
    )


@app.route("/api/voices", methods=["GET"])
def list_voices():
    voices = [
        {"id": "es-CO-GonzaloNeural", "name": "Gonzalo", "gender": "Masculino", "region": "Colombia", "recommended": True},
        {"id": "es-CO-SalomeNeural", "name": "Salomé", "gender": "Femenina", "region": "Colombia"},
        {"id": "es-MX-JorgeNeural", "name": "Jorge", "gender": "Masculino", "region": "México"},
        {"id": "es-MX-DaliaNeural", "name": "Dalia", "gender": "Femenina", "region": "México"},
        {"id": "es-PE-AlexNeural", "name": "Alex", "gender": "Masculino", "region": "Perú"},
        {"id": "es-AR-TomasNeural", "name": "Tomás", "gender": "Masculino", "region": "Argentina"},
        {"id": "es-CL-LorenzoNeural", "name": "Lorenzo", "gender": "Masculino", "region": "Chile"},
        {"id": "es-VE-SebastianNeural", "name": "Sebastián", "gender": "Masculino", "region": "Venezuela"},
        {"id": "es-US-PalomaNeural", "name": "Paloma", "gender": "Femenina", "region": "Estados Unidos (español)"},
    ]
    return jsonify({"voices": voices, "current": config.TTS_VOICE})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=config.PORT, debug=config.DEBUG)
