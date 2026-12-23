"""CPU text-to-speech via espeak-ng (F1; Qwen3-TTS in F2)."""

from __future__ import annotations

import struct

from babilus_shared import async_process
from babilus_shared.tts_audio import (
    MAX_AUDIO_BYTES,
    MAX_TEXT_BYTES,
    SUPPORTED_VOICES,
    profile_voice,
)


def resolve_voice(locale: str | None, *, profile: bool = False) -> str:
    voice = profile_voice(locale)
    if profile and voice is None:
        raise ValueError("Unsupported profile voice")
    return voice or "en"


async def synthesize_wav(
    text: str, *, locale: str = "tr", voice: str | None = None
) -> bytes:
    data = text.strip().encode("utf-8")
    if not data or len(data) > MAX_TEXT_BYTES:
        raise ValueError("Invalid speech text length")

    voice_name = voice or resolve_voice(locale)
    if voice_name not in SUPPORTED_VOICES:
        raise ValueError("Unsupported voice")
    audio = await async_process.run_process(
        ["espeak-ng", "-v", voice_name, "--stdout", "--stdin"],
        input_bytes=data,
        max_output_bytes=MAX_AUDIO_BYTES,
        timeout=30.0,
    )
    # On a non-seekable pipe eSpeak NG writes fixed placeholder lengths. Only
    # replace those known values after clean process exit and bounded EOF.
    if (
        audio[:4] == b"RIFF"
        and audio[8:16] == b"WAVEfmt "
        and audio[36:40] == b"data"
        and audio[4:8] == struct.pack("<I", 0x7FFFF024)
        and audio[40:44] == struct.pack("<I", 0x7FFFF000)
    ):
        header = bytearray(audio[:44])
        struct.pack_into("<I", header, 4, len(audio) - 8)
        struct.pack_into("<I", header, 40, len(audio) - 44)
        return bytes(header) + audio[44:]
    return audio
