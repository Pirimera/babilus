"""VLM worker tests."""

import pytest
from fastapi.testclient import TestClient
from src.main import app
from src.ollama_client import _parse_task_result, resolve_model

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


def test_resolve_model_maps_registry_id(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OLLAMA_VLM_MODEL", "default:latest")
    assert resolve_model("qwen3-vl-8b") == "qwen3-vl:8b-instruct"
    assert resolve_model("custom:8b") == "custom:8b"
    assert resolve_model(None) == "default:latest"


def test_parse_labels_dedupes() -> None:
    raw = '[{"name": "earring", "confidence": 0.4}, {"name": "Earring", "confidence": 0.8}]'
    result = _parse_task_result("labels", raw)
    assert len(result["labels"]) == 1
    assert result["labels"][0]["confidence"] == 0.8


def test_parse_labels_json() -> None:
    result = _parse_task_result("labels", '[{"name": "cat", "confidence": 0.9}]')
    assert result["labels"] == [{"name": "cat", "confidence": 0.9}]
