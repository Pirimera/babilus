"""Validate durable job admission, retry and cancellation against the existing wire protocol."""

import asyncio
import base64
import hashlib
import hmac
import json
import re
import secrets

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from tests.contract.client import ContractClient
from tests.fixtures.fixture import fixed_worker
from tests.parity.environment import gateways

SUBMIT = "/v1/jobs/submit"
LIST = "/v1/jobs"
URL = "https://receiver.invalid/başarı"
MEDIA = [{"url": "https://media.invalid/data"}]
LANE = "queue:jobs:v2:high"


def compact(value):
    return json.dumps(
        value, ensure_ascii=False, separators=(",", ":"), sort_keys=True
    ).encode()


def verify(keys, body, row, secret):
    def derive(purpose):
        return HKDF(
            algorithm=hashes.SHA256(),
            length=32,
            salt=None,
            info=f"jobs/v1/{purpose}/v1".encode(),
        ).derive(base64.b64decode(keys["job_key"]))

    payload = {k: body[k] for k in ("input_urls", "options", "processing")}
    assert json.loads(row["payload_json"]) == payload
    ctx = compact([row["id"], body["tenant_id"], URL])
    assert row["key_version"] == "v1"
    if body["idempotency_key"] is None:
        for key in ("admission_key_version", "request_digest", "callback_secret_mac"):
            assert row[key] is None
    else:
        digest = hashlib.sha256(
            compact([body["job_type"].strip(), body["priority"], payload])
        ).digest()
        assert row["request_digest"] == digest
        assert row["key_version"] == row["admission_key_version"] == "v1"
        expected = hmac.digest(
            derive("admission"),
            digest + ctx + body["callback_secret"].encode(),
            "sha256",
        )
        assert hmac.compare_digest(expected, row["callback_secret_mac"])
    blob = row["ciphertext"]
    assert (
        AESGCM(derive("callback")).decrypt(blob[:12], blob[12:], ctx).decode() == secret
    )


async def check(client, keys, db, redis):
    secret = secrets.token_hex(20)
    replacement = secrets.token_hex(24)
    body = {
        "tenant_id": "normal",
        "job_type": " content.enrich ",
        "callback_url": URL,
        "callback_secret": secret,
        "priority": "high",
        "input_urls": [],
        "options": {
            "input": "İçerik خبر",
            "nested": [1e-5, 1e-4, 1e15, 1e16, -0.0, True, None],
        },
        "processing": {"type": "test"},
        "idempotency_key": "one",
    }
    results = []

    async def call(method, path, status, code=None, tenant="normal", **kwargs):
        headers = {"Authorization": f"Bearer {keys[tenant]}"}
        res = await client.request(method, path, headers=headers, **kwargs)
        assert res.status_code == status, (method, path, status, res.status_code, code)
        assert all(
            value not in res.text for value in (secret, replacement, URL, "İçerik")
        )
        if status == 204:
            assert not res.content
            return None
        data = res.json()
        if code:
            assert data["detail"]["error"]["code"] == code, (
                path,
                code,
                data["detail"]["error"]["code"],
            )
            results.append((status, code))
        return data

    async def load(job):
        return await db.fetchrow(
            "SELECT * FROM jobs j JOIN job_callback_secrets s ON j.id=s.job_id WHERE id=$1",
            job,
        )

    for override, code in [
        ({"job_type": "other"}, "UNSUPPORTED_JOB_TYPE"),
        ({"callback_secret": "   short  "}, "INVALID_CALLBACK_SECRET"),
        ({"callback_secret": "ü" * 257}, "INVALID_CALLBACK_SECRET"),
        ({"callback_url": "  "}, "INVALID_CALLBACK_URL"),
        ({"callback_url": "http://127.0.0.1/private"}, "INVALID_URL"),
        ({"callback_url": "file:///tmp/private"}, "INVALID_URL"),
        ({"options": {"input": " "}}, "INVALID_OPTIONS"),
        ({"options": {"input": "ok", "cache": 1}}, "INVALID_OPTIONS"),
        ({"priority": "low!"}, "INVALID_PRIORITY"),
        ({"idempotency_key": " "}, "INVALID_IDEMPOTENCY_KEY"),
        ({"idempotency_key": "x" * 129}, "INVALID_IDEMPOTENCY_KEY"),
        ({"job_type": "transform"}, "INVALID_INPUT_URLS"),
        ({"input_urls": [{}]}, "INVALID_INPUT_URLS"),
        ({"input_urls": MEDIA * 21}, "INVALID_INPUT_URLS"),
        ({"input_urls": [{"url": "http://10.0.0.1/a"}]}, "INVALID_URL"),
        (
            {
                "job_type": "vision.analyze",
                "input_urls": MEDIA,
                "options": {"tasks": ["labels", "labels"]},
            },
            "INVALID_OPTIONS",
        ),
    ]:
        await call("POST", SUBMIT, 400, code, json=body | override)
    for job_type, code in (
        ("voice.clone", "VOICE_CLONE_UNAVAILABLE"),
        ("image.generate", "IMAGE_GENERATION_UNAVAILABLE"),
    ):
        await call(
            "POST",
            SUBMIT,
            503,
            code,
            json=body | {"job_type": job_type, "input_urls": MEDIA},
        )
    await call("POST", SUBMIT, 403, "TENANT_MISMATCH", tenant="limited", json=body)
    await call(
        "POST",
        SUBMIT,
        403,
        "FEATURE_DISABLED",
        tenant="denied",
        json=body | {"tenant_id": "denied"},
    )
    await call(
        "POST",
        SUBMIT,
        403,
        "FEATURE_DISABLED",
        json=body | {"options": {"input": "test", "prompt_key": "labels"}},
    )
    assert not await db.fetchval("SELECT count(*) FROM jobs")
    batch = await asyncio.gather(
        *(call("POST", SUBMIT, 202, json=body) for _ in range(10))
    )
    job = batch[0]["job_id"]
    assert re.fullmatch("job_[a-f0-9]{12}", job)
    assert (
        batch
        == [{"status": "queued", "job_id": job, "estimated_wait_seconds": 30}] * 10
    )
    row = await load(job)
    verify(keys, body, row, secret)
    assert await db.fetchval("SELECT count(*) FROM jobs") == 1
    assert await redis.zscore(LANE, job) == row["admission_seq"]
    for change in [
        {"priority": "low"},
        {"callback_url": URL + "2"},
        {"callback_secret": replacement},
        {"processing": {}},
        {"options": {"input": "changed"}},
    ]:
        await call("POST", SUBMIT, 409, "IDEMPOTENCY_CONFLICT", json=body | change)
    path = f"{LIST}/{job}"
    ensure = path + "/ensure-enqueued"
    retry = f"/v1/admin/jobs/{job}/requeue"
    for method, url in (("GET", path), ("DELETE", path), ("POST", ensure)):
        await call(method, url, 404, "JOB_NOT_FOUND", tenant="limited")
    await call("POST", retry, 401, "UNAUTHORIZED")
    await call("POST", retry, 409, "JOB_NOT_REQUEUEABLE", tenant="admin")
    await call("GET", LIST + "?tenant_id=limited", 403, "TENANT_MISMATCH")
    for query in (
        "",
        "?tenant_id=normal&limit=101",
        "?tenant_id=normal&status=unknown",
    ):
        await call("GET", LIST + query, 422, "INVALID_REQUEST")
    public = {
        "job_id": job,
        "tenant_id": "normal",
        "status": "queued",
        "job_type": "content.enrich",
        "result": None,
        "error": None,
    }
    assert await call("GET", path, 200) == public
    assert await call("GET", LIST + "?tenant_id=normal&status=queued&limit=1", 200) == {
        "jobs": [public]
    }
    assert not (await call("POST", ensure, 200))["enqueued"]
    await redis.zrem(LANE, job)
    repairs = await asyncio.gather(*(call("POST", ensure, 200) for _ in range(6)))
    assert sum(r["enqueued"] for r in repairs) == 1
    assert await redis.zscore(LANE, job) == row["admission_seq"]
    delivery = {
        "state": "exhausted",
        "callback_attempts": 5,
        "callback_delivered": False,
        "delivery_id": "341452f3-5c02-4e9e-81aa-823ec973ea32",
    }
    result = {"_delivery": delivery | {"internal": False}}
    await db.execute(
        "UPDATE jobs SET status='failed',result_json=$2,attempts=3 WHERE id=$1",
        job,
        json.dumps(result),
    )
    await redis.zrem(LANE, job)
    assert await call("GET", path, 200) == public | {
        "status": "failed",
        "result": result,
        "callback_delivery": delivery,
    }
    assert await call("POST", ensure, 200) == {
        "job_id": job,
        "status": "failed",
        "enqueued": False,
    }
    assert await call("POST", retry, 200, tenant="admin") == public
    reused = await load(job)
    assert reused["run_id"] != row["run_id"] and reused["attempts"] == 0
    verify(keys, body, reused, secret)
    await db.execute("UPDATE jobs SET status='failed' WHERE id=$1", job)
    await db.execute(
        "UPDATE job_callback_secrets SET ciphertext='invalid',expires_at=now()+interval '1 hour' WHERE job_id=$1",
        job,
    )
    await call("POST", retry, 503, "CALLBACK_KEY_UNAVAILABLE", tenant="admin")
    assert (await load(job))["expires_at"]
    await db.execute(
        "UPDATE job_callback_secrets SET expires_at=now()-interval '1 second' WHERE job_id=$1",
        job,
    )
    await call("POST", retry, 409, "CALLBACK_SECRET_EXPIRED", tenant="admin")
    await call(
        "POST",
        retry,
        400,
        "INVALID_CALLBACK_SECRET",
        tenant="admin",
        json={"callback_secret": "oops"},
    )
    assert (await load(job))["status"] == "failed"
    assert (
        await call(
            "POST", retry, 200, tenant="admin", json={"callback_secret": replacement}
        )
        == public
    )
    verify(keys, body, await load(job), replacement)
    assert (await call("POST", SUBMIT, 202, json=body))["job_id"] == job
    await call(
        "POST",
        SUBMIT,
        409,
        "IDEMPOTENCY_CONFLICT",
        json=body | {"callback_secret": replacement},
    )
    await db.execute("UPDATE jobs SET retry_cloud_tokens=17 WHERE id=$1", job)
    cancels = await asyncio.gather(
        *(
            client.delete(path, headers={"Authorization": f"Bearer {keys['normal']}"})
            for _ in range(4)
        )
    )
    assert sorted(r.status_code for r in cancels) == [204, 409, 409, 409]
    await call("DELETE", path, 409, "NOT_CANCELLABLE")
    assert not await load(job)
    assert await redis.zscore(LANE, job) is None
    assert tuple(
        await db.fetchrow(
            "SELECT request_count,cloud_tokens FROM usage_daily WHERE tenant_id='normal'"
        )
    ) == (1, 17)
    assert (
        await db.fetchval("SELECT count(*) FROM job_usage_events WHERE job_id=$1", job)
        == 1
    )
    assert (await call("POST", SUBMIT, 202, json=body))["status"] == "cancelled"
    for kind in (
        "transform",
        "recognize",
        "recognize_and_transform",
        "video.keyframe",
        "vision.analyze",
    ):
        other = body | {
            "job_type": kind,
            "input_urls": MEDIA,
            "idempotency_key": None,
            "options": {},
        }
        accepted = await call("POST", SUBMIT, 202, json=other)
        verify(keys, other, await load(accepted["job_id"]), secret)
        await call("DELETE", LIST + "/" + accepted["job_id"], 204)
    return results


async def main():
    async with fixed_worker() as (worker, port), gateways(port) as (roles, keys, _):
        observed = {}
        for name, (_, url, db, redis) in roles.items():
            async with ContractClient(base_url=url, trust_env=False) as client:
                observed[name] = await check(client, keys, db, redis)
                print(
                    f"{name}: 6 job operations, {len(observed[name])} rejections, encrypted retries and concurrency OK"
                )
        assert observed["upgraded"] == observed["fresh"]
        assert not worker.calls


if __name__ == "__main__":
    asyncio.run(main())
