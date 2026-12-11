import re

import app as iam_app


def _client():
    iam_app.app.config.update(TESTING=True)
    return iam_app.app.test_client()


def _uid(client):
    with client.session_transaction() as sess:
        return (sess.get("call_state") or {}).get("user_id")


def test_inicio_y_saludo():
    client = _client()
    assert client.get("/").status_code == 200
    resp = client.post("/api/chat", json={"action": "nueva_llamada"})
    assert resp.status_code == 200
    data = resp.get_json()
    assert "Hola" in data["response"]
    assert data["end_call"] is False


def test_detecta_nombre_en_conversacion():
    client = _client()
    client.post("/api/chat", json={"action": "nueva_llamada"})
    resp = client.post("/api/chat", json={"message": "me llamo Ana"})
    assert resp.status_code == 200
    perfil = client.get("/api/profile").get_json()
    assert perfil["nombre"] == "Ana"


def test_perfil_actualiza_ciudad():
    client = _client()
    client.post("/api/profile", json={"nombre": "Luis", "ciudad": "Medellín"})
    perfil = client.get("/api/profile").get_json()
    assert perfil["nombre"] == "Luis"
    assert perfil["ciudad"] == "Medellín"


def test_medicion_por_chat():
    client = _client()
    client.post("/api/profile", json={"nombre": "Ana", "ciudad": "Cali"})
    resp = client.post("/api/chat", json={"message": "mi presión está en 120 sobre 80"})
    assert resp.status_code == 200
    assert "120/80" in resp.get_json()["response"]


def test_listar_recordatorios_sin_datos():
    client = _client()
    client.post("/api/profile", json={"nombre": "Ana", "ciudad": "Cali"})
    resp = client.post("/api/chat", json={"message": "¿qué recordatorios tengo?"})
    assert resp.status_code == 200
    assert "recordatorio" in resp.get_json()["response"].lower()


def test_medicion_pide_nombre_si_falta():
    client = _client()
    client.post("/api/chat", json={"action": "nueva_llamada"})
    resp = client.post("/api/chat", json={"message": "mi glucosa es 110"})
    assert resp.status_code == 200
    assert "nombre" in resp.get_json()["response"].lower()


def test_sesion_asigna_uid_estable():
    client = _client()
    client.get("/api/profile")
    uid1 = _uid(client)
    assert re.fullmatch(r"[0-9a-f]{32}", uid1 or "")
    client.post("/api/chat", json={"action": "nueva_llamada"})
    assert _uid(client) == uid1


def test_sesiones_distintas_no_comparten_uid():
    a = _client()
    b = _client()
    a.get("/api/profile")
    b.get("/api/profile")
    assert _uid(a) and _uid(b)
    assert _uid(a) != _uid(b)


def test_headers_de_seguridad():
    resp = _client().get("/")
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.headers["X-Frame-Options"] == "DENY"
    assert "default-src 'self'" in resp.headers["Content-Security-Policy"]


def test_conocimiento_requiere_token():
    client = _client()
    resp = client.post("/api/knowledge/delete", json={"source": "x.pdf"})
    assert resp.status_code == 401
    resp_ok = client.post(
        "/api/knowledge/delete",
        json={"source": "x.pdf"},
        headers={"X-Admin-Token": "test-admin-token"},
    )
    # Con token pasa la autenticación; sin RAG/Pinecone puede dar 404.
    assert resp_ok.status_code in (200, 404, 503)


def test_health_no_expone_secretos():
    data = _client().get("/api/health").get_json()
    assert data["status"] == "healthy"
    assert "llm_providers" in data
    assert "OPENROUTER_API_KEY" not in data
