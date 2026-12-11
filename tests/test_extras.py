from datetime import date, timedelta

from extras import extraer_medicion, extraer_recordatorio


def test_extrae_presion():
    m = extraer_medicion("mi presión está en 120 sobre 80")
    assert m == {"tipo": "presion", "valor": "120/80", "unidad": "mmHg"}


def test_extrae_glucosa_saturacion_temperatura_pulso():
    assert extraer_medicion("mi glucosa es 110")["tipo"] == "glucosa"
    assert extraer_medicion("la saturación está en 95%")["valor"] == "95"
    assert extraer_medicion("tengo temperatura de 37,5")["valor"] == "37.5"
    assert extraer_medicion("mi pulso es 80")["tipo"] == "pulso"


def test_no_inventa_mediciones():
    assert extraer_medicion("me duele la cabeza") is None
    assert extraer_medicion("tengo la presión alta") is None


def test_recordatorio_con_fecha_larga():
    hoy = date.today()
    r = extraer_recordatorio(
        "recuérdame la cita del médico el 20 de diciembre a las 3 de la tarde"
    )
    assert r is not None
    assert r["fecha"].endswith("-12-20")
    assert r["hora"] == "15:00"
    assert "cita" in r["titulo"].lower()


def test_recordatorio_manana():
    r = extraer_recordatorio("recuérdame el mercado mañana")
    assert r is not None
    assert r["fecha"] == (date.today() + timedelta(days=1)).isoformat()


def test_recordatorio_fecha_numerica():
    r = extraer_recordatorio("anótame la cita el 20/12/2026")
    assert r is not None
    assert r["fecha"] == "2026-12-20"


def test_sin_recordatorio():
    assert extraer_recordatorio("recuérdame cómo se toma la pastilla") is None
    assert extraer_recordatorio("hola") is None
