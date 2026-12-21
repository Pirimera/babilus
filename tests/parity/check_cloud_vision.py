"""Check isolated image fallback, response validation and authorization at job execution."""

from __future__ import annotations

import asyncio
import base64
import json
from email.parser import BytesHeaderParser

import httpx

from tests.e2e.check_consumer import Pipeline, wait_state
from tests.fixtures.fixture import HIDDEN, encode
from tests.parity.check_text import patch_policy
from tests.parity.check_vision import PNG, TASKS, VisionWorker
from tests.parity.compare import headers, totals
from tests.parity.consumer import consume
from tests.parity.environment import ROLES, gateways

ACCESS = {"enabled": True, "allow_vision": True}
PROMPTS = {task: {"instruction": f"Test {task}"} for task in ("labels", "moderation")}
MODEL = "gemini-3.5-flash"
LABELS = [{"name": "İstanbul", "confidence": 0.8}]
MODERATION = {"safe": False, "categories": {"news": True}}


class Google:
    def __init__(self):
        self.calls = []
        self.image = PNG
        self.mode = "success"
        self.errors = 0
        self.closed = asyncio.Event()

    def response(self, task):
        if self.mode == "unavailable":
            return 503, encode({"error": HIDDEN})
        content = (
            '```JSON\r\n[{"name":" İstanbul ","confidence":0.8}]\r\n```'
            if task == "labels"
            else json.dumps(MODERATION)
        )
        content = {
            "duplicate": '[{"name":"foo","name":"bar"}]',
            "bad-labels": '[{"name":"foo","confidence":true}]',
            "bad-moderation": '{"safe":1}',
            "extra": '[{"name":"foo"}] {"details":"extra"}',
        }.get(self.mode, content)
        candidate = {"content": {"parts": [{"text": content}]}, "finishReason": "STOP"}
        if self.mode == "truncated":
            candidate["finishReason"] = "MAX_TOKENS"
        return 200, encode(
            {
                "candidates": [candidate] * (2 if self.mode == "multiple" else 1),
                "diagnostics": HIDDEN,
                "usageMetadata": {
                    "promptTokenCount": 45,
                    "candidatesTokenCount": 4,
                    "totalTokenCount": 49,
                },
            }
        )

    async def handle(self, reader, writer):
        try:
            first, raw = (await reader.readuntil(b"\r\n\r\n")).split(b"\r\n", 1)
            h = BytesHeaderParser().parsebytes(raw)
            assert first.decode().split()[:2] == [
                "POST",
                f"/google/v1beta/models/{MODEL}:generateContent",
            ]
            assert h["x-goog-api-key"] == "fixture-google" and "authorization" not in h
            body = json.loads(await reader.readexactly(int(h["Content-Length"])))
            instruction = body["contents"][0]["parts"][0]["text"]
            task = instruction.removeprefix("Test ")
            assert task in PROMPTS
            # Verify no URLs, tenant data, endpoint credentials or extra message parts.
            assert body == {
                "contents": [
                    {
                        "parts": [
                            {"text": PROMPTS[task]["instruction"]},
                            {
                                "inline_data": {
                                    "mime_type": "image/png"
                                    if self.image == PNG
                                    else "image/avif",
                                    "data": base64.b64encode(self.image).decode(),
                                }
                            },
                        ]
                    }
                ],
                "generationConfig": {
                    "maxOutputTokens": 1024,
                    "responseMimeType": "application/json",
                },
            }
            self.calls.append(task)
            if self.mode == "stall":
                assert await asyncio.wait_for(reader.read(1), 3) == b""
                self.closed.set()
                return
            status, data = self.response(task)
            writer.write(
                f"HTTP/1.1 {status} Test\r\nContent-Type: application/json\r\nConnection: close\r\nContent-Length: {len(data)}\r\n\r\n".encode()
                + data
            )
            await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        except Exception:
            self.errors += 1
            raise
        finally:
            writer.close()


async def run(role, service, keys, worker, cloud, receiver, ports):
    _, url, db, _ = service
    origin = f"http://127.0.0.1:{ports[0]}/media/"
    reports = []

    async def configure(access, override):
        await patch_policy(
            db,
            "normal",
            cloud_fallback=access,
            prompt_overrides=PROMPTS,
            task_overrides={"vision_analyze": override},
        )

    async def check(
        name,
        status,
        *,
        tasks=("labels",),
        calls=(),
        local="unavailable",
        remote="success",
        access=ACCESS,
        override=None,
        source="image",
        error=None,
    ):
        await configure(access, override or {})
        worker.mode = local
        cloud.mode = remote
        cloud.image = worker.avif.get(source, PNG)
        cloud.closed.clear()
        fetched = len(worker.downloads)
        sent = len(cloud.calls)
        usage = (await totals(db)).get("normal", (0, 0))
        response = await client.post(
            "/v1/vision/analyze",
            json={"tenant_id": "normal", "tasks": tasks, "image_url": origin + source},
        )
        assert response.status_code == 200, (role, name, response.status_code)
        assert HIDDEN not in response.text and "fixture-google" not in response.text
        report = response.json()
        assert report["status"] == status, (role, name, report)
        if error is not None:
            assert report["errors"][tasks[0]] == error, (role, name, report)
        if remote == "stall":
            await asyncio.wait_for(cloud.closed.wait(), 3)
        assert len(worker.downloads) == fetched + 1
        assert sorted(cloud.calls[sent:]) == sorted(calls), (
            role,
            name,
            cloud.calls[sent:],
        )
        for task, value in [("labels", LABELS), ("moderation", MODERATION)]:
            if task in calls and remote == "success":
                assert report[task] == value, (role, name, report)
        # The reference vision API counts a partial/completed analysis once. It
        # ignores the separate vendor usage metadata for this endpoint.
        assert (await totals(db)).get("normal", (0, 0)) == (
            usage[0] + int(status != "failed"),
            0,
        )
        reports.append((name, report))

    async def job(revoke):
        await configure(ACCESS, {})
        worker.mode = "unavailable"
        cloud.mode = "success"
        sent = len(cloud.calls)
        response = await client.post(
            "/v1/jobs/submit",
            json={
                "tenant_id": "normal",
                "job_type": "vision.analyze",
                "input_urls": [{"url": origin + "image"}],
                "options": {"tasks": ["labels"]},
                "callback_url": "https://receiver.invalid/receive",
                "callback_secret": receiver.secret,
                "idempotency_key": "vision-" + str(revoke),
            },
        )
        assert response.status_code == 202, (role, response.status_code)
        job_id = response.json()["job_id"]
        if revoke:
            await configure({"enabled": False}, {})
        async with consume(
            service, keys, ports[0], ports[2], attempts=1, cloud_port=ports[1]
        ):
            row = await wait_state(db, job_id)
        assert cloud.calls[sent:] == ([] if revoke else ["labels"])
        assert row["status"] == ("failed" if revoke else "completed")
        assert receiver.deliveries[job_id] == [row["body"]]
        assert (
            HIDDEN.encode() not in row["body"] and b"fixture-google" not in row["body"]
        )
        usage = await db.fetchrow(
            "SELECT request_count,cloud_tokens FROM job_usage_events WHERE job_id=$1",
            job_id,
        )
        assert tuple(usage) == (int(not revoke), 0)
        if not revoke:
            assert json.loads(row["body"])["vision"]["labels"] == LABELS

    async with httpx.AsyncClient(
        base_url=url, headers=headers(keys["normal"]), trust_env=False, timeout=6
    ) as client:
        await check("local-first", "completed", local="success", tasks=TASKS)
        await check(
            "disabled", "failed", access={"enabled": False, "allow_vision": True}
        )
        await check("text-only", "failed", access={"enabled": True, "allow_text": True})
        await check("no-inheritance", "failed", override={"fallback": None})
        await check(
            "unsupported",
            "failed",
            override={
                "fallback": {"tier": "cloud", "provider": "openai", "model": "gpt-4.1"}
            },
        )
        await check(
            "pdf-stays-local",
            "partial",
            source="pdf",
            local="success",
            tasks=("labels", "text"),
        )
        await check("opt-in", "partial", tasks=TASKS, calls=("labels", "moderation"))
        await check("avif", "completed", source="avif-mif1", calls=("labels",))
        await check(
            "avif-sequence", "completed", source="avif-sequence", calls=("labels",)
        )
        await check("avif-over-budget", "failed", source="avif-too-many-pixels")
        await check("invalid-local", "completed", calls=("labels",), local="invalid")
        await check(
            "one-fallback",
            "completed",
            tasks=("labels", "moderation"),
            calls=("labels",),
            local="mixed",
        )
        await check(
            "preserve-invalid",
            "failed",
            local="invalid",
            remote="unavailable",
            calls=("labels",),
            error="INVALID_RESPONSE",
        )
        await check(
            "preserve-failed",
            "failed",
            local="failed",
            remote="unavailable",
            calls=("labels",),
            error="WORKER_FAILED",
        )
        await check(
            "deadline",
            "partial",
            override={"max_ms": 500},
            tasks=("labels", "faces"),
            calls=("labels",),
            local="mixed",
            remote="stall",
            error="WORKER_FAILED",
        )
        for mode in (
            "duplicate",
            "bad-labels",
            "bad-moderation",
            "extra",
            "truncated",
            "multiple",
        ):
            task = "moderation" if mode == "bad-moderation" else "labels"
            await check(
                mode,
                "failed",
                tasks=(task,),
                calls=(task,),
                remote=mode,
                error="INVALID_RESPONSE",
            )
        for revoke in (False, True):
            await job(revoke)
    return reports


async def main():
    worker = VisionWorker()
    cloud = Google()
    receiver = Pipeline()
    receiver.decline_first = False
    async with (
        await asyncio.start_server(worker.handle, "127.0.0.1", 0) as local,
        await asyncio.start_server(cloud.handle, "127.0.0.1", 0) as remote,
        await asyncio.start_server(receiver.serve, "127.0.0.1", 0) as callbacks,
    ):
        ports = [
            server.sockets[0].getsockname()[1] for server in (local, remote, callbacks)
        ]
        async with gateways(ports[0], media=True, cloud_port=ports[1]) as (
            roles,
            keys,
            _,
        ):
            upgraded, fresh = [
                await run(role, roles[role], keys, worker, cloud, receiver, ports)
                for role in ROLES
            ]
    assert not worker.errors and not cloud.errors and not receiver.errors
    for a, b in zip(upgraded, fresh, strict=True):
        assert a == b, (a, b)
    print(
        f"Cloud vision: {len(fresh)} matched cases per gateway, signed jobs and revoked permission verified"
    )


if __name__ == "__main__":
    asyncio.run(main())
