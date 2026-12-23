"""Test real TLS connections to a private model with no public provider access."""

import asyncio
import json
from email.parser import BytesHeaderParser
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from babilus_shared.remote import remote_target

from tests.e2e.check_consumer import Pipeline, wait_state
from tests.fixtures.remote import certificate
from tests.parity.check_cloud_jobs import GOOD
from tests.parity.check_cpu_cloud import (
    CLOUD,
    JOB,
    LOCAL,
    SUBMIT,
    TENANT,
    TEXT,
    TEXT_BODY,
)
from tests.parity.check_text import cache_snapshot, patch_policy
from tests.parity.compare import PATH, headers, request, response_events, totals
from tests.parity.consumer import consume
from tests.parity.environment import gateways
from tools.lib.release import ReleaseError, verify_remote

MODEL = "org/fixture"
GRANT = {
    "endpoint": "lab",
    "model": MODEL,
    "tasks": ["text_summarize", "chat_completions", "content_enrich"],
}
ALLOWED = {**CLOUD, "remote": GRANT}
USAGE = {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5}


class Model:
    def __init__(self):
        self.calls = []
        self.errors = []
        self.fault = None
        self.port = None

    async def handle(self, reader, writer):
        try:
            raw = await reader.readuntil(b"\r\n\r\n")
            first, rest = raw.split(b"\r\n", 1)
            fields = BytesHeaderParser().parsebytes(rest)
            assert fields["Host"] == f"model.test:{self.port}"
            assert fields["Authorization"] == "Bearer synthetic-remote-token"
            kind = "application/json"
            model = "other" if self.fault == "model" else MODEL
            status = "200 OK"
            if first.startswith(b"GET /v1/models "):
                self.calls.append("discovery")
                if self.fault == "auth":
                    status = "401 Unauthorized"
                body = json.dumps({"data": [{"id": model}]}).encode()
            else:
                assert first.startswith(b"POST /v1/chat/completions ")
                data = json.loads(
                    await reader.readexactly(int(fields["Content-Length"]))
                )
                self.calls.append(data)
                assert data["model"] == MODEL
                assert data.keys() <= {"model", "max_tokens", "messages", "stream"}
                assert fields["Accept-Encoding"] == "identity"
                if self.fault == "stall":
                    # The gateway must enforce the task deadline and close the connection.
                    await asyncio.wait_for(reader.read(), 3)
                    return
                if self.fault == "redirect":
                    status = "307 Temporary Redirect\r\nLocation: /v1/models"
                    body = b""
                elif data.get("stream"):
                    kind = "text/event-stream"
                    frame = {
                        "model": model,
                        "choices": [
                            {"delta": {"content": "ok"}, "finish_reason": "stop"}
                        ],
                    }
                    body = (
                        "data: " + json.dumps(frame) + "\n\ndata: [DONE]\n\n"
                    ).encode()
                else:
                    choice = {
                        "message": {"content": json.dumps(GOOD)},
                        "finish_reason": "stop",
                    }
                    body = json.dumps(
                        {"model": model, "choices": [choice], "usage": USAGE}
                    ).encode()
                    if self.fault == "size":
                        body = b" " * (4 * 1024 * 1024) + body
                    elif self.fault == "schema":
                        body = json.dumps({"model": model, "choices": []}).encode()
            writer.write(
                (
                    f"HTTP/1.1 {status}\r\nContent-Type: {kind}\r\n"
                    f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n"
                ).encode()
                + body
            )
            await writer.drain()
        except (
            AssertionError,
            ValueError,
            TypeError,
            KeyError,
            OSError,
            asyncio.IncompleteReadError,
        ) as error:
            self.errors.append(error)
        finally:
            writer.close()


async def exercise(role, service, keys, model, remote, port, receiver, pipeline):
    _, url, db, redis = service
    model.calls.clear()
    async with httpx.AsyncClient(
        base_url=url, headers=headers(keys["normal"]), trust_env=False
    ) as client:
        policy_path = "/v1/admin/tenants/normal/policy"
        admin = headers(keys["admin"])
        original = (await client.get(policy_path, headers=admin)).json()

        async def sync(grant, overrides=None):
            result = await client.put(
                policy_path,
                headers=admin,
                json={
                    **original,
                    "task_overrides": overrides or {},
                    "cloud_fallback": grant,
                },
            )
            assert (
                result.status_code == 200 and result.json()["cloud_fallback"] == grant
            )

        async def denied(path, payload):
            result = await client.post(path, json=payload)
            assert (
                result.status_code == 503
                and result.json()["detail"]["error"]["code"] == "TASK_UNAVAILABLE"
            ), result.text

        for policy in (
            CLOUD,
            {**ALLOWED, "allow_text": False},
            {**ALLOWED, "enabled": False},
            *(
                {**CLOUD, "remote": {**GRANT, **deny}}
                for deny in (
                    {"endpoint": "other"},
                    {"model": "other"},
                    {"tasks": ["chat_completions"]},
                )
            ),
        ):
            await sync(policy)
            await denied(TEXT, TEXT_BODY)
            await denied(SUBMIT, JOB)
        await sync(ALLOWED, {"text_summarize": {"primary": LOCAL}})
        await denied(TEXT, TEXT_BODY)
        assert not model.calls and not await totals(db)
        assert not await db.fetchval("SELECT count(*) FROM jobs")
        assert not await db.fetchval("SELECT count(*) FROM job_callback_secrets")
        assert not await redis.keys("queue:jobs:*")
        await sync(ALLOWED)
        preview = (
            await client.get(
                "/v1/admin/routing/effective",
                headers=headers(keys["admin"]),
                params={**TENANT, "task": "text_summarize"},
            )
        ).json()
        assert [v["provider_id"] for v in preview["provider_chain"]] == ["remote"], (
            preview
        )
        assert "model.test" not in str(preview) and "synthetic-remote" not in str(
            preview
        )
        for fault in ("model", "redirect"):
            model.fault = fault
            result = await client.post(TEXT, json=TEXT_BODY)
            assert (
                result.status_code == 502
                and result.json()["detail"]["error"]["code"] == "INFERENCE_FAILED"
            ), result.text
        assert not await totals(db) and len(model.calls) == 2
        model.fault = None
        result = await client.post(TEXT, json=TEXT_BODY)
        assert result.status_code == 200 and result.json()["source"] == "cloud", (
            result.text,
            model.errors,
        )
        assert await totals(db) == {"normal": (1, 5)}
        async with client.stream("POST", PATH, json=request("remote")) as response:
            _, events = await response_events(response)
            assert events[-1] == "done" and "ok" in str(events), events
        assert not await cache_snapshot(redis)
        consumer = consume(
            service, keys, port, receiver, remote=remote, device_profile="vps-cpu"
        )
        revoked = await client.post(
            SUBMIT,
            json={
                **JOB,
                "callback_secret": pipeline.secret,
                "idempotency_key": "revoked",
            },
        )
        assert revoked.status_code == 202
        await sync(CLOUD)
        async with consumer:
            rejected = await wait_state(db, revoked.json()["job_id"])
            assert rejected["status"] == "failed" and len(model.calls) == 4
            await sync(ALLOWED)
            admission = await client.post(
                SUBMIT, json={**JOB, "callback_secret": pipeline.secret}
            )
            assert admission.status_code == 202, admission.text
            job = admission.json()["job_id"]
            row = await wait_state(db, job)
            assert (
                row["status"] == "completed" and len(pipeline.deliveries[job]) == 1
            ), row["status"]
            result = json.loads(row["body"])["enrichment"]
            assert result["model"] == "remote:" + MODEL and result["source"] == "cloud"
            assert json.loads(result["output"])["summary"] == GOOD["summary"]
        before = await totals(db)
        for fault in ("schema", "size", "stall"):
            model.fault = fault
            if fault == "stall":
                await sync(ALLOWED, {"text_summarize": {"max_ms": 350}})
            async with asyncio.timeout(2):
                result = await client.post(TEXT, json=TEXT_BODY)
            assert result.status_code in (502, 504), (fault, result.status_code)
        assert await totals(db) == before
        await sync(CLOUD)
        await denied(TEXT, TEXT_BODY)
        assert not model.errors and len(model.calls) == 8, (
            model.errors,
            len(model.calls),
        )
        return preview, model.calls.copy(), await totals(db)


async def probe(remote, ok):
    target = remote_target(
        {**remote, "BABILUS_DEPLOYMENT_PROFILE": "cpu-remote"}, cpu=True
    )
    try:
        await asyncio.to_thread(verify_remote, target)
    except ReleaseError:
        assert not ok
    else:
        assert ok


async def main():
    model = Model()
    pipeline = Pipeline()
    pipeline.decline_first = False
    attempts = []

    async def unexpected(reader, writer):
        attempts.append(True)
        writer.close()

    with TemporaryDirectory() as tmp:
        tls, remote = certificate(Path(tmp))
        _, other = certificate(Path(tmp))
    async with (
        await asyncio.start_server(model.handle, "127.0.0.1", 0, ssl=tls) as server,
        await asyncio.start_server(unexpected, "127.0.0.1", 0) as worker,
        await asyncio.start_server(pipeline.serve, "127.0.0.1", 0) as receiver,
    ):
        model.port = server.sockets[0].getsockname()[1]
        remote["BABILUS_REMOTE_PORT"] = str(model.port)
        port = worker.sockets[0].getsockname()[1]
        callback = receiver.sockets[0].getsockname()[1]
        await probe(remote, True)
        for fault in ("model", "auth"):
            model.fault = fault
            await probe(remote, False)
        assert model.calls == ["discovery"] * 3
        model.fault = None
        model.calls.clear()
        for invalid in (
            {"BABILUS_REMOTE_HOST": "other.test"},
            {"BABILUS_REMOTE_CA_DER": other["BABILUS_REMOTE_CA_DER"]},
        ):
            values = {**remote, **invalid}
            await probe(values, False)
            async with gateways(
                port, cloud_port=port, device_profile="vps-cpu", remote=values
            ) as (roles, keys, _):
                for _, url, db, _ in roles.values():
                    await patch_policy(db, "normal", cloud_fallback=ALLOWED)
                    async with httpx.AsyncClient(
                        base_url=url, headers=headers(keys["normal"]), trust_env=False
                    ) as client:
                        result = await client.post(TEXT, json=TEXT_BODY)
                        assert result.status_code == 502 and not await totals(db), (
                            result.text
                        )
            assert not model.calls and not model.errors and not attempts
        async with gateways(
            port, cloud_port=port, device_profile="vps-cpu", remote=remote
        ) as (roles, keys, _):
            upgraded, fresh = [
                await exercise(
                    role, service, keys, model, remote, port, callback, pipeline
                )
                for role, service in roles.items()
            ]
            assert upgraded == fresh, (upgraded, fresh)
            assert not attempts and not pipeline.errors and not pipeline.calls
    print(
        "Private model TLS, authorization, requests, usage, admission and signed callbacks agree"
    )


if __name__ == "__main__":
    asyncio.run(main())
