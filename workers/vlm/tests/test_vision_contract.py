"""The worker must never infer safety from malformed, missing or simulated output."""

import base64
import io
import json
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from babilus_shared import media
from fastapi.testclient import TestClient
from PIL import Image
from src import main, vision, vllm_client
from src.vision import _parse_task_result

MARKER = "synthetic-private-output"


@pytest.mark.parametrize(
    "content",
    [
        "",
        "   ",
        MARKER,
        '{"safe":true',
        'prefix {"safe":true}',
        '{"safe":true} trailing',
        '{"safe":false,"safe":true}',
        '{"safe":true,"categories":{"a":1,"a":2}}',
        "null",
        "[]",
        "{}",
        '{"safe":null}',
        '{"safe":"true"}',
        '{"safe":1}',
        '{"safe":true,"categories":[]}',
        '{"safe":true,"categories":{"x":NaN}}',
        '{"safe":true,"categories":{"x":1e999}}',
        '{"safe":true,"raw":"synthetic-private-output"}',
        '{"safe":true,"error":"stop"}',
        '{"moderation":{"safe":true}}',
    ],
)
def test_invalid_moderation_never_returns_a_decision(content: str) -> None:
    with pytest.raises(ValueError) as error:
        _parse_task_result("moderation", content)
    assert MARKER not in str(error.value)


@pytest.mark.parametrize(
    "content",
    [
        "",
        "not an array",
        "{}",
        "[null]",
        "[{}]",
        '[{"name":""}]',
        '[{"name":" "}]',
        '[{"name":"cat"},{"name":1}]',
        '[{"name":"cat","confidence":"0.8"}]',
        '[{"name":"cat","confidence":true}]',
        '[{"name":"cat","confidence":null}]',
        '[{"name":"cat","confidence":-0.1}]',
        '[{"name":"cat","confidence":1.1}]',
        '[{"name":"cat","confidence":NaN}]',
        '[{"name":"cat","name":"dog"}]',
        json.dumps([{"name": str(i)} for i in range(16)]),
    ],
)
def test_invalid_labels_cannot_turn_into_successful_empty_labels(content: str) -> None:
    with pytest.raises(ValueError):
        _parse_task_result("labels", content)


def test_valid_moderation_preserves_actual_boolean_and_categories() -> None:
    assert _parse_task_result("moderation", '{"safe":false}') == {
        "moderation": {"safe": False, "categories": {}}
    }
    content = '```json\n{"safe":true,"categories":{"violence":false}}\n```'
    assert _parse_task_result("moderation", content) == {
        "moderation": {"safe": True, "categories": {"violence": False}}
    }


def test_empty_and_localized_labels_are_valid() -> None:
    assert _parse_task_result("labels", "[]") == {"labels": []}
    items = [{"name": "قطة", "confidence": 1.0}, {"name": "ışık", "confidence": 0.9}]
    assert _parse_task_result("labels", json.dumps(items)) == {"labels": items}


def test_optional_confidence_is_not_invented() -> None:
    assert _parse_task_result("labels", '[{"name":"cat"}]') == {
        "labels": [{"name": "cat"}]
    }


@pytest.mark.parametrize(
    "task,content",
    [
        ("labels", MARKER),
        ("moderation", MARKER),
        ("labels", []),
        ("moderation", {"safe": True}),
        ("moderation", None),
    ],
)
def test_malformed_model_reply_returns_static_worker_failure(
    task, content, monkeypatch, caplog, image_base64
) -> None:
    monkeypatch.setattr(main, "MOCK", False)
    response = httpx.Response(
        200,
        request=httpx.Request("POST", "http://model.invalid/api/chat"),
        json={"message": {"content": content}},
    )
    with patch.object(httpx.AsyncClient, "post", AsyncMock(return_value=response)):
        result = TestClient(main.app).post(
            "/infer",
            json={
                "task": task,
                "model": "m",
                "image_base64": image_base64,
                "instruction": "Inspect",
            },
        )
    assert result.json()["status"] == "failed"
    assert result.json()["error"] == "INVALID_RESPONSE"
    assert task not in result.json()
    assert MARKER not in result.text + caplog.text


@pytest.mark.parametrize(
    "fields", [{"error": MARKER}, {"done": False}, {"done_reason": "length"}]
)
def test_unfinished_or_failed_model_cannot_supply_a_decision(
    fields, monkeypatch, image_base64
) -> None:
    monkeypatch.setattr(main, "MOCK", False)
    response = httpx.Response(
        200,
        request=httpx.Request("POST", "http://model.invalid/api/chat"),
        json={"message": {"content": '{"safe":true}'}, **fields},
    )
    with patch.object(httpx.AsyncClient, "post", AsyncMock(return_value=response)):
        result = TestClient(main.app).post(
            "/infer",
            json={
                "task": "moderation",
                "model": "m",
                "image_base64": image_base64,
                "instruction": "Inspect",
            },
        )
    assert result.json()["error"] == "INVALID_RESPONSE"
    assert "moderation" not in result.json()
    assert MARKER not in result.text


@pytest.mark.parametrize(
    "options,expected_prompt",
    [({"instruction": "Describe"}, "Describe"), ({}, "Localized labels")],
)
def test_worker_sends_only_checked_image_to_model(
    monkeypatch, tmp_path, image_base64, options, expected_prompt
) -> None:
    # Locate the catalog from the worker, independently of cwd and site-packages.
    worker = tmp_path / "worker"
    catalog = worker / "config" / "prompts" / "catalog.yaml"
    catalog.parent.mkdir(parents=True)
    catalog.write_text(
        "default: {}\ntr:\n  tasks:\n    labels:\n      instruction: Localized labels\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("BABILUS_CONFIG_DIR", raising=False)
    monkeypatch.setattr(vision, "__file__", str(worker / "src" / "vision.py"))
    monkeypatch.setattr(main, "MOCK", False)
    response = httpx.Response(
        200,
        request=httpx.Request("POST", "http://model.invalid/api/chat"),
        json={"message": {"content": "[]"}},
    )
    with patch.object(
        httpx.AsyncClient, "post", AsyncMock(return_value=response)
    ) as post:
        result = TestClient(main.app).post(
            "/infer",
            json={
                "task": "labels",
                "model": "registered-id",
                "ollama_model": "site:8b",
                "image_base64": image_base64,
                **options,
            },
        )
    assert result.json()["labels"] == []
    payload = json.loads(post.await_args.kwargs["content"])
    assert payload["model"] == "site:8b"
    assert payload["messages"] == [
        {"role": "user", "images": [image_base64], "content": expected_prompt}
    ]


@pytest.fixture
def vllm(monkeypatch):
    monkeypatch.setattr(main, "MOCK", False)
    monkeypatch.setattr(vision, "ENGINE", vllm_client)

    def ask(body: dict[str, object], image: str, **fields: object):
        response = httpx.Response(
            200,
            request=httpx.Request("POST", "http://model.invalid/v1/chat/completions"),
            json=body,
        )
        with patch.object(
            httpx.AsyncClient, "post", AsyncMock(return_value=response)
        ) as post:
            result = TestClient(main.app).post(
                "/infer",
                json={
                    "task": "moderation",
                    "model": "registered-id",
                    "ollama_model": "site:8b",
                    "image_base64": image,
                    "instruction": "Inspect",
                    **fields,
                },
            )
        return result, post

    return ask


def _choice(content: object, reason: str = "stop") -> dict[str, object]:
    return {"choices": [{"message": {"content": content}, "finish_reason": reason}]}


def test_vllm_receives_the_registered_model_and_inline_bytes(
    vllm, image_base64
) -> None:
    result, post = vllm(_choice('{"safe":true}'), image_base64)
    assert result.json()["moderation"] == {"safe": True, "categories": {}}
    assert post.await_args.args[0].endswith("/v1/chat/completions")
    payload = json.loads(post.await_args.kwargs["content"])
    assert payload["model"] == "registered-id"
    assert "response_format" not in payload and "max_tokens" not in payload
    assert payload["messages"][0]["content"] == [
        {
            "type": "image_url",
            "image_url": {"url": f"data:image/png;base64,{image_base64}"},
        },
        {"type": "text", "text": "Inspect"},
    ]


def test_vllm_label_generation_is_bounded_and_still_requires_a_complete_reply(
    vllm, image_base64
) -> None:
    labels = '[{"name":"tree","confidence":0.9}]'
    result, post = vllm(_choice(labels), image_base64, task="labels")
    assert result.json()["labels"] == json.loads(labels)
    payload = json.loads(post.await_args.kwargs["content"])
    assert payload["max_tokens"] == 768
    fmt = payload["response_format"]
    assert fmt["type"] == "json_schema"
    schema = fmt["json_schema"]["schema"]
    assert schema["type"] == "array" and schema["maxItems"] == 15
    assert "name" in schema["items"]["required"]
    for invalid in (
        _choice(labels, "length"),
        _choice('[{"name":"tree","confidence":2}]'),
    ):
        result, _ = vllm(invalid, image_base64, task="labels")
        assert result.json()["error"] == "INVALID_RESPONSE"
        assert "labels" not in result.json()


def test_a_job_without_a_model_uses_the_configured_vllm_model(
    vllm, monkeypatch, image_base64
) -> None:
    reply = _choice('{"safe":true}')
    monkeypatch.setenv("VLLM_VLM_MODEL", "served-id")
    result, post = vllm(reply, image_base64, model=None, ollama_model=None)
    assert result.json()["moderation"]["safe"] is True
    assert json.loads(post.await_args.kwargs["content"])["model"] == "served-id"
    monkeypatch.delenv("VLLM_VLM_MODEL")
    result, post = vllm(reply, image_base64, model=None, ollama_model=None)
    assert result.json()["status"] == "failed"
    post.assert_not_awaited()


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"choices": []},
        {"choices": [None]},
        {"error": {"message": MARKER}, **_choice('{"safe":true}')},
        _choice('{"safe":true}', "length"),
        _choice(None),
        _choice(MARKER),
        {"choices": _choice('{"safe":true}')["choices"] * 2},
    ],
)
def test_unusable_vllm_reply_never_returns_a_decision(vllm, body, image_base64) -> None:
    result, _ = vllm(body, image_base64)
    assert result.json()["error"] == "INVALID_RESPONSE"
    assert "moderation" not in result.json()
    assert MARKER not in result.text


def test_invalid_image_never_reaches_vllm(vllm) -> None:
    result, post = vllm(_choice('{"safe":true}'), "JVBERi0=")
    assert result.json()["status"] == "failed"
    post.assert_not_awaited()


def test_engine_selection_is_strict() -> None:
    assert vision.select_engine(None).NAME == "ollama"
    assert vision.select_engine(" vLLM ").NAME == "vllm"
    for name in ("auto", "openai"):
        with pytest.raises(ValueError, match="VLM_ENGINE"):
            vision.select_engine(name)


def test_camera_photos_fit_the_default_pixel_limit() -> None:
    def photo(width: int, height: int) -> bytes:
        with io.BytesIO() as out:
            Image.new("L", (width, height)).save(out, "JPEG")
            return out.getvalue()

    # 45 MP is a common full-frame camera size.
    assert media.validate_image(photo(8256, 5504)) == "image/jpeg"
    with pytest.raises(media.MediaTooLargeError):
        media.validate_image(photo(10001, 5000))


def test_embedded_previews_do_not_count_as_pixels() -> None:
    def photo(width: int, height: int) -> bytes:
        previews = [Image.new("L", (1620, 1080)), Image.new("L", (160, 120))]
        with io.BytesIO() as out:
            Image.new("L", (width, height)).save(
                out, "MPO", save_all=True, append_images=previews
            )
            return out.getvalue()

    data = photo(8256, 5504)
    with Image.open(io.BytesIO(data)) as image:
        assert (image.format, image.n_frames) == ("MPO", 3)
    assert media.validate_image(data) == "image/jpeg"
    with pytest.raises(media.MediaTooLargeError):
        media.validate_image(photo(10001, 5000))


def test_default_byte_limit_is_32_mib() -> None:
    with io.BytesIO() as out:
        Image.new("L", (8, 8)).save(out, "JPEG")
        data = out.getvalue()
    # Decoders ignore bytes after the end of the image.
    data = data.ljust(32 * 1024 * 1024, b"\0")
    encoded = base64.b64encode(data).decode()
    assert media.decode_image_base64(encoded) == data
    with pytest.raises(media.MediaTooLargeError):
        media.validate_image(data + b"\0")


@pytest.mark.parametrize("invalid", ["url", "base64", "pdf", "pixels", "size"])
def test_invalid_images_never_reach_model(
    monkeypatch, invalid, image_base64, caplog
) -> None:
    monkeypatch.setattr(main, "MOCK", False)
    data = {"image_base64": image_base64}
    if invalid == "url":
        data = {"image_url": f"https://example.invalid/{MARKER}"}
    elif invalid == "base64":
        data = {"image_base64": MARKER}
    elif invalid == "pdf":
        data = {"image_base64": "JVBERi0="}
    elif invalid == "pixels":
        monkeypatch.setattr(media, "MAX_IMAGE_PIXELS", 15)
    else:
        monkeypatch.setattr(media, "MAX_IMAGE_BYTES", 1)
    with patch.object(httpx.AsyncClient, "send", AsyncMock()) as network:
        result = TestClient(main.app).post(
            "/infer", json={**data, "model": "m", "instruction": "Inspect"}
        )
    assert result.json()["status"] == "failed"
    network.assert_not_called()
    assert MARKER not in result.text + caplog.text
