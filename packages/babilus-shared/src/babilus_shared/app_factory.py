"""FastAPI scaffold shared by inference workers."""

from __future__ import annotations

import inspect
import logging
import os
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from . import safe_logging as _logging

ReadyFn = Callable[[], dict[str, object] | Awaitable[dict[str, object]]]


def env_flag(name: str, *, default: str = "true") -> bool:
    return os.environ.get(name, default).strip().lower() in ("1", "true", "yes")


def configure_logging() -> None:
    _logging.configure_transport_logging()
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "info").upper())


def create_worker_app(
    *,
    service: str,
    mock_env: str,
    ready_extra: ReadyFn | None = None,
) -> tuple[FastAPI, bool]:
    configure_logging()
    mock = env_flag(mock_env)

    app = FastAPI(title=f"babilus-{service}")

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, _exc: RequestValidationError) -> JSONResponse:
        # FastAPI's default errors contain the rejected value, including raw media.
        return JSONResponse(status_code=422, content={"detail": "Invalid worker request"})

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": service}

    @app.get("/ready")
    async def ready() -> dict[str, object]:
        body: dict[str, object] = {"ready": True, "mock": mock}
        if ready_extra is not None:
            extra = ready_extra()
            if inspect.isawaitable(extra):
                extra = await extra
            if isinstance(extra, dict):
                body.update(extra)
        return body

    return app, mock
