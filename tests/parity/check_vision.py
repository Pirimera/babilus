"""Exercise local image fetch, task fan-out, validation and billing on both gateways."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import struct
from email.parser import BytesHeaderParser

from PIL import Image

from tests.contract.client import ContractClient
from tests.fixtures.fixture import HIDDEN, encode
from tests.parity.environment import ROLES, gateways

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)
PDF = b"%PDF-1.4\n%Synthetic OCR\n%%EOF"
TASKS = ["labels", "text", "moderation", "faces"]
GOOD = {
    "labels": [{"name": " İstanbul ", "confidence": 0.9}, {"name": "منظر"}],
    "moderation": {"safe": True},
    "faces": [
        {"bounding_box": {"x": 0, "y": 2, "width": 10, "height": 20}},
        {
            "bounding_box": {"x": 20, "y": 4, "width": 12, "height": 18},
            "celebrity": {"id": "person-42", "name": "Örnek", "confidence": 93.5},
        },
    ],
    "text": [
        {"detected_text": "  çıkış ", "page": 1},
        {"detected_text": "Örnek", "confidence": 0.25},
    ],
}


def avif_samples():
    def encode_frames(count, mode="RGB"):
        frames = [Image.new(mode, (7, 5), (128, i * 64, 80, 200)) for i in range(count)]
        stream = io.BytesIO()
        frames[0].save(
            stream, "AVIF", save_all=True, append_images=frames[1:], max_threads=1
        )
        return stream.getvalue()

    still = encode_frames(1)
    animated = encode_frames(3)

    # Set the declared canvas directly, avoiding large pixel buffers. libavif
    # uses ispe for stills and the 16.16 track header for image sequences.
    def resize_header(data, tag, width, height):
        start = data.index(tag) + 4
        if tag == b"tkhd":
            start += 88 if data[start] == 1 else 76
            width <<= 16
            height <<= 16
        else:
            start += 4
        return data[:start] + struct.pack(">II", width, height) + data[start + 8 :]

    return {
        "avif": still,
        "avif-alpha": encode_frames(1, "RGBA"),
        "avif-sequence": animated,
        "avif-sequence-alpha": encode_frames(3, "RGBA"),
        "avif-mif1": still[:8] + b"mif1" + still[12:],
        "avif-msf1": animated[:8] + b"msf1" + animated[12:],
        "avif-at-limit": resize_header(still, b"ispe", 10000, 5000),
        "avif-too-large": resize_header(still, b"ispe", 10001, 5000),
        "avif-too-many-pixels": resize_header(animated, b"tkhd", 4100, 4100),
        "avif-truncated": animated[:-1],
        "avif-no-sequence": still[:8] + b"avis" + still[12:],
        "avif-no-data": still[:32],
        "avif-wrong-brand": still[:8] + b"heic" + still[12:],
    }


class VisionWorker:
    def __init__(self):
        self.avif = avif_samples()
        self.downloads = []
        self.calls = []
        self.errors = 0
        self.mode = "success"

    def media(self, name):
        self.downloads.append(name)
        if name in self.avif:
            return 200, self.avif[name], b"Content-Type: image/png\r\n"
        return {
            "image": (200, PNG, b""),
            "pdf": (200, PDF, b""),
            "invalid": (200, b"bad format", b""),
            "redirect": (302, b"", b"Location: /media/image\r\n"),
            "unsafe": (302, b"", b"Location: file:///media/image\r\n"),
            "loop": (302, b"", b"Location: /media/loop\r\n"),
            "unavailable": (503, b"", b""),
            "missing": (404, b"", b""),
            "encoded": (200, PNG, b"Content-Encoding: gzip\r\n"),
        }[name]

    async def infer(self, reader, payload):
        assert base64.b64decode(payload["image_base64"], validate=True) in (
            PNG,
            PDF,
            *self.avif.values(),
        )
        assert "image_url" not in payload
        task = payload["task"]
        self.calls.append(payload)
        if self.mode == "deadline" and task == "text":
            await asyncio.wait_for(reader.read(1), 4)
            return None
        if self.mode == "unavailable":
            return 503, encode({"error": HIDDEN}), b""
        if self.mode == "duplicate":
            return 200, b'{"status":"failed","status":"ok","labels":[]}', b""
        if self.mode == "failed":
            data = {"status": "failed", "error": HIDDEN}
        elif self.mode == "contradiction":
            data = {"status": "completed", "error": HIDDEN, task: GOOD[task]}
        elif self.mode == "mock":
            data = {"status": "completed", "mock": True, task: GOOD[task]}
        elif self.mode == "mixed" and task == "labels":
            data = {"status": "failed", "error": HIDDEN}
        else:
            content = GOOD[task]
            if self.mode == "invalid":
                content = {
                    "labels": [{"name": "x", "confidence": True}],
                    "moderation": {"safe": 0},
                    "text": [{"detected_text": "bad", "page": 0}],
                    "faces": [
                        {"bounding_box": {"x": 0, "y": 2, "width": 0, "height": 1}}
                    ],
                }[task]
            if self.mode == "mixed" and task == "text":
                content = [{"detected_text": "   "}]
            if self.mode == "missing-face-id" and task == "faces":
                content = [
                    GOOD["faces"][0],
                    {
                        **GOOD["faces"][1],
                        "celebrity": {"name": "Örnek", "confidence": 93.5},
                    },
                ]
            data = {
                "status": "ok",
                task: content,
                "service": "fixture",
                "diagnostic": HIDDEN,
            }
        return 200, encode(data), b"Content-Type: application/json\r\n"

    async def handle(self, reader, writer):
        try:
            request = await reader.readuntil(b"\r\n\r\n")
            line, raw = request.split(b"\r\n", 1)
            method, path, _ = line.decode().split()
            headers = BytesHeaderParser().parsebytes(raw)
            assert headers.get("Accept-Encoding") == "identity"
            assert "Authorization" not in headers
            if method == "GET":
                status, body, extra = self.media(path.removeprefix("/media/"))
            else:
                assert method == "POST" and path == "/infer"
                length = int(headers["Content-Length"])
                assert 0 < length < 100_000
                answer = await self.infer(
                    reader, json.loads(await reader.readexactly(length))
                )
                if answer is None:
                    return
                status, body, extra = answer
            writer.write(
                f"HTTP/1.1 {status} Fixture\r\nConnection: close\r\nContent-Length: {len(body)}\r\n".encode()
                + extra
                + b"\r\n"
                + body
            )
            await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        except Exception:
            self.errors += 1
            raise
        finally:
            writer.close()


async def run(role, service, keys, worker, port):
    _, url, db, redis = service
    origin = f"http://127.0.0.1:{port}/media/"
    reports = []

    async def check(
        name,
        status,
        tasks=None,
        *,
        code=200,
        tenant="normal",
        key=None,
        admin=False,
        mode="success",
        source="image",
        body=None,
        downloads=None,
        calls=None,
    ):
        if tasks is None:
            tasks = TASKS
        data = {"image_url": origin + source, "tasks": tasks}
        if not admin:
            data["tenant_id"] = tenant
        data.update(body or {})
        key = key or ("admin" if admin else tenant)
        auth = {} if key == "missing" else {"Authorization": "Bearer " + keys[key]}
        endpoint = (
            "/v1/admin/playground/vision/analyze" if admin else "/v1/vision/analyze"
        )
        worker.mode = mode
        a, b = len(worker.downloads), len(worker.calls)
        count = await db.fetchval(
            "SELECT coalesce(sum(request_count),0) FROM usage_daily"
        )
        audits = await db.fetchval("SELECT count(*) FROM audit_log")
        res = await client.post(endpoint, headers=auth, json=data)
        payload = res.json()
        assert res.status_code == code, (role, name, res.status_code, payload)
        assert HIDDEN not in res.text and "image_base64" not in res.text
        if code == 200:
            assert payload["status"] == status, (role, name, payload)
            if mode == "success" and status == "completed" and "faces" in tasks:
                assert payload["faces"] == GOOD["faces"]
            if mode == "missing-face-id":
                assert payload["errors"] == {"faces": "INVALID_RESPONSE"}
                assert "faces" not in payload
        else:
            assert payload["detail"]["error"]["code"] == status, (role, name, payload)
        fetched = worker.downloads[a:]
        invoked = sorted(worker.calls[b:], key=lambda p: p["task"])
        assert len(fetched) == (
            downloads if downloads is not None else int(code == 200)
        ), (role, name, fetched)
        assert len(invoked) == (
            calls if calls is not None else len(tasks) if code == 200 else 0
        ), (role, name, len(invoked))
        usage = await db.fetch(
            "SELECT tenant_id,request_count,cloud_tokens FROM usage_daily ORDER BY tenant_id"
        )
        assert sum(row["request_count"] for row in usage) == count + int(
            status in ("completed", "partial")
        )
        assert all(row["cloud_tokens"] == 0 for row in usage)
        audit = await db.fetch(
            "SELECT tenant_id,action,actor,details_json FROM audit_log ORDER BY created_at"
        )
        assert len(audit) == audits + int(admin and code == 200)
        reports.append(
            (
                name,
                payload,
                fetched,
                invoked,
                [tuple(r) for r in usage],
                [tuple(r) for r in audit],
            )
        )

    async with ContractClient(base_url=url, timeout=6, trust_env=False) as client:
        await check("anonymous", "UNAUTHORIZED", code=401, key="missing")
        await check("wrong-tenant", "TENANT_MISMATCH", code=403, key="limited")
        await check("disabled", "TENANT_DISABLED", code=403, tenant="disabled")
        for index, tasks in enumerate(
            [[], ["labels", "labels"], ["label"], [False], TASKS + ["faces"]]
        ):
            await check("malformed-" + str(index), "INVALID_REQUEST", tasks, code=422)
        for index, invalid in enumerate(
            [
                "data:abc",
                "https:///",
                "http://user@localhost/x",
                "http://127.0.0.2/",
                "http://[::1]/",
                "http://127.0.0.1:0/",
                "http://[::1]:bad/",
            ]
        ):
            await check(
                "bad-url-" + str(index),
                "INVALID_URL",
                code=400,
                body={"image_url": invalid},
            )
        await redis.set("platform:maintenance_mode", "true")
        await check(
            "maintenance", "MAINTENANCE_MODE", code=503, body={"image_url": "bad"}
        )
        await redis.delete("platform:maintenance_mode")
        for flag in (
            "vision",
            "vision.analyze",
            "vision_analyze",
            "ocr",
            "faces",
            "labels",
            "moderation",
        ):
            await db.execute(
                "UPDATE tenant_policies SET policy_json=jsonb_set(policy_json,'{features}',$1::jsonb) WHERE tenant_id='denied'",
                json.dumps({flag: False}),
            )
            await check(
                "denied-" + flag,
                "FEATURE_DISABLED",
                code=403,
                tenant="denied",
                body={"image_url": "bad"},
            )
        await check("all", "completed")
        await check("missing-face-id", "failed", ["faces"], mode="missing-face-id")
        await check(
            "locale", "completed", ["moderation", "labels"], body={"locale": "ar"}
        )
        await check("custom-tenant", "completed", ["text", "faces"], tenant="fallback")
        await db.execute(
            "UPDATE tenant_policies SET policy_json=policy_json || $1::jsonb WHERE tenant_id='normal'",
            json.dumps(
                {
                    "prompt_overrides": {"labels": {"instruction": "Yerel {locale}"}},
                    "cloud_fallback": {"enabled": True, "allow_vision": True},
                }
            ),
        )
        await check("local-override", "completed", ["labels"])
        await check("redirect", "completed", source="redirect", downloads=2)
        await check("redirect-invalid", "failed", source="unsafe", calls=0)
        await check("redirect-loop", "failed", source="loop", downloads=6, calls=0)
        for source in ("invalid", "encoded", "missing", "unavailable"):
            await check(source, "failed", source=source, calls=0)
        for source in (
            "avif",
            "avif-alpha",
            "avif-sequence",
            "avif-sequence-alpha",
            "avif-mif1",
            "avif-msf1",
            "avif-at-limit",
        ):
            await check(source, "completed", ["labels"], source=source)
        for source in (
            "avif-too-large",
            "avif-too-many-pixels",
            "avif-truncated",
            "avif-no-sequence",
            "avif-no-data",
            "avif-wrong-brand",
        ):
            await check(source, "failed", ["labels"], source=source, calls=0)
        await check("pdf-only-ocr", "partial", source="pdf", calls=1)
        await check("pdf-no-ocr", "failed", ["labels"], source="pdf", calls=0)
        await check("pdf-complete", "completed", ["text"], source="pdf")
        for mode in (
            "failed",
            "unavailable",
            "mock",
            "contradiction",
            "invalid",
            "duplicate",
            "mixed",
        ):
            await check(
                "worker-" + mode, "partial" if mode == "mixed" else "failed", mode=mode
            )
        await check("quota-first", "completed", ["labels"], tenant="limited")
        await check("quota-exhausted", "QUOTA_EXCEEDED", code=429, tenant="limited")
        await db.execute(
            "UPDATE tenant_policies SET policy_json=policy_json || $1::jsonb WHERE tenant_id='deadline'",
            json.dumps({"task_overrides": {"vision_analyze": {"max_ms": 600}}}),
        )
        await check(
            "shared-deadline",
            "partial",
            ["text", "labels"],
            tenant="deadline",
            mode="deadline",
        )
        await check("admin-auth", "UNAUTHORIZED", admin=True, key="normal", code=401)
        await check(
            "admin-mismatch",
            "TENANT_MISMATCH",
            admin=True,
            body={"tenant_id": "normal"},
            code=403,
        )
        await check("admin", "completed", admin=True)
        await check("admin-failed", "failed", admin=True, mode="failed")
    return reports


async def main():
    worker = VisionWorker()
    server = await asyncio.start_server(worker.handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    async with server, gateways(port, media=True) as (roles, keys, _):
        results = [await run(role, roles[role], keys, worker, port) for role in ROLES]
    assert not worker.errors
    for one, two in zip(*results, strict=True):
        for label, a, b in zip(
            ("name", "response", "fetches", "inference", "usage", "audit"),
            one,
            two,
            strict=True,
        ):
            assert a == b, (one[0], label, a, b)
    print(f"vision: {len(results[0])} matching scenarios per gateway")


if __name__ == "__main__":
    asyncio.run(main())
