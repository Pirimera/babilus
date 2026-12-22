"""Verify metered Rust enrichment jobs and signed callbacks on isolated gateway stores."""

import asyncio
import json
from email.parser import BytesHeaderParser

import httpx

from tests.e2e.check_consumer import Pipeline, wait_state
from tests.fixtures.fixture import HIDDEN, encode
from tests.parity.check_text import cache_snapshot, patch_policy, wait_for_meter
from tests.parity.consumer import consume
from tests.parity.environment import gateways

MODEL = "gpt-4.1"
PROCESSING = {"title": "private-processing-marker"}
GOOD = {
    "primary_topic": "Gündem",
    "summary": "Haber",
    "urgency_score": 1,
    "sentiment": "mixed",
}
CASES = {
    "success": [True],
    "recovered": [False, True],
    "exhausted": [False, False, False],
}


async def provider(reader, writer, requests):
    """Hold the response until the test has checked the current lease and charges."""
    try:
        request = await reader.readuntil(b"\r\n\r\n")
        first, rest = request.split(b"\r\n", 1)
        headers = BytesHeaderParser().parsebytes(rest)
        body = await reader.readexactly(int(headers.get("Content-Length", 0)))
        reply = asyncio.get_running_loop().create_future()
        requests.put_nowait((first, headers, request + body, json.loads(body), reply))
        data = encode(await asyncio.wait_for(reply, 8))
        writer.write(
            b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
            b"Content-Length: %d\r\nConnection: close\r\n\r\n" % len(data) + data
        )
        await writer.drain()
    finally:
        writer.close()
        await writer.wait_closed()


async def check_attempt(db, job, attempt, accrued, secret, previous):
    row = await db.fetchrow(
        """SELECT j.status,j.attempts,j.retry_cloud_tokens,j.payload_json,
                  s.key_version,s.ciphertext,s.expires_at
           FROM jobs j JOIN job_callback_secrets s ON s.job_id=j.id WHERE j.id=$1""",
        job,
    )
    assert row["status"] == "processing" and row["attempts"] == attempt
    assert row["retry_cloud_tokens"] == accrued
    assert row["key_version"] == "v1" and row["expires_at"] is None
    assert (
        secret not in row["payload_json"] and secret.encode() not in row["ciphertext"]
    )
    assert row["ciphertext"] and (previous is None or row["ciphertext"] == previous)
    assert not await db.fetchval(
        """SELECT EXISTS (SELECT FROM job_usage_events WHERE job_id=$1)
               OR EXISTS (SELECT FROM job_deliveries WHERE job_id=$1)""",
        job,
    )
    return row["ciphertext"]


async def check_delivery(db, job, key, fixture, attempts, accrued, ciphertext, sends):
    row = await wait_state(db, job)
    ok = attempts[-1]
    event = json.loads(row["body"])
    assert row["status"] == event["status"] == ("completed" if ok else "failed")
    assert row["attempts"] == len(attempts)
    assert row["sends"] == sends
    assert fixture.deliveries[job] == [row["body"]] * row["sends"]
    assert row["key_version"] is None and row["ciphertext"] is None
    assert event["idempotency_key"] == key and event["processing"] == PROCESSING
    assert event["run_id"] == str(row["run_id"])
    assert event["delivery_id"] == str(row["delivery_id"])
    for marker in (HIDDEN, fixture.secret, "fixture-openai", "Özel haber metni"):
        assert marker not in row["result_json"] and marker not in json.dumps(
            event, ensure_ascii=False
        )
    saved = await db.fetchrow(
        """SELECT key_version,ciphertext,expires_at>clock_timestamp() AS active
           FROM job_callback_secrets WHERE job_id=$1""",
        job,
    )
    if ok:
        assert saved is None
        result = event["enrichment"]
        assert result["source"] == "cloud" and result["model"] == f"openai:{MODEL}"
        assert json.loads(result["output"])["summary"] == GOOD["summary"]
        assert result["usage"] == {
            "meter": "provider",
            "input_tokens": 10,
            "output_tokens": len(attempts),
            "total_tokens": 10 + len(attempts),
        }
    else:
        # A failed run can still be retried by an operator until its secret expires.
        assert tuple(saved) == ("v1", ciphertext, True)
        assert event["error"] == row["error_message"] == "SCHEMA_VALIDATION_FAILED"
        assert "enrichment" not in event
    usage = await db.fetch(
        """SELECT run_id,tenant_id,request_count,cloud_tokens
           FROM job_usage_events WHERE job_id=$1""",
        job,
    )
    assert [tuple(u) for u in usage] == [(row["run_id"], "normal", 1, accrued)]


async def run(role, service, keys, port, receiver, fixture, requests, device):
    _, url, db, redis = service
    await patch_policy(
        db,
        "normal",
        cloud_fallback={"enabled": True, "allow_text": True},
        task_overrides={
            "content_enrich": {
                "primary": {"tier": "cloud", "provider": "openai", "model": MODEL},
                "fallback": None,
            }
        },
    )
    total = 0
    async with (
        httpx.AsyncClient(
            base_url=url,
            headers={"Authorization": "Bearer " + keys["normal"]},
            trust_env=False,
        ) as client,
        consume(service, keys, port, receiver, cloud_port=port, device_profile=device),
    ):
        for index, (case, attempts) in enumerate(CASES.items(), 1):
            # Exercise delivery retry independently of provider retry.
            fixture.decline_first = case == "success"
            sends = 2 if fixture.decline_first else 1
            key = f"private-idempotency-{case}"
            text = f"Özel haber metni {case}"
            r = await client.post(
                "/v1/jobs/submit",
                json={
                    "tenant_id": "normal",
                    "job_type": "content.enrich",
                    "callback_url": "https://receiver.invalid/receive",
                    "callback_secret": fixture.secret,
                    "processing": PROCESSING,
                    "idempotency_key": key,
                    "input_urls": [],
                    "options": {
                        "input": text,
                        "content_hash": "private-hash",
                    },
                },
            )
            assert r.status_code == 202, (role, case, r.status_code)
            job = r.json()["job_id"]
            accrued = 0
            ciphertext = None
            for n, valid in enumerate(attempts, 1):
                first, headers, raw, body, reply = await asyncio.wait_for(
                    requests.get(), 8
                )
                assert first == b"POST /openai/chat/completions HTTP/1.1"
                assert headers["Authorization"] == "Bearer fixture-openai"
                for marker in (
                    job,
                    key,
                    PROCESSING["title"],
                    fixture.secret,
                    keys["normal"],
                    "receiver.invalid",
                    "private-hash",
                    "tenant_id",
                    HIDDEN,
                ):
                    assert marker.encode() not in raw
                budget = "max_completion_tokens"
                assert set(body) == {"model", "messages", budget}
                assert body["model"] == MODEL and body[budget] == 1500
                system, user = body["messages"]
                assert system["role"] == "system" and user["role"] == "user"
                assert user["content"].endswith(text)
                ciphertext = await check_attempt(
                    db, job, n, accrued, fixture.secret, ciphertext
                )
                content = json.dumps(GOOD if valid else {"unexpected": HIDDEN})
                result = {
                    "choices": [
                        {
                            "message": {
                                "content": f"<think>{{{HIDDEN}}}</think>\n{content}"
                            }
                        }
                    ],
                    "usage": {"prompt_tokens": 10, "completion_tokens": n},
                }
                if case == "success":
                    async with db.transaction():
                        await db.execute("LOCK TABLE job_usage_events IN SHARE MODE")
                        reply.set_result(result)
                        await wait_for_meter(db)
                        assert not await cache_snapshot(redis)
                else:
                    reply.set_result(result)
                accrued += 10 + n
            await check_delivery(
                db, job, key, fixture, attempts, accrued, ciphertext, sends
            )
            cached = await cache_snapshot(redis)
            assert len(cached) == min(index, 2) and HIDDEN not in str(cached)
            total += accrued
            daily = await db.fetchrow(
                """SELECT sum(request_count),sum(cloud_tokens)
                   FROM usage_daily WHERE tenant_id='normal'"""
            )
            assert tuple(daily) == (index, total)
    assert not fixture.errors and not fixture.calls and requests.empty()
    print(
        f"{device} {role} gateway → Rust consumer: {len(CASES)} cloud jobs, {total} tokens, signed callbacks OK"
    )


async def main():
    fixture = Pipeline()
    requests = asyncio.Queue()
    cloud = await asyncio.start_server(
        lambda reader, writer: provider(reader, writer, requests), "127.0.0.1", 0
    )
    receiver = await asyncio.start_server(fixture.serve, "127.0.0.1", 0)
    port = cloud.sockets[0].getsockname()[1]
    target = receiver.sockets[0].getsockname()[1]
    async with cloud, receiver:
        for device in ("dev-local", "vps-cpu"):
            async with gateways(port, cloud_port=port, device_profile=device) as (
                roles,
                keys,
                _,
            ):
                for role, service in roles.items():
                    await run(
                        role, service, keys, port, target, fixture, requests, device
                    )


if __name__ == "__main__":
    asyncio.run(main())
