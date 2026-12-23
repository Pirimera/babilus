"""The local speech engine's profile and output contract."""

from __future__ import annotations

import io
import struct
import wave

MAX_TEXT_BYTES = 16 * 1024
MAX_AUDIO_BYTES = 16 * 1024 * 1024
SUPPORTED_VOICES = frozenset({"tr", "en", "ar", "de", "fr", "es"})


def profile_voice(locale: object) -> str | None:
    """A saved profile cannot fall back to the default voice."""
    if not isinstance(locale, str):
        return None
    language = locale.strip().lower().split("-", 1)[0]
    return language if language in SUPPORTED_VOICES else None


def speech_duration(audio: bytes) -> float:
    """Verify complete, non-silent PCM speech and derive duration from its samples."""
    if not isinstance(audio, bytes) or int.from_bytes(audio[4:8], "little") + 8 != len(
        audio
    ):
        raise ValueError("Invalid WAV size")
    try:
        with wave.open(io.BytesIO(audio), "rb") as stream:
            count = stream.getnframes()
            rate = stream.getframerate()
            width = stream.getsampwidth()
            frame_size = width * stream.getnchannels()
            if count <= 0 or rate <= 0 or count * frame_size > len(audio):
                raise ValueError("Invalid WAV frames")
            samples = stream.readframes(count)
            if len(samples) != count * frame_size or stream.readframes(1):
                raise ValueError("Incomplete WAV frames")
    except (wave.Error, EOFError, struct.error, RuntimeError) as exc:
        raise ValueError("Invalid WAV data") from exc
    # 8-bit PCM is unsigned. Wider PCM samples encode silence as zero.
    silence = b"\x80" if width == 1 else b"\x00"
    if samples.count(silence) == len(samples):
        raise ValueError("Silent WAV")
    return count / rate
