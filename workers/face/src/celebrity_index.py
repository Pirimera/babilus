"""TR celebrity index loader and matcher."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from src.embedding import compute_embedding, cosine_similarity

logger = logging.getLogger(__name__)

_INDEX_CACHE: dict[str, Any] | None = None
_MATCH_THRESHOLD = float(os.environ.get("FACE_MATCH_THRESHOLD", "0.92"))


def _data_dir() -> Path:
    return Path(os.environ.get("FACE_DATA_DIR", "/data/face"))


def index_file() -> Path:
    return _data_dir() / "tr-celebrity-index" / "index.json"


def load_index(*, force: bool = False) -> dict[str, Any]:
    global _INDEX_CACHE
    if _INDEX_CACHE is not None and not force:
        return _INDEX_CACHE

    path = index_file()
    if not path.is_file():
        _INDEX_CACHE = {"version": 1, "entries": []}
        return _INDEX_CACHE

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        logger.warning("Failed to load celebrity index")
        _INDEX_CACHE = {"version": 1, "entries": []}
        return _INDEX_CACHE

    if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
        _INDEX_CACHE = {"version": 1, "entries": []}
        return _INDEX_CACHE

    _INDEX_CACHE = data
    return _INDEX_CACHE


def match_face_crop(face_bgr: np.ndarray) -> dict[str, object] | None:
    entries = load_index().get("entries", [])
    if not entries:
        return None

    try:
        query = compute_embedding(face_bgr)
    except ValueError:
        return None

    best_entry: dict[str, Any] | None = None
    best_score = -1.0
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        embeddings = entry.get("embeddings")
        if not isinstance(embeddings, list):
            continue
        for raw in embeddings:
            if not isinstance(raw, list) or not raw:
                continue
            score = cosine_similarity(query, np.asarray(raw, dtype=np.float32))
            if score > best_score:
                best_score = score
                best_entry = entry

    if best_entry is None or best_score < _MATCH_THRESHOLD:
        return None

    return {
        "id": str(best_entry.get("id", "")),
        "name": str(best_entry.get("name", best_entry.get("id", ""))),
        "confidence": round(best_score * 100, 1),
    }


def detect_largest_face(image_bgr: np.ndarray) -> np.ndarray | None:
    cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
    regions = cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=4, minSize=(32, 32))
    if len(regions) == 0:
        return None
    x, y, w, h = max(regions, key=lambda item: item[2] * item[3])
    return image_bgr[y : y + h, x : x + w]
