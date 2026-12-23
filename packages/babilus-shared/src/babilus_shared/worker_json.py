"""Strict JSON decoding at model, worker and cache boundaries."""

from __future__ import annotations

import json
from typing import Any


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def decode_worker_document(raw: str | bytes) -> Any:
    """Decode one document without silently dropping contradictory values."""
    try:
        return json.loads(raw, object_pairs_hook=_unique_object)
    except (ValueError, RecursionError):
        raise ValueError("Invalid worker JSON") from None
