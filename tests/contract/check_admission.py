"""Exercise Rust HTTP admission with real stores, no external inference or credentials."""

import asyncio
import hashlib
import json
import os
import secrets
import time
from urllib.parse import urlsplit

from tests.fixtures.fixture import fixed_worker
from tests.parity.environment import ROOT, gateways

CARGO_TEST = (
    "cargo",
    "test",
    "--locked",
    "--offline",
    "-p",
    "babilus-runtime",
    "--test",
    "admission",
)
FLAGS = (
    "text",
    "text_rewrite",
    "text_summarize",
    "text_translate",
    "content.enrich",
    "content_classify",
    "tts",
    "chat_completions",
    "image_gen",
    "ocr",
    "faces",
    "vision",
    "moderation",
    "transform",
    "labels",
)


async def run_cases(address, tokens, *filters):
    process = await asyncio.create_subprocess_exec(
        *CARGO_TEST,
        "--",
        "--include-ignored",
        *filters,
        cwd=ROOT,
        stdout=asyncio.subprocess.PIPE,
        env={
            **os.environ,
            "TEST_GATEWAY_PORT": str(urlsplit(address).port),
            "TEST_GATEWAY_TOKENS": json.dumps(tokens),
        },
    )
    try:
        output, _ = await process.communicate()
        print(output.decode(), end="")
        if process.returncode or b"running 0 tests" in output:
            raise RuntimeError("Rust admission tests failed")
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()


async def exercise(service, keys):
    _, address, db, redis = service
    tokens = {
        k: keys[k]
        for k in ("normal", "limited", "disabled", "admin", "blocked", "fallback")
    }
    for feature in FLAGS:
        token = secrets.token_hex(32)
        tokens[feature] = token
        await db.execute(
            "INSERT INTO tenant_policies (tenant_id, policy_json) VALUES ($1,$2::jsonb)",
            feature,
            json.dumps(
                {
                    "tenant_id": feature,
                    "enabled": True,
                    "features": {feature: False},
                    "auth": {
                        "api_key_hash": "sha256:"
                        + hashlib.sha256(token.encode()).hexdigest()
                    },
                }
            ),
        )
    await db.execute(
        "INSERT INTO usage_daily (tenant_id,date,request_count) VALUES ('limited',current_date,1)"
    )
    # A corrupt counter must not grant unlimited work. Cover a minute rollover.
    minute = int(time.time()) // 60
    for bucket in (minute, minute + 1):
        await redis.set(f"ratelimit:tenant:blocked:{bucket}", "invalid", ex=120)
    await db.execute(
        "INSERT INTO usage_daily (tenant_id,date,request_count) VALUES ('fallback',current_date,NULL)"
    )
    maintenance = "shared_maintenance_blocks_every_route"
    await run_cases(address, tokens, "--skip", maintenance)
    await redis.set("platform:maintenance_mode", "true")
    await run_cases(address, tokens, "--exact", maintenance)
    for table in (
        "jobs",
        "job_callback_secrets",
        "job_deliveries",
        "job_usage_events",
        "audit_log",
        "capability_runs",
    ):
        assert not await db.fetchval(f"SELECT EXISTS(SELECT FROM {table})"), table
    usage = await db.fetch(
        "SELECT tenant_id,request_count,cloud_tokens FROM usage_daily ORDER BY tenant_id"
    )
    assert [tuple(row) for row in usage] == [("fallback", None, 0), ("limited", 1, 0)]
    for pattern in ("queue:jobs:*", "babilus:result:*", "*callback*"):
        assert not await redis.keys(pattern), pattern


async def main():
    # A cold build can span both rate-limit buckets seeded in exercise().
    build = await asyncio.create_subprocess_exec(*CARGO_TEST, "--no-run", cwd=ROOT)
    if await build.wait():
        raise RuntimeError("Rust admission tests failed to build")
    async with fixed_worker() as (worker, port), gateways(port) as (roles, keys, _):
        for role, service in roles.items():
            await exercise(service, keys)
            assert not worker.calls and not worker.errors
            print(f"{role}: no work, writes or charges on denied requests")


if __name__ == "__main__":
    asyncio.run(main())
