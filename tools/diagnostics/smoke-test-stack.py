#!/usr/bin/env python3
"""Smoke-test a running Babilus stack (health, text, async jobs).

Examples:
    python tools/diagnostics/smoke-test-stack.py
    python tools/diagnostics/smoke-test-stack.py --tenant-id demo --api-key sk-dev-...
    GATEWAY_URL=http://127.0.0.1:3080 python tools/diagnostics/smoke-test-stack.py
"""

from __future__ import annotations

import argparse
import os
import sys
import time
import uuid
from pathlib import Path

_LIB = Path(__file__).resolve().parents[1] / "lib"
if str(_LIB) not in sys.path:
    sys.path.insert(0, str(_LIB))

from babilus_cli import load_repo_env, request_json, tenant_key_is_valid  # noqa: E402


def check(name: str, ok: bool, detail: str = "") -> bool:
    status = "PASS" if ok else "FAIL"
    suffix = f" — {detail}" if detail else ""
    print(f"[{status}] {name}{suffix}")
    return ok


def poll_job(gateway: str, tenant_id: str, api_key: str, job_id: str, timeout_s: int) -> tuple[bool, object]:
    deadline = time.time() + timeout_s
    url = f"{gateway}/v1/jobs/{job_id}?tenant_id={tenant_id}"
    headers = {"Authorization": f"Bearer {api_key}"}
    last: object = {}
    while time.time() < deadline:
        code, body = request_json("GET", url, headers=headers)
        if code != 200:
            return False, body
        last = body
        status = body.get("status") if isinstance(body, dict) else None
        if status in {"completed", "failed", "cancelled"}:
            return status == "completed", last
        time.sleep(2)
    return False, last


def main() -> int:
    load_repo_env(script_file=__file__)
    parser = argparse.ArgumentParser(description="Smoke test Babilus stack")
    parser.add_argument("--gateway-url", default=os.environ.get("GATEWAY_URL", "http://127.0.0.1:3080"))
    parser.add_argument("--tenant-id", default=os.environ.get("SMOKE_TENANT_ID", "demo"))
    parser.add_argument("--api-key", default=os.environ.get("TENANT_API_KEY"))
    parser.add_argument("--admin-key", default=os.environ.get("PLATFORM_ADMIN_KEY"))
    parser.add_argument("--job-timeout", type=int, default=120)
    args = parser.parse_args()

    gateway = args.gateway_url.rstrip("/")
    passed = 0
    total = 0

    def run(name: str, ok: bool, detail: str = "") -> None:
        nonlocal passed, total
        total += 1
        if check(name, ok, detail):
            passed += 1

    code, health = request_json("GET", f"{gateway}/health")
    run("GET /health", code == 200 and isinstance(health, dict) and health.get("status") == "ok")

    code, ready = request_json("GET", f"{gateway}/ready")
    deps = ready.get("dependencies", {}) if isinstance(ready, dict) else {}
    run(
        "GET /ready",
        code == 200 and isinstance(ready, dict) and ready.get("ready") is True,
        f"redis={deps.get('redis')} postgres={deps.get('postgres')}",
    )

    if args.admin_key:
        code, detail = request_json(
            "GET",
            f"{gateway}/v1/admin/health/detail",
            headers={"Authorization": f"Bearer {args.admin_key}"},
        )
        workers = detail.get("workers", {}) if isinstance(detail, dict) else {}
        down = [name for name, status in workers.items() if status != "ok"] if isinstance(workers, dict) else []
        run("GET /v1/admin/health/detail", code == 200, f"down={down or 'none'}")

    if not args.api_key:
        print("\nSkipping tenant tests (set --api-key or TENANT_API_KEY)")
        print(f"\nResult: {passed}/{total} checks passed")
        return 0 if passed == total else 1

    if not tenant_key_is_valid(args.api_key):
        print("\nSkipping tenant tests (TENANT_API_KEY is stale — refresh from tüketici admin Babilus → Tenants → Reveal API Key)")
        print("Then update .env and re-run: python tools/dev/sync-smoke-tenant.py")
        print(f"\nResult: {passed}/{total} checks passed (infra only)")
        return 0 if passed == total else 1

    rewrite_body = {
        "tenant_id": args.tenant_id,
        "input": "merhaba dunya",
        "locale": "tr",
        "options": {"tone": "formal"},
    }
    code, rewrite = request_json(
        "POST",
        f"{gateway}/v1/text/rewrite",
        headers={"Authorization": f"Bearer {args.api_key}"},
        body=rewrite_body,
        timeout=180.0,
    )
    output = rewrite.get("output", "") if isinstance(rewrite, dict) else ""
    run("POST /v1/text/rewrite", code == 200 and bool(str(output).strip()), str(output)[:80])

    sample_image = "https://picsum.photos/seed/babilus-smoke/640/480"
    callback_url = os.environ.get("SMOKE_CALLBACK_URL", "https://httpbin.org/post")
    job_body = {
        "tenant_id": args.tenant_id,
        "job_type": "transform",
        "input_urls": [{"url": sample_image, "role": "primary", "content_type": "image/jpeg"}],
        "callback_url": callback_url,
        "callback_secret": f"smoke-{uuid.uuid4().hex}",
        "idempotency_key": f"smoke-transform-{uuid.uuid4().hex}",
    }
    code, submitted = request_json(
        "POST",
        f"{gateway}/v1/jobs/submit",
        headers={"Authorization": f"Bearer {args.api_key}"},
        body=job_body,
    )
    job_id = submitted.get("job_id") if isinstance(submitted, dict) else None
    run("POST /v1/jobs/submit (transform)", code == 202 and isinstance(job_id, str), job_id or "")

    if job_id:
        ok, final = poll_job(gateway, args.tenant_id, args.api_key, job_id, args.job_timeout)
        detail = ""
        if isinstance(final, dict):
            detail = str(final.get("status"))
            if final.get("error"):
                detail += f" error={final.get('error')}"
        run("job transform completes", ok, detail)

    # --- F2 operational checks ---
    if args.admin_key:
        code, audit = request_json(
            "GET",
            f"{gateway}/v1/admin/audit?limit=5",
            headers={"Authorization": f"Bearer {args.admin_key}"},
        )
        items = audit.get("items") if isinstance(audit, dict) else None
        run("GET /v1/admin/audit (F2)", code == 200 and isinstance(items, list))

        code, models = request_json(
            "GET",
            f"{gateway}/v1/admin/models",
            headers={"Authorization": f"Bearer {args.admin_key}"},
        )
        model_list = models.get("models") if isinstance(models, dict) else None
        run("GET /v1/admin/models (F2)", code == 200 and isinstance(model_list, list))

    if args.api_key and tenant_key_is_valid(args.api_key):
        feedback_body = {
            "tenant_id": args.tenant_id,
            "task": "text_rewrite",
            "locale": "tr",
            "input": "smoke test input",
            "model_output": "smoke model output",
            "human_correction": "smoke human correction",
            "rating": 1,
        }
        code, feedback = request_json(
            "POST",
            f"{gateway}/v1/training/feedback",
            headers={"Authorization": f"Bearer {args.api_key}"},
            body=feedback_body,
        )
        feedback_id = feedback.get("id") if isinstance(feedback, dict) else None
        run("POST /v1/training/feedback (F2)", code == 201 and isinstance(feedback_id, str), feedback_id or "")

        code, voices = request_json(
            "GET",
            f"{gateway}/v1/voice/profiles?tenant_id={args.tenant_id}",
            headers={"Authorization": f"Bearer {args.api_key}"},
        )
        profiles = voices.get("profiles") if isinstance(voices, dict) else None
        run("GET /v1/voice/profiles (F2)", code == 200 and isinstance(profiles, list))

    print(f"\nResult: {passed}/{total} checks passed")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
