"""Lightweight face embeddings for F1 celebrity index (InsightFace/AuraFace in F2)."""

from __future__ import annotations

import cv2
import numpy as np

_EMBED_SIZE = (64, 64)


def compute_embedding(face_bgr: np.ndarray) -> np.ndarray:
    if face_bgr.size == 0:
        raise ValueError("empty face crop")
    gray = cv2.cvtColor(face_bgr, cv2.COLOR_BGR2GRAY)
    resized = cv2.resize(gray, _EMBED_SIZE, interpolation=cv2.INTER_AREA)
    vector = resized.astype(np.float32).reshape(-1)
    norm = float(np.linalg.norm(vector))
    if norm < 1e-8:
        raise ValueError("degenerate face embedding")
    return vector / norm


def cosine_similarity(left: np.ndarray, right: np.ndarray) -> float:
    return float(np.dot(left, right))
