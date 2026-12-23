#!/usr/bin/env python3
"""Re-sync a consumer tenant policy into local Babilus Redis (smoke-test helper)."""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

_LIB = Path(__file__).resolve().parents[1] / "lib"
if str(_LIB) not in sys.path:
    sys.path.insert(0, str(_LIB))

from babilus_cli import hash_key, load_repo_env  # noqa: E402


def main() -> int:
    load_repo_env(script_file=__file__)
    gateway = os.environ.get("GATEWAY_URL", "http://127.0.0.1:3080").rstrip("/")
    tenant_id = os.environ.get("SMOKE_TENANT_ID", "c9e02e4a-8501-42f6-be36-af24a77f9d2a")
    admin_key = os.environ.get("PLATFORM_ADMIN_KEY")
    api_key_hash = os.environ.get("TENANT_API_KEY_HASH")
    api_key = os.environ.get("TENANT_API_KEY") if not api_key_hash else None

    if not admin_key:
        print("Missing PLATFORM_ADMIN_KEY in .env", file=sys.stderr)
        return 1

    if api_key:
        resolved_hash = hash_key(api_key)
        if api_key_hash and resolved_hash != api_key_hash:
            print("TENANT_API_KEY does not match TENANT_API_KEY_HASH — update .env from tüketici admin", file=sys.stderr)
            return 1
    elif not api_key_hash:
        print("Set TENANT_API_KEY or TENANT_API_KEY_HASH in .env", file=sys.stderr)
        return 1
    else:
        resolved_hash = api_key_hash

    policy = {
        "tenant_id": tenant_id,
        "enabled": True,
        "display_name": "Smoke tenant",
        "auth": {"api_key_hash": resolved_hash},
        "quota": {
            "daily_requests": 10000,
            "max_text_tokens": 8192,
            "concurrent_gpu_jobs": 2,
        },
        "latency_policy": {"prefer": "local", "max_wait_seconds": 120},
        "models": {},
        "cloud_fallback": {"enabled": False, "order": []},
        "features": {
            "text": True,
            "vision": True,
            "audio": True,
            "image_gen": True,
            "video_keyframe": True,
            "training_feedback": True,
        },
    }

    expected_hash = os.environ.get("TENANT_API_KEY_HASH")
    if expected_hash and resolved_hash != expected_hash:
        print("Resolved api key hash mismatch", file=sys.stderr)
        return 1

    body = json.dumps(policy).encode()
    req = urllib.request.Request(
        f"{gateway}/v1/admin/tenants/{tenant_id}/policy",
        data=body,
        method="PUT",
        headers={
            "Authorization": f"Bearer {admin_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
            payload = json.loads(resp.read().decode())
            print(f"Synced tenant policy for {payload.get('tenant_id', tenant_id)}")
            return 0
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode()
        print(f"Policy sync failed ({exc.code}): {detail}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
