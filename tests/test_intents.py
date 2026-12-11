from guion import (
    clasificar_intencion,
    detectar_ciudad_en_texto,
    detectar_nombre_en_texto,
)


def test_clasifica_emergencia_antes_que_salud():
    assert clasificar_intencion("me duele el pecho y no puedo respirar") == "emergencia"


def test_fiebre_no_se_confunde_con_clima():
    assert clasificar_intencion("tengo temperatura y fiebre") == "salud"


def test_clima():
    # "va a llover" ahora se clasifica como alerta temprana (prioridad más alta)
    assert clasificar_intencion("¿va a llover hoy?") == "alertas_tempranas"
    assert clasificar_intencion("cómo está el clima") == "clima"
    assert clasificar_intencion("qué temperatura hace") == "clima"


def test_fecha_hora():
    assert clasificar_intencion("¿qué hora es?") == "fecha_hora"


def test_indicadores():
    assert clasificar_intencion("cuánto está el dólar") == "dolar"
    assert clasificar_intencion("precio del euro") == "euro"
    # "precio del café" ahora se clasifica como precios_alimentos (prioridad más alta)
    assert clasificar_intencion("precio del café") == "precios_alimentos"
    assert clasificar_intencion("precio interno del café") == "cafe"


def test_hogar_y_caida_leve():
    assert clasificar_intencion("se fundió el foco") == "hogar"
    assert clasificar_intencion("me caí") == "hogar"
    assert clasificar_intencion("me caí fuerte y no puedo moverme") == "emergencia"


def test_noticias_y_despedida():
    assert clasificar_intencion("cuéntame las noticias") == "noticias"
    assert clasificar_intencion("adiós") == "despedida"


def test_sin_intencion():
    assert clasificar_intencion("") is None
    assert clasificar_intencion("mmm, déjeme pensar") is None


def test_saludo():
    assert clasificar_intencion("hola") == "saludo"
    assert clasificar_intencion("buenos días") == "saludo"


def test_detecta_nombre():
    assert detectar_nombre_en_texto("Hola, me llamo Julio Cesar") == "Julio Cesar"
    assert detectar_nombre_en_texto("mi nombre es Ana") == "Ana"
    assert detectar_nombre_en_texto("me llamo Ana de Cali") == "Ana"
    assert detectar_nombre_en_texto("soy de Bogotá") is None


def test_detecta_ciudad():
    assert detectar_ciudad_en_texto("¿cómo está el clima en Bogotá?") == "Bogotá"
    assert detectar_ciudad_en_texto("vivo en Pasto") == "Pasto"
    assert detectar_ciudad_en_texto("no sé") is None
