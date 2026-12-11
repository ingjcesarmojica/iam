"""Contactos de confianza: resolución por nombre o parentesco."""

from __future__ import annotations

import re
import unicodedata


def normalizar(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", (texto or "").lower())
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", texto).strip()


# Variantes de parentesco que IAM debe reconocer por voz.
_PARENTESCO_VARIANTES = {
    "esposa": ["esposa", "mi esposa", "la esposa", "mi mujer", "la mujer", "mi compañera", "la compañera"],
    "esposo": ["esposo", "mi esposo", "el esposo", "mi marido", "el marido", "mi compañero", "el compañero"],
    "hija": ["hija", "mi hija", "la hija", "mi niña", "la niña"],
    "hijo": ["hijo", "mi hijo", "el hijo", "mi niño", "el niño"],
    "madre": ["mama", "mamá", "mi mama", "mi mamá", "la mama", "la mamá", "madre", "mi madre", "la madre"],
    "padre": ["papa", "papá", "mi papa", "mi papá", "el papa", "el papá", "padre", "mi padre", "el padre"],
    "hermana": ["hermana", "mi hermana", "la hermana"],
    "hermano": ["hermano", "mi hermano", "el hermano"],
    "nieta": ["nieta", "mi nieta", "la nieta"],
    "nieto": ["nieto", "mi nieto", "el nieto"],
    "cuidadora": ["cuidadora", "mi cuidadora", "la cuidadora"],
    "cuidador": ["cuidador", "mi cuidador", "el cuidador"],
    "sobrina": ["sobrina", "mi sobrina", "la sobrina"],
    "sobrino": ["sobrino", "mi sobrino", "el sobrino"],
    "amiga": ["amiga", "mi amiga", "la amiga"],
    "amigo": ["amigo", "mi amigo", "el amigo"],
    "vecina": ["vecina", "mi vecina", "la vecina"],
    "vecino": ["vecino", "mi vecino", "el vecino"],
    "tia": ["tia", "tía", "mi tia", "mi tía", "la tia", "la tía"],
    "tio": ["tio", "tío", "mi tio", "mi tío", "el tio", "el tío"],
    "abuela": ["abuela", "mi abuela", "la abuela", "abuelita", "mi abuelita"],
    "abuelo": ["abuelo", "mi abuelo", "el abuelo", "abuelito", "mi abuelito"],
    "prima": ["prima", "mi prima", "la prima"],
    "primo": ["primo", "mi primo", "el primo"],
    "nuera": ["nuera", "mi nuera", "la nuera"],
    "yerno": ["yerno", "mi yerno", "el yerno"],
    "suegra": ["suegra", "mi suegra", "la suegra"],
    "suegro": ["suegro", "mi suegro", "el suegro"],
    "cuñada": ["cuñada", "mi cuñada", "la cuñada"],
    "cuñado": ["cuñado", "mi cuñado", "el cuñado"],
    "hermanastra": ["hermanastra", "mi hermanastra", "la hermanastra"],
    "hermanastro": ["hermanastro", "mi hermanastro", "el hermanastro"],
    "madrastra": ["madrastra", "mi madrastra", "la madrastra"],
    "padrastro": ["padrastro", "mi padrastro", "el padrastro"],
    "hijastra": ["hijastra", "mi hijastra", "la hijastra"],
    "hijastro": ["hijastro", "mi hijastro", "el hijastro"],
    "biznieta": ["biznieta", "mi biznieta", "la biznieta"],
    "biznieto": ["biznieto", "mi biznieto", "el biznieto"],
}


def resolver(texto: str, contactos: list[dict]) -> dict | None:
    """Devuelve el contacto mencionado por nombre o parentesco."""
    t = normalizar(texto)
    if not t or not contactos:
        return None

    # 1. Buscar por nombre exacto (prioridad máxima).
    mejor = None
    mejor_largo = 0
    for contacto in contactos:
        nombre = normalizar(contacto.get("nombre", ""))
        if not nombre:
            continue
        patron = r"(?<!\w)" + re.escape(nombre) + r"(?!\w)"
        if re.search(patron, t) and len(nombre) > mejor_largo:
            mejor = contacto
            mejor_largo = len(nombre)
    if mejor:
        return mejor

    # 2. Buscar por parentesco con todas las variantes conocidas.
    for contacto in contactos:
        parentesco = normalizar(contacto.get("parentesco", ""))
        if not parentesco:
            continue
        variantes = _PARENTESCO_VARIANTES.get(parentesco, [parentesco])
        for variante in variantes:
            variante_norm = normalizar(variante)
            if not variante_norm:
                continue
            patron = r"(?<!\w)" + re.escape(variante_norm) + r"(?!\w)"
            if re.search(patron, t):
                return contacto

    # 3. Fallback: buscar por parentesco genérico.
    for contacto in contactos:
        parentesco = normalizar(contacto.get("parentesco", ""))
        if not parentesco:
            continue
        candidatos = {
            f"mi {parentesco}",
            f"mi {parentesco}s",
            f"mis {parentesco}s",
            f"{parentesco}",
        }
        if any(re.search(r"(?<!\w)" + re.escape(c) + r"(?!\w)", t) for c in candidatos):
            return contacto
    return None


def es_plural(texto: str) -> bool:
    t = normalizar(texto)
    return any(
        p in t
        for p in (" avisales ", " avísales ", " a todos", " todos ", " todos.", " les ")
    ) or t.endswith(" avisales") or t.endswith(" avísales")
