"""End-to-end failures from Rust job execution, including pre-existing disabled jobs."""

from __future__ import annotations

import asyncio
import json
from collections import Counter
from email.parser import BytesHeaderParser

import httpx

from tests.e2e.check_consumer import Pipeline, wait_state
from tests.fixtures.fixture import HIDDEN, encode
from tests.parity.check_vision import GOOD, PNG
from tests.parity.consumer import consume
from tests.parity.environment import gateways

ACTIVE = {
    "content.enrich": "SCHEMA_VALIDATION_FAILED",
    "vision.analyze": "VISION_ANALYSIS_FAILED",
    "recognize": "Job rejected",
    "recognize_and_transform": "Job rejected",
    "transform": "Job rejected",
    "video.keyframe": "Job rejected",
}
DISABLED = {
    "image.generate": "IMAGE_GENERATION_UNAVAILABLE",
    "voice.clone": "VOICE_CLONE_UNAVAILABLE",
}
EXPECTED = ACTIVE | DISABLED


def invalid_output(task):
    if task == "faces":
        face = {**GOOD["faces"][1], "celebrity": {"name": HIDDEN, "confidence": 93.5}}
        return {"status": "completed", "faces": [face]}
    if task == "content_enrich":
        return {"status": "completed", "output": HIDDEN}
    if task == "keyframe":
        return {"status": "completed", "keyframes": [{"data_base64": HIDDEN}]}
    if task == "transform":
        # A definitive failure over HTTP 200 is permanent. A lost connection is retryable.
        return {"status": "failed", "error": HIDDEN}
    assert task in ("labels", "moderation")
    return {"status": "completed", task: HIDDEN}


class FailedWorker:
    def __init__(self):
        self.calls = Counter()
        self.errors = []
        self.pending = asyncio.Event()

    async def serve(self, reader, writer):
        try:
            request = await reader.readuntil(b"\r\n\r\n")
            first, rest = request.split(b"\r\n", 1)
            headers = BytesHeaderParser().parsebytes(rest)
            assert "Authorization" not in headers
            if first.startswith(b"GET /media/image "):
                self.calls["download"] += 1
                data = PNG
            else:
                assert first.startswith(b"POST /infer ")
                size = int(headers["Content-Length"])
                assert 0 < size < 100_000
                payload = json.loads(await reader.readexactly(size))
                task = payload.get("task", "transform")
                self.calls[task] += 1
                if task == "text":
                    # The earlier task fails, so the consumer must drop this request.
                    self.pending.set()
                    assert await asyncio.wait_for(reader.read(1), 5) == b""
                    self.calls["dropped"] += 1
                    return
                if task == "labels" and "job_id" in payload:
                    await asyncio.wait_for(self.pending.wait(), 5)
                data = encode(invalid_output(task))
            writer.write(
                b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: %d\r\n\r\n"
                % len(data)
                + data
            )
            await writer.drain()
        except (
            KeyError,
            ValueError,
            AssertionError,
            TimeoutError,
            asyncio.IncompleteReadError,
        ) as exc:
            self.errors.append(type(exc).__name__)
        finally:
            writer.close()
            await writer.wait_closed()


async def admit(client, db, port, secret):
    jobs = {}
    for kind in EXPECTED:
        options = {}
        if kind == "content.enrich":
            options = {"input": "enrichment", "no_cache": True}
        elif kind == "recognize":
            options = {"tasks": ["labels", "text"]}
        elif kind == "recognize_and_transform":
            options = {"tasks": ["faces"]}
        body = {
            "tenant_id": "normal",
            "job_type": kind,
            "priority": "normal",
            "options": options,
            "input_urls": []
            if kind == "content.enrich"
            else [{"url": f"http://127.0.0.1:{port}/media/image"}],
            "callback_url": "https://receiver.invalid/receive",
            "callback_secret": secret,
        }
        response = await client.post("/v1/jobs/submit", json=body)
        if kind in DISABLED:
            assert response.status_code == 503
            assert response.json()["detail"]["error"]["code"] == DISABLED[kind]
            # Simulate a job queued before this engine was disabled. A non-idempotent
            # admission gives it a real encrypted callback secret and queue position.
            response = await client.post(
                "/v1/jobs/submit", json=body | {"job_type": "transform"}
            )
        assert response.status_code == 202, (kind, response.status_code)
        job = response.json()["job_id"]
        jobs[kind] = job
        if kind in DISABLED:
            updated = await db.execute(
                """UPDATE jobs SET job_type=$2
                WHERE id=$1 AND status='queued' AND request_digest IS NULL""",
                job,
                kind,
            )
            assert updated == "UPDATE 1"
    assert await db.fetchval("SELECT count(*) FROM jobs") == len(EXPECTED)
    return jobs


async def run(role, service, keys, worker, receiver, port, target):
    _, url, db, redis = service
    worker.calls.clear()
    worker.pending.clear()
    receiver.decline_first = False
    async with httpx.AsyncClient(
        base_url=url,
        trust_env=False,
        headers={"Authorization": "Bearer " + keys["normal"]},
    ) as client:
        jobs = await admit(client, db, port, receiver.secret)
        async with consume(service, keys, port, target, attempts=3):
            for kind, job in jobs.items():
                row = await wait_state(db, job)
                assert (
                    row["status"] == "failed" and row["error_message"] == EXPECTED[kind]
                ), (role, kind, row["status"], row["error_message"])
                assert row["attempts"] == (3 if kind == "content.enrich" else 1), (
                    role,
                    kind,
                    row["attempts"],
                )
                assert row["sends"] == 1 and receiver.deliveries[job] == [row["body"]]
                event = json.loads(row["body"])
                assert event["error"] == EXPECTED[kind] and event["status"] == "failed"
                assert event["job_type"] == kind and event["job_id"] == job
                assert HIDDEN not in row["result_json"]
                if kind == "vision.analyze":
                    assert event["vision"] == {
                        "status": "failed",
                        "moderation": None,
                        "errors": {
                            "labels": "INVALID_RESPONSE",
                            "moderation": "INVALID_RESPONSE",
                        },
                    }
                view = await client.get(f"/v1/jobs/{job}")
                assert view.status_code == 200 and HIDDEN not in view.text
                assert view.json()["error"] == EXPECTED[kind]
                if EXPECTED[kind] == "Job rejected":
                    code = (
                        "WORKER_FAILED"
                        if kind == "transform"
                        else "WORKER_RESPONSE_INVALID"
                    )
                    assert event["error_code"] == view.json()["error_code"] == code
                else:
                    assert "error_code" not in event and "error_code" not in view.json()
                assert view.json()["callback_delivery"]["callback_delivered"] is True
        # No stale queue entry, duplicate accounting or callback after permanent failure.
        assert await redis.zcard("queue:jobs:v2:normal") == 0
        failed = await redis.lrange("queue:jobs:dlq", 0, -1)
        assert sorted(failed) == sorted(job.encode() for job in jobs.values())
        assert not await db.fetchval("SELECT count(*) FROM usage_daily")
        events = await db.fetch(
            "SELECT job_id,request_count,cloud_tokens,gpu_seconds FROM job_usage_events"
        )
        assert sorted(row["job_id"] for row in events) == sorted(jobs.values())
        assert all(
            row["request_count"] == row["cloud_tokens"] == row["gpu_seconds"] == 0
            for row in events
        )
        assert not receiver.errors and not worker.errors
        # Both disabled jobs stop before provider or media access. The failed first
        # stage of recognize_and_transform must not trigger thumbnail work either.
        assert worker.calls == Counter(
            content_enrich=3,
            download=3,
            labels=2,
            text=1,
            dropped=1,
            faces=1,
            moderation=1,
            transform=1,
            keyframe=1,
        ), (role, worker.calls)
    print(
        f"{role} gateway → Rust consumer: 6 failure paths, 2 disabled legacy jobs, no charges"
    )


async def main():
    fixture = FailedWorker()
    receiver = Pipeline()
    server = await asyncio.start_server(fixture.serve, "127.0.0.1", 0)
    callbacks = await asyncio.start_server(receiver.serve, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    target = callbacks.sockets[0].getsockname()[1]
    async with server, callbacks, gateways(port, media=True) as (roles, keys, _):
        for role, service in roles.items():
            await run(role, service, keys, fixture, receiver, port, target)


if __name__ == "__main__":
    asyncio.run(main())
