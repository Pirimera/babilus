"""Versioned job credentials. Only derived keys are used for encryption or MACs."""

from __future__ import annotations

import base64
import json
import os
import re

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    job_secret_keys: SecretStr = SecretStr("")
    job_secret_active_version: str = "v1"
    callback_secret_ttl_seconds: int = Field(default=604800, gt=0)


settings = Settings()

_NONCE_BYTES = 12


class SecretUnavailable(RuntimeError):
    """Configuration or authenticated decryption failed. Never echo the input."""

    def __init__(self) -> None:
        super().__init__("Callback key unavailable")


def _decode_keys(pairs: list[tuple[str, object]]) -> dict[str, bytes]:
    keys = {}
    for version, encoded in pairs:
        if (
            not re.fullmatch(r"[A-Za-z0-9_-]{1,48}", version)
            or version in keys
            or not isinstance(encoded, str)
        ):
            raise SecretUnavailable()
        key = base64.b64decode(encoded, validate=True)
        if len(key) != 32:
            raise SecretUnavailable()
        keys[version] = key
    return keys


def read_keys(config: Settings) -> dict[str, bytes]:
    try:
        keys = json.loads(
            config.job_secret_keys.get_secret_value(), object_pairs_hook=_decode_keys
        )
    except (ValueError, RecursionError):
        raise SecretUnavailable() from None
    if not isinstance(keys, dict) or config.job_secret_active_version not in keys:
        raise SecretUnavailable()
    return keys


def _derive(version: str, purpose: bytes) -> bytes:
    key = read_keys(settings).get(version)
    if key is None:
        raise SecretUnavailable()
    return HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=None,
        info=b"jobs/v1/" + purpose + b"/" + version.encode("ascii"),
    ).derive(key)


def _context(job_id: str, tenant_id: str, callback_url: str) -> bytes:
    return json.dumps(
        [job_id, tenant_id, callback_url], ensure_ascii=False, separators=(",", ":")
    ).encode()


def encrypt_secret(
    job_id: str, tenant_id: str, callback_url: str, secret: str
) -> tuple[str, bytes]:
    version = settings.job_secret_active_version
    nonce = os.urandom(_NONCE_BYTES)
    encrypted = AESGCM(_derive(version, b"callback")).encrypt(
        nonce, secret.encode(), _context(job_id, tenant_id, callback_url)
    )
    return version, nonce + encrypted


def decrypt_secret(
    job_id: str, tenant_id: str, callback_url: str, key_version: str, ciphertext: bytes
) -> str:
    key = _derive(key_version, b"callback")
    try:
        return (
            AESGCM(key)
            .decrypt(
                ciphertext[:_NONCE_BYTES],
                ciphertext[_NONCE_BYTES:],
                _context(job_id, tenant_id, callback_url),
            )
            .decode()
        )
    except (InvalidTag, ValueError):
        raise SecretUnavailable() from None
