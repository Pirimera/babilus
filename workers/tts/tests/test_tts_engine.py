"""TTS worker tests."""

import asyncio
import shutil
import subprocess
from unittest.mock import AsyncMock

import pytest
from babilus_shared.tts_audio import MAX_TEXT_BYTES, speech_duration
from src import main
from src.tts_engine import resolve_voice, synthesize_wav


def test_resolve_voice_locale() -> None:
    assert resolve_voice("tr") == "tr"
    assert resolve_voice("en-US") == "en"
    assert resolve_voice("xx") == "en"


def test_profile_voice_has_no_fallback() -> None:
    assert resolve_voice("ar-EG", profile=True) == "ar"
    with pytest.raises(ValueError):
        resolve_voice("xx", profile=True)


def test_synthesize_wav_requires_text() -> None:
    with pytest.raises(ValueError):
        asyncio.run(synthesize_wav("   "))


def test_reject_empty_speech() -> None:
    with pytest.raises(ValueError):
        speech_duration(b"")


def test_failed_synthesis_does_not_expose_subprocess_arguments(
    monkeypatch, caplog
) -> None:
    marker = "synthetic-private-input"
    failure = subprocess.CalledProcessError(1, ["espeak-ng", marker], stderr=marker)
    monkeypatch.setattr(main, "MOCK", False)
    monkeypatch.setattr(main, "synthesize_wav", AsyncMock(side_effect=failure))
    response = asyncio.run(main.infer({"text": marker}))
    assert response["status"] == "failed"
    assert marker not in str(response) + caplog.text


def test_limit_applies_to_encoded_text_before_spawn(monkeypatch) -> None:
    spawn = AsyncMock()
    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    with pytest.raises(ValueError):
        asyncio.run(synthesize_wav("ş" * (MAX_TEXT_BYTES // 2 + 1)))
    spawn.assert_not_called()


@pytest.mark.skipif(not shutil.which("espeak-ng"), reason="espeak-ng must be installed")
def test_espeak_pipe_produces_complete_non_silent_riff() -> None:
    audio = asyncio.run(synthesize_wav("Merhaba dünya"))
    assert speech_duration(audio) > 0
