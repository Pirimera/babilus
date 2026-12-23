"""tts-service — CPU TTS (espeak-ng in F1; Qwen3-TTS in F2)."""

from __future__ import annotations

import base64
import shutil

from babilus_shared import responses
from babilus_shared.app_factory import create_worker_app
from babilus_shared.async_process import InferenceGuard
from babilus_shared.tts_audio import speech_duration

from src.tts_engine import resolve_voice, synthesize_wav

SERVICE = "tts-service"


def _speech_readiness() -> dict[str, object]:
    ready = not MOCK and shutil.which("espeak-ng") is not None
    return {"ready": ready, "engine": "espeak-ng" if ready else None}


app, MOCK = create_worker_app(
    service=SERVICE,
    mock_env="TTS_MOCK",
    ready_extra=_speech_readiness,
)
app.add_middleware(
    InferenceGuard, service=SERVICE, timeout=30.0, max_body_bytes=256 * 1024
)


@app.post("/infer")
@responses.inference_errors(SERVICE)
async def infer(payload: dict[str, object]) -> dict[str, object]:
    task = str(payload.get("task", "tts"))
    if task in {"voice.clone", "voice_clone"}:
        return responses.failed(SERVICE, "VOICE_CLONE_UNAVAILABLE", mock=MOCK)
    if MOCK:
        return responses.failed(SERVICE, "TTS_UNAVAILABLE", mock=True)

    options = payload.get("options", {})
    if (
        task != "tts"
        or not isinstance(options, dict)
        or options.get("format", "wav") != "wav"
    ):
        return responses.failed(SERVICE, "INVALID_REQUEST")
    text = payload.get("text", payload.get("input"))
    profile_id = payload.get("voice_profile_id", options.get("voice_profile_id"))
    locale = payload.get("locale", options.get("locale"))
    if not isinstance(text, str) or not text.strip():
        return responses.failed(SERVICE, "INVALID_REQUEST")
    if profile_id is not None and (
        not isinstance(profile_id, str) or not profile_id.strip()
    ):
        return responses.failed(SERVICE, "INVALID_REQUEST")
    if locale is None and profile_id is None:
        locale = "tr"
    if not isinstance(locale, str) or not locale.strip():
        return responses.failed(SERVICE, "INVALID_REQUEST")

    # The gateway resolves a stored profile's locale. An opaque ID is never
    # an espeak voice name and this engine does not clone reference audio.
    voice = resolve_voice(locale, profile=profile_id is not None)
    wav_bytes = await synthesize_wav(text, locale=locale, voice=voice)
    duration = speech_duration(wav_bytes)

    encoded = base64.b64encode(wav_bytes).decode("ascii")
    return responses.completed(
        SERVICE,
        task=task,
        content_type="audio/wav",
        data_base64=encoded,
        duration_seconds=duration,
        voice_profile_id=profile_id,
        engine="espeak-ng",
    )
