import guion

import app as iam_app
import config


def _client():
    iam_app.app.config.update(TESTING=True)
    return iam_app.app.test_client()


def test_clasifica_nuevas_intenciones():
    assert guion.clasificar_intencion("quiero una receta de sopa") == "recetas"
    assert guion.clasificar_intencion("un remedio casero para la tos") == "remedios"
    assert guion.clasificar_intencion("cuéntame un dato curioso") == "cultura"
    assert guion.clasificar_intencion("cómo está el tráfico hoy") == "trafico"
    assert guion.clasificar_intencion("hay un paro en la vía") == "paro"
    assert guion.clasificar_intencion("dame el resumen del día") == "briefing"


def test_briefing_responde_texto(monkeypatch):
    monkeypatch.setattr(
        iam_app.services,
        "obtener_resumen_dia",
        lambda ciudad, nombre: "Buenos días. Hoy hay sol en Cali.",
    )
    resp = _client().get("/api/briefing")
    assert resp.status_code == 200
    assert "sol en Cali" in resp.get_json()["texto"]


def test_briefing_sin_datos_devuelve_503(monkeypatch):
    monkeypatch.setattr(
        iam_app.services, "obtener_resumen_dia", lambda ciudad, nombre: ""
    )
    assert _client().get("/api/briefing").status_code == 503


def test_emergencia_por_voz_activa_sirena():
    client = _client()
    client.post("/api/profile", json={"nombre": "Ana", "ciudad": "Cali"})
    resp = client.post("/api/chat", json={"message": "avisa que estoy mal"})
    data = resp.get_json()
    assert resp.status_code == 200
    assert data["emergency"] is True
    assert data["siren"] is True
    assert "123" in data["response"]


def test_sirena_off():
    client = _client()
    client.post("/api/profile", json={"nombre": "Ana", "ciudad": "Cali"})
    resp = client.post("/api/chat", json={"message": "apaga la sirena"})
    data = resp.get_json()
    assert data["stop_siren"] is True


def test_contactos_crud():
    client = _client()
    client.post("/api/profile", json={"nombre": "Ana", "ciudad": "Cali"})
    creado = client.post(
        "/api/contacts",
        json={
            "nombre": "María",
            "parentesco": "hermana",
            "telefono": "+573001234567",
            "emergencia": True,
        },
    )
    assert creado.status_code == 200
    cid = creado.get_json()["contacto"]["id"]
    lista = client.get("/api/contacts").get_json()["contactos"]
    assert any(c["id"] == cid and c["nombre"] == "María" for c in lista)

    eliminado = client.delete("/api/contacts", json={"id": cid})
    assert eliminado.status_code == 200
    assert not any(c["id"] == cid for c in eliminado.get_json()["contactos"])


def test_emergencia_sin_contacto_devuelve_400(monkeypatch):
    monkeypatch.setattr(config, "EMERGENCY_CONTACT_NAME", "")
    monkeypatch.setattr(config, "EMERGENCY_CONTACT_PHONE", "")
    monkeypatch.setattr(config, "EMERGENCY_ALERTS_ENABLED", True)
    client = _client()
    client.post("/api/profile", json={"nombre": "Ana", "ciudad": "Cali"})
    resp = client.post(
        "/api/emergency",
        data={"contacto_nombre": "", "contacto_telefono": "", "motivo": "prueba"},
    )
    assert resp.status_code == 400


def test_vision_sin_configurar_devuelve_503(monkeypatch):
    monkeypatch.setattr(iam_app.vision, "disponible", lambda: False)
    resp = _client().post(
        "/api/vision",
        data={"image": (b"fake", "foto.jpg")},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 503
