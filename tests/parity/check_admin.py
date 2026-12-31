"""Exercise audit reads, CSV safety and redacted job health with a local worker."""

from __future__ import annotations

import asyncio
import csv
import io
import json

from tests.contract.client import ContractClient
from tests.integration.check_operations import verify_private_stores
from tests.parity.environment import gateways

AUDIT = "/v1/admin/audit"
EXPORT = AUDIT + "/export"
DETAIL = "/v1/admin/health/detail"
PRIVATE = "private-marker"
WORKERS = ("llm", "vlm", "face", "ocr", "image-gen", "tts", "video", "transform")


class Worker:
    status = 200

    def __init__(self):
        self.calls = 0
        self.invalid = 0

    async def handle(self, reader, writer):
        try:
            request = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 3)
            self.calls += 1
            if (
                not request.startswith(b"GET /health ")
                or b"authorization:" in request.lower()
            ):
                self.invalid += 1
            writer.write(
                f"HTTP/1.1 {self.status} test\r\nConnection: close\r\nContent-Length: 0\r\n\r\n".encode()
            )
            await writer.drain()
        finally:
            writer.close()


async def check_audit(call, db):
    details = {"description": 'İşlem, örnek\n"sample"', "count": 1}
    await db.execute(
        """
        INSERT INTO audit_log (id,tenant_id,action,actor,details_json,created_at)
        VALUES ('aud_1','normal','sample.action','operator',$1,'2025-01-01T12:00:00Z'),
               ('aud_2','other','sample.action','operator','{}','2025-01-01T13:00:00Z'),
               ('aud_3',' +1','sample.other','=2+2','{}','2025-01-01T14:00:00.031Z');
    """,
        json.dumps(details),
    )
    await db.execute("""
        INSERT INTO audit_log (id,action,details_json,created_at)
        SELECT 'extra-'||i,'extra',NULL,'2024-01-01'::timestamptz+i*interval '1 second'
        FROM generate_series(1,55) AS i
    """)
    for path in [AUDIT, EXPORT]:
        for limit in ("bad", 0, 501):
            await call(path, 422, "INVALID_REQUEST", params={"limit": limit})
        for bad in (
            "bad",
            "2025-01-01",
            "2025-01-01Z",
            "2025-01-01T00:00:00",
            "2025-02-29T12:00:00Z",
            "2025-01-01T12:00:00z",
            "2025-01-01T12:00:60Z",
            "2025-01-01T12:00+24:00",
            "2025-01-01T12:0000Z",
        ):
            await call(path, 400, "INVALID_SINCE", params={"since": bad})
        # Compare inclusive cutoffs at microsecond precision, newest first.
        stamps = [
            "2025-01-01T14:00:00.031000+00:00",
            "2025-01-01T13:00:00+00:00",
            "2025-01-01T12:00:00+00:00",
        ]
        for since, count in (
            ("20250101T12Z", 3),
            ("2025-W01-3T12:00-01", 2),
            ("2025W013T183000+0530", 2),
            ("2025-01-01 13:00:01+00:00:01", 2),
            ("2025-01-01T16:00:00,031+02:00", 1),
            ("2025-01-01T14:00:00.0310009Z", 1),
            ("2025-01-01T14:00:00.031001Z", 0),
        ):
            result = await call(path, params={"since": since})
            rows = (
                result["items"]
                if path == AUDIT
                else csv.DictReader(io.StringIO(result))
            )
            assert [r["created_at"] for r in rows] == stamps[:count], (path, since)
        params = {
            "tenant_id": "normal",
            "action": "sample.action",
            "actor": "operator",
            "limit": 1,
            "since": "2025-01-01T15:00:00+03:00",
        }
        filtered = await call(path, params=params)
        defaults = await call(path)
        if path == AUDIT:
            [item] = filtered["items"]
            assert item["details"] == details and item["id"] == "aud_1"
            assert len(defaults["items"]) == 50
            assert defaults["items"][-1]["details"] == {}
            assert defaults["items"][0]["actor"] == "=2+2"
            assert (
                defaults["items"][0]["created_at"] == "2025-01-01T14:00:00.031000+00:00"
            )
        else:
            [item] = csv.DictReader(io.StringIO(filtered))
            assert (
                item["tenant_id"] == "normal" and json.loads(item["details"]) == details
            )
            rows = list(csv.DictReader(io.StringIO(defaults)))
            assert len(rows) == 58
            assert rows[0]["actor"] == "'=2+2" and rows[0]["tenant_id"] == "' +1"
    assert (await call(AUDIT, params={"since": "2025-01-02T00:00:00Z"}))["items"] == []
    assert await db.fetchval("SELECT COUNT(*) FROM audit_log") == 58


async def check_detail(call, db, redis, worker):
    worker.status = 200
    first = await call(DETAIL)
    assert first["workers"] == dict.fromkeys(WORKERS, "ok")
    assert not first["recent_jobs"] and not first["failed_jobs"]
    assert first["maintenance_mode"] is False and first["queue_depth"] == 0
    await redis.set("platform:maintenance_mode", "true")
    await redis.set("platform:job_consumer_concurrency", 4)
    for priority in ("critical", "high", "normal", "low"):
        await redis.zadd(f"queue:jobs:v2:{priority}", {f"test-{priority}": 1})
    await db.execute(
        """
        INSERT INTO jobs (id,tenant_id,job_type,status,priority,payload_json,result_json,
            callback_url,error_message,created_at,queued_at,started_at,completed_at)
        SELECT 'j'||i,'normal','test',CASE i WHEN 1 THEN 'failed' WHEN 2 THEN 'queued'
            WHEN 3 THEN 'processing' ELSE 'completed' END,'normal',$1,$1,
            'https://callback.invalid', 'test_error', now()-i*interval '1 minute',
            now()-interval '100 seconds',
            CASE WHEN i IN (1,3) THEN now()-interval '98 seconds' ELSE NULL END,
            '2025-03-01T12:00:00Z' FROM generate_series(1,20) AS i
    """,
        json.dumps({"payload": PRIVATE}),
    )
    worker.status = 503
    health = await call(DETAIL)
    assert health["workers"] == dict.fromkeys(WORKERS, "down")
    assert (
        health["gateway"] == health["redis"] == health["postgres"] == {"status": "ok"}
    )
    assert (
        health["device_profile"] == "dev-local"
        and health["device"]["gpu"]["count"] == 0
    )
    assert health["job_consumer"]["concurrency"] == 4
    assert health["maintenance_mode"] is True and health["queue_depth"] == 4
    assert health["job_counts"] == {
        "failed": 1,
        "queued": 1,
        "processing": 1,
        "completed": 17,
        "cancelled": 0,
    }
    assert (
        len(health["recent_jobs"]) == 15 and health["recent_jobs"][0]["job_id"] == "j1"
    )
    [failed] = health["failed_jobs"]
    assert failed["error"] == "test_error" and failed["job_id"] == "j1"
    assert health["queue_latency"]["sample_count"] == 2
    assert (
        health["queue_latency"]["p50_seconds"]
        == health["queue_latency"]["p95_seconds"]
        == 2
    )
    assert 100 <= health["queue_latency"]["queued_avg_seconds"] < 115


async def check(role, context, keys, worker):
    _, url, db, redis = context
    observed = []
    await verify_private_stores(role, db, redis)
    async with ContractClient(base_url=url, trust_env=False, timeout=8) as client:

        async def call(path, status=200, code=None, **kwargs):
            response = await client.get(path, **kwargs)
            assert response.status_code == status, (
                role,
                path,
                status,
                response.status_code,
            )
            assert (
                PRIVATE not in response.text and "callback.invalid" not in response.text
            )
            assert all(token not in response.text for token in keys.values())
            if status == 200 and path == EXPORT:
                assert response.headers["content-type"].startswith("text/csv")
                assert (
                    response.headers["content-disposition"]
                    == 'attachment; filename="audit-export.csv"'
                )
                payload = response.text
            else:
                payload = response.json()
            if code:
                assert payload["detail"]["error"]["code"] == code
            comparable = payload
            if status == 200 and path == DETAIL:
                host = payload.pop("host")
                assert (
                    host["source"] == "container"
                    and not host["disks"]
                    and host["gpu_vram"] is None
                )
                assert (
                    host["uptime_seconds"] > 0 and 0 <= host["memory"]["percent"] <= 100
                )
                total = host["memory"]["total_bytes"]
                assert all(
                    0 <= host["memory"][key] <= total
                    for key in ("used_bytes", "available_bytes")
                )
                if role == "fresh":
                    assert (
                        total
                        == host["memory"]["used_bytes"]
                        + host["memory"]["available_bytes"]
                    )
                # Elapsed time keeps increasing between the two HTTP calls.
                # check_detail validates the raw value against the fixture timestamp.
                latency = payload["queue_latency"].copy()
                if latency["queued_avg_seconds"] is not None:
                    latency["queued_avg_seconds"] = "measured"
                comparable = {**payload, "queue_latency": latency}
            observed.append((path, status, comparable))
            return payload

        for auth in ({}, {"Authorization": f"Bearer {keys['normal']}"}):
            for path in (AUDIT, EXPORT, DETAIL):
                await call(path, 401, "UNAUTHORIZED", headers=auth)
        client.headers["Authorization"] = f"Bearer {keys['admin']}"
        await check_audit(call, db)
        await check_detail(call, db, redis, worker)
    return observed


async def run():
    worker = Worker()
    server = await asyncio.start_server(worker.handle, "127.0.0.1", 0)
    async with server, gateways(server.sockets[0].getsockname()[1]) as (roles, keys, _):
        upgraded = await check("upgraded", roles["upgraded"], keys, worker)
        calls = worker.calls
        fresh = await check("fresh", roles["fresh"], keys, worker)
        assert worker.invalid == 0 and worker.calls > calls > 0
    for i, (left, right) in enumerate(zip(upgraded, fresh, strict=True)):
        assert left == right, (i, left[:2])
    selected = [name for name in WORKERS if name != "image-gen"]
    settings = {
        "BABILUS_HEALTH_WORKERS": ",".join(name + "-service" for name in selected)
    }
    worker.status = 503
    server = await asyncio.start_server(worker.handle, "127.0.0.1", 0)
    async with (
        server,
        gateways(server.sockets[0].getsockname()[1], settings=settings) as (
            roles,
            keys,
            _,
        ),
    ):
        for _, url, _, _ in roles.values():
            before = worker.calls
            async with ContractClient(base_url=url, trust_env=False) as client:
                assert (await client.get(DETAIL)).status_code == 401
                assert worker.calls == before
                client.headers["Authorization"] = f"Bearer {keys['admin']}"
                result = (await client.get(DETAIL)).json()
                assert result["workers"] == dict.fromkeys(selected, "down")
                assert worker.calls == before + len(selected)
    print(
        f"Audit and health parity passed for {len(upgraded)} requests per gateway, including redaction, CSV and worker failures"
    )


if __name__ == "__main__":
    asyncio.run(run())
