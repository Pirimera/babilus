"""Exercise both gateways with the isolated Rust worker and a signed loopback receiver."""

from __future__ import annotations

import asyncio
import base64
import hmac
import json
import secrets
import time
from collections import defaultdict
from email.parser import BytesHeaderParser

import httpx

from tests.fixtures.fixture import HIDDEN, USAGE
from tests.parity.check_vision import GOOD, PNG
from tests.parity.consumer import consume
from tests.parity.environment import gateways

KINDS = (
    "content.enrich",
    "transform",
    "recognize",
    "recognize_and_transform",
    "video.keyframe",
    "vision.analyze",
)


class Pipeline:
    def __init__(self):
        self.secret = secrets.token_hex(32)
        self.calls = []
        self.deliveries = defaultdict(list)
        self.errors = []
        self.stalled = asyncio.Event()
        self.stall = False
        self.decline_first = True
        self.retry_once = False
        self.recognitions = defaultdict(lambda: asyncio.Barrier(3))

    async def serve(self, reader, writer):
        try:
            request = await reader.readuntil(b"\r\n\r\n")
            first, rest = request.split(b"\r\n", 1)
            headers = BytesHeaderParser().parsebytes(rest)
            assert "Authorization" not in headers
            raw = await reader.readexactly(int(headers.get("Content-Length", "0")))
            assert self.secret.encode() not in raw
            code = 200
            if first.startswith(b"GET /media/image "):
                data = PNG
            elif first.startswith(b"POST /receive "):
                stamp = headers["X-Babilus-Timestamp"]
                assert abs(time.time() - int(stamp)) < 30
                expected = hmac.digest(
                    self.secret.encode(), stamp.encode() + b"." + raw, "sha256"
                ).hex()
                assert hmac.compare_digest(headers["X-Babilus-Signature"], expected)
                assert HIDDEN.encode() not in raw
                event = json.loads(raw)
                self.deliveries[event["job_id"]].append(raw)
                code = 503 if self.decline_first else 204
                self.decline_first = False
                data = b""
            else:
                assert first.startswith(b"POST /infer ")
                payload = json.loads(raw)
                task = payload.get("task", "transform")
                self.calls.append(task)
                if self.stall:
                    self.stalled.set()
                    await asyncio.wait_for(reader.read(1), 8)
                    return
                output = {"status": "completed"}
                if self.retry_once:
                    code = 503
                    output = {"status": "failed", "error": HIDDEN}
                    self.retry_once = False
                elif task == "content_enrich":
                    assert payload["input"] == "enrichment"
                    output.update(
                        output=json.dumps(
                            {
                                "primary_topic": "Gündem",
                                "summary": "Haber",
                                "urgency_score": 1,
                                "sentiment": "mixed",
                            }
                        ),
                        usage=USAGE,
                    )
                elif task == "keyframe":
                    output["keyframes"] = [
                        {"data_base64": base64.b64encode(PNG).decode()}
                    ]
                elif task == "transform":
                    output["thumbnail"] = "ok"
                else:
                    assert base64.b64decode(payload["image_base64"]) == PNG
                    if "job_id" in payload and "locale" in payload:
                        # Answer a recognition job only while all three tasks wait.
                        barrier = self.recognitions[payload["job_id"]]
                        await asyncio.wait_for(barrier.wait(), 5)
                    output[task] = GOOD[task]
                data = json.dumps(output).encode()
            writer.write(
                f"HTTP/1.1 {code} Test\r\nContent-Type: application/json\r\nContent-Length: {len(data)}\r\nConnection: close\r\n\r\n".encode()
                + data
            )
            await writer.drain()
        except (KeyError, ValueError, AssertionError, TimeoutError) as exc:
            self.errors.append(type(exc).__name__)
        finally:
            writer.close()
            await writer.wait_closed()


async def wait_state(db, job, status="delivered"):
    async with asyncio.timeout(15):
        while True:
            row = await db.fetchrow(
                """SELECT j.status, j.attempts,j.result_json,j.error_message,
                                              d.delivery_id,d.run_id,d.body,d.state,d.attempts AS sends,
                                              d.key_version,d.ciphertext
                                      FROM jobs j JOIN job_deliveries d ON j.run_id=d.run_id
                                      WHERE j.id=$1""",
                job,
            )
            if row and row["state"] == status:
                return row
            await asyncio.sleep(0.04)


async def run(role, service, keys, port, receiver, fixture):
    _, url, db, redis = service
    fixture.decline_first = True
    fixture.calls.clear()
    async with httpx.AsyncClient(
        base_url=url,
        headers={"Authorization": "Bearer " + keys["normal"]},
        trust_env=False,
    ) as client:

        async def submit(kind, key, priority="normal"):
            enrich = kind == "content.enrich"
            body = {
                "tenant_id": "normal",
                "job_type": kind,
                "callback_url": "https://receiver.invalid/receive",
                "callback_secret": fixture.secret,
                "priority": priority,
                "processing": {"title": "Deneme وثيقة"},
                "idempotency_key": key,
                "input_urls": []
                if enrich
                else [{"url": f"http://127.0.0.1:{port}/media/image"}],
                "options": {"input": "enrichment", "no_cache": True} if enrich else {},
            }
            r = await client.post("/v1/jobs/submit", json=body)
            assert r.status_code == 202, (role, kind, r.status_code)
            return r.json()["job_id"]

        jobs = {
            kind: await submit(
                kind, kind, "critical" if kind == "content.enrich" else "normal"
            )
            for kind in KINDS
        }
        # Losing the whole index must not lose the jobs or their original priority.
        await redis.delete("queue:jobs:v2:critical", "queue:jobs:v2:normal")
        await redis.set("platform:job_consumer_concurrency", "1")
        async with consume(service, keys, port, receiver, concurrency=3):
            for kind, job in jobs.items():
                row = await wait_state(db, job)
                assert row["status"] == "completed", (
                    role,
                    kind,
                    row["error_message"],
                    fixture.errors,
                )
                assert row["attempts"] == 1
                assert row["sends"] == (2 if kind == "content.enrich" else 1)
                assert row["key_version"] is None and row["ciphertext"] is None
                assert fixture.deliveries[job] == [row["body"]] * row["sends"]
                event = json.loads(row["body"])
                assert (
                    event["idempotency_key"] == kind
                    and event["processing"]["title"] == "Deneme وثيقة"
                )
                assert event["run_id"] == str(row["run_id"]) and event[
                    "delivery_id"
                ] == str(row["delivery_id"])
                view = (await client.get(f"/v1/jobs/{job}")).json()
                assert view["callback_delivery"]["callback_delivered"]
                assert view["callback_delivery"]["delivery_id"] == event["delivery_id"]
                if kind == "content.enrich":
                    assert (
                        json.loads(event["enrichment"]["output"])["summary"] == "Haber"
                    )
                elif kind == "vision.analyze":
                    assert "vision" in event
                elif kind == "video.keyframe":
                    assert event["recognition"]["labels"]["labels"]
                else:
                    if "recognize" in kind:
                        assert {"text", "faces", "labels"} <= event[
                            "recognition"
                        ].keys()
                        stored = json.loads(row["result_json"])
                        assert stored["recognition"]["faces"]["faces"] == GOOD["faces"]
                        assert event["recognition"]["faces"]["faces"] == GOOD["faces"]
                    if "transform" in kind:
                        assert event["transformations"][0]["thumbnail"] == "ok"
            assert fixture.calls[0] == "content_enrich"
            assert (
                await db.fetchval(
                    "SELECT request_count FROM usage_daily WHERE tenant_id='normal'"
                )
                == 6
            )
            assert await db.fetchval("SELECT count(*) FROM job_usage_events") == 6
            assert not await db.fetchval("SELECT count(*) FROM job_callback_secrets")
            fixture.retry_once = True
            job = await submit("transform", "transient")
            row = await wait_state(db, job)
            assert row["status"] == "completed" and row["attempts"] == 2
        # Revoke an implicit capability after admission and before claim.
        job = await submit("recognize_and_transform", "revoke")
        await db.execute(
            """UPDATE tenant_policies SET policy_json=jsonb_set(policy_json,'{features,ocr}','false') WHERE tenant_id='normal'"""
        )
        count = len(fixture.calls)
        async with consume(service, keys, port, receiver):
            row = await wait_state(db, job)
            assert row["status"] == "failed" and row["error_message"] == "Job rejected"
            assert row["attempts"] == 1 and len(fixture.calls) == count
            assert await redis.lrange("queue:jobs:dlq", 0, -1) == [job.encode()]
        # Terminate with an in-flight lease, then recover from PostgreSQL.
        fixture.stall = True
        fixture.stalled.clear()
        job = await submit("transform", "crash")
        async with consume(
            service, keys, port, receiver, lease=1, expect_kill=True
        ) as proc:
            await asyncio.wait_for(fixture.stalled.wait(), 5)
            await asyncio.sleep(1.2)
            assert await db.fetchval(
                "SELECT lease_expires_at>clock_timestamp() FROM jobs WHERE id=$1", job
            )
            proc.kill()
            await proc.wait()
        fixture.stall = False
        async with consume(service, keys, port, receiver, lease=1):
            row = await wait_state(db, job)
            assert row["status"] == "completed" and row["attempts"] == 2
            assert len(fixture.deliveries[job]) == 1
            # Simulate a missed admission after startup. Legacy queue timestamps
            # can be NULL. Neither priority nor recovery may depend on them.
            await db.execute(
                """INSERT INTO jobs
                (id,tenant_id,job_type,priority,payload_json,queued_at,created_at)
                SELECT 'orphan',tenant_id,job_type,priority,payload_json,NULL,now()-interval '1 day'
                FROM jobs WHERE id=$1""",
                job,
            )
            async with asyncio.timeout(6):
                while not await db.fetchval(
                    "SELECT status='completed' FROM jobs WHERE id='orphan'"
                ):
                    await asyncio.sleep(0.08)
        assert await db.fetchval("SELECT count(*) FROM job_usage_events") == 10
        assert (
            await db.fetchval(
                "SELECT request_count FROM usage_daily WHERE tenant_id='normal'"
            )
            == 9
        )
        assert not fixture.errors, fixture.errors
        print(
            f"{role} gateway → Rust consumer: 6 enabled kinds, retry, revocation, crash recovery and signed callbacks OK"
        )


async def main():
    fixture = Pipeline()
    worker = await asyncio.start_server(fixture.serve, "127.0.0.1", 0)
    receiver = await asyncio.start_server(fixture.serve, "127.0.0.1", 0)
    port = worker.sockets[0].getsockname()[1]
    target = receiver.sockets[0].getsockname()[1]
    async with worker, receiver, gateways(port, media=True) as (roles, keys, _):
        for role, service in roles.items():
            await run(role, service, keys, port, target, fixture)


if __name__ == "__main__":
    asyncio.run(main())
