"""Index of public figures and matching by face embedding."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

import numpy as np

logger = logging.getLogger(__name__)

# Vectors of another model are not comparable. Rebuild the index after a change.
ENGINE = "sface-2021dec"
_EMPTY: dict[str, Any] = {"version": 1, "engine": ENGINE, "entries": []}
_INDEX_CACHE: dict[str, Any] | None = None
# The model authors use 0.363 for one comparison. A photo is compared with every
# entry and a wrong name is worse than none, so ask for more.
_MATCH_THRESHOLD = float(os.environ.get("FACE_MATCH_THRESHOLD", "0.5"))


def _data_dir() -> Path:
    return Path(os.environ.get("FACE_DATA_DIR", "/data/face"))


def index_file() -> Path:
    return _data_dir() / "tr-celebrity-index" / "index.json"


def _read(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return _EMPTY
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.warning("Failed to load celebrity index")
        return _EMPTY
    if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
        logger.warning("Invalid celebrity index")
        return _EMPTY
    if data.get("engine") != ENGINE:
        logger.warning("Celebrity index was built for another model. Rebuild it")
        return _EMPTY
    return data


def load_index(*, force: bool = False) -> dict[str, Any]:
    global _INDEX_CACHE
    if _INDEX_CACHE is None or force:
        _INDEX_CACHE = _read(index_file())
    return _INDEX_CACHE


def has_entries() -> bool:
    return bool(load_index()["entries"])


def match_embedding(query: np.ndarray) -> dict[str, object] | None:
    best_entry: dict[str, Any] | None = None
    best_score = -1.0
    for entry in load_index()["entries"]:
        if not isinstance(entry, dict):
            continue
        embeddings = entry.get("embeddings")
        if not isinstance(embeddings, list):
            continue
        for raw in embeddings:
            if not isinstance(raw, list) or len(raw) != query.size:
                continue
            score = float(np.dot(query, np.asarray(raw, dtype=np.float32)))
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
