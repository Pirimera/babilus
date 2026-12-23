#!/usr/bin/env python3
"""Register a development tenant via the gateway admin API.

Generates an API key (or uses a provided one), syncs a tenant policy through
PUT /v1/admin/tenants/{tenant_id}/policy, and prints the raw key so you can
immediately exercise tenant-authenticated endpoints. Uses only the standard
library so it runs without installing the gateway package.

Examples:
    python tools/dev/seed-dev-tenant.py
    python tools/dev/seed-dev-tenant.py --tenant-id demo --gateway-url http://127.0.0.1:3080
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import shlex
import sys
import urllib.error
import urllib.request
from pathlib import Path

_LIB = Path(__file__).resolve().parents[1] / "lib"
if str(_LIB) not in sys.path:
    sys.path.insert(0, str(_LIB))

from babilus_cli import hash_key  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed a dev tenant via gateway admin API")
    parser.add_argument("--tenant-id", default="demo")
    parser.add_argument("--gateway-url", default=os.environ.get("GATEWAY_URL", "http://127.0.0.1:3080"))
    parser.add_argument(
        "--admin-key",
        default=os.environ.get("PLATFORM_ADMIN_KEY", "change-me-platform-admin-key"),
    )
    parser.add_argument("--api-key", default=None, help="Raw tenant API key (random if omitted)")
    parser.add_argument("--daily-requests", type=int, default=1000)
    args = parser.parse_args()

    api_key = args.api_key or f"sk-dev-{secrets.token_urlsafe(24)}"
    policy = {
        "tenant_id": args.tenant_id,
        "enabled": True,
        "display_name": f"Dev tenant {args.tenant_id}",
        "auth": {"api_key_hash": hash_key(api_key)},
        "quota": {"daily_requests": args.daily_requests},
        "latency_policy": {"prefer": "local", "max_wait_seconds": 30},
        "cloud_fallback": {"enabled": False, "allow_text": False, "allow_vision": False},
        "features": {"text": True, "vision": True},
    }

    url = f"{args.gateway_url.rstrip('/')}/v1/admin/tenants/{args.tenant_id}/policy"
    request = urllib.request.Request(
        url,
        data=json.dumps(policy).encode(),
        method="PUT",
        headers={
            "Authorization": f"Bearer {args.admin_key}",
            "Content-Type": "application/json",
        },
    )

    try:
        with urllib.request.urlopen(request, timeout=10) as resp:  # noqa: S310 - local dev tool
            body = resp.read().decode()
    except urllib.error.HTTPError as exc:
        print(f"Failed ({exc.code}): {exc.read().decode()}", file=sys.stderr)
        return 1
    except urllib.error.URLError as exc:
        print(f"Could not reach gateway at {args.gateway_url}: {exc.reason}", file=sys.stderr)
        return 1

    print("Tenant synced:", body)
    print()
    print(f"  tenant_id : {args.tenant_id}")
    print(f"  API key   : {api_key}")
    print()
    print("Try it:")
    example = {"tenant_id": args.tenant_id, "input": "merhaba dunya", "options": {"tone": "formal"}}
    print(
        shlex.join(
            [
                "curl",
                "-X",
                "POST",
                f"{args.gateway_url.rstrip('/')}/v1/text/rewrite",
                "-H",
                f"Authorization: Bearer {api_key}",
                "-H",
                "Content-Type: application/json",
                "-d",
                json.dumps(example),
            ]
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
