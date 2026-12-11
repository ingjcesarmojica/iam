import services


def test_cache_expira():
    cache = services.TTLCache()
    cache.set("clave", "valor", ttl=60)
    assert cache.get("clave") == "valor"
    cache.set("viejo", "valor", ttl=-1)
    assert cache.get("viejo") is None


def test_codigos_de_clima():
    assert services._WEATHER_CODES[0] == "despejado"
    assert services._WEATHER_CODES[61] == "con lluvia ligera"


def test_noticias_limpia_fuentes(monkeypatch):
    xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <rss><channel>
      <item><title>Noticia uno - Caracol Radio</title></item>
      <item><title>Noticia dos - El Tiempo</title></item>
      <item><title>Noticia tres - RCN</title></item>
      <item><title>Noticia cuatro - La FM</title></item>
    </channel></rss>"""

    class Resp:
        content = xml

        def raise_for_status(self):
            return None

    monkeypatch.setattr(services.requests, "get", lambda *a, **k: Resp())
    services._cache.clear()

    titulares = services.obtener_noticias_colombia(max_items=3)
    assert titulares == ["Noticia uno", "Noticia dos", "Noticia tres"]


def test_geocode_falla_sin_datos(monkeypatch):
    class Resp:
        def raise_for_status(self):
            return None

        def json(self):
            return {"results": []}

    monkeypatch.setattr(services.requests, "get", lambda *a, **k: Resp())
    services._cache.clear()
    assert services._geocode_ciudad("CiudadInexistenteXYZ") is None
