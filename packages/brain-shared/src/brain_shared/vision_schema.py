"""Strict output contract shared by the VLM worker and vision providers."""

from __future__ import annotations

import json
import re
from typing import Any

from .worker_json import decode_worker_document

MAX_LABELS = 15
VisionPayload = list[dict[str, Any]] | dict[str, Any]
_JSON_FENCE = re.compile(
    r"```(?:json)?[ \t]*\r?\n(.*?)\r?\n```", re.IGNORECASE | re.DOTALL
)


def _moderation(value: object) -> dict[str, Any]:
    if not isinstance(value, dict) or value.keys() - {"safe", "categories"}:
        raise ValueError("Invalid moderation object")
    safe = value.get("safe")
    categories = value.get("categories", {})
    if isinstance(safe, bool) and isinstance(categories, dict):
        _validate_categories(categories)
        return {"safe": safe, "categories": categories}
    raise ValueError("Invalid moderation decision")


def _validate_categories(categories: dict[str, Any]) -> None:
    # Categories are open-ended. Reject invalid Unicode and non-finite numbers
    # anywhere in them before the response is cached or serialized for delivery.
    try:
        encoded = json.dumps(categories, allow_nan=False, ensure_ascii=False)
        encoded.encode()
        if "\\u0000" in encoded:  # PostgreSQL jsonb cannot store a NUL.
            raise ValueError("Invalid moderation categories")
    except (ValueError, TypeError, RecursionError, OverflowError):
        raise ValueError("Invalid moderation categories") from None


def _label(item: object) -> dict[str, Any]:
    if not isinstance(item, dict) or item.keys() - {"name", "confidence"}:
        raise ValueError("Invalid label object")
    name = item.get("name")
    if not isinstance(name, str) or not name.strip() or "\x00" in name:
        raise ValueError("Invalid label name")
    try:
        name.encode()
    except UnicodeEncodeError:
        raise ValueError("Invalid label name") from None
    normalized: dict[str, Any] = {"name": name.strip()}
    if "confidence" in item:
        score = item["confidence"]
        if type(score) not in (int, float) or not 0 <= score <= 1:
            raise ValueError("Invalid label confidence")
        normalized["confidence"] = score
    return normalized


def validate_vision_payload(task: str, value: object) -> VisionPayload:
    """Validate the complete payload before any filtering or deduplication."""
    if task == "moderation":
        return _moderation(value)
    if task == "labels" and isinstance(value, list) and len(value) <= MAX_LABELS:
        return [_label(item) for item in value]
    raise ValueError("Invalid vision payload")


def parse_vision_json(task: str, text: str) -> VisionPayload:
    """Accept one complete JSON document, optionally fenced by the model."""
    content = text.strip() if isinstance(text, str) else ""
    if not content:
        raise ValueError("Invalid vision JSON")
    fence = _JSON_FENCE.fullmatch(content)
    payload = decode_worker_document(fence.group(1) if fence else content)
    return validate_vision_payload(task, payload)
