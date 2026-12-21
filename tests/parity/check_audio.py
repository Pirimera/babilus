"""Exercise both audio gateways with the same local worker, profile and quota scenarios."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import wave

from tests.contract.client import ContractClient
from tests.fixtures.fixture import HIDDEN, Worker, encode
from tests.parity.environment import gateways

AUDIO = "/v1/audio/tts"
VOICE = "/v1/voice/profiles"
BODY = {"tenant_id": "normal", "text": "İstanbul مرحبا"}


def sound(frame=b"\x01\x00"):
    output = io.BytesIO()
    with wave.open(output, "wb") as stream:
        stream.setparams((1, 2, 8000, 0, "NONE", ""))
        stream.writeframes(frame * 80)
    return output.getvalue()


def b64(data):
    return base64.b64encode(data).decode("ascii")


SAMPLE = b64(sound())
SPEECH = {
    "status": "completed",
    "task": "tts",
    "content_type": "audio/wav",
    "engine": "espeak-ng",
    "data_base64": SAMPLE,
    "duration_seconds": 99,
}
MALFORMED = {
    "mock": {"mock": True},
    "null-mock": {"mock": None},
    "numeric-mock": {"mock": 0},
    "error": {"error": HIDDEN},
    "status": {"status": "ok"},
    "failed": {"status": "failed"},
    "wrong-type": {"content_type": "audio/mpeg"},
    "wrong-engine": {"engine": "other"},
    "wrong-profile": {"voice_profile_id": "other"},
    "wrong-task": {"task": "asr"},
    "malformed": {"data_base64": "!" + SAMPLE},
    "empty": {"data_base64": ""},
    "silent": {"data_base64": b64(sound(b"\0\0"))},
    "truncated": {"data_base64": b64(sound()[:-1])},
}


class SpeechWorker(Worker):
    async def respond(self, reader, writer, first, payload, start):
        assert first == b"post /infer http/1.1"
        case = payload["text"]
        self.calls[case].append(payload)
        if case == "deadline":
            await asyncio.wait_for(reader.read(1), 2)
            self.released.set()
            return False
        result = {
            **SPEECH,
            "voice_profile_id": payload["voice_profile_id"],
            **MALFORMED.get(case, {}),
        }
        data = encode(result)
        status = b"200 OK"
        extra = b""
        if case == "bad-http":
            status = b"503 Unavailable"
            data = encode({"error": HIDDEN})
        elif case == "duplicate":
            data = b'{"task":"asr",' + data[1:]
        elif case == "nested-duplicate":
            data = b'{"info":{"ok":false,"ok":true},' + data[1:]
        elif case == "compressed":
            extra = b"Content-Encoding: gzip\r\n"
        elif case == "bad-json":
            data = b"{"
        elif case == "oversize":
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 25165825\r\n\r\n")
            await writer.drain()
            return False
        writer.write(
            b"HTTP/1.1 "
            + status
            + b"\r\nContent-Type: application/json\r\n"
            + extra
            + b"Content-Length: %d\r\n\r\n" % len(data)
            + data
        )
        await writer.drain()
        return True


async def check(client, keys, db, redis, worker):
    worker.calls.clear()
    worker.released.clear()
    errors = []

    def auth(tenant):
        return {"Authorization": f"Bearer {keys[tenant]}"} if tenant else {}

    async def create(tenant="normal", **kwargs):
        response = await client.post(
            VOICE,
            headers=auth(tenant),
            json={"tenant_id": tenant, "name": "test", **kwargs},
        )
        assert response.status_code == 201
        return response.json()["id"]

    async def request(status=200, code=None, *, tenant="normal", **fields):
        body = {**BODY, "tenant_id": tenant or "normal", **fields}
        response = await client.post(AUDIO, headers=auth(tenant), json=body)
        assert response.status_code == status, (code, status, response.status_code)
        data = response.json()
        if code:
            assert data["detail"]["error"]["code"] == code
            assert HIDDEN not in response.text
            errors.append((status, data))
        else:
            assert data == {
                "audio_url": "data:audio/wav;base64," + SAMPLE,
                "duration_seconds": 0.01,
                "engine": "espeak-ng",
                "mock": False,
            }

    preferred = await create(locale="EN-US")
    foreign = await create("limited")
    unsupported = await create(locale="zz")
    reference = await create(reference_audio_path="not-a-url")
    await request(401, "UNAUTHORIZED", tenant=None)
    await request(403, "TENANT_DISABLED", tenant="disabled")
    for invalid in [
        {"text": "\n "},
        {"text": "ı" * 8193},
        {"text": None},
        {"format": "mp3"},
        {"voice_profile_id": ""},
        {"locale": " "},
        {"locale": None},
    ]:
        await request(422, "INVALID_REQUEST", **invalid)
    for mismatch in ("", "limited"):
        await request(403, "TENANT_MISMATCH", tenant_id=mismatch)
    await redis.set("platform:maintenance_mode", "true")
    await request(503, "MAINTENANCE_MODE")
    await redis.delete("platform:maintenance_mode")
    for feature in ("audio", "tts", "audio_tts"):
        await db.execute(
            """UPDATE tenant_policies SET policy_json=jsonb_set(policy_json,
               '{features}', $1::jsonb) WHERE tenant_id='denied'""",
            json.dumps({feature: False}),
        )
        await request(403, "FEATURE_DISABLED", tenant="denied")
    for profile in (foreign, "missing"):
        await request(404, "VOICE_PROFILE_NOT_FOUND", voice_profile_id=profile)
    for profile in (unsupported, reference):
        await request(503, "VOICE_PROFILE_UNAVAILABLE", voice_profile_id=profile)
    assert not worker.calls

    failures = [
        *MALFORMED,
        "bad-http",
        "duplicate",
        "nested-duplicate",
        "compressed",
        "bad-json",
        "oversize",
    ]
    for case in failures:
        await request(502, "TTS_FAILED", text=case)
    await db.execute(
        """UPDATE tenant_policies SET policy_json=jsonb_set(policy_json,
           '{task_overrides,audio_tts}', '{"max_ms":150}'::jsonb) WHERE tenant_id='deadline'"""
    )
    await request(502, "TTS_FAILED", tenant="deadline", text="deadline")
    await asyncio.wait_for(worker.released.wait(), 1)
    assert set(worker.calls) == {*failures, "deadline"}
    assert all(len(calls) == 1 for calls in worker.calls.values())
    assert not await db.fetchval("SELECT EXISTS(SELECT FROM usage_daily)")

    for tenant, text, fields, locale in [
        ("normal", BODY["text"], {}, "tr"),
        (
            "normal",
            "preferred",
            {"voice_profile_id": preferred, "locale": "ar"},
            "EN-US",
        ),
        ("normal", "ı" * 8192, {"locale": "de-DE", "format": "wav"}, "de-DE"),
        ("limited", "last", {}, "tr"),
    ]:
        await request(tenant=tenant, text=text, **fields)
        assert worker.calls[text] == [
            {
                "task": "tts",
                "text": text,
                "locale": locale,
                "options": {"format": "wav"},
                "voice_profile_id": fields.get("voice_profile_id"),
            }
        ]
    await request(429, "QUOTA_EXCEEDED", tenant="limited", text="over-quota")
    assert "over-quota" not in worker.calls
    rows = await db.fetch(
        "SELECT tenant_id,request_count,cloud_tokens FROM usage_daily ORDER BY tenant_id"
    )
    assert [tuple(row) for row in rows] == [("limited", 1, 0), ("normal", 3, 0)]
    return errors


async def main():
    worker = SpeechWorker()
    server = await asyncio.start_server(worker.handle, "127.0.0.1", 0)
    async with server, gateways(server.sockets[0].getsockname()[1]) as (roles, keys, _):
        observed = {}
        for role, (_, url, db, redis) in roles.items():
            async with ContractClient(base_url=url, trust_env=False) as client:
                observed[role] = await check(client, keys, db, redis, worker)
                assert not worker.errors
                print(
                    f"{role}: audioTts, 4 validated PCM results, {len(observed[role])} rejections OK"
                )
        assert observed["upgraded"] == observed["fresh"]


if __name__ == "__main__":
    asyncio.run(main())
