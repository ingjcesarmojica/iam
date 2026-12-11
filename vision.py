"""Visión de IAM: leer etiquetas, documentos y describir el entorno."""

from __future__ import annotations

import logging

import config

logger = logging.getLogger(__name__)

MIMES_PERMITIDOS = {
    "image/jpeg",
    "image/jpg",
    "image/png",
    "image/webp",
    "image/heic",
    "image/heif",
}

_PROMPTS = {
    "auto": (
        "Eres IAM, asistente de voz para un adulto mayor. Describe en español, con "
        "frases cortas, lo que ves en la imagen. Lee en voz alta cualquier texto "
        "importante (etiquetas, cartas, recibos, medicamentos). Si es un medicamento, "
        "lee el nombre y la dosis exactamente como aparecen y recomienda confirmar con "
        "el farmacéutico o el médico. No diagnostiques ni cambies tratamientos. Si hay "
        "una señal de peligro, dilo primero y recomienda llamar al 123."
    ),
    "leer": (
        "Transcribe en español el texto visible de la imagen, en orden y sin inventar. "
        "Si hay letras pequeñas o borrosas, indícalo. No interpretes como diagnóstico."
    ),
    "describir": (
        "Describe en español, con calidez y en pocas frases, lo que aparece en la imagen: "
        "personas, objetos, lugar y cualquier detalle útil para la persona. No inventes."
    ),
    "medicamento": (
        "Lee la etiqueta del medicamento en español: nombre, concentración, dosis, "
        "frecuencia y advertencias visibles. Transcribe sin inventar y recuerda confirmar "
        "con el médico o farmacéutico. No recomiendes cambiar la dosis."
    ),
}


def disponible() -> bool:
    return bool(config.GEMINI_API_KEY)


def analizar(imagen: bytes, mime: str, modo: str = "auto", pregunta: str = ""):
    """Devuelve (texto, error)."""
    if not disponible():
        return None, "Visión no configurada. Defina GEMINI_API_KEY."
    if mime not in MIMES_PERMITIDOS:
        return None, "Formato de imagen no soportado. Use JPG, PNG o WEBP."
    if not imagen:
        return None, "La imagen está vacía."

    try:
        import google.generativeai as genai

        genai.configure(api_key=config.GEMINI_API_KEY)
        modelo = genai.GenerativeModel(config.GEMINI_MODEL)
        prompt = _PROMPTS.get(modo, _PROMPTS["auto"])
        if pregunta:
            prompt += f"\nPregunta de la persona: {pregunta[:300]}"
        respuesta = modelo.generate_content(
            [prompt, {"mime_type": "image/jpeg" if mime == "image/jpg" else mime, "data": imagen}]
        )
        texto = (getattr(respuesta, "text", "") or "").strip()
        if not texto:
            return None, "No pude interpretar la imagen."
        return texto, None
    except Exception as exc:
        logger.error("Error en visión: %s", exc)
        return None, "No pude analizar la imagen en este momento."
