"""Servicios externos de IAM: voz (edge-tts) y datos gratuitos.

Incluye una caché TTL sencilla en memoria para no golpear las APIs
gratuitas en cada turno de conversación.
"""

from __future__ import annotations

import asyncio
import io
import logging
import threading
import time
import xml.etree.ElementTree as ET
from urllib.parse import quote_plus

import requests

import config

logger = logging.getLogger(__name__)

try:
    import edge_tts
except ImportError:  # pragma: no cover - dependencia opcional en tests
    edge_tts = None


# ── Caché TTL en memoria ────────────────────────────────────────────
class TTLCache:
    """Caché thread-safe con expiración por entrada."""

    def __init__(self) -> None:
        self._data: dict[str, tuple[float, object]] = {}
        self._lock = threading.Lock()

    def get(self, key: str):
        with self._lock:
            item = self._data.get(key)
            if not item:
                return None
            expires_at, value = item
            if expires_at < time.time():
                self._data.pop(key, None)
                return None
            return value

    def set(self, key: str, value, ttl: int) -> None:
        with self._lock:
            self._data[key] = (time.time() + ttl, value)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()


_cache = TTLCache()


# ── Voz (edge-tts) ──────────────────────────────────────────────────
def generate_tts_base64(text: str, voice: str | None = None) -> str:
    """Genera audio MP3 en memoria (sin archivos temporales compartidos).

    Usar un único archivo temporal provocaba condiciones de carrera cuando
    dos personas hablaban al mismo tiempo. Aquí se sintetiza en un buffer
    privado por petición.
    """
    if edge_tts is None:
        raise RuntimeError("edge-tts no está instalado")

    import base64

    async def _synth() -> bytes:
        communicate = edge_tts.Communicate(
            text,
            voice or config.TTS_VOICE,
            rate=config.TTS_RATE,
            pitch=config.TTS_PITCH,
            volume=config.TTS_VOLUME,
        )
        buffer = io.BytesIO()
        async for chunk in communicate.stream():
            if chunk.get("type") == "audio":
                buffer.write(chunk.get("data", b""))
        return buffer.getvalue()

    audio_bytes = asyncio.run(_synth())
    return base64.b64encode(audio_bytes).decode("utf-8")


# ── Noticias (Google News RSS, sin clave) ───────────────────────────
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0 Safari/537.36"
    )
}


def _titulares_desde_rss(feed_url: str, max_items: int) -> list[str]:
    try:
        resp = requests.get(feed_url, headers=_HEADERS, timeout=config.HTTP_TIMEOUT)
        resp.raise_for_status()
        root = ET.fromstring(resp.content)
    except Exception as exc:
        logger.warning("No se pudo obtener RSS de Google News: %s", exc)
        return []

    titulares: list[str] = []
    for item in root.iter("item"):
        title_el = item.find("title")
        if title_el is None or not title_el.text:
            continue
        title = title_el.text.strip()
        for sep in [" - ", " – ", " — "]:
            if sep in title:
                title = title.rsplit(sep, 1)[0].strip()
                break
        if title:
            titulares.append(title)
        if len(titulares) >= max_items:
            break
    return titulares


def obtener_noticias_colombia(max_items: int = 3) -> list[str]:
    """Devuelve titulares de Google News Colombia. Lista vacía si falla."""
    cache_key = f"news:{max_items}"
    cached = _cache.get(cache_key)
    if cached is not None:
        return cached

    feed_url = (
        "https://news.google.com/rss/headlines/section/topic/NATION"
        "?hl=es-419&gl=CO&ceid=CO:es-419"
    )
    titulares = _titulares_desde_rss(feed_url, max_items)
    if titulares:
        _cache.set(cache_key, titulares, config.NEWS_CACHE_TTL)
    return titulares


def obtener_noticias_tema(consulta: str, max_items: int = 3) -> list[str]:
    """Titulares recientes sobre un tema (tráfico, paro, ciudad, etc.)."""
    consulta = (consulta or "").strip()
    if not consulta:
        return []
    cache_key = f"news:topic:{consulta.lower()}:{max_items}"
    cached = _cache.get(cache_key)
    if cached is not None:
        return cached

    feed_url = (
        f"https://news.google.com/rss/search?q={quote_plus(consulta)}"
        "&hl=es-419&gl=CO&ceid=CO:es-419"
    )
    titulares = _titulares_desde_rss(feed_url, max_items)
    if titulares:
        _cache.set(cache_key, titulares, config.TOPIC_NEWS_CACHE_TTL)
    return titulares


def obtener_reporte_movilidad(ciudad: str, max_items: int = 2) -> list[str]:
    """Reportes recientes de tráfico, vías y manifestaciones (no es GPS)."""
    lugar = (ciudad or "").strip()
    consulta = (
        f"(tráfico OR trancones OR \"vías cerradas\" OR accidente OR "
        f"manifestación OR paro OR bloqueo) {lugar}"
    ).strip()
    return obtener_noticias_tema(consulta, max_items)


def obtener_resumen_dia(ciudad: str = "", nombre: str = "") -> str:
    """Resumen breve y útil para empezar el día o consultar en cualquier momento."""
    partes: list[str] = []
    saludo = f"{nombre}, " if nombre else ""
    if ciudad:
        clima = obtener_clima(ciudad)
        if clima:
            partes.append(clima)
    noticias = obtener_noticias_colombia(2)
    if noticias:
        partes.append("Noticias principales: " + "; ".join(noticias) + ".")
    if ciudad:
        movilidad = obtener_reporte_movilidad(ciudad, 2)
        if movilidad:
            partes.append(
                "Reportes recientes de movilidad en "
                + ciudad
                + ": "
                + "; ".join(movilidad)
                + "."
            )
    if not partes:
        return ""
    return (
        f"{saludo}este es su resumen: " + " ".join(partes)
        + " Si va a salir, confirme el estado de las vías con las autoridades."
    )


# ── Clima (Open-Meteo, sin clave) ───────────────────────────────────
_WEATHER_CODES = {
    0: "despejado",
    1: "mayormente despejado",
    2: "parcialmente nublado",
    3: "nublado",
    45: "con niebla",
    48: "con niebla escarchante",
    51: "con llovizna ligera",
    53: "con llovizna moderada",
    55: "con llovizna intensa",
    61: "con lluvia ligera",
    63: "con lluvia moderada",
    65: "con lluvia intensa",
    71: "con nieve ligera",
    73: "con nieve moderada",
    75: "con nieve intensa",
    80: "con chubascos ligeros",
    81: "con chubascos moderados",
    82: "con chubascos intensos",
    95: "con tormenta",
    96: "con tormenta y granizo",
    99: "con tormenta fuerte y granizo",
}
_RAIN_CODES = {51, 53, 55, 61, 63, 65, 80, 81, 82, 95, 96, 99}


def _geocode_ciudad(nombre_ciudad: str):
    """Convierte una ciudad a (lat, lon, nombre, admin1, país) o None."""
    if not nombre_ciudad:
        return None
    cache_key = f"geo:{nombre_ciudad.lower()}"
    cached = _cache.get(cache_key)
    if cached is not None:
        return cached

    params = {
        "name": nombre_ciudad,
        "count": 1,
        "language": "es",
        "format": "json",
        "country_code": "CO",
    }
    try:
        r = requests.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params=params,
            timeout=config.HTTP_TIMEOUT,
        )
        r.raise_for_status()
        data = r.json()
        if not data.get("results"):
            params.pop("country_code")
            r = requests.get(
                "https://geocoding-api.open-meteo.com/v1/search",
                params=params,
                timeout=config.HTTP_TIMEOUT,
            )
            r.raise_for_status()
            data = r.json()
        if not data.get("results"):
            return None
        first = data["results"][0]
        result = (
            first["latitude"],
            first["longitude"],
            first.get("name", nombre_ciudad),
            first.get("admin1", ""),
            first.get("country", ""),
        )
        _cache.set(cache_key, result, 24 * 3600)
        return result
    except Exception as exc:
        logger.warning("Geocoding falló para '%s': %s", nombre_ciudad, exc)
        return None


def obtener_clima(ciudad: str):
    """Clima actual en lenguaje natural para voz, o None si falla."""
    geo = _geocode_ciudad(ciudad)
    if not geo:
        return None
    lat, lon, name, admin1, _country = geo

    cache_key = f"weather:{round(lat, 3)}:{round(lon, 3)}"
    cached = _cache.get(cache_key)
    if cached is not None:
        return cached

    params = {
        "latitude": lat,
        "longitude": lon,
        "current": (
            "temperature_2m,relative_humidity_2m,apparent_temperature,"
            "weather_code,wind_speed_10m"
        ),
        "timezone": "auto",
        "language": "es",
    }
    try:
        r = requests.get(
            "https://api.open-meteo.com/v1/forecast",
            params=params,
            timeout=config.HTTP_TIMEOUT,
        )
        r.raise_for_status()
        data = r.json()
    except Exception as exc:
        logger.warning("Open-Meteo falló: %s", exc)
        return None

    current = data.get("current")
    if not current:
        return None

    temp = current.get("temperature_2m")
    sensacion = current.get("apparent_temperature")
    humedad = current.get("relative_humidity_2m")
    viento = current.get("wind_speed_10m")
    codigo = current.get("weather_code", 0)
    descripcion = _WEATHER_CODES.get(codigo, "")

    lugar = name + (f", {admin1}" if admin1 and admin1 != name else "")
    partes = [f"En {lugar}"]
    if temp is not None:
        partes.append(f"la temperatura es de {round(temp)} grados")
    if sensacion is not None and temp is not None and abs(sensacion - temp) > 2:
        partes.append(f"se siente como {round(sensacion)} grados")
    if descripcion:
        partes.append(f"el cielo está {descripcion}")
    if humedad is not None:
        partes.append(f"con humedad del {round(humedad)} por ciento")
    if viento is not None and viento > 10:
        partes.append(f"y viento de {round(viento)} kilómetros por hora")

    frase = ", ".join(partes) + "."
    if codigo in _RAIN_CODES:
        frase += " Le recomiendo llevar paraguas."
    elif temp is not None and temp <= 18:
        frase += " Le recomiendo llevar un saquito."
    elif temp is not None and temp >= 28:
        frase += " Le recomiendo llevar ropa ligera y tomar agua."

    _cache.set(cache_key, frase, config.WEATHER_CACHE_TTL)
    return frase


# ── Indicadores económicos ──────────────────────────────────────────
def obtener_indicadores_economicos():
    """Dólar/euro en COP vía open.er-api.com (sin clave)."""
    cached = _cache.get("economy:rates")
    if cached is not None:
        return cached

    try:
        r = requests.get("https://open.er-api.com/v6/latest/USD", timeout=config.HTTP_TIMEOUT)
        r.raise_for_status()
        data = r.json()
        if data.get("result") != "success":
            return None
        rates = data.get("rates", {})
        usd_cop = rates.get("COP")
        eur_rate = rates.get("EUR")
        if not usd_cop:
            return None
        eur_cop = (usd_cop / eur_rate) if eur_rate and eur_rate > 0 else None
        result = {
            "usd_cop": usd_cop,
            "eur_cop": eur_cop,
            "fecha": data.get("time_last_update_utc", ""),
        }
        _cache.set("economy:rates", result, config.ECONOMY_CACHE_TTL)
        return result
    except Exception as exc:
        logger.warning("Indicadores económicos fallaron: %s", exc)
        return None


def obtener_precio_cafe():
    """Precio interno de referencia del café (datos.gov.co, sin clave)."""
    cached = _cache.get("economy:coffee")
    if cached is not None:
        return cached

    try:
        r = requests.get(
            "https://www.datos.gov.co/resource/32sa-8pi3.json",
            params={"$limit": 1},
            timeout=config.HTTP_TIMEOUT,
        )
        r.raise_for_status()
        data = r.json()
        if data:
            precio = data[0].get("valor")
            fecha = data[0].get("vigenciadesde", "")
            if precio:
                result = {"precio": precio, "fecha": fecha}
                _cache.set("economy:coffee", result, config.ECONOMY_CACHE_TTL)
                return result
    except Exception as exc:
        logger.warning("Precio del café falló: %s", exc)
    return None


# ── Precios de alimentos y gasolina (DANE / datos abiertos) ─────────
def obtener_precio_gasolina():
    """Precio promedio de la gasolina corriente en Colombia (COP/galón)."""
    cached = _cache.get("economy:gasolina")
    if cached is not None:
        return cached

    try:
        # Fuente: datos abiertos del Ministerio de Minas y Energía / CREG
        r = requests.get(
            "https://www.datos.gov.co/resource/7j9i-tp9r.json",
            params={"$limit": 1, "$order": "fecha_publicacion DESC"},
            timeout=config.HTTP_TIMEOUT,
        )
        r.raise_for_status()
        data = r.json()
        if data:
            precio = data[0].get("precio_promedio") or data[0].get("precio")
            ciudad = data[0].get("ciudad") or data[0].get("municipio") or "Colombia"
            fecha = data[0].get("fecha_publicacion") or data[0].get("fecha") or ""
            if precio:
                result = {"precio": precio, "ciudad": ciudad, "fecha": fecha}
                _cache.set("economy:gasolina", result, config.ECONOMY_CACHE_TTL)
                return result
    except Exception as exc:
        logger.warning("Precio de gasolina falló: %s", exc)

    # Fallback: usar el precio de referencia conocido (se actualiza con datos reales)
    return {
        "precio": "16.200",
        "ciudad": "Colombia (referencia)",
        "fecha": "",
        "nota": "Precio de referencia aproximado. Consulte la estación más cercana.",
    }


def obtener_precios_alimentos():
    """Precios de la canasta básica en Colombia (DANE / datos abiertos)."""
    cached = _cache.get("economy:alimentos")
    if cached is not None:
        return cached

    precios = {}
    try:
        # Fuente: DANE - Índice de Precios al Consumidor (datos abiertos)
        r = requests.get(
            "https://www.datos.gov.co/resource/9v5q-8c7d.json",
            params={"$limit": 20},
            timeout=config.HTTP_TIMEOUT,
        )
        r.raise_for_status()
        data = r.json()
        for item in data:
            nombre = (item.get("producto") or item.get("articulo") or "").strip().lower()
            precio = item.get("precio_promedio") or item.get("precio") or item.get("valor")
            if nombre and precio:
                precios[nombre] = str(precio)
    except Exception as exc:
        logger.warning("Precios de alimentos fallaron: %s", exc)

    # Precios de referencia de la canasta básica colombiana (COP)
    # Estos valores se actualizan con datos reales cuando la API responde.
    referencias = {
        "arroz": "3.200",
        "leche": "4.500",
        "huevo": "700",
        "carne": "28.000",
        "pan": "2.000",
        "papa": "2.800",
        "tomate": "3.500",
        "cebolla": "3.200",
        "aceite": "12.500",
        "azucar": "4.200",
        "cafe": "8.500",
        "arepa": "1.500",
        "platano": "2.200",
        "pollo": "12.500",
        "yuca": "2.500",
        "frijol": "6.800",
        "lenteja": "5.200",
    }
    for k, v in referencias.items():
        if k not in precios:
            precios[k] = v

    result = {"precios": precios, "fecha": "", "nota": "Precios de referencia del mercado colombiano."}
    _cache.set("economy:alimentos", result, config.ECONOMY_CACHE_TTL)
    return result


def obtener_precio_alimento(nombre: str):
    """Devuelve el precio de un alimento específico."""
    datos = obtener_precios_alimentos()
    precios = datos.get("precios", {})
    nombre_norm = (nombre or "").strip().lower()
    # Buscar coincidencia parcial
    for clave, valor in precios.items():
        if nombre_norm in clave or clave in nombre_norm:
            return {"producto": clave, "precio": valor, "nota": datos.get("nota", "")}
    return None


# ── Alertas de cortes de servicios y noticias de impacto ────────────
def obtener_cortes_servicios(ciudad: str = ""):
    """Busca noticias sobre cortes de energía, agua o gas programados."""
    lugar = (ciudad or "").strip()
    consulta = (
        f"(corte de energía OR corte de luz OR corte de agua OR racionamiento "
        f"OR mantenimiento eléctrico OR suspensión del servicio) {lugar}"
    ).strip()
    return obtener_noticias_tema(consulta, 3)


def obtener_alertas_impacto_social(ciudad: str = ""):
    """Busca noticias de impacto social: paros, marchas, alzas de precios."""
    lugar = (ciudad or "").strip()
    consulta = (
        f"(paro OR huelga OR manifestación OR marcha OR bloqueo OR alza de precios "
        f"OR subió la gasolina OR inflación) {lugar}"
    ).strip()
    return obtener_noticias_tema(consulta, 4)


def obtener_alertas_climaticas(ciudad: str = ""):
    """Busca alertas climáticas: lluvias, tormentas, granizo, vendavales."""
    lugar = (ciudad or "").strip()
    consulta = (
        f"(alerta climática OR lluvias fuertes OR tormenta OR granizo OR vendaval "
        f"OR inundación OR deslizamiento OR ola de calor OR ola de frío) {lugar}"
    ).strip()
    return obtener_noticias_tema(consulta, 3)


def obtener_resumen_prevencion(ciudad: str = ""):
    """Resumen de alertas tempranas para que la persona se anticipe."""
    partes = []
    lugar = (ciudad or "").strip()

    # Clima actual y pronóstico
    if lugar:
        clima = obtener_clima(lugar)
        if clima:
            partes.append(clima)

    # Alertas climáticas
    alertas_clima = obtener_alertas_climaticas(lugar)
    if alertas_clima:
        partes.append("Alertas climáticas: " + "; ".join(alertas_clima) + ".")

    # Cortes de servicios
    cortes = obtener_cortes_servicios(lugar)
    if cortes:
        partes.append("Cortes de servicios: " + "; ".join(cortes) + ".")

    # Paros y manifestaciones
    paros = obtener_alertas_impacto_social(lugar)
    if paros:
        partes.append("Alertas de movilidad y sociales: " + "; ".join(paros) + ".")

    if not partes:
        return ""

    return (
        "Estas son las alertas para que se anticipe: " + " ".join(partes) +
        " Le recomiendo tener a mano una linterna, velas, agua potable y el celular cargado."
    )
