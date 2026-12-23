"""Real HTTP request/log boundaries with synthetic input, without external calls."""

import logging
import socket
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from brain_shared.url_security import UrlSecurityError, validate_outbound_url
from fastapi.testclient import TestClient
from src import main
from src.ollama_client import _parse_task_result
from uvicorn.logging import AccessFormatter, DefaultFormatter

MARKER = "synthetic-private-input"
SIGNED_URL = f"https://example.invalid/{MARKER}?signature={MARKER}"


def test_worker_does_not_echo_invalid_body() -> None:
    response = TestClient(main.app).post("/infer", json=[SIGNED_URL])
    assert response.status_code == 422
    assert MARKER not in response.text


@pytest.mark.parametrize("exc", [ValueError(MARKER), httpx.ReadTimeout(SIGNED_URL)])
def test_worker_failure_hides_input(exc, monkeypatch, caplog, image_base64) -> None:
    monkeypatch.setattr(main, "MOCK", False)
    monkeypatch.setattr(main, "analyze", AsyncMock(side_effect=exc))
    response = TestClient(main.app).post(
        "/infer",
        json={"model": "m", "image_base64": image_base64, "instruction": SIGNED_URL},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "failed"
    assert response.json()["service"] == main.SERVICE
    assert response.json()["error"]
    assert MARKER not in response.text + caplog.text
    assert type(exc).__name__ in caplog.text


def test_malformed_vision_output_is_not_logged(caplog) -> None:
    caplog.set_level(logging.DEBUG)
    with pytest.raises(ValueError) as error:
        _parse_task_result("labels", f"[{MARKER}]")
    assert MARKER not in caplog.text + str(error.value)


@pytest.mark.parametrize("status", [200, 403])
def test_httpx_logs_method_and_status_only(status, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    transport = httpx.MockTransport(
        lambda _: httpx.Response(status, extensions={"reason_phrase": MARKER.encode()})
    )
    with httpx.Client(transport=transport) as client:
        client.get(SIGNED_URL)
    assert MARKER not in caplog.text
    assert "GET" in caplog.text and str(status) in caplog.text


@pytest.mark.parametrize(
    "name",
    ["redis.asyncio.connection", "httpcore.http11", "httpx.extra", "uvicorn.asgi"],
)
def test_transport_debug_and_exception_text_are_private(name, caplog) -> None:
    caplog.set_level(logging.DEBUG, logger=name)
    logger = logging.getLogger(name)
    logger.debug("debug %s", MARKER)
    try:
        raise RuntimeError(MARKER)
    except RuntimeError:
        logger.exception(SIGNED_URL)
    assert MARKER not in caplog.text


def test_server_formatters_cannot_reintroduce_request_data(caplog) -> None:
    caplog.set_level(logging.INFO)
    logging.getLogger("uvicorn.access").info(
        '%s - "%s %s HTTP/%s" %d', MARKER, "POST", SIGNED_URL, MARKER, 422
    )
    try:
        raise RuntimeError(MARKER)
    except RuntimeError:
        logging.getLogger("uvicorn.error").exception(
            "Failed %s", MARKER, extra={"color_message": MARKER}
        )
    access, error = caplog.records
    rendered = AccessFormatter(
        "%(client_addr)s %(request_line)s %(status_code)s", use_colors=False
    ).format(access)
    assert "POST" in rendered and "422" in rendered
    rendered += DefaultFormatter("%(message)s", use_colors=True).format(error)
    assert MARKER not in rendered + caplog.text


def test_server_events_keep_static_diagnostics(caplog) -> None:
    caplog.set_level(logging.INFO)
    logger = logging.getLogger("uvicorn.error")
    logger.info("Started server process [%d]", 123, extra={"color_message": MARKER})
    logger.info("Application startup complete.")
    try:
        raise RuntimeError(MARKER)
    except RuntimeError:
        logger.exception("Exception in ASGI application\n")
    assert "Started server process" in caplog.text
    assert "Application startup complete" in caplog.text
    assert "Exception in ASGI application" in caplog.text
    assert MARKER not in caplog.text


@pytest.mark.parametrize("username", ["name", "n%40me", "n\\ame"])
def test_credentials_rejected_even_for_trusted_hosts(username, monkeypatch) -> None:
    monkeypatch.setenv("SSRF_ALLOWED_HOSTS", "example.invalid")
    with pytest.raises(UrlSecurityError) as error:
        validate_outbound_url(f"https://{username}:{MARKER}@example.invalid/image")
    assert MARKER not in str(error.value)


@pytest.mark.parametrize("host", ["127.0.0.1", "10.0.0.8", "169.254.169.254", "[::1]"])
def test_private_addresses_have_no_global_exception(host, monkeypatch) -> None:
    # Older releases honored this variable. An exact trusted host is the only exception.
    monkeypatch.setenv("SSRF_ALLOW_PRIVATE_URLS", "true")
    monkeypatch.delenv("SSRF_ALLOWED_HOSTS", raising=False)
    with pytest.raises(UrlSecurityError, match="forbidden range"):
        validate_outbound_url(f"http://{host}/image")
    monkeypatch.setenv("SSRF_ALLOWED_HOSTS", host.strip("[]"))
    validate_outbound_url(f"http://{host}/image")


@pytest.mark.parametrize(
    "url",
    [
        f"{MARKER}://example.invalid/invalid-scheme",
        f"https://example.invalid:{MARKER}/invalid-port",
        f"https://[{MARKER}]/invalid-host",
        f"https://{MARKER}.invalid/unresolvable",
    ],
)
def test_url_errors_only_describe_static_reason(url, monkeypatch) -> None:
    monkeypatch.delenv("SSRF_ALLOWED_HOSTS", raising=False)
    monkeypatch.setattr(
        socket, "getaddrinfo", Mock(side_effect=socket.gaierror(MARKER))
    )
    with pytest.raises(UrlSecurityError) as error:
        validate_outbound_url(url, purpose="image_url")
    assert MARKER not in str(error.value)
    assert "image_url" in str(error.value)
