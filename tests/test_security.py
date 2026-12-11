from flask import Flask, jsonify

import security
from security import rate_limit


def _cliente():
    app = Flask(__name__)
    app.secret_key = "test"

    @app.route("/limitado")
    @rate_limit(2, 60)
    def limitado():
        return jsonify({"ok": True})

    return app.test_client()


def test_rate_limit_bloquea_tercera_llamada():
    security._limiter.clear()
    client = _cliente()
    assert client.get("/limitado").status_code == 200
    assert client.get("/limitado").status_code == 200
    tercera = client.get("/limitado")
    assert tercera.status_code == 429
    assert "Retry-After" in tercera.headers
