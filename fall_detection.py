"""
Módulo de Detección de Caídas para IAM.

Implementa detección de caídas usando visión por computadora (OpenCV).
Analiza frames de video para detectar cambios bruscos en la posición
corporal que indiquen una posible caída.

Características:
- Detección de caídas por análisis de movimiento y postura
- Cancelación por voz ("Estoy bien") para reducir falsas alarmas
- Alerta automática con captura de pantalla
- Procesamiento local (privacidad: no envía video crudo a la nube)
"""

from __future__ import annotations

import base64
import logging
import os
import time
from pathlib import Path

import cv2
import numpy as np

logger = logging.getLogger(__name__)

# Directorio para capturas de caídas
FALLS_DIR = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "instance", "falls"
)

# Umbrales de detección
FALL_ACCELERATION_THRESHOLD = 2.5  # Cambio brusco de posición
FALL_ASPECT_RATIO_THRESHOLD = 0.5  # Relación ancho/alto del cuerpo
FALL_MIN_DURATION = 0.5  # Segundos mínimos para considerar caída
FALL_CONFIRM_WINDOW = 3.0  # Ventana para cancelar por voz


class FallDetector:
    """Detector de caídas basado en análisis de frames de video."""

    def __init__(self):
        self._prev_centroid = None
        self._prev_time = None
        self._fall_start_time = None
        self._fall_detected = False
        self._last_frame = None
        self._motion_history = []

    def _ensure_dir(self):
        Path(FALLS_DIR).mkdir(parents=True, exist_ok=True)

    def _detect_person(self, frame):
        """Detecta la persona en el frame usando sustracción de fondo."""
        try:
            # Convertir a escala de grises
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            # Aplicar desenfoque para reducir ruido
            gray = cv2.GaussianBlur(gray, (21, 21), 0)

            # Si no hay frame anterior, inicializar
            if not hasattr(self, '_background'):
                self._background = gray.copy().astype("float")
                return None

            # Actualizar fondo (promedio ponderado)
            cv2.accumulateWeighted(gray, self._background, 0.5)

            # Diferencia entre frame actual y fondo
            diff = cv2.absdiff(gray, cv2.convertScaleAbs(self._background))
            thresh = cv2.threshold(diff, 25, 255, cv2.THRESH_BINARY)[1]
            thresh = cv2.dilate(thresh, None, iterations=2)

            # Encontrar contornos
            contours, _ = cv2.findContours(
                thresh.copy(), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
            )

            # Seleccionar el contorno más grande (la persona)
            if not contours:
                return None

            largest = max(contours, key=cv2.contourArea)
            if cv2.contourArea(largest) < 5000:  # Área mínima
                return None

            x, y, w, h = cv2.boundingRect(largest)
            return {
                "bbox": (x, y, w, h),
                "centroid": (x + w // 2, y + h // 2),
                "aspect_ratio": w / h if h > 0 else 0,
                "area": cv2.contourArea(largest),
            }
        except Exception as exc:
            logger.error("Error detectando persona: %s", exc)
            return None

    def process_frame(self, frame):
        """Procesa un frame de video. Devuelve (caida_detectada, info)."""
        if frame is None:
            return False, None

        self._last_frame = frame.copy()
        person = self._detect_person(frame)
        if person is None:
            return False, None

        now = time.time()
        info = {"person": person, "fall": False, "elapsed": 0}

        # Calcular velocidad de movimiento
        if self._prev_centroid is not None and self._prev_time is not None:
            dt = now - self._prev_time
            if dt > 0:
                dx = person["centroid"][0] - self._prev_centroid[0]
                dy = person["centroid"][1] - self._prev_centroid[1]
                velocity = np.sqrt(dx**2 + dy**2) / dt

                # Detectar caída: movimiento brusco + cambio de aspecto
                aspect_change = abs(person["aspect_ratio"] - 0.4)  # 0.4 = de pie
                is_fall = (
                    velocity > FALL_ACCELERATION_THRESHOLD
                    and person["aspect_ratio"] > FALL_ASPECT_RATIO_THRESHOLD
                )

                info["velocity"] = velocity
                info["aspect_ratio"] = person["aspect_ratio"]

                if is_fall:
                    if self._fall_start_time is None:
                        self._fall_start_time = now
                        logger.info("Posible caída detectada (velocidad=%.1f)", velocity)
                    elif now - self._fall_start_time >= FALL_MIN_DURATION:
                        self._fall_detected = True
                        info["fall"] = True
                        info["elapsed"] = now - self._fall_start_time
                        self._save_capture(frame)
                        return True, info
                else:
                    self._fall_start_time = None
        else:
            info["velocity"] = 0

        self._prev_centroid = person["centroid"]
        self._prev_time = now

        return False, info

    def _save_capture(self, frame):
        """Guarda una captura de la caída (solo local, privacidad)."""
        self._ensure_dir()
        try:
            timestamp = int(time.time())
            path = os.path.join(FALLS_DIR, f"fall_{timestamp}.jpg")
            cv2.imwrite(path, frame)
            logger.info("Captura de caída guardada: %s", path)
            return path
        except Exception as exc:
            logger.error("Error guardando captura: %s", exc)
            return None

    def cancel_fall(self):
        """Cancela la alerta de caída (cuando el usuario dice 'Estoy bien')."""
        self._fall_detected = False
        self._fall_start_time = None
        logger.info("Alerta de caída cancelada por voz")
        return True

    def reset(self):
        """Reinicia el detector."""
        self._prev_centroid = None
        self._prev_time = None
        self._fall_start_time = None
        self._fall_detected = False
        self._last_frame = None
        if hasattr(self, '_background'):
            del self._background

    def get_last_capture_base64(self):
        """Devuelve la última captura en base64 (para enviar al cuidador)."""
        if self._last_frame is None:
            return None
        try:
            _, buffer = cv2.imencode(".jpg", self._last_frame)
            return base64.b64encode(buffer).decode("ascii")
        except Exception:
            return None


# Instancia global del detector
_detector = FallDetector()


def detectar_caida(frame_bytes):
    """Detecta una caída en un frame de video (bytes).

    Devuelve (caida_detectada, info_dict).
    """
    try:
        nparr = np.frombuffer(frame_bytes, np.uint8)
        frame = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        if frame is None:
            return False, None
        return _detector.process_frame(frame)
    except Exception as exc:
        logger.error("Error en detección de caída: %s", exc)
        return False, None


def cancelar_alerta():
    """Cancela la alerta de caída."""
    return _detector.cancel_fall()


def disponible():
    """Verifica si la detección de caídas está disponible."""
    try:
        import cv2  # noqa: F401
        return True
    except ImportError:
        return False