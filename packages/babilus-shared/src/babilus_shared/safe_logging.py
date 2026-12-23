"""Allow only static diagnostics and HTTP method/status from transport logs."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

_TRANSPORTS = {"httpx", "httpcore", "redis", "uvicorn"}
_METHODS = {"GET", "HEAD", "POST", "PUT", "DELETE", "PATCH", "OPTIONS"}
_SERVER_EVENTS = (
    "Started server process",
    "Waiting for application startup",
    "Application startup complete",
    "Application startup failed",
    "Uvicorn running",
    "Exception in ASGI application",
    "Exception in 'lifespan' protocol",
    "Invalid HTTP request received",
    "Exceeded concurrency limit",
    "Shutting down",
    "Waiting for application shutdown",
    "Application shutdown complete",
    "Application shutdown failed",
    "Finished server process",
)


def _sanitize(record: logging.LogRecord) -> None:
    family = record.name.partition(".")[0]
    if family not in _TRANSPORTS:
        return

    # Exception chains and tracebacks can include full requests or response bodies.
    record.exc_info = record.exc_text = record.stack_info = None
    args = record.args
    if record.name in {"httpx", "uvicorn.access"}:
        method, status = "-", 0
        if isinstance(args, tuple) and len(args) == 5:
            # HTTPX: method, URL, version, status, phrase. Uvicorn: peer, method,
            # request target, version, status. Treat unknown shapes as opaque.
            offset = 1 if record.name == "uvicorn.access" else 0
            candidate, code = args[offset], args[offset + 3]
            if isinstance(candidate, str) and candidate in _METHODS:
                method = candidate
            if isinstance(code, int) and 100 <= code <= 599:
                status = int(code)
        if record.name == "uvicorn.access":
            # AccessFormatter requires the five positional fields even without a URL.
            record.msg = '%s - "%s %s HTTP/%s" %d'
            record.args = ("-", method, "-", "-", status)
        else:
            record.msg = "HTTP request method=%s status=%d"
            record.args = (method, status)
    elif record.name == "uvicorn.error":
        # Keep only known event names, never a bind address, exception or message suffix.
        msg = record.msg if isinstance(record.msg, str) else ""
        fallback = "Server error" if record.levelno >= logging.ERROR else "Server event"
        record.msg = next((event for event in _SERVER_EVENTS if msg.startswith(event)), fallback)
        record.args = ()
    else:
        record.name = family
        record.msg = "Transport event"
        record.args = ()


def _strip_color_message(record: logging.LogRecord) -> bool:
    # Uvicorn appends this alternative format string via extra after record creation.
    record.__dict__.pop("color_message", None)
    return True


class _TransportLogFactory:
    def __init__(self, previous: Callable[..., logging.LogRecord]) -> None:
        self.previous = previous

    def __call__(self, *args: Any, **kwargs: Any) -> logging.LogRecord:
        record = self.previous(*args, **kwargs)
        _sanitize(record)
        return record


def configure_transport_logging() -> None:
    """Protect child loggers and non-propagating server handlers before formatting."""
    previous = logging.getLogRecordFactory()
    if isinstance(previous, _TransportLogFactory):
        return
    logging.setLogRecordFactory(_TransportLogFactory(previous))
    logging.getLogger("uvicorn.error").addFilter(_strip_color_message)
