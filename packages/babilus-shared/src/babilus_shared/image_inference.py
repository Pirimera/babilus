"""Admission and payload checks shared by image inference workers."""

from __future__ import annotations

import os

from fastapi import FastAPI

from . import async_process as _process
from .media import MAX_IMAGE_BYTES


def guard(app: FastAPI, service: str) -> None:
    # Base64 expands each three-byte block to four characters. Reserve room for
    # instructions and metadata without allowing unbounded JSON before validation.
    app.add_middleware(
        _process.InferenceGuard,
        service=service,
        concurrency=int(os.getenv("IMAGE_INFERENCE_CONCURRENCY", "2")),
        timeout=float(os.getenv("IMAGE_INFERENCE_TIMEOUT_SECONDS", "120")),
        max_body_bytes=4 * ((MAX_IMAGE_BYTES + 2) // 3) + 128 * 1024,
    )


def encoded_image(payload: dict[str, object]) -> str:
    encoded = payload.get("image_base64")
    if not isinstance(encoded, str) or not encoded:
        raise ValueError("An encoded image is required")
    return encoded
