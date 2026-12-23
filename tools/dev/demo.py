"""One-shot offline walkthrough. Run with the tools environment and built Rust binaries and -I."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import hmac
import json
import logging
import os
import secrets
import signal
import socket
import sys
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Request

ROOT = Path(__file__).resolve().parents[2]
HOST = "127.0.0.1"
GRANT = "capability.evidence.quote@1.0.0"
SOURCES = [
    {"ref": "notice@1", "text": "Sergi 8 Mayıs'ta açılacak."},
    {"ref": "notice@2", "text": "Serginin açılışı 10 Mayıs'a ertelendi."},
]
ARTICLE = " ".join(row["text"] for row in SOURCES)
SUMMARY = "[DEMO • SABİT YANIT] Yeni açılış tarihi 10 Mayıs."
ANSWERS = {
    "text_summarize": SUMMARY,
    "content_enrich": json.dumps(
        {
            "summary": SUMMARY,
            "primary_topic": "Kültür",
            "urgency_score": 1,
            "sentiment": "neutral",
        }
    ),
}


class DemoError(RuntimeError):
    """Report only the failed step, never credentials, payloads or service errors."""


def require(ok: bool, step: str) -> None:
    if not ok:
        raise DemoError(step)


def local_only(directory: Path, port: int) -> None:
    """Restrict Python connections for the lifetime of this isolated CLI process."""

    def guard(event: str, args: tuple[Any, ...]) -> None:
        if event == "socket.connect":
            target = args[1]
            if target == (HOST, port):
                return
            if (
                isinstance(target, (str, bytes))
                and Path(os.fsdecode(target)).parent == directory
            ):
                return
            raise PermissionError("Demo connection refused")
        if event in {
            "socket.getaddrinfo",
            "socket.gethostbyname",
            "socket.gethostbyaddr",
        } and args[0] not in (HOST, HOST.encode()):
            raise PermissionError("Demo DNS refused")

    sys.addaudithook(guard)


class Fixture:
    """Only the synthetic document and the signed result of its job are accepted."""

    def __init__(self) -> None:
        self.secret = secrets.token_hex(32)
        self.calls: list[str] = []
        self.job_id = ""
        self.delivered = False

    async def infer(self, request: Request) -> dict[str, str]:
        data = await request.json()
        task = data.get("task")
        if data.get("input") != ARTICLE or task not in ANSWERS:
            raise HTTPException(404)
        self.calls.append(task)
        return {"status": "completed", "output": ANSWERS[task]}

    async def receive(self, request: Request) -> dict[str, bool]:
        stamp = request.headers.get("X-Babilus-Timestamp", "")
        body = await request.body()
        expected = hmac.digest(
            self.secret.encode(), stamp.encode() + b"." + body, "sha256"
        ).hex()
        if (
            not hmac.compare_digest(
                request.headers.get("X-Babilus-Signature", ""), expected
            )
            or abs(time.time() - int(stamp)) > 60
        ):
            raise HTTPException(403)
        event = json.loads(body)
        if (
            not self.job_id
            or event["job_id"] != self.job_id
            or event["tenant_id"] != "demo"
            or event["status"] != "completed"
            or json.loads(event["enrichment"]["output"])["summary"] != SUMMARY
        ):
            raise HTTPException(400)
        self.delivered = True
        return {"received": True}


@asynccontextmanager
async def responder(fixture: Fixture) -> AsyncIterator[int]:
    api = FastAPI(openapi_url=None)
    api.post("/infer")(fixture.infer)
    api.post("/result")(fixture.receive)
    config = uvicorn.Config(
        api, lifespan="off", ws="none", access_log=False, log_config=None
    )
    server = uvicorn.Server(config)
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            while not server.started:
                require(not task.done(), "yerel yanıt servisi")
                await asyncio.sleep(0.01)
            yield port
        finally:
            server.should_exit = True
            await task


async def walkthrough(
    client: httpx.AsyncClient,
    fixture: Fixture,
    port: int,
    tenant_key: str,
    service,
    keys,
) -> dict[str, Any]:
    from tests.parity.consumer import consume

    admin = {"Authorization": "Bearer " + keys["admin"]}

    async def policy(enabled: bool) -> None:
        response = await client.put(
            "/v1/admin/tenants/demo/policy",
            headers=admin,
            json={
                "tenant_id": "demo",
                "auth": {
                    "api_key_hash": "sha256:"
                    + hashlib.sha256(tenant_key.encode()).hexdigest()
                },
                "features": {"text": enabled, GRANT: True},
                "cloud_fallback": {"enabled": False},
            },
        )
        require(response.status_code == 200, "kurum politikası")

    path = "/v1/capabilities/evidence.quote/run"
    body: dict[str, Any] = {
        "version": "1.0.0",
        "locale": "tr",
        "sources": SOURCES,
        "input": {"quote": "10 Mayıs"},
    }
    await policy(False)
    hidden = await client.get("/v1/capabilities")
    denied = await client.post(path, json=body)
    preview = await client.get(
        "/v1/admin/routing/effective",
        headers=admin,
        params={"tenant_id": "demo", "task": GRANT},
    )
    reason = preview.raise_for_status().json()["capability_decision"]["reason"]
    require(
        hidden.raise_for_status().json() == {"capabilities": []}
        and denied.status_code == 404
        and denied.json()["detail"]["error"]["code"] == "CAPABILITY_NOT_FOUND"
        and reason == "TASK_DISABLED"
        and not fixture.calls,
        "yetki reddi",
    )

    await policy(True)
    catalog = (await client.get("/v1/capabilities")).raise_for_status().json()
    result = (await client.post(path, json=body)).raise_for_status().json()
    decision = result["decision"]
    missing = (
        (await client.post(path, json={**body, "sources": SOURCES[:1]}))
        .raise_for_status()
        .json()
    )
    require(
        missing["output"] == {"status": "insufficient_evidence", "source_refs": []}
        and missing["review_status"] == "required",
        "eksik kaynak",
    )
    require(
        len(catalog["capabilities"]) == 1
        and result["output"] == {"status": "matched", "source_refs": ["notice@2"]}
        and result["review_status"] == "required"
        and decision["execution"] == "local"
        and decision["external_actions"] is False
        and not fixture.calls,
        "kaynak ve inceleme",
    )

    text = await client.post(
        "/v1/text/summarize", json={"tenant_id": "demo", "input": ARTICLE}
    )
    summary = text.raise_for_status().json()["output"]
    require(summary == SUMMARY and fixture.calls == ["text_summarize"], "sabit özet")

    accepted = await client.post(
        "/v1/jobs/submit",
        json={
            "tenant_id": "demo",
            "job_type": "content.enrich",
            "input_urls": [],
            "options": {"input": ARTICLE, "no_cache": True},
            "idempotency_key": "notice-v2",
            "callback_url": "https://receiver.invalid/result",
            "callback_secret": fixture.secret,
        },
    )
    require(
        accepted.status_code == 202 and accepted.json()["status"] == "queued",
        "kuyruğa kabul",
    )
    fixture.job_id = accepted.json()["job_id"]
    require(await service[3].zcard("queue:jobs:v2:normal") == 1, "Valkey kuyruğu")
    async with consume(service, keys, port, port):
        async with asyncio.timeout(10):
            while True:
                view = (
                    (await client.get("/v1/jobs/" + fixture.job_id))
                    .raise_for_status()
                    .json()
                )
                if view.get("callback_delivery", {}).get("callback_delivered"):
                    break
                await asyncio.sleep(0.05)
    require(
        view["status"] == "completed"
        and fixture.calls == ["text_summarize", "content_enrich"]
        and fixture.delivered
        and view["callback_delivery"]["callback_delivered"],
        "iş ve imzalı teslim",
    )
    return {
        "profile": "demo",
        "simulation": True,
        "model": "fixed-response",
        "sources": SOURCES,
        "denied": {"http": denied.status_code, "reason": reason},
        "capability": GRANT,
        "quote": body["input"]["quote"],
        "source_refs": result["output"]["source_refs"],
        "review_status": result["review_status"],
        "external_actions": decision["external_actions"],
        "without_correction": missing["output"]["status"],
        "summary": summary,
        "job": {
            "type": "content.enrich",
            "initial": accepted.json()["status"],
            "status": view["status"],
            "callback_verified": fixture.delivered,
        },
    }


async def run(device: str) -> dict[str, Any]:
    from tests.parity.environment import gateways

    fixture = Fixture()
    async with (
        responder(fixture) as port,
        gateways(port, device_profile=device, include_upgraded=False) as (
            roles,
            keys,
            _,
        ),
    ):
        service = roles["fresh"]
        key = secrets.token_hex(32)
        directory = Path(service[3].connection_pool.connection_kwargs["path"]).parent
        local_only(directory, int(service[1].rsplit(":", 1)[-1]))
        async with httpx.AsyncClient(
            base_url=service[1],
            headers={"Authorization": "Bearer " + key},
            trust_env=False,
        ) as client:
            return await walkthrough(client, fixture, port, key, service, keys)


def demo() -> dict[str, Any]:
    require(
        bool(sys.flags.isolated) and sys.platform == "linux" and os.geteuid() != 0,
        "Linux, normal kullanıcı ve python -I gerekli",
    )
    sys.path.insert(0, str(ROOT))
    from tools.lib.deployment import read_demo_profile
    from tools.lib.isolated import environment, snapshot

    with TemporaryDirectory(dir="/tmp", prefix="babilus-demo-") as temp:
        root = Path(temp)
        snapshot(root)
        profile = read_demo_profile(ROOT, catalog_root=root)
        binaries = {
            k: os.environ[k]
            for k in ("PATH", "PG_BIN", "VALKEY_SERVER", "PILOT_LIB", "CARGO_TARGET_DIR")
            if k in os.environ
        }
        os.environ.clear()
        os.environ.update(environment(root) | binaries)
        from tests.parity.environment import EXE

        require(
            EXE.is_file() and EXE.with_name("babilus-consumer").is_file(),
            "cargo build --locked --release --workspace",
        )
        return asyncio.run(run(profile.device)) | {"platform": profile.platform}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    logging.disable(logging.CRITICAL)
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        report = demo()
    except DemoError as exc:
        print(f"DEMO durduruldu — {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("DEMO iptal edildi.", file=sys.stderr)
        return 130
    except Exception as exc:  # noqa: BLE001 - never echo gateway errors or connection strings
        print(
            f"DEMO durduruldu ({type(exc).__name__}). Profil ve yerel bağımlılıkları kontrol edin.",
            file=sys.stderr,
        )
        return 1

    if args.json:
        print(json.dumps(report, ensure_ascii=False))
    else:
        print("BABILUS DEMO • SİMÜLASYON • Yapay veri ve sabit model yanıtları")
        for item in report["sources"]:
            print(f"  {item['ref']}  {item['text']}")
        print(
            f"1. Metin izni kapalı → HTTP {report['denied']['http']} ({report['denied']['reason']})"
        )
        print(
            f"2. İzin açıldı → evidence.quote “{report['quote']}” → {report['source_refs'][0]}"
        )
        print(
            f"   Düzeltme çıkarılınca → {report['without_correction']} (kanıt yetersiz)"
        )
        print("   İnsan incelemesi gerekli. Dış işlem yapılmadı.")
        print(f"3. Özet → {report['summary']}")
        print("4. content.enrich → queued → completed • İmzalı sonuç doğrulandı.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
