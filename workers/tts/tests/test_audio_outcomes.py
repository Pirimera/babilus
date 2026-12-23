"""The current engine produces locale-based speech only."""

import asyncio
import base64
import io
import wave
from unittest.mock import AsyncMock

import pytest
from babilus_shared import async_process
from src import main


def wav(frames: bytes = b"\x01\x00" * 80) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as stream:
        stream.setparams((1, 2, 8000, 0, "NONE", ""))
        stream.writeframes(frames)
    return buffer.getvalue()


@pytest.mark.parametrize("task", ["voice.clone", "voice_clone"])
@pytest.mark.parametrize("mock", [True, False])
def test_voice_clone_cannot_return_an_unsaved_profile(task, mock, monkeypatch) -> None:
    monkeypatch.setattr(main, "MOCK", mock)
    response = asyncio.run(
        main.infer({"task": task, "input_urls": [{"url": "private-marker"}]})
    )
    assert response["status"] == "failed"
    assert response["error"] == "VOICE_CLONE_UNAVAILABLE"
    assert "profile_id" not in response
    assert "private-marker" not in str(response)


@pytest.mark.parametrize(
    "data", [b"", b"garbage", wav(b""), wav()[:-4], wav(b"\x00" * 160)]
)
def test_worker_rejects_invalid_speech(data, monkeypatch) -> None:
    monkeypatch.setattr(main, "MOCK", False)
    monkeypatch.setattr(main, "synthesize_wav", AsyncMock(return_value=data))
    response = asyncio.run(main.infer({"text": "example"}))
    assert response["status"] == "failed"
    assert "data_base64" not in response


def test_mock_never_claims_completed_speech(monkeypatch) -> None:
    monkeypatch.setattr(main, "MOCK", True)
    response = asyncio.run(main.infer({"text": "example"}))
    assert response["status"] == "failed"
    assert response["mock"] is True
    assert "data_base64" not in response


def test_profile_uses_its_locale_as_the_engine_voice(monkeypatch) -> None:
    monkeypatch.setattr(main, "MOCK", False)
    synthesize = AsyncMock(return_value=wav())
    monkeypatch.setattr(main, "synthesize_wav", synthesize)
    response = asyncio.run(
        main.infer(
            {"text": "example", "locale": "en-US", "voice_profile_id": "vp_demo"}
        )
    )
    assert response["status"] == "completed"
    assert response["voice_profile_id"] == "vp_demo"
    assert response["duration_seconds"] == 0.01
    assert base64.b64decode(response["data_base64"]) == wav()
    synthesize.assert_awaited_once_with("example", locale="en-US", voice="en")


def test_synthesis_command_keeps_input_out_of_arguments(monkeypatch) -> None:
    private_text = "--synthetic-örnek"

    async def run(cmd, *, input_bytes, **kwargs):
        assert "--stdin" in cmd and private_text not in cmd
        assert cmd[cmd.index("-v") + 1] == "tr"
        assert "--stdout" in cmd
        assert input_bytes == private_text.encode("utf-8")
        return wav()

    monkeypatch.setattr(main, "MOCK", False)
    monkeypatch.setattr(async_process, "run_process", run)
    response = asyncio.run(main.infer({"text": private_text}))
    assert response["status"] == "completed"
    assert base64.b64decode(response["data_base64"]) == wav()
    assert private_text not in str(response)


@pytest.mark.parametrize(
    "fields",
    [
        {"task": "other"},
        {"options": {"format": "mp3"}},
        {"locale": "xx", "voice_profile_id": "vp_demo"},
        {"voice_profile_id": "vp_demo"},
    ],
)
def test_worker_never_replaces_unsupported_profile_or_format(
    fields, monkeypatch
) -> None:
    monkeypatch.setattr(main, "MOCK", False)
    synthesize = AsyncMock(return_value=wav())
    monkeypatch.setattr(main, "synthesize_wav", synthesize)
    response = asyncio.run(main.infer({"text": "hello", **fields}))
    assert response["status"] == "failed"
    synthesize.assert_not_called()
