"""Start both service executables without inheriting the host environment or data."""

import asyncio
import base64
import json
import os
import secrets
import socket
import time
from collections import Counter
from contextlib import AsyncExitStack, ExitStack, asynccontextmanager
from email.parser import BytesHeaderParser
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory

import asyncpg
import httpx
from redis.asyncio import Redis

from tests.e2e.check_consumer import Pipeline, wait_state
from tests.parity.check_admin import DETAIL, WORKERS
from tests.parity.environment import (
    EXE,
    MODEL,
    ROOT,
    TENANTS,
    environment,
    seed,
    snapshot,
    stores,
)

CONSUMER = EXE.with_name("babilus-consumer")
LATENCY = (ROOT / "deploy/diagnostics/job-latency.sql").read_text()
EIGHT_DAYS = 8 * 86400


async def latency(db):
    async with db.transaction(readonly=True):
        return await db.fetchrow(LATENCY)


class Receiver(Pipeline):
    def __init__(self):
        super().__init__()
        self.decline_first = False
        self.arrived = asyncio.Event()
        self.release = asyncio.Event()

    async def serve(self, reader, writer):
        self.arrived.set()
        try:
            await asyncio.wait_for(self.release.wait(), 10)
            await super().serve(reader, writer)
        finally:
            writer.close()


HOST = "127.0.0.1"


def address(port):
    return f"http://{HOST}:{port}"


def reserve():
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        return str(sock.getsockname()[1])


async def listen(stack, handler):
    server = await asyncio.start_server(handler, HOST, 0)
    await stack.enter_async_context(server)
    return address(server.sockets[0].getsockname()[1])


async def endpoint(name, hits, reader, writer):
    try:
        line, headers = (await reader.readuntil(b"\r\n\r\n")).split(b"\r\n", 1)
        info = BytesHeaderParser().parsebytes(headers)
        assert "authorization" not in info
        body = await reader.readexactly(int(info.get("content-length", "0")))
        path = line.split()[1].decode()
        hits[name, path] += 1
        code = 200
        if path == "/health":
            code = 503 if name == "face" else 200
            data = {}
        elif name == "ollama" and path == "/api/embeddings":
            assert json.loads(body)["prompt"] == "embed"
            data = {"embedding": [1.0] + [0.0] * 767}
        elif name == "ollama" and path == "/api/version":
            data = {"version": "synthetic"}
        elif name == "ollama" and path == "/api/generate":
            assert json.loads(body) == {
                "model": "qwen3:30b-a3b",
                "prompt": "Reply with OK only.",
                "stream": False,
                "think": False,
                "options": {"num_predict": 16},
            }
            data = {"model": "qwen3:30b-a3b", "response": "OK", "done": True}
        elif name == "llm" and path == "/infer" and "task" not in json.loads(body):
            assert json.loads(body) == {
                "input": "Reply with OK only.",
                "options": {"max_tokens": 16},
            }
            hits["probe"] += 1
            data = {
                "status": "completed",
                "engine": "ollama",
                "mock": hits["probe"] == 1,
                "output": "OK",
            }
        elif (
            name == "llm"
            and path == "/infer"
            and json.loads(body)["task"] == "chat_completions"
        ):
            if "circuit-failure" in json.loads(body)["prompt"]:
                code = 503
                data = {}
            else:
                data = {"status": "completed", "output": "recovered"}
        elif name == "llm" and path == "/infer":
            assert json.loads(body)["task"] == "content_enrich"
            data = {
                "status": "completed",
                "output": json.dumps(
                    {
                        "primary_topic": "Gündem",
                        "summary": "Haber",
                        "urgency_score": 1,
                        "sentiment": "mixed",
                    }
                ),
            }
        else:
            raise AssertionError("misrouted request")
        reply = json.dumps(data).encode()
        writer.write(
            f"HTTP/1.1 {code} Test\r\nContent-Length: {len(reply)}\r\nConnection: close\r\n\r\n".encode()
            + reply
        )
        await writer.drain()
    finally:
        writer.close()
        await writer.wait_closed()


@asynccontextmanager
async def process(exe, env, *args):
    child = await asyncio.create_subprocess_exec(
        exe,
        *args,
        env=env,
        cwd=env["HOME"],
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        yield child
    finally:
        if child.returncode is None:
            child.terminate()
            try:
                await asyncio.wait_for(child.wait(), 8)
            except TimeoutError:
                child.kill()
                await child.wait()
                raise


async def reject(exe, env, stage, **changes):
    invalid = env | changes
    async with process(exe, invalid) as child:
        out, err = await asyncio.wait_for(child.communicate(), 6)
        assert not out and child.returncode == 1, stage
        assert err.endswith(f"unavailable at {stage}.\n".encode()), stage
        for key in ("PLATFORM_ADMIN_KEY", "JOB_SECRET_KEYS", "DATABASE_URL"):
            assert invalid[key].encode() not in err


async def check_provider_catalog(root, env):
    # Use check-only processes and a synthetic credential. No inference is sent.
    configured = env | {"OPENAI_API_KEY": "synthetic-" + secrets.token_hex(16)}
    catalog = root / "config/providers/registry.yaml"
    source = catalog.read_text()
    unsafe = source.replace("https://api.openai.com/v1", "https://untrusted.invalid/v1")
    assert unsafe != source
    for exe in (EXE, CONSUMER):
        async with process(exe, configured, "--check") as child:
            assert await asyncio.wait_for(child.communicate(), 6) == (b"", b"")
            assert child.returncode == 0
        try:
            catalog.write_text(unsafe)
            async with process(exe, configured, "--check") as child:
                out, err = await asyncio.wait_for(child.communicate(), 6)
                assert (
                    child.returncode == 1
                    and not out
                    and err.endswith(b"unavailable at cloud provider catalog.\n")
                )
                assert configured["OPENAI_API_KEY"].encode() not in err
        finally:
            catalog.write_text(source)


@asynccontextmanager
async def running(exe, env):
    gateway = exe == EXE
    port = env["BABILUS_BIND_PORT" if gateway else "JOB_METRICS_PORT"]
    async with process(exe, env) as child:
        started = await asyncio.wait_for(child.stdout.readline(), 8)
        assert started.strip() == (port.encode() if gateway else b"ready"), exe.name
        async with httpx.AsyncClient(base_url=address(port), trust_env=False) as client:
            assert (await client.get("/health")).json() == {"status": "ok"}
            ready = (await client.get("/ready")).json()
            assert ready["ready"] and ready["device_profile"] == env["DEVICE_PROFILE"]
            assert (await client.get("/metrics")).status_code == 401
            yield client
    assert child.returncode == 0


async def check_circuit(env, normal, hits):
    for key, value in [
        ("PROVIDER_CIRCUIT_ENABLED", "bad"),
        ("PROVIDER_CIRCUIT_WINDOW_SECONDS", "0"),
        ("PROVIDER_CIRCUIT_OPEN_SECONDS", "-1"),
        ("PROVIDER_CIRCUIT_FAILURE_THRESHOLD", "1.5"),
    ]:
        await reject(EXE, env, key, **{key: value})

    async def ask(client, *, ok=False, skipped=False):
        before = hits["llm", "/infer"]
        result = await client.post(
            "/v1/chat/completions",
            headers={"Authorization": "Bearer " + normal},
            json={
                "messages": [
                    {"role": "user", "content": "recover" if ok else "circuit-failure"}
                ]
            },
        )
        assert result.status_code == (200 if ok else 502)
        assert hits["llm", "/infer"] == before + int(not skipped)

    failures = f"provider_circuit:failures:local:{MODEL}"
    opened = f"provider_circuit:open_until:local:{MODEL}"
    config = env | {
        "PROVIDER_CIRCUIT_FAILURE_THRESHOLD": "2",
        "PROVIDER_CIRCUIT_WINDOW_SECONDS": "31",
        "PROVIDER_CIRCUIT_OPEN_SECONDS": "13",
    }
    async with Redis.from_url(env["VALKEY_URL"]) as redis:
        async with running(EXE, config) as client:
            await ask(client)
            assert await redis.get(failures) == b"1" and not await redis.exists(opened)
            assert 0 < await redis.ttl(failures) <= 31
            before = time.time()
            await ask(client)
            assert before + 13 <= float(await redis.get(opened)) <= time.time() + 13
            assert 31 < await redis.ttl(opened) <= 44
            await ask(client, skipped=True)
        # Disabling a breaker leaves other replicas' existing state untouched.
        async with running(EXE, env | {"PROVIDER_CIRCUIT_ENABLED": "off"}) as client:
            await ask(client, ok=True)
            assert await redis.exists(opened) and await redis.get(failures) == b"2"
            await ask(client)
            assert await redis.get(failures) == b"2"
        await redis.set(opened, str(time.time() - 1))
        async with running(EXE, env) as client:
            await ask(client, ok=True)
            assert not await redis.exists(opened, failures)
            for _ in range(4):
                await ask(client)
            assert await redis.get(failures) == b"4" and not await redis.exists(opened)
            assert 31 < await redis.ttl(failures) <= 60
            await ask(client)
            assert 120 < await redis.ttl(opened) <= 180
            await ask(client, skipped=True)


async def check_console(db, env):
    """The console listener opens only with complete settings of its own."""
    closed = env | {"CONSOLE_BIND_PORT": reserve()}
    url = address(closed["CONSOLE_BIND_PORT"])
    async with running(EXE, closed), httpx.AsyncClient(trust_env=False) as client:
        try:
            await client.get(url + "/health")
        except httpx.ConnectError:
            pass
        else:
            raise AssertionError("Console listener opened without an origin")
    key = json.dumps({"v1": base64.b64encode(secrets.token_bytes(32)).decode()})
    console = closed | {
        "CONSOLE_ORIGIN": "https://console.example.test",
        "CONSOLE_SECRET_KEYS": key,
    }
    for stage, changes in (
        ("CONSOLE_ORIGIN", {"CONSOLE_ORIGIN": "http://console.example.test"}),
        ("CONSOLE_SECRET_KEYS", {"CONSOLE_SECRET_KEYS": ""}),
        ("console keyring", {"CONSOLE_SECRET_KEYS": "{}"}),
        ("CONSOLE_BIND_PORT", {"CONSOLE_BIND_PORT": "0"}),
        (
            "CONSOLE_SECRET_KEYS must differ from job keys",
            {"CONSOLE_SECRET_KEYS": env["JOB_SECRET_KEYS"]},
        ),
    ):
        await reject(EXE, console, stage, **changes)
    async with process(EXE, console, "console-setup", "ada") as child:
        out, err = await asyncio.wait_for(child.communicate(), 8)
        assert child.returncode == 0 and not err and b"ada (admin)" in out
    async with running(EXE, console) as gateway:
        assert (await gateway.get("/v1/console/session")).status_code == 404
        async with httpx.AsyncClient(base_url=url, trust_env=False) as client:
            assert (await client.get("/health")).json() == {"status": "ok"}
            assert (await client.get("/v1/console/session")).status_code == 401
            assert (await client.get("/metrics")).status_code == 404
    # A missing key version stops the console. The gateway still starts without it.
    await reject(
        EXE,
        console,
        "console key versions",
        CONSOLE_SECRET_KEYS=key.replace('"v1"', '"v2"'),
        CONSOLE_SECRET_ACTIVE_VERSION="v2",
    )
    async with process(EXE, env, "--check") as child:
        assert await asyncio.wait_for(child.communicate(), 6) == (b"", b"")
        assert child.returncode == 0
    await db.execute("DELETE FROM console_users")


async def check_direct(env, hits):
    """Settings, health and the deployment probe without llm-service."""
    direct = env | {
        "LOCAL_TEXT_TRANSPORT": "direct",
        "VLLM_LLM_URL": "http://vllm-llm:8000/v1",
    }
    for exe in (EXE, CONSUMER):
        await reject(exe, env, "LOCAL_TEXT_TRANSPORT", LOCAL_TEXT_TRANSPORT="Direct")
        for key, value in (
            ("LLM_ENGINE", "llama"),
            ("LLM_ENGINE", ""),
            ("VLLM_LLM_URL", "http://other:8000/v1"),
        ):
            await reject(exe, direct, key, **{key: value})
        async with process(exe, direct, "--check") as child:
            assert await asyncio.wait_for(child.communicate(), 6) == (b"", b"")
            assert child.returncode == 0
    worker_calls = hits["llm", "/health"], hits["llm", "/infer"]
    async with running(EXE, direct) as gateway:
        response = await gateway.get(
            DETAIL,
            headers={
                "Authorization": "Bearer " + env["PLATFORM_ADMIN_KEY"],
                "Tailscale-User-Login": "test",
            },
        )
        assert response.json()["workers"]["llm"] == "ok"
        assert hits["ollama", "/api/version"] == 1
    # The default release requires Ollama. This vLLM address does not resolve.
    for engine, code in (("ollama", 0), ("vllm", 1)):
        async with process(EXE, direct | {"LLM_ENGINE": engine}, "--probe") as child:
            out, err = await asyncio.wait_for(child.communicate(), 20)
            assert child.returncode == code and not out, engine
            assert not err or b"local inference" in err
        async with Redis.from_url(env["VALKEY_URL"]) as redis:
            assert not await redis.exists("gpu_mutex:device:0")
    assert hits["ollama", "/api/generate"] == 1
    assert worker_calls == (hits["llm", "/health"], hits["llm", "/infer"])


async def check_host_gpu(gateway, admin, env, host):
    # Exercise the running service with a private sample and private proc tree.
    # An unavailable counter is never interpreted as an idle GPU.
    assert "gpu_activity" not in host
    profile = Path(env["HOST_PROC_PATH"]) / "driver/nvidia/gpus/private-id"
    profile.mkdir(parents=True)
    (profile / "information").write_text("Model: NVIDIA GB10\nGPU UUID: private-uuid\n")
    sample = Path(env["HOST_ROOT_PATH"]) / env["HOST_GPU_SAMPLE_PATH"]
    sample.write_text("NVIDIA GB10, [N/A], [N/A], [N/A], 0\n")

    async def check(source, usage):
        response = await gateway.get(DETAIL, headers=admin)
        assert response.status_code == 200
        host = response.json()["host"]
        assert host["gpu_activity"] == {
            "source": source,
            "devices": [{"name": "NVIDIA GB10", "utilization_percent": usage}],
        }
        assert "private-" not in json.dumps(host)
        assert all(
            device["name"] != "NVIDIA GB10"
            for device in (host["gpu_vram"] or {}).get("devices", [])
        )

    await asyncio.gather(*(check("nvidia-smi", 0) for _ in range(8)))
    os.utime(sample, (0, 0))
    await check("nvidia-proc", None)
    sample.unlink()
    await check("nvidia-proc", None)


async def exercise(db, env, normal, receiver, cb, hits):
    admin = {
        "Authorization": "Bearer " + env["PLATFORM_ADMIN_KEY"],
        "Tailscale-User-Login": "test",
    }
    tenant = {"Authorization": "Bearer " + normal}
    job = {
        "tenant_id": "normal",
        "job_type": "content.enrich",
        "input_urls": [],
        "options": {"input": "enrichment", "no_cache": True},
        "callback_secret": receiver.secret,
        "callback_url": cb + "/receive",
        "idempotency_key": "once",
    }
    async with running(EXE, env) as gateway:
        assert (
            await gateway.get(DETAIL, headers={"Authorization": admin["Authorization"]})
        ).status_code == 401
        detail = (await gateway.get(DETAIL, headers=admin)).json()
        assert detail["workers"] == dict.fromkeys(WORKERS, "ok") | {"face": "down"}
        assert hits == Counter({(name, "/health"): 1 for name in WORKERS})
        await check_host_gpu(gateway, admin, env, detail["host"])
        embed = await gateway.post(
            "/v1/text/embed",
            headers=tenant,
            json={"tenant_id": "normal", "input": "embed"},
        )
        assert embed.status_code == 200 and hits["ollama", "/api/embeddings"] == 1
        bad = await gateway.post(
            "/v1/jobs/submit",
            headers=tenant,
            json=job | {"callback_url": "http://10.0.0.1/deny"},
        )
        assert bad.status_code == 400
        accepted = await gateway.post("/v1/jobs/submit", headers=tenant, json=job)
        assert accepted.status_code == 202
        job_id = accepted.json()["job_id"]
        # Time in the queue may exceed the seven-day terminal secret window.
        await db.execute(
            """UPDATE jobs SET created_at=now()-interval '8 days',
            queued_at=now()-interval '8 days' WHERE id=$1""",
            job_id,
        )
        before = await latency(db)
        assert (
            before["queued_jobs"] == 1 and before["oldest_queued_seconds"] >= EIGHT_DAYS
        )
        assert before["pending_deliveries"] == 0 and before["wait_p95_ms"] is None
        # Preflight may not take queued work, run recovery or open a port.
        for exe in (EXE, CONSUMER):
            async with process(exe, env, "--check") as child:
                assert await asyncio.wait_for(child.communicate(), 6) == (b"", b"")
                assert child.returncode == 0
        # A replacement key cannot consume an already admitted job.
        await reject(
            CONSUMER,
            env,
            "job key versions",
            JOB_SECRET_KEYS=env["JOB_SECRET_KEYS"].replace('"v1"', '"v2"'),
            JOB_SECRET_ACTIVE_VERSION="v2",
        )
        assert (
            await db.fetchval("SELECT status FROM jobs WHERE id=$1", job_id) == "queued"
        )
        async with running(CONSUMER, env) as worker:
            assert (await worker.get(DETAIL, headers=admin)).status_code == 404
            try:
                await asyncio.wait_for(receiver.arrived.wait(), 8)
                pending = await latency(db)
                assert (
                    pending["queued_jobs"] == 0 and pending["pending_deliveries"] == 1
                )
                assert pending["oldest_pending_delivery_seconds"] >= 0
                assert (
                    pending["completed_samples"] == 1
                    and pending["delivered_samples"] == 0
                )
                assert (
                    pending["wait_p95_ms"] >= 1000 * EIGHT_DAYS
                    and pending["work_p95_ms"] >= 0
                )
                assert pending["delivery_p95_ms"] is None
            finally:
                receiver.release.set()
            info = await wait_state(db, job_id)
            after = await latency(db)
            assert (
                after["pending_deliveries"] == 0
                and after["oldest_pending_delivery_seconds"] is None
            )
            assert after["delivered_samples"] == 1 and after["delivery_p95_ms"] >= 0
            assert info["status"] == "completed" and info["sends"] == 1
            assert len(receiver.deliveries[job_id]) == 1 and not receiver.errors
            assert hits["llm", "/infer"] == 1
            assert (
                await db.fetchval(
                    "SELECT count(*) FROM job_usage_events WHERE job_id=$1", job_id
                )
                == 1
            )
            stats = (await worker.get("/metrics", headers=admin)).text
            assert 'babilus_process_info{component="job_consumer"} 1' in stats
            assert (
                'babilus_job_processing_ms_count{component="job_consumer",job_type="content.enrich",status="completed"} 1'
                in stats
            )
            assert (
                'babilus_job_queue_wait_ms_count{component="job_consumer",job_type="content.enrich"} 1'
                in stats
            )
            assert (
                'babilus_delivery_attempt_ms_count{component="job_consumer"} 1' in stats
            )
            assert job_id not in stats and receiver.secret not in stats
            assert (
                'babilus_callback_deliveries_total{component="job_consumer",status="success"} 1'
                in stats
            )
            assert "babilus_gpu_mutex_wait_ms" in stats
            assert (
                "babilus_gateway_duration_ms"
                in (await gateway.get("/metrics", headers=admin)).text
            )
            # The JSON reply of a health endpoint is a reachable, unsupported file.
            source = env["OLLAMA_URL"] + "/health"
            refused = await gateway.post(
                "/v1/jobs/submit",
                headers=tenant,
                json=job
                | {
                    "job_type": "recognize",
                    "input_urls": [{"url": source}],
                    "options": {},
                    "idempotency_key": "refused",
                },
            )
            assert refused.status_code == 202
            info = await wait_state(db, refused.json()["job_id"])
            assert json.loads(info["body"])["error_code"] == "MEDIA_TYPE_UNSUPPORTED"
            stats = (await worker.get("/metrics", headers=admin)).text
            assert (
                'babilus_job_failures_total{component="job_consumer",category="input",phase="failed",error_code="MEDIA_TYPE_UNSUPPORTED"} 1'
                in stats
            )
            assert source not in stats
            for enabled in [True, False]:
                response = await gateway.post(
                    "/v1/admin/maintenance/enable",
                    headers=admin,
                    json={"enabled": enabled},
                )
                assert response.status_code == 200
                for service in (worker, gateway):
                    assert (await service.get("/ready")).json()["ready"] is not enabled
        replay = await gateway.post("/v1/jobs/submit", headers=tenant, json=job)
        assert replay.json()["job_id"] == job_id
    assert len(receiver.deliveries[job_id]) == 1
    for code in (1, 0):
        async with process(EXE, env, "--probe") as child:
            out, err = await asyncio.wait_for(child.communicate(), 6)
            assert child.returncode == code and not out
            assert not err or b"local inference" in err
        # Process exit waits for both the database and Redis fences.
        async with Redis.from_url(env["VALKEY_URL"]) as redis:
            assert not await redis.exists("gpu_mutex:device:0")
    assert hits["probe"] == 2


async def main():
    with (
        TemporaryDirectory(dir="/tmp", prefix="babilus-service-") as tmp,
        ExitStack() as stack,
    ):
        root = Path(tmp)
        snapshot(root)
        stores(root, "db", stack)
        keys = {name: secrets.token_hex(32) for name in TENANTS}
        await seed(
            root / "db", keys, (root / "database/schema/init.sql").read_text(), 5000
        )
        async with AsyncExitStack() as resources:
            db = await asyncpg.connect(
                host=str(root / "db"), user="pilot", database="pilot"
            )
            resources.push_async_callback(db.close)
            receiver = Receiver()
            cb = await listen(resources, receiver.serve)
            env = environment(root) | {
                "BABILUS_RUNTIME": "service",
                "HOST_ROOT_PATH": str(root),
                "HOST_PROC_PATH": str(root / "proc"),
                "HOST_GPU_METRICS": "true",
                "HOST_GPU_SAMPLE_PATH": "nvidia-gpu.csv",
                "DATABASE_URL": f"postgresql://pilot@/pilot?host={root}/db",
                "VALKEY_URL": f"unix://{root}/db/redis.sock",
                "BABILUS_CONFIG_DIR": str(root / "config"),
                "DEVICE_PROFILE": "dgx-spark-gb10",
                "PLATFORM_ADMIN_KEY": secrets.token_hex(32),
                "OPS_REQUIRE_TAILSCALE": "true",
                "JOB_SECRET_KEYS": json.dumps(
                    {"v1": base64.b64encode(secrets.token_bytes(32)).decode()}
                ),
                "SSRF_ALLOWED_HOSTS": HOST,
                "BABILUS_BIND_PORT": reserve(),
                "JOB_METRICS_PORT": reserve(),
            }
            # No worker origins, model credentials, GPU devices or inference probes.
            cpu = env | {"DEVICE_PROFILE": "vps-cpu", "HOST_GPU_METRICS": "false"}
            async with running(EXE, cpu) as gateway, running(CONSUMER, cpu):
                ready = (await gateway.get("/ready")).json()
                assert ready["gpu"] == {"count": 0, "available": False, "mock": False}
                health = await gateway.get(
                    DETAIL,
                    headers={
                        "Authorization": "Bearer " + env["PLATFORM_ADMIN_KEY"],
                        "Tailscale-User-Login": "test",
                    },
                )
                assert health.json()["workers"] == {}
            hits = Counter()
            for name in (*WORKERS, "ollama"):
                key = (
                    "OLLAMA_URL"
                    if name == "ollama"
                    else name.upper().replace("-", "_") + "_SERVICE_URL"
                )
                env[key] = await listen(resources, partial(endpoint, name, hits))
            await reject(EXE, env, "BABILUS_RUNTIME", BABILUS_RUNTIME="prod")
            await reject(EXE, env, "service environment", BABILUS_TEST_MEDIA="1")
            await reject(
                EXE, env, "HOST_LOG_RELAY_DIR", HOST_LOG_RELAY_DIR="../outside"
            )
            await reject(
                EXE, env, "BABILUS_HEALTH_WORKERS", BABILUS_HEALTH_WORKERS="unknown"
            )
            for exe in (EXE, CONSUMER):
                for field in ("BABILUS_DEPLOYMENT_PROFILE", "DEVICE_PROFILE"):
                    await reject(exe, env, "service environment", **{field: " DeMo "})
            await reject(
                EXE,
                env,
                "PLATFORM_ADMIN_KEY",
                PLATFORM_ADMIN_KEY="change-me-platform-admin-key",
            )
            await reject(EXE, env, "LLM_MOCK", LLM_MOCK="true")
            await reject(EXE, env, "DEVICE_PROFILE", DEVICE_PROFILE="missing")
            await reject(
                EXE, env, "PLAYGROUND_DAILY_REQUESTS", PLAYGROUND_DAILY_REQUESTS="none"
            )
            await reject(
                CONSUMER,
                env,
                "JOB_CONSUMER_CONCURRENCY",
                JOB_CONSUMER_CONCURRENCY="bad",
            )
            await reject(
                EXE,
                env,
                "LLM_SERVICE_URL",
                LLM_SERVICE_URL="http://user:secret@localhost",
            )
            await check_provider_catalog(root, env)
            await exercise(db, env, keys["normal"], receiver, cb, hits)
            await check_console(db, env)
            await check_direct(env, hits)
            await check_circuit(env, keys["normal"], hits)
            await db.execute(
                "UPDATE schema_migrations SET checksum='drift' WHERE version=7"
            )
            for exe in (EXE, CONSUMER):
                await reject(exe, env, "schema ledger")
            assert (
                await db.fetchval(
                    "SELECT checksum FROM schema_migrations WHERE version=7"
                )
                == "drift"
            )
    print(
        "Service mode passed preflight, routing, queue ownership, signed delivery, usage, metrics and shutdown"
    )


if __name__ == "__main__":
    asyncio.run(main())
