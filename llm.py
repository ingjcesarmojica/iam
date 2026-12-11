"""Capa de LLM de IAM con cadena de proveedores y memoria conversacional.

Proveedores soportados (todos con opción gratuita):
- OpenRouter (modelos `:free`)
- Google Gemini (nivel gratuito)
- Groq (nivel gratuito, muy baja latencia)

Se intentan en el orden definido por `LLM_PROVIDER_CHAIN` y se devuelve la
primera respuesta válida. La función nunca lanza excepciones hacia arriba:
si todo falla, retorna `None` para que la app use su respuesta de respaldo.
"""

from __future__ import annotations

import logging

import requests

import config
from prompts import SYSTEM_PROMPT, build_base_prompt, build_rag_block

logger = logging.getLogger(__name__)

try:  # Gemini es opcional: la app puede correr solo con OpenRouter/Groq.
    import google.generativeai as genai
except ImportError:  # pragma: no cover
    genai = None

_gemini_configured = False
if genai is not None and config.GEMINI_API_KEY:
    try:
        genai.configure(api_key=config.GEMINI_API_KEY)
        _gemini_configured = True
    except Exception as exc:  # pragma: no cover
        logger.error("No se pudo configurar Gemini: %s", exc)


def _build_system_prompt(context: str = "", rag_snippets=None) -> str:
    prompt = SYSTEM_PROMPT
    if context:
        prompt += "\n\nCONTEXTO DE ESTA CONVERSACIÓN:\n" + context
    prompt += build_rag_block(rag_snippets)
    return prompt


def _trim_history(history):
    """Devuelve los últimos N turnos en formato role/content."""
    if not history:
        return []
    max_messages = max(0, config.LLM_HISTORY_TURNS * 2)
    return list(history[-max_messages:]) if max_messages else []


def _openai_compatible(url: str, api_key: str, model: str, messages, extra_headers=None):
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    if extra_headers:
        headers.update(extra_headers)
    payload = {
        "model": model,
        "messages": messages,
        "temperature": config.LLM_TEMPERATURE,
        "max_tokens": config.LLM_MAX_TOKENS,
    }
    resp = requests.post(url, headers=headers, json=payload, timeout=config.LLM_TIMEOUT)
    if resp.status_code != 200:
        logger.error("LLM %s respondió %s: %s", url, resp.status_code, resp.text[:300])
        resp.raise_for_status()
    data = resp.json()
    content = data["choices"][0]["message"]["content"]
    return (content or "").strip() or None


def _openrouter(messages):
    if not config.OPENROUTER_API_KEY:
        return None
    return _openai_compatible(
        "https://openrouter.ai/api/v1/chat/completions",
        config.OPENROUTER_API_KEY,
        config.OPENROUTER_MODEL,
        messages,
        extra_headers={
            "HTTP-Referer": "https://iam.example.com",
            "X-Title": "IAM - Asistente para el Adulto Mayor",
        },
    )


def _groq(messages):
    if not config.GROQ_API_KEY:
        return None
    return _openai_compatible(
        "https://api.groq.com/openai/v1/chat/completions",
        config.GROQ_API_KEY,
        config.GROQ_MODEL,
        messages,
    )


def _gemini(messages):
    if genai is None or not _gemini_configured:
        return None
    parts = []
    for msg in messages:
        role = msg.get("role", "user")
        prefix = "Usuario" if role == "user" else "IAM"
        parts.append(f"{prefix}: {msg.get('content', '')}")
    response = genai.GenerativeModel(config.GEMINI_MODEL).generate_content(
        "\n\n".join(parts)
    )
    text = getattr(response, "text", "") or ""
    return text.strip() or None


_PROVIDERS = {
    "openrouter": _openrouter,
    "gemini": _gemini,
    "groq": _groq,
}


def provider_status() -> dict:
    return {
        "openrouter": bool(config.OPENROUTER_API_KEY),
        "gemini": _gemini_configured,
        "groq": bool(config.GROQ_API_KEY),
    }


def generate_reply(
    user_message: str,
    context: str = "",
    history=None,
    rag_snippets=None,
) -> str | None:
    """Genera una respuesta usando la cadena de proveedores configurada."""
    system_prompt = _build_system_prompt(context, rag_snippets)
    messages = [{"role": "system", "content": system_prompt}]
    messages.extend(_trim_history(history))
    messages.append({"role": "user", "content": user_message})

    for provider_name in config.LLM_PROVIDER_CHAIN:
        provider = _PROVIDERS.get(provider_name)
        if provider is None:
            continue
        try:
            result = provider(messages)
        except Exception as exc:
            logger.warning("Proveedor %s falló: %s", provider_name, exc)
            continue
        if result:
            logger.info("Respuesta generada por %s", provider_name)
            return result

    logger.error("Ningún proveedor de LLM respondió")
    return None


def build_context(nombre: str = "", ciudad: str = "") -> str:
    """Atajo para construir el contexto corto del usuario."""
    return build_base_prompt(nombre, ciudad)
