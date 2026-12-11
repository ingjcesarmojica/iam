"""
Módulo de Reconocimiento Facial para IAM.

Permite que IAM reconozca a las personas del hogar (adulto mayor, familiares,
cuidadores) usando OpenCV. Las caras registradas se guardan en el directorio
`instance/faces/` como archivos de imagen + metadatos JSON.

Funcionalidades:
- Registrar un rostro con nombre y parentesco
- Reconocer a una persona en una imagen
- Listar personas registradas
- Eliminar un registro facial
"""

from __future__ import annotations

import base64
import json
import logging
import os
import time
import uuid
from pathlib import Path

import cv2
import numpy as np

logger = logging.getLogger(__name__)

# Directorio donde se guardan los rostros registrados
FACES_DIR = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "instance", "faces"
)

# Clasificador Haar Cascade para detección de rostros
_CASCADE_PATH = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
_cascade = None


def _get_cascade():
    """Carga el clasificador de rostros (singleton)."""
    global _cascade
    if _cascade is None:
        try:
            _cascade = cv2.CascadeClassifier(_CASCADE_PATH)
            if _cascade.empty():
                logger.error("No se pudo cargar el clasificador Haar Cascade")
                _cascade = None
        except Exception as exc:
            logger.error("Error cargando clasificador: %s", exc)
            _cascade = None
    return _cascade


def _ensure_dir():
    """Crea el directorio de rostros si no existe."""
    Path(FACES_DIR).mkdir(parents=True, exist_ok=True)


def _face_encoding(imagen_bgr):
    """Extrae el encoding facial (vector de características) de un rostro.

    Usa un enfoque basado en histogramas de color y bordes para crear un
    vector de características estable. En producción se recomienda usar
    face_recognition (dlib) o DeepFace para mayor precisión.
    """
    try:
        # Redimensionar a tamaño estándar
        cara = cv2.resize(imagen_bgr, (128, 128))
        # Convertir a escala de grises
        gris = cv2.cvtColor(cara, cv2.COLOR_BGR2GRAY)
        # Aplicar ecualización de histograma para mejorar contraste
        gris = cv2.equalizeHist(gris)
        # Calcular histograma de gradientes (HOG simplificado)
        # Usamos LBP (Local Binary Pattern) simplificado
        lbp = np.zeros(256, dtype=np.float32)
        for i in range(1, gris.shape[0] - 1):
            for j in range(1, gris.shape[1] - 1):
                center = gris[i, j]
                code = 0
                code |= (gris[i-1, j-1] > center) << 7
                code |= (gris[i-1, j] > center) << 6
                code |= (gris[i-1, j+1] > center) << 5
                code |= (gris[i, j+1] > center) << 4
                code |= (gris[i+1, j+1] > center) << 3
                code |= (gris[i+1, j] > center) << 2
                code |= (gris[i+1, j-1] > center) << 1
                code |= (gris[i, j-1] > center) << 0
                lbp[code] += 1
        # Normalizar
        total = lbp.sum()
        if total > 0:
            lbp = lbp / total
        # Añadir histograma de color HSV
        hsv = cv2.cvtColor(cara, cv2.COLOR_BGR2HSV)
        hist_h = cv2.calcHist([hsv], [0], None, [32], [0, 180]).flatten()
        hist_s = cv2.calcHist([hsv], [1], None, [32], [0, 256]).flatten()
        hist_h = hist_h / (hist_h.sum() + 1e-6)
        hist_s = hist_s / (hist_s.sum() + 1e-6)
        # Concatenar características
        encoding = np.concatenate([lbp, hist_h, hist_s])
        return encoding.astype(np.float32)
    except Exception as exc:
        logger.error("Error calculando encoding facial: %s", exc)
        return None


def _cosine_similarity(a, b):
    """Similitud coseno entre dos vectores."""
    a = np.asarray(a, dtype=np.float32)
    b = np.asarray(b, dtype=np.float32)
    if a.shape != b.shape or a.size == 0:
        return 0.0
    dot = np.dot(a, b)
    norm_a = np.linalg.norm(a)
    norm_b = np.linalg.norm(b)
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return float(dot / (norm_a * norm_b))


def detectar_rostros(imagen_bytes):
    """Detecta rostros en una imagen. Devuelve lista de (x, y, w, h)."""
    cascade = _get_cascade()
    if cascade is None:
        return []
    try:
        # Decodificar imagen
        nparr = np.frombuffer(imagen_bytes, np.uint8)
        img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        if img is None:
            return []
        gris = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        rostros = cascade.detectMultiScale(
            gris, scaleFactor=1.1, minNeighbors=5, minSize=(60, 60)
        )
        return [(int(x), int(y), int(w), int(h)) for (x, y, w, h) in rostros]
    except Exception as exc:
        logger.error("Error detectando rostros: %s", exc)
        return []


def registrar_rostro(imagen_bytes, nombre, parentesco="", telefono=""):
    """Registra un rostro con nombre y parentesco.

    Devuelve (True, id) o (False, error).
    """
    _ensure_dir()
    try:
        nparr = np.frombuffer(imagen_bytes, np.uint8)
        img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        if img is None:
            return False, "No se pudo decodificar la imagen."

        rostros = detectar_rostros(imagen_bytes)
        if not rostros:
            return False, "No se detectó ningún rostro en la imagen. Asegúrese de que la cara esté bien iluminada y de frente."

        # Usar el rostro más grande
        x, y, w, h = max(rostros, key=lambda r: r[2] * r[3])
        cara = img[y:y+h, x:x+w]

        encoding = _face_encoding(cara)
        if encoding is None:
            return False, "No se pudo extraer las características faciales."

        # Guardar encoding como base64
        encoding_b64 = base64.b64encode(encoding.tobytes()).decode("ascii")

        face_id = uuid.uuid4().hex[:12]
        registro = {
            "id": face_id,
            "nombre": nombre.strip()[:60],
            "parentesco": parentesco.strip()[:40],
            "telefono": telefono.strip()[:20],
            "encoding": encoding_b64,
            "creado_en": time.time(),
        }

        # Guardar metadatos
        meta_path = os.path.join(FACES_DIR, f"{face_id}.json")
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(registro, f, ensure_ascii=False, indent=2)

        # Guardar imagen de referencia
        img_path = os.path.join(FACES_DIR, f"{face_id}.jpg")
        cv2.imwrite(img_path, cara)

        logger.info("Rostro registrado: %s (%s)", registro["nombre"], face_id)
        return True, face_id
    except Exception as exc:
        logger.error("Error registrando rostro: %s", exc)
        return False, f"Error al registrar el rostro: {str(exc)}"


def reconocer_rostro(imagen_bytes, umbral=0.55):
    """Reconoce a una persona en una imagen.

    Devuelve (True, persona_dict) o (False, None).
    """
    _ensure_dir()
    try:
        rostros = detectar_rostros(imagen_bytes)
        if not rostros:
            return False, None

        nparr = np.frombuffer(imagen_bytes, np.uint8)
        img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        if img is None:
            return False, None

        # Cargar todos los rostros registrados
        personas = []
        for fname in os.listdir(FACES_DIR):
            if not fname.endswith(".json"):
                continue
            try:
                with open(os.path.join(FACES_DIR, fname), "r", encoding="utf-8") as f:
                    data = json.load(f)
                if data.get("encoding"):
                    enc = np.frombuffer(
                        base64.b64decode(data["encoding"]), dtype=np.float32
                    )
                    personas.append((data, enc))
            except Exception as exc:
                logger.warning("Error cargando rostro %s: %s", fname, exc)

        if not personas:
            return False, None

        # Para cada rostro detectado, comparar con los registrados
        mejor_persona = None
        mejor_similitud = 0.0

        for (x, y, w, h) in rostros:
            cara = img[y:y+h, x:x+w]
            encoding = _face_encoding(cara)
            if encoding is None:
                continue

            for data, enc_reg in personas:
                sim = _cosine_similarity(encoding, enc_reg)
                if sim > mejor_similitud:
                    mejor_similitud = sim
                    mejor_persona = data

        if mejor_persona and mejor_similitud >= umbral:
            return True, {
                "id": mejor_persona.get("id", ""),
                "nombre": mejor_persona.get("nombre", ""),
                "parentesco": mejor_persona.get("parentesco", ""),
                "telefono": mejor_persona.get("telefono", ""),
                "similitud": round(mejor_similitud, 3),
            }

        return False, None
    except Exception as exc:
        logger.error("Error reconociendo rostro: %s", exc)
        return False, None


def listar_personas():
    """Lista todas las personas registradas."""
    _ensure_dir()
    personas = []
    for fname in os.listdir(FACES_DIR):
        if not fname.endswith(".json"):
            continue
        try:
            with open(os.path.join(FACES_DIR, fname), "r", encoding="utf-8") as f:
                data = json.load(f)
            personas.append({
                "id": data.get("id", ""),
                "nombre": data.get("nombre", ""),
                "parentesco": data.get("parentesco", ""),
                "telefono": data.get("telefono", ""),
                "creado_en": data.get("creado_en", 0),
            })
        except Exception:
            continue
    return personas


def eliminar_persona(persona_id):
    """Elimina un registro facial."""
    _ensure_dir()
    try:
        meta_path = os.path.join(FACES_DIR, f"{persona_id}.json")
        img_path = os.path.join(FACES_DIR, f"{persona_id}.jpg")
        if os.path.exists(meta_path):
            os.remove(meta_path)
        if os.path.exists(img_path):
            os.remove(img_path)
        return True, "Persona eliminada."
    except Exception as exc:
        return False, f"Error al eliminar: {str(exc)}"


def disponible():
    """Verifica si el módulo de reconocimiento facial está disponible."""
    try:
        import cv2  # noqa: F401
        return True
    except ImportError:
        return False