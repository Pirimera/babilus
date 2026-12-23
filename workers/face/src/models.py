"""OpenCV face detection (YuNet) and recognition (SFace)."""

from __future__ import annotations

import os
import threading
from functools import cache
from pathlib import Path

import cv2
import numpy as np

_DIR = Path(os.environ.get("FACE_MODEL_DIR", Path(__file__).parents[1] / "models"))
# Faces stay detectable at this size and a 50 MP photo costs no more than a small one.
_MAX_SIDE = 1920
_MIN_SCORE = 0.7
_OVERLAP = 0.3

# Both networks own mutable state.
_LOCK = threading.Lock()


@cache
def _detector() -> cv2.FaceDetectorYN:
    path = str(_DIR / "face_detection_yunet_2023mar.onnx")
    return cv2.FaceDetectorYN.create(path, "", (320, 320), _MIN_SCORE, _OVERLAP)


@cache
def _recognizer() -> cv2.FaceRecognizerSF:
    path = str(_DIR / "face_recognition_sface_2021dec.onnx")
    return cv2.FaceRecognizerSF.create(path, "")


def load() -> None:
    """Fail when a model file is missing or damaged."""
    with _LOCK:
        _detector()
        _recognizer()


def detect(image: np.ndarray) -> np.ndarray:
    """One row per face in image pixels: box, five landmarks and score."""
    height, width = image.shape[:2]
    scale = min(1.0, _MAX_SIDE / max(height, width))
    size = (max(1, round(width * scale)), max(1, round(height * scale)))
    small = image
    if scale < 1:
        small = cv2.resize(image, size, interpolation=cv2.INTER_AREA)
    with _LOCK:
        detector = _detector()
        detector.setInputSize(size)
        _, faces = detector.detect(small)
    if faces is None:
        return np.empty((0, 15), dtype=np.float32)
    faces[:, :14] /= scale
    # Very narrow images can produce infinite coordinates.
    return faces[np.isfinite(faces).all(axis=1)]


def embed(image: np.ndarray, face: np.ndarray) -> np.ndarray:
    """Align one detected face by its landmarks and return a unit vector."""
    with _LOCK:
        recognizer = _recognizer()
        crop = recognizer.alignCrop(image, face)
        vector = recognizer.feature(crop).reshape(-1).copy()
    norm = float(np.linalg.norm(vector))
    if not np.isfinite(norm) or norm < 1e-8:
        raise ValueError("degenerate face embedding")
    return vector / norm
