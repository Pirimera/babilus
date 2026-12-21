"""Shared helpers for Babilus dev/smoke Python scripts (stdlib only)."""

from __future__ import annotations

import hashlib
import json
import os
import urllib.error
import urllib.request
from pathlib import Path


def repo_root_for_script(script_file: str | Path) -> Path:
    return Path(script_file).resolve().parents[2]


def load_repo_env(*, repo_root: Path | None = None, script_file: str | Path | None = None) -> None:
    """Load unset keys from repo ``.env`` (including commented ``# TENANT_API_KEY=``)."""
    root = repo_root or repo_root_for_script(script_file or Path(__file__))
    env_path = root / ".env"
    if not env_path.is_file():
        return

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#"):
            if line.startswith("# TENANT_API_KEY="):
                key, _, value = line[2:].strip().partition("=")
                if key and value and not os.environ.get(key):
                    os.environ[key] = value
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if key and value and not os.environ.get(key):
            os.environ[key] = value.strip()


def hash_key(key: str) -> str:
    return f"sha256:{hashlib.sha256(key.encode()).hexdigest()}"


def tenant_key_is_valid(api_key: str | None) -> bool:
    expected = os.environ.get("TENANT_API_KEY_HASH")
    if not api_key or not expected:
        return bool(api_key)
    return hash_key(api_key) == expected


def request_json(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    body: dict[str, object] | None = None,
    timeout: float = 30.0,
) -> tuple[int, object]:
    data = None
    req_headers = {"Accept": "application/json", **(headers or {})}
    if body is not None:
        data = json.dumps(body).encode()
        req_headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=req_headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
            raw = resp.read().decode()
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode()
        try:
            payload = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            payload = {"raw": raw}
        return exc.code, payload
