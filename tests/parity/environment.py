"""Isolated, single-core Rust gateways with fresh and upgraded databases. Does not inherit application settings."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import secrets
from contextlib import AsyncExitStack, ExitStack, asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import asyncpg
import yaml
from redis.asyncio import Redis

from tools.database.migrations import migrate
from tools.lib.isolated import environment, snapshot, stores

ROOT = Path(__file__).resolve().parents[2]
MODEL = "qwen3-30b-a3b"
ROLES = ("upgraded", "fresh")
CONSOLE_ORIGIN = "https://console.example.test"
TENANTS = {
    "normal": {},
    "disabled": {"enabled": False},
    "denied": {"features": {"text": False}},
    "denied-task": {"features": {"chat_completions": False}},
    "limited": {"quota": {"daily_requests": 1}},
    "fallback": {
        "task_overrides": {
            "chat_completions": {
                "primary": {"tier": "local", "model": "unavailable"},
                "fallback": {"tier": "local", "model": MODEL},
            }
        }
    },
    "blocked": {
        "task_overrides": {
            "chat_completions": {
                "primary": {
                    "tier": "cloud",
                    "provider": "anthropic",
                    "model": "claude-sonnet-4-6",
                },
                "fallback": None,
            }
        }
    },
    "deadline": {"task_overrides": {"chat_completions": {"max_ms": 150}}},
}
EXE = (
    Path(os.getenv("CARGO_TARGET_DIR", ROOT / "target")).resolve()
    / "release/babilus-gateway"
)


def apply_remote(env, remote):
    from babilus_shared.remote import KEYS

    assert remote.keys() == KEYS
    assert remote["BABILUS_REMOTE_IP"] == "127.0.0.1"
    assert int(remote["BABILUS_REMOTE_PORT"]) >= 32768
    assert remote["BABILUS_REMOTE_TOKEN"] == "synthetic-remote-token"
    env.update(remote, BABILUS_DEPLOYMENT_PROFILE="cpu-remote")


async def seed(directory, keys, schema, timeout_ms):
    conn = await asyncpg.connect(host=str(directory), user="pilot", database="postgres")
    try:
        await conn.execute("CREATE DATABASE pilot")
    finally:
        await conn.close()
    db = await asyncpg.connect(host=str(directory), user="pilot", database="pilot")
    try:
        if directory.name == "upgraded":
            await db.execute((ROOT / "tests/fixtures/schema_010.sql").read_text())
            assert await migrate(db, apply=True) == [11, 12, 13, 14, 15, 16, 17, 18, 19]
        else:
            await db.execute(schema)
        assert await migrate(db) == []
        for tenant, override in TENANTS.items():
            digest = hashlib.sha256(keys[tenant].encode()).hexdigest()
            document = {
                "tenant_id": tenant,
                "enabled": True,
                "auth": {"api_key_hash": "sha256:" + digest},
                "quota": {"daily_requests": 100000},
                "features": {"text": True},
                "cloud_fallback": {"enabled": False},
                "models": {"llm": MODEL},
                "task_overrides": {"chat_completions": {"max_ms": timeout_ms}},
                **override,
            }
            await db.execute(
                "INSERT INTO tenant_policies(tenant_id, policy_json) VALUES ($1, $2::jsonb)",
                tenant,
                json.dumps(document),
            )
    finally:
        await db.close()


CLOUD_PROVIDERS = (
    "openai",
    "anthropic",
    "google",
    "deepseek",
    "zai",
    "meta",
    "moonshot",
)


def cloud_snapshot(root, port):
    if not 32768 <= port <= 65535:
        raise ValueError("Expected a private cloud fixture port")
    path = root / "config/providers/registry.yaml"
    doc = yaml.safe_load(path.read_text())
    cloud = {k: v for k, v in doc["providers"].items() if v["tier"] == "cloud"}
    assert set(cloud) == set(CLOUD_PROVIDERS)
    for name, spec in cloud.items():
        assert spec["api_key_env"] == name.upper() + "_API_KEY"
        spec["base_url"] = f"http://127.0.0.1:{port}/{name}"
    path.write_text(yaml.safe_dump(doc, sort_keys=False))


async def start_gateway(
    root,
    role,
    worker_port,
    cpu,
    stack,
    admin,
    job_key,
    rate_limit,
    media,
    identity,
    cloud_port,
    device_profile,
    remote,
    hardware,
    settings,
):
    env = environment(root) | (settings or {})
    if remote:
        apply_remote(env, remote)

    async def child(*args, **kwargs):
        proc = await asyncio.create_subprocess_exec(*args, env=env, **kwargs)

        async def shutdown():
            if proc.returncode is None:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), 5)
                except TimeoutError:
                    proc.kill()
                    await proc.wait()

        stack.push_async_callback(shutdown)
        os.sched_setaffinity(proc.pid, {cpu})
        return proc

    env.update(
        BABILUS_RUN_LEDGER="1",
        PLATFORM_ADMIN_KEY=admin,
        OPS_REQUIRE_TAILSCALE=str(identity).lower(),
        JOB_SECRET_KEYS=json.dumps({"v1": job_key}),
        SSRF_ALLOWED_HOSTS="receiver.invalid,media.invalid",
        RATE_LIMIT_RPM=str(rate_limit),
        DOCKER_LOGS_ENABLED="true" if (root / "log-test.sock").is_socket() else "false",
        DOCKER_SOCKET_PATH=str(root / "log-test.sock"),
    )
    if media:
        env["VLM_MOCK"] = "false"
        # Only the local vision fixture needs to load synthetic images from loopback.
        env["SSRF_ALLOWED_HOSTS"] += ",127.0.0.1"
        env["BABILUS_TEST_MEDIA"] = "1"
    if cloud_port is not None:
        env["BABILUS_TEST_CLOUD_PORT"] = str(cloud_port)
    if hardware is not None:
        env["BABILUS_TEST_HARDWARE"] = json.dumps(hardware)
    env.update(
        BABILUS_TEST_DEVICE_PROFILE=device_profile,
        BABILUS_TEST_SOURCE=role,
        BABILUS_TEST_DIR=str(root),
        BABILUS_TEST_WORKER_PORT=str(worker_port),
    )
    proc = await child(str(EXE), cwd=root, stdout=asyncio.subprocess.PIPE)
    port = int(await asyncio.wait_for(proc.stdout.readline(), 10))
    console = (
        int(await asyncio.wait_for(proc.stdout.readline(), 10))
        if env.get("CONSOLE_ORIGIN")
        else None
    )
    return proc.pid, port, console, env


@asynccontextmanager
async def gateways(
    worker_port,
    *,
    timeout_ms=5000,
    rate_limit=100_000,
    media=False,
    log_handler=None,
    identity=False,
    cloud_port=None,
    device_profile="dev-local",
    remote=None,
    capability_models=None,
    include_upgraded=True,
    hardware=None,
    settings=None,
    console=False,
):
    if not 32768 <= worker_port <= 65535 or not 1 <= rate_limit <= 1_000_000:
        raise ValueError("Invalid test worker or rate limit")
    if not EXE.is_file():
        raise RuntimeError("Build the locked Rust release first")
    cpu = max(os.sched_getaffinity(0))
    keys = {name: secrets.token_hex(32) for name in TENANTS}
    keys["admin"] = secrets.token_hex(32)
    job_key = base64.b64encode(os.urandom(32)).decode()
    keys["job_key"] = job_key
    if console:
        # The listener URLs of each installation are added once the gateways run.
        console_key = base64.b64encode(os.urandom(32)).decode()
        settings = (settings or {}) | {
            "CONSOLE_ORIGIN": CONSOLE_ORIGIN,
            "CONSOLE_SECRET_KEYS": json.dumps({"v1": console_key}),
        }
        keys["console"], keys["console_env"] = {}, {}
        keys["console_key"] = console_key
    with (
        TemporaryDirectory(dir="/tmp", prefix="babilus-chat-") as temp,
        ExitStack() as infrastructure,
    ):
        root = Path(temp)
        snapshot(root)
        if capability_models is not None:
            path = root / "config/devices/profiles.yaml"
            profiles = yaml.safe_load(path.read_text())
            profiles["profiles"][device_profile]["capability_models"] = (
                capability_models
            )
            path.write_text(yaml.safe_dump(profiles))
        if cloud_port is not None:
            cloud_snapshot(root, cloud_port)
        schema = (root / "database/schema/init.sql").read_text()
        async with AsyncExitStack() as services:
            if log_handler is not None:
                server = await asyncio.start_unix_server(
                    log_handler, root / "log-test.sock"
                )
                await services.enter_async_context(server)
            by_role = {}
            for role in ROLES if include_upgraded else ("fresh",):
                stores(root, role, infrastructure)
                await seed(root / role, keys, schema, timeout_ms)
                pid, port, console_port, env = await start_gateway(
                    root,
                    role,
                    worker_port,
                    cpu,
                    services,
                    keys["admin"],
                    job_key,
                    rate_limit,
                    media,
                    identity,
                    cloud_port,
                    device_profile,
                    remote,
                    hardware,
                    settings,
                )
                db = await asyncpg.connect(
                    host=str(root / role), user="pilot", database="pilot"
                )
                services.push_async_callback(db.close)
                redis = Redis(unix_socket_path=str(root / role / "redis.sock"))
                services.push_async_callback(redis.aclose)
                by_role[role] = (pid, f"http://127.0.0.1:{port}", db, redis)
                if console:
                    keys["console"][role] = f"http://127.0.0.1:{console_port}"
                    keys["console_env"][role] = env
            yield by_role, keys, cpu
