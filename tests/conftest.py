"""Configuración de pytest para IAM."""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# Entorno determinista y sin secretos reales para las pruebas.
os.environ.setdefault("SECRET_KEY", "test-secret-key-not-for-production")
os.environ.setdefault("SESSION_COOKIE_SECURE", "0")
os.environ.setdefault("ADMIN_TOKEN", "test-admin-token")
os.environ.setdefault("FLASK_DEBUG", "0")
os.environ.setdefault("LLM_PROVIDER_CHAIN", "openrouter,gemini,groq")
