"""Extracción de datos estructurados desde el lenguaje natural.

Permite que la persona diga cosas como "mi presión está en 120 sobre 80" o
"recuérdame la cita del doctor el 20 de diciembre a las 3 de la tarde" y que
IAM pueda guardarlo sin depender del LLM.

El texto nunca se usa para diagnosticar: solo se registra y se confirma.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta

_MESES = {
    "enero": 1,
    "febrero": 2,
    "marzo": 3,
    "abril": 4,
    "mayo": 5,
    "junio": 6,
    "julio": 7,
    "agosto": 8,
    "septiembre": 9,
    "setiembre": 9,
    "octubre": 10,
    "noviembre": 11,
    "diciembre": 12,
}

_PATRONES_MEDICION = [
    (
        "presion",
        "mmHg",
        re.compile(
            r"(?:presi[oó]n|tensi[oó]n)(?:\s+arterial)?[^\d]{0,25}"
            r"(\d{2,3})\s*(?:/|sobre)\s*(\d{2,3})",
            re.IGNORECASE,
        ),
    ),
    (
        "glucosa",
        "mg/dL",
        re.compile(
            r"(?:glucosa|az[uú]car(?:\s+en\s+la\s+sangre)?|glicemia)[^\d]{0,25}(\d{2,3})",
            re.IGNORECASE,
        ),
    ),
    (
        "saturacion",
        "%",
        re.compile(
            r"(?:saturaci[oó]n|ox[ií]geno|oximetr[ií]a)[^\d]{0,25}(\d{2,3})",
            re.IGNORECASE,
        ),
    ),
    (
        "temperatura",
        "°C",
        re.compile(
            r"(?:temperatura|fiebre)[^\d]{0,25}(\d{2}(?:[.,]\d)?)",
            re.IGNORECASE,
        ),
    ),
    (
        "pulso",
        "lpm",
        re.compile(
            r"(?:pulso|frecuencia\s+card[ií]aca|latidos)[^\d]{0,25}(\d{2,3})",
            re.IGNORECASE,
        ),
    ),
]

_UNIDADES_TEXTO = {
    "presion": "de presión",
    "glucosa": "de glucosa",
    "saturacion": "de saturación",
    "temperatura": "de temperatura",
    "pulso": "de pulso",
}


def extraer_medicion(texto: str):
    """Devuelve {'tipo','valor','unidad'} si el texto contiene una medición."""
    if not texto:
        return None
    for tipo, unidad, patron in _PATRONES_MEDICION:
        match = patron.search(texto)
        if not match:
            continue
        if tipo == "presion":
            valor = f"{match.group(1)}/{match.group(2)}"
        else:
            valor = match.group(1).replace(",", ".")
        return {"tipo": tipo, "valor": valor, "unidad": unidad}
    return None


def describir_medicion(tipo: str) -> str:
    return _UNIDADES_TEXTO.get(tipo, "de salud")


def _fecha(texto: str, hoy: date):
    match = re.search(
        r"\b(\d{1,2})\s+de\s+(" + "|".join(_MESES) + r")(?:\s+de\s+(\d{4}))?",
        texto,
        re.IGNORECASE,
    )
    if match:
        dia = int(match.group(1))
        mes = _MESES[match.group(2).lower()]
        anio = int(match.group(3)) if match.group(3) else hoy.year
        try:
            fecha = date(anio, mes, dia)
        except ValueError:
            return None
        if not match.group(3) and fecha < hoy:
            fecha = date(anio + 1, mes, dia)
        return fecha

    match = re.search(r"\b(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?\b", texto)
    if match:
        dia, mes = int(match.group(1)), int(match.group(2))
        anio = match.group(3)
        if anio:
            anio = int(anio)
            if anio < 100:
                anio += 2000
        else:
            anio = hoy.year
        try:
            fecha = date(anio, mes, dia)
        except ValueError:
            return None
        if not match.group(3) and fecha < hoy:
            fecha = date(anio + 1, mes, dia)
        return fecha

    texto_norm = texto.lower()
    if "pasado mañana" in texto_norm or "pasado manana" in texto_norm:
        return hoy + timedelta(days=2)
    if re.search(r"\bmañana\b", texto_norm):
        return hoy + timedelta(days=1)
    return None


def _hora(texto: str):
    match = re.search(
        r"a\s+las\s+(\d{1,2})(?::(\d{2}))?\s*"
        r"(de\s+la\s+mañana|de\s+la\s+tarde|de\s+la\s+noche|am|pm)?",
        texto,
        re.IGNORECASE,
    )
    if not match:
        return ""
    hora = int(match.group(1))
    minutos = int(match.group(2)) if match.group(2) else 0
    sufijo = (match.group(3) or "").lower()
    if ("tarde" in sufijo or "noche" in sufijo or sufijo == "pm") and hora < 12:
        hora += 12
    if hora > 23 or minutos > 59:
        return ""
    return f"{hora:02d}:{minutos:02d}"


def _titulo(texto: str) -> str:
    limpio = re.sub(
        r"\b(recu[eé]rdame|recordatorio|acu[eé]rdate|an[oó]tame)\b",
        " ",
        texto,
        flags=re.IGNORECASE,
    )
    limpio = re.sub(
        r"\b(el|para el|del)?\s*\d{1,2}\s+de\s+(" + "|".join(_MESES) + r")(\s+de\s+\d{4})?\b",
        " ",
        limpio,
        flags=re.IGNORECASE,
    )
    limpio = re.sub(
        r"\b\d{1,2}[/-]\d{1,2}([/-]\d{2,4})?\b", " ", limpio
    )
    limpio = re.sub(
        r"\ba\s+las\s+\d{1,2}(:\d{2})?\s*(de\s+la\s+(mañana|tarde|noche)|am|pm)?\b",
        " ",
        limpio,
        flags=re.IGNORECASE,
    )
    limpio = re.sub(r"\s+", " ", limpio).strip(" .,-")
    return (limpio[:120] or "Recordatorio").strip()


def extraer_recordatorio(texto: str):
    """Devuelve {'titulo','fecha','hora'} si el texto pide un recordatorio."""
    if not texto:
        return None
    if not re.search(
        r"\b(recu[eé]rdame|recordatorio|acu[eé]rdate|an[oó]tame)\b",
        texto,
        re.IGNORECASE,
    ):
        return None
    hoy = datetime.now().date()
    fecha = _fecha(texto, hoy)
    if not fecha:
        return None
    return {
        "titulo": _titulo(texto),
        "fecha": fecha.isoformat(),
        "hora": _hora(texto),
        "tipo": "otro",
    }
