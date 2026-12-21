"""Run the same HTTP contract from each worker's own Python environment."""

import importlib
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from src import main

ROLE = Path.cwd().name
SERVICE = f"{ROLE}-service"
MOCK_ENV = ROLE.upper().replace("-", "_") + "_MOCK"
PRIVATE_PROMPT = "synthetic-private-prompt"


@dataclass(frozen=True)
class Case:
    endpoint: str
    mock: bool
    installed: bool = True
    prompt: bool = False

    def name(self) -> str:
        mode = "mock" if self.mock else "production"
        detail = "-prompt" if self.prompt else ""
        if not self.installed:
            detail = "-missing-engine"
        return f"{ROLE}-{self.endpoint}-{mode}{detail}"


def cases() -> Iterator[Case]:
    modes = (True, False) if ROLE == "image-gen" else (True,)
    for mock in modes:
        yield Case("health", mock)
        yield Case("ready", mock)
        yield Case("infer", mock)
        if ROLE == "image-gen":
            yield Case("infer", mock, prompt=True)
    if ROLE == "tts":
        yield Case("ready", mock=False, installed=False)
        yield Case("ready", mock=False, installed=True)


@pytest.fixture
def client(case: Case, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    # Readiness captures mock mode at app creation. Restore the original app
    # after switching modes so subsequent worker tests use their own settings.
    switch = main.MOCK is not case.mock
    try:
        with monkeypatch.context() as env:
            if switch:
                env.setenv(MOCK_ENV, str(case.mock))
                importlib.reload(main)
            assert main.MOCK is case.mock
            if ROLE == "tts":
                env.setattr(
                    "shutil.which",
                    lambda _: "/bin/espeak-ng" if case.installed else None,
                )
            with TestClient(main.app) as http:
                yield http
    finally:
        if switch:
            importlib.reload(main)


@pytest.mark.parametrize("case", list(cases()), ids=Case.name)
def test_worker_contract(
    case: Case, client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    if case.endpoint == "infer":
        task = {"options": {"prompt": PRIVATE_PROMPT}} if case.prompt else {}
        response = client.post("/infer", json=task)
    else:
        response = client.get(f"/{case.endpoint}")

    assert response.status_code == 200
    body = response.json()
    if case.endpoint == "health":
        assert body["status"] == "ok"
        assert body["service"] == SERVICE
        return

    assert body["mock"] is case.mock
    if case.endpoint == "ready":
        if ROLE == "tts":
            ready = case.installed and not case.mock
            assert body["ready"] is ready
            assert body["engine"] == ("espeak-ng" if ready else None)
        elif ROLE == "image-gen":
            assert body["ready"] is False
            assert body["engine"] is None
        else:
            assert body["ready"] is True
        return

    assert body["service"] == SERVICE
    if ROLE == "image-gen":
        assert body == {
            "status": "failed",
            "service": SERVICE,
            "error": "IMAGE_GENERATION_UNAVAILABLE",
            "mock": case.mock,
        }
        assert PRIVATE_PROMPT not in caplog.text
    elif ROLE == "tts":
        assert body["status"] == "failed"
        assert body["error"] == "TTS_UNAVAILABLE"
    else:
        assert body["status"] == "completed"
