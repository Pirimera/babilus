"""Standard worker HTTP response envelopes."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from functools import wraps
from typing import Any

logger = logging.getLogger(__name__)

Inference = Callable[[dict[str, object]], Awaitable[dict[str, object]]]

# Use names to avoid importing optional clients in CPU-only worker images.
_FAILURE_TYPES = {
    "CalledProcessError",
    "ConnectError",
    "ConnectTimeout",
    "FileNotFoundError",
    "HTTPStatusError",
    "MediaTooLargeError",
    "ReadTimeout",
    "TimeoutError",
    "UrlSecurityError",
    "ValueError",
}


def completed(service: str, **fields: Any) -> dict[str, Any]:
    return {"status": "completed", "service": service, **fields}


def failed(service: str, error: str, **fields: Any) -> dict[str, Any]:
    return {"status": "failed", "service": service, "error": error, **fields}


class InferenceFailure(Exception):
    """A safe reason for both JSON and streaming transports."""


@contextmanager
def inference_boundary() -> Iterator[None]:
    """Translate provider failures while letting cancellation pass through."""
    try:
        yield
    except Exception as exc:
        kind = type(exc).__name__
        raise InferenceFailure(kind if kind in _FAILURE_TYPES else "other") from exc


def inference_errors(service: str) -> Callable[[Inference], Inference]:
    """Keep raw HTTP errors, subprocess arguments and input outside failure envelopes."""

    def decorate(infer: Inference) -> Inference:
        @wraps(infer)
        async def run(payload: dict[str, object]) -> dict[str, object]:
            try:
                with inference_boundary():
                    return await infer(payload)
            except InferenceFailure as exc:
                logger.warning("Inference failed service=%s reason=%s", service, str(exc))
                return failed(service, "Inference failed")

        return run

    return decorate


def mock_completed(service: str, **fields: Any) -> dict[str, Any]:
    return completed(service, mock=True, **fields)
