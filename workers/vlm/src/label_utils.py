"""Normalize VLM label output — dedupe, confidence filter, cap."""

from __future__ import annotations

import os
import re
from typing import Any

MIN_CONFIDENCE = float(os.environ.get("VLM_MIN_LABEL_CONFIDENCE", "0.35"))
MAX_LABELS = int(os.environ.get("VLM_MAX_LABELS", "15"))


def _normalize_key(name: str) -> str:
    cleaned = re.sub(r"\s+", " ", name.strip().casefold())
    return re.sub(r"[^\w\s]", "", cleaned) or cleaned


def normalize_labels(raw: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Filter validated labels, preserving missing scores and preferring known ones."""
    best: dict[str, dict[str, Any]] = {}

    for item in raw:
        confidence = item.get("confidence")
        if confidence is not None and confidence < MIN_CONFIDENCE:
            continue

        key = _normalize_key(item["name"])
        existing = best.get(key)
        if existing is None or item.get("confidence", -1) > existing.get(
            "confidence", -1
        ):
            best[key] = item

    ordered = sorted(
        best.values(), key=lambda entry: entry.get("confidence", -1), reverse=True
    )
    return [
        {**item, "confidence": round(item["confidence"], 3)}
        if "confidence" in item
        else item
        for item in ordered[:MAX_LABELS]
    ]
