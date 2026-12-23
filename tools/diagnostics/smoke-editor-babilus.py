#!/usr/bin/env python3
"""Smoke-test Babilus editor endpoints (mirrors consumer sync-proxy payloads).

Covers: proofread, improve, grammar, simplify, translate, summarize, SEO generate, vision analyze.

Examples:
    python tools/diagnostics/smoke-editor-babilus.py
    python tools/diagnostics/smoke-editor-babilus.py --provision
    GATEWAY_URL=http://127.0.0.1:3080 python tools/diagnostics/smoke-editor-babilus.py --tenant-id demo --api-key sk-...
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import uuid
from pathlib import Path

_LIB = Path(__file__).resolve().parents[1] / "lib"
if str(_LIB) not in sys.path:
    sys.path.insert(0, str(_LIB))

from babilus_cli import hash_key, load_repo_env, request_json  # noqa: E402

SAMPLE_TEXT_TR = (
    "Bugün İstanbul'da hava güneşli. Editör yapay zeka özellikleri test ediliyor "
    "ve metin düzeltme işlemleri çalışmalıdır."
)

SEO_FIELDS = ["metaTitle", "metaDescription", "keywords", "ogTitle", "ogDescription"]
VISION_IMAGE = "https://picsum.photos/seed/editor-smoke/640/480"


def check(name: str, ok: bool, detail: str = "") -> bool:
    status = "PASS" if ok else "FAIL"
    suffix = f" — {detail}" if detail else ""
    print(f"[{status}] {name}{suffix}")
    return ok


def check_vision(code: int, body: object) -> tuple[bool, str]:
    """The editor requests labels, moderation and OCR. All three must finish."""
    if code != 200 or not isinstance(body, dict):
        return False, f"HTTP {code}, no vision result"
    status = body.get("status")
    if status in ("partial", "failed"):
        return False, f"analysis={status}"
    labels, text = body.get("labels"), body.get("text")
    moderation = body.get("moderation")
    if (
        status != "completed"
        or body.get("errors") != {}
        or not isinstance(labels, list)
        or not isinstance(text, list)
        or not isinstance(moderation, dict)
        or not isinstance(moderation.get("safe"), bool)
        or not isinstance(moderation.get("categories"), dict)
    ):
        return False, "Invalid vision result"
    return True, f"labels={len(labels)} text={len(text)} moderation=completed"


def extract_output(body: object) -> str:
    if isinstance(body, dict):
        output = body.get("output")
        if isinstance(output, str):
            return output.strip()
    return ""


def parse_seo_json(raw: str) -> dict[str, str]:
    trimmed = raw.strip()
    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", trimmed, re.IGNORECASE)
    candidate = fenced.group(1).strip() if fenced else trimmed
    start = candidate.find("{")
    end = candidate.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("no JSON object in SEO output")
    parsed = json.loads(candidate[start : end + 1])
    if not isinstance(parsed, dict):
        raise ValueError("SEO output is not an object")
    return {k: str(v).strip() for k, v in parsed.items() if isinstance(v, str) and str(v).strip()}


def provision_tenant(gateway: str, tenant_id: str, admin_key: str, api_key: str) -> bool:
    policy = {
        "tenant_id": tenant_id,
        "enabled": True,
        "display_name": "Editor smoke tenant",
        "auth": {"api_key_hash": hash_key(api_key)},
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
            "audio": False,
            "image_gen": False,
            "video_keyframe": False,
            "training_feedback": True,
        },
    }
    code, body = request_json(
        "PUT",
        f"{gateway}/v1/admin/tenants/{tenant_id}/policy",
        headers={"Authorization": f"Bearer {admin_key}"},
        body=policy,
        timeout=30.0,
    )
    if code != 200:
        detail = body.get("detail") if isinstance(body, dict) else body
        print(f"Policy provision failed ({code}): {detail}", file=sys.stderr)
        return False
    print(f"Provisioned tenant policy for {tenant_id}")
    return True


def main() -> int:
    load_repo_env(script_file=__file__)
    parser = argparse.ArgumentParser(description="Smoke test Babilus editor endpoints")
    parser.add_argument("--gateway-url", default=os.environ.get("GATEWAY_URL", "http://127.0.0.1:3080"))
    parser.add_argument("--tenant-id", default=os.environ.get("SMOKE_TENANT_ID", "editor-smoke"))
    parser.add_argument("--api-key", default=os.environ.get("TENANT_API_KEY"))
    parser.add_argument("--admin-key", default=os.environ.get("PLATFORM_ADMIN_KEY"))
    parser.add_argument("--locale", default="tr")
    parser.add_argument(
        "--provision",
        action="store_true",
        help="Create/update tenant policy with --api-key or an ephemeral key",
    )
    parser.add_argument(
        "--admin-playground",
        action="store_true",
        help="Use /v1/admin/playground/* with PLATFORM_ADMIN_KEY (no tenant API key)",
    )
    args = parser.parse_args()
    if not args.locale.strip():
        parser.error("--locale must be a nonblank string")

    gateway = args.gateway_url.rstrip("/")
    passed = 0
    total = 0

    def run(name: str, ok: bool, detail: str = "") -> None:
        nonlocal passed, total
        total += 1
        if check(name, ok, detail):
            passed += 1

    code, health = request_json("GET", f"{gateway}/health", timeout=10.0)
    run("GET /health", code == 200 and isinstance(health, dict) and health.get("status") == "ok")

    if args.admin_playground:
        if not args.admin_key:
            print("Missing PLATFORM_ADMIN_KEY for --admin-playground", file=sys.stderr)
            return 1
        api_key = args.admin_key
        prefix = f"{gateway}/v1/admin/playground"
        scope = {}
    else:
        api_key = args.api_key
        if args.provision:
            if not args.admin_key:
                print("Missing PLATFORM_ADMIN_KEY for --provision", file=sys.stderr)
                return 1
            if not api_key:
                api_key = f"sk-smoke-editor-{uuid.uuid4().hex[:16]}"
                print("Generated ephemeral API key")
            if not provision_tenant(gateway, args.tenant_id, args.admin_key, api_key):
                return 1

        if not api_key:
            print("\nSkipping editor endpoint tests (set --api-key, TENANT_API_KEY, or --provision)")
            print(f"\nResult: {passed}/{total} checks passed")
            return 0 if passed == total else 1

        prefix = f"{gateway}/v1"
        scope = {"tenant_id": args.tenant_id}

    auth = {"Authorization": f"Bearer {api_key}"}
    locale = args.locale.strip()
    text_body = {**scope, "input": SAMPLE_TEXT_TR, "locale": locale}

    rewrite_cases = [
        (
            "proofread",
            {
                "style": "proofread",
                "instruction": (
                    "Proofread the following text. Fix spelling, punctuation, and typos only. "
                    "Do not change meaning or style. Output only the corrected text — no preamble or explanations."
                ),
            },
        ),
        ("improve writing", {"tone": "clear"}),
        (
            "fix grammar",
            {
                "style": "grammar",
                "instruction": (
                    "Fix grammar and syntax in the following text. Preserve meaning and word choice where possible. "
                    "Output only the corrected text — no preamble or explanations."
                ),
            },
        ),
        (
            "simplify",
            {
                "tone": "plain",
                "style": "simple",
                "instruction": (
                    "Simplify the language in the following text. Use shorter sentences and simpler words "
                    "while preserving meaning. Output only the simplified text — no preamble or explanations."
                ),
            },
        ),
    ]

    for name, options in rewrite_cases:
        code, resp = request_json(
            "POST",
            f"{prefix}/text/rewrite",
            headers=auth,
            body={**text_body, "options": {"stream": False, **options}},
        )
        output = extract_output(resp)
        run(f"editor: {name} (text/rewrite)", code == 200 and bool(output), output[:72] or str(resp)[:120])

    code, resp = request_json(
        "POST",
        f"{prefix}/text/translate",
        headers=auth,
        body={**text_body, "locale": "en"},
    )
    output = extract_output(resp)
    run("editor: translate → en (text/translate)", code == 200 and bool(output), output[:72] or str(resp)[:120])

    code, resp = request_json(
        "POST",
        f"{prefix}/text/summarize",
        headers=auth,
        body=text_body,
    )
    output = extract_output(resp)
    run("editor: summarize (text/summarize)", code == 200 and bool(output), output[:72] or str(resp)[:120])

    field_list = ", ".join(SEO_FIELDS)
    seo_instruction = (
        f"Generate SEO metadata for the article content below. "
        f"Return ONLY a valid JSON object with these keys: {field_list}. "
        "metaTitle: max 60 characters. metaDescription: max 160 characters. "
        "keywords: comma-separated string. ogTitle and ogDescription: suitable for social sharing. "
        f'Write in locale "{locale}". No markdown, labels, or explanations — JSON only.'
    )
    seo_body = {
        **text_body,
        "options": {"instruction": seo_instruction},
    }
    code, resp = request_json(
        "POST",
        f"{prefix}/text/generate",
        headers=auth,
        body=seo_body,
    )
    seo_ok = False
    seo_detail = ""
    if code == 200:
        try:
            fields = parse_seo_json(extract_output(resp))
            found = [f for f in SEO_FIELDS if f in fields]
            seo_ok = len(found) >= 2
            seo_detail = f"fields={found}"
        except (ValueError, json.JSONDecodeError) as exc:
            seo_detail = str(exc)
    else:
        seo_detail = str(resp)[:120]
    run("editor: SEO generate (text/generate)", seo_ok, seo_detail)

    vision_body = {
        **scope,
        "image_url": VISION_IMAGE,
        "tasks": ["labels", "moderation", "text"],
        "locale": locale,
    }
    code, resp = request_json(
        "POST",
        f"{prefix}/vision/analyze",
        headers=auth,
        body=vision_body,
        timeout=120.0,
    )
    run("editor: image analyze (vision/analyze)", *check_vision(code, resp))

    context = " (admin playground)" if args.admin_playground else ""
    print(f"\nResult: {passed}/{total} checks passed{context}")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
