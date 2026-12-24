"""Follow refused job inputs through polling, signed delivery and private logs."""

from __future__ import annotations

import asyncio
import io
import json
import struct
import zlib
from collections import Counter
from tempfile import TemporaryFile

from PIL import Image

from tests.contract.client import OPERATIONS, ContractClient, validate
from tests.e2e.check_consumer import Pipeline, wait_state
from tests.fixtures.fixture import HIDDEN
from tests.parity.consumer import consume
from tests.parity.environment import gateways

KIND = "recognize_and_transform"
REDIRECT = "http://127.0.0.2:9/private-target"
EVENT = OPERATIONS["submitJob"][2]["callbacks"]["jobResult"][
    "{$request.body#/callback_url}"
]["post"]["requestBody"]["content"]["application/json"]["schema"]


def jpeg():
    stream = io.BytesIO()
    Image.effect_noise((64, 64), 50).save(stream, "JPEG")
    return stream.getvalue()


def wide_png():
    # Only the declared size matters. No pixel buffer is ever allocated.
    header = b"IHDR" + struct.pack(">IIBBBBB", 10_001, 5_000, 8, 0, 0, 0, 0)
    chunks = [header, b"IDAT" + zlib.compress(b"\0"), b"IEND"]
    return b"\x89PNG\r\n\x1a\n" + b"".join(
        struct.pack(">I", len(chunk) - 4) + chunk + struct.pack(">I", zlib.crc32(chunk))
        for chunk in chunks
    )


SECRET_BODY = HIDDEN.encode()
MP4 = b"\0\0\0\x18ftypisom\0\0\x02\0isommp42" + b"\0\0\0\x08free"
# name: (status, extra headers, body, code)
SOURCES = {
    "private-clip.mp4": (200, "", MP4, "MEDIA_TYPE_UNSUPPORTED"),
    "private-page.jpg": (200, "", b"<html>", "MEDIA_TYPE_UNSUPPORTED"),
    "private-denied.jpg": (403, "", SECRET_BODY, "SOURCE_FORBIDDEN"),
    "private-absent.jpg": (404, "", SECRET_BODY, "SOURCE_NOT_FOUND"),
    "private-other.jpg": (400, "", SECRET_BODY, "SOURCE_HTTP_ERROR"),
    "private-broken.jpg": (200, "", jpeg()[:200], "MEDIA_INVALID"),
    "private-wide.png": (200, "", wide_png(), "MEDIA_PIXEL_LIMIT_EXCEEDED"),
    "private-large.jpg": (
        200,
        f"Content-Length: {32 * 1024 * 1024 + 1}\r\n",
        b"",
        "MEDIA_TOO_LARGE",
    ),
    "private-moved.jpg": (302, f"Location: {REDIRECT}\r\n", b"", "SOURCE_URL_REJECTED"),
}
BUSY = "private-busy.jpg"


class Source:
    def __init__(self):
        self.calls = Counter()
        self.errors = []

    async def serve(self, reader, writer):
        try:
            line = (await reader.readuntil(b"\r\n\r\n")).split(b"\r\n", 1)[0]
            method, path, _ = line.decode().split()
            name = path.removeprefix("/media/")
            self.calls[name] += 1
            assert method == "GET", "A refused input must not reach a worker"
            if name == BUSY:
                status, extra, body = 503, "", SECRET_BODY
            else:
                status, extra, body, _ = SOURCES[name]
            if "Content-Length" not in extra:
                extra += f"Content-Length: {len(body)}\r\n"
            writer.write(
                f"HTTP/1.1 {status} Test\r\nConnection: close\r\n{extra}\r\n".encode()
                + body
            )
            await writer.drain()
        except (AssertionError, KeyError, ValueError) as exc:
            self.errors.append(repr(exc))
        finally:
            writer.close()


async def run(role, service, keys, source, receiver, port, target):
    _, url, db, _ = service
    source.calls.clear()
    receiver.decline_first = False
    async with ContractClient(
        base_url=url,
        trust_env=False,
        headers={"Authorization": "Bearer " + keys["normal"]},
    ) as client:

        async def submit(name, kind=KIND):
            response = await client.post(
                "/v1/jobs/submit",
                json={
                    "tenant_id": "normal",
                    "job_type": kind,
                    "input_urls": [{"url": f"http://127.0.0.1:{port}/media/{name}"}],
                    "callback_url": "https://receiver.invalid/receive",
                    "callback_secret": receiver.secret,
                },
            )
            assert response.status_code == 202, (role, name, response.status_code)
            return response.json()["job_id"]

        expected = {await submit(name): spec[3] for name, spec in SOURCES.items()}
        # The address rules can change between admission and execution.
        blocked = await submit("private-unused.jpg")
        await db.execute(
            """UPDATE jobs SET payload_json=jsonb_set(payload_json,'{input_urls,0,url}',
               '"http://10.0.0.1/private-host"') WHERE id=$1""",
            blocked,
        )
        expected[blocked] = "SOURCE_URL_REJECTED"
        busy = await submit(BUSY)
        report = await submit("private-clip.mp4", "vision.analyze")
        private = ("private-", "127.0.0", "10.0.0.1", str(port), HIDDEN, "http")
        with TemporaryFile() as log:
            async with consume(service, keys, port, target, attempts=2, stderr=log):
                for job, code in expected.items():
                    row = await wait_state(db, job)
                    assert row["status"] == "failed" and row["attempts"] == 1, code
                    assert row["error_message"] == "Job rejected"
                    assert receiver.deliveries[job] == [row["body"]]
                    event = json.loads(row["body"])
                    validate(EVENT, event)
                    view = (await client.get(f"/v1/jobs/{job}")).json()
                    for answer in (event, view):
                        assert answer["status"] == "failed"
                        assert answer["error"] == "Job rejected"
                        assert answer["error_code"] == code, (role, code, answer)
                        text = json.dumps(answer)
                        assert not any(value in text for value in private), code
                    # The result keeps the shape it had before codes existed.
                    assert view["result"].keys() == {"_delivery"}
                # A temporary source failure keeps its retries and has no code.
                row = await wait_state(db, busy)
                assert row["attempts"] == 2
                assert row["error_message"] == "Provider unavailable"
                assert "error_code" not in json.loads(row["body"])
                row = await wait_state(db, report)
                event = json.loads(row["body"])
                assert event["error"] == "VISION_ANALYSIS_FAILED"
                assert "error_code" not in event
            log.seek(0)
            lines = log.read().decode().splitlines()
        listed = await client.get("/v1/jobs", params={"tenant_id": "normal"})
        codes = {
            view["job_id"]: view.get("error_code") for view in listed.json()["jobs"]
        }
        assert codes == expected | {busy: None, report: None}
        for job, code in expected.items():
            assert (
                f"job_failure job={job} attempt=1 phase=failed category=input error_code={code}"
                in lines
            ), (role, code)
        assert f"job_failure job={busy} attempt=2 phase=failed category=input" in lines
        assert not any(value in line for line in lines for value in private), lines
        # A new run starts without the reason of the previous one.
        again = await client.post(
            f"/v1/admin/jobs/{blocked}/requeue",
            headers={"Authorization": "Bearer " + keys["admin"]},
        )
        assert again.status_code == 200 and again.json()["status"] == "queued"
        assert again.json()["result"] is None and "error_code" not in again.json()
    # One download per refused input, two for the retried one, no worker or usage.
    downloads = dict.fromkeys(SOURCES, 1) | {BUSY: 2, "private-clip.mp4": 2}
    assert source.calls == downloads, (role, source.calls)
    assert not source.errors and not receiver.errors, (source.errors, receiver.errors)
    assert not await db.fetchval("SELECT count(*) FROM usage_daily")
    print(
        f"{role}: {len(expected)} refused inputs, {len(set(expected.values()))} codes"
    )


async def main():
    source, receiver = Source(), Pipeline()
    server = await asyncio.start_server(source.serve, "127.0.0.1", 0)
    callbacks = await asyncio.start_server(receiver.serve, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    target = callbacks.sockets[0].getsockname()[1]
    async with server, callbacks, gateways(port, media=True) as (roles, keys, _):
        for role, service in roles.items():
            await run(role, service, keys, source, receiver, port, target)


if __name__ == "__main__":
    asyncio.run(main())
