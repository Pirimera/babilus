"""Verify GPU admission against private PostgreSQL and Redis, with no physical GPU.

Both local text transports must hold the device until the engine is released.
"""

from __future__ import annotations

import asyncio
import json
import re
from email.parser import BytesHeaderParser

import httpx
import yaml

from tests.fixtures.fixture import encode
from tests.integration.check_operations import verify_private_stores
from tests.parity.check_admin import DETAIL
from tests.parity.check_audio import AUDIO, BODY, SPEECH
from tests.parity.compare import PATH, headers, request
from tests.parity.environment import MODEL, gateways

KEY = "gpu_mutex:device:"
OTHER = b"C:" + b"f" * 32
LOCK = "SELECT pg_try_advisory_lock(hashtext('babilus.gpu'), $1::int)"
UNLOCK = "SELECT pg_advisory_unlock(hashtext('babilus.gpu'), $1::int)"
HOLDER = """
    SELECT pid FROM pg_locks WHERE locktype = 'advisory' AND granted
    AND classid = hashtext('babilus.gpu')::oid AND objid = $1::oid AND objsubid = 2
"""


class Worker:
    def __init__(self, direct):
        self.direct = direct
        self.started = asyncio.Event()
        self.released = asyncio.Event()
        self.calls = 0

    async def handle(self, reader, writer):
        try:
            path = (await reader.readline()).split()[1]
            fields = BytesHeaderParser().parsebytes(await reader.readuntil(b"\r\n\r\n"))
            raw = await reader.readexactly(int(fields.get("Content-Length", "0")))
            assert path != b"/infer" or b'"tts"' in raw or not self.direct
            if path not in (b"/health", b"/api/version"):
                self.calls += 1
            writer.write(b"HTTP/1.1 200 OK\r\nConnection: close\r\n")
            generate = json.loads(raw) if path == b"/api/generate" else None
            if generate and not generate["stream"] and "hold" in generate["prompt"]:
                self.released.clear()
                self.started.set()
                await asyncio.wait_for(reader.read(1), 35)
                self.released.set()
            elif generate:
                self.released.clear()
                writer.write(b"Content-Type: application/x-ndjson\r\n\r\n")
                done = not generate["stream"]
                writer.write(encode({"response": "Merhaba!", "done": done}) + b"\n")
                await writer.drain()
                if not done:
                    await asyncio.wait_for(reader.read(1), 35)
                    self.released.set()
            elif path == b"/infer/stream":
                self.released.clear()
                writer.write(b"Content-Type: application/x-ndjson\r\n\r\n")
                writer.write(encode({"content": "Merhaba!"}) + b"\n")
                await writer.drain()
                # Leave the upstream unfinished until cancellation or fence loss.
                await asyncio.wait_for(reader.read(1), 35)
                self.released.set()
            else:
                writer.write(b"Content-Type: application/json\r\n\r\n")
                if raw and json.loads(raw).get("task") == "tts":
                    writer.write(encode(SPEECH))
                else:
                    writer.write(encode({"status": "completed", "output": "Merhaba!"}))
                await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError):
            self.released.set()
        finally:
            writer.close()


def replace(path, document):
    temp = path.with_suffix(".fixture")
    temp.write_text(yaml.safe_dump(document, sort_keys=False))
    temp.replace(path)


async def verify(service, worker, keys):
    _, url, db, redis = service
    root = (await verify_private_stores("fresh", db, redis)).parent / "config"
    devices = root / "devices/profiles.yaml"
    config = yaml.safe_load(devices.read_bytes())
    profile = config["profiles"]["dev-local"]
    key = KEY + "0"
    admin = headers(keys["admin"])
    await db.execute(
        """UPDATE tenant_policies SET policy_json=jsonb_set(policy_json,
           '{task_overrides,audio_tts}', '{"max_ms":150}'::jsonb) WHERE tenant_id='deadline'"""
    )

    async def blocked():
        calls = worker.calls
        result = await client.post(
            PATH, headers=headers(keys["deadline"]), json=request("blocked", False)
        )
        assert result.status_code == 502 and worker.calls == calls

    async def released(device, expected=None):
        async with asyncio.timeout(4):
            await worker.released.wait()
            while await db.fetchval(HOLDER, device) is not None:
                await asyncio.sleep(0.02)
            assert await redis.get(KEY + str(device)) == expected

    def stream():
        return client.stream("POST", PATH, json=request("hold"))

    async with httpx.AsyncClient(
        base_url=url, headers=headers(keys["normal"]), trust_env=False, timeout=35
    ) as client:
        # CPU-only profiles bypass the mutex.
        await redis.set(key, OTHER, ex=60)
        result = await client.post(PATH, json=request("cpu", False))
        assert result.status_code == 200 and worker.calls == 1
        assert await redis.get(key) == OTHER

        # Treat speech as a GPU engine. The shipped eSpeak NG needs no device.
        groups = root / "models/gpu.yaml"
        catalog = yaml.safe_load(groups.read_bytes())
        assert "tts-service" in catalog["gpu_mutex_groups"]["light"]
        catalog["gpu_mutex_groups"]["light"].remove("tts-service")
        catalog["gpu_mutex_groups"]["B"].append("tts-service")
        replace(groups, catalog)
        profile["gpu"]["count"] = 1
        profile["gpu_mutex"] = {"mode": "single_heavy"}
        replace(devices, config)

        # Both stores must grant access. A failed SET NX must release the PG session.
        await blocked()
        assert await redis.get(key) == OTHER
        assert await db.fetchval(LOCK, 0)
        await redis.delete(key)
        await blocked()
        assert not await redis.exists(key)
        assert await db.fetchval(UNLOCK, 0)

        failures = f"provider_circuit:failures:local:{MODEL}"
        # Neither GPU wait reached a worker, even though both requests timed out.
        assert not await redis.exists(failures)
        # A stream that has sent bytes still respects the original request deadline.
        result = await client.post(
            PATH, headers=headers(keys["deadline"]), json=request("mid-deadline")
        )
        assert result.status_code == 200
        assert b"INFERENCE_FAILED" in result.content and b"[DONE]" not in result.content
        await released(0)
        assert await redis.get(failures) == b"1"

        # A streamed response owns the physical device, including between tokens.
        async with stream() as response:
            assert response.status_code == 200
            owner = await redis.get(key)
            assert re.fullmatch(rb"A:[a-f0-9]{32}", owner)
            assert not await db.fetchval(LOCK, 0)
            report = await client.get(DETAIL, headers=admin)
            assert report.json()["gpu_mutex"] == {"A": owner[2:10].decode()}
            assert owner[2:] not in report.content
            async with asyncio.timeout(15):
                while await redis.pttl(key) > 24_000:
                    await asyncio.sleep(0.2)
                while await redis.pttl(key) < 27_000:
                    await asyncio.sleep(0.2)
            assert await redis.get(key) == owner
            await redis.set(key, OTHER, ex=60)
        # Cancelling a stale stream cannot delete a successor's lease.
        await released(0, OTHER)
        await redis.delete(key)

        # Losing Redis ownership revokes upstream I/O on the next renewal.
        async with stream() as response:
            assert response.status_code == 200
            await redis.delete(key)
            await blocked()  # Even with Redis empty, PG fences the worker.
            await redis.set(key, OTHER, ex=60)
            body = await asyncio.wait_for(response.aread(), 14)
            assert b"INFERENCE_FAILED" in body and b"[DONE]" not in body
        await released(0, OTHER)
        assert await redis.ttl(key) > 35

        # Multiple groups can share a physical device. The ordinal determines
        # contention. A terminated private backend must revoke the worker too.
        profile["gpu"]["count"] = 2
        profile["gpu_mutex"] = {
            "mode": "multi_gpu",
            "device_by_group": {"A": 1, "B": 1, "C": 0},
        }
        replace(devices, config)
        async with stream() as response:
            assert response.status_code == 200
            assert (await redis.get(KEY + "1")).startswith(b"A:")
            assert await redis.get(key) == OTHER
            # This TTS request uses group B, but cannot preempt A on device 1.
            calls = worker.calls
            audio = await client.post(
                AUDIO,
                json={**BODY, "tenant_id": "deadline"},
                headers=headers(keys["deadline"]),
            )
            assert audio.status_code == 502 and worker.calls == calls
            pid = await db.fetchval(HOLDER, 1)
            assert pid and pid != db.get_server_pid()
            assert await db.fetchval("SELECT pg_terminate_backend($1)", pid)
            body = await asyncio.wait_for(response.aread(), 4)
            assert b"INFERENCE_FAILED" in body and b"[DONE]" not in body
        await released(1)
        if worker.direct:
            # Buffered requests hold the device as well, and no worker remains to
            # continue generation after the caller leaves or the lease is lost.
            for cause in ("disconnect", "fence"):
                worker.started.clear()
                call = asyncio.create_task(
                    client.post(PATH, json=request("hold", False))
                )
                await asyncio.wait_for(worker.started.wait(), 5)
                pid = await db.fetchval(HOLDER, 1)
                assert pid
                if cause == "disconnect":
                    call.cancel()
                    await asyncio.gather(call, return_exceptions=True)
                else:
                    assert await db.fetchval("SELECT pg_terminate_backend($1)", pid)
                await asyncio.wait_for(
                    worker.released.wait(), 1 + 3 * (cause == "fence")
                )
                await released(1)
                if cause == "fence":
                    assert (await call).status_code == 502
            calls = worker.calls
        audio = await client.post(AUDIO, json=BODY)
        assert audio.status_code == 200 and worker.calls == calls + 1
        await released(1)

        catalog["gpu_mutex_groups"]["light"].append("llm-service")
        replace(groups, catalog)
        await blocked()

        # Neither a lost fence nor a lost Redis lease is a model error.
        assert await redis.get(failures) == b"1"
        metrics = await client.get("/metrics", headers=admin)
        assert owner[2:] not in metrics.content
        for group in ("A", "B"):
            assert (
                f'babilus_gpu_mutex_wait_ms_count{{component="gateway",group="{group}",status="acquired"}}'
                in metrics.text
            )
        for event, count in (("lost", 1), ("fence_lost", 1 + worker.direct)):
            assert (
                f'babilus_gpu_lease_events_total{{component="gateway",event="{event}"}} {count}'
                in metrics.text
            )


async def main():
    for transport in ("worker", "direct"):
        worker = Worker(transport == "direct")
        server = await asyncio.start_server(worker.handle, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        settings = {"LOCAL_TEXT_TRANSPORT": transport}
        async with (
            server,
            gateways(port, timeout_ms=30_000, settings=settings) as (roles, keys, _),
        ):
            await verify(roles["fresh"], worker, keys)
        print(
            f"Rust GPU admission, fencing, renewal, cancellation and redaction passed ({transport})"
        )


if __name__ == "__main__":
    asyncio.run(main())
