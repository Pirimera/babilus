"""VLM worker tests."""

import pytest
from babilus_shared.ollama_base import resolve_model
from fastapi.testclient import TestClient
from src.main import app
from src.ollama_client import _MODEL_ENV
from src.vision import _parse_task_result

client = TestClient(app)


def test_infer_mock_labels(image_base64) -> None:
    body = client.post(
        "/infer",
        json={"task": "labels", "image_base64": image_base64},
    ).json()
    assert body["status"] == "completed"
    assert body["labels"] == []


def test_infer_mock_moderation(image_base64) -> None:
    body = client.post(
        "/infer",
        json={"task": "moderation", "image_base64": image_base64},
    ).json()
    assert body["status"] == "failed"
    assert body["mock"] is True
    assert "moderation" not in body


def test_registered_name_precedes_the_vision_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OLLAMA_VLM_MODEL", "default:latest")
    monkeypatch.setenv("OLLAMA_MODEL", "text:latest")
    names = [("site:8b", "registered-id"), (None, "custom:8b"), (None, None)]
    assert [resolve_model(*name, env_names=_MODEL_ENV) for name in names] == [
        "site:8b",
        "custom:8b",
        "default:latest",
    ]


def test_parse_labels_dedupes() -> None:
    raw = '[{"name": "earring", "confidence": 0.4}, {"name": "Earring", "confidence": 0.8}]'
    result = _parse_task_result("labels", raw)
    assert len(result["labels"]) == 1
    assert result["labels"][0]["confidence"] == 0.8


def test_parse_labels_json() -> None:
    result = _parse_task_result("labels", '[{"name": "cat", "confidence": 0.9}]')
    assert result["labels"] == [{"name": "cat", "confidence": 0.9}]
