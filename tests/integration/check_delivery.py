"""Exercise the Rust outbox against disposable PostgreSQL, two consumers and a local receiver."""

from __future__ import annotations

import asyncio
import base64
import hmac
import json
import secrets
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID, uuid4

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from tests.fixtures.fixture import fixed_worker
from tests.parity.consumer import consume, retry
from tests.parity.environment import ROOT, gateways


def compact(value):
    return json.dumps(
        value, ensure_ascii=False, separators=(",", ":"), sort_keys=True
    ).encode()


@dataclass(repr=False)
class Event:
    job: str
    path: str
    status: int = 204
    run: UUID = field(default_factory=uuid4)
    delivery: UUID = field(default_factory=uuid4)
    secret: str = field(default_factory=lambda: secrets.token_hex(24))
    calls: int = 0
    hold: asyncio.Event | None = None

    @property
    def body(self):
        return compact(
            {
                "job_id": self.job,
                "run_id": str(self.run),
                "delivery_id": str(self.delivery),
                "tenant_id": "normal",
                "processing": {"text": "İstanbul مرحبا ✅"},
            }
        )

    def pause(self):
        self.hold = asyncio.Event()
        return self.hold


class Receiver:
    def __init__(self):
        self.events = {}
        self.failures = []

    async def handle(self, reader, writer):
        try:
            headers = await reader.readuntil(b"\r\n\r\n")
            first, *lines = headers.decode("ascii").strip().split("\r\n")
            pairs = [line.split(":", 1) for line in lines]
            headers = {k.lower(): v.strip() for k, v in pairs}
            assert len(pairs) == len(headers)
            size = int(headers["content-length"])
            assert 0 < size < 16384
            body = await reader.readexactly(size)
            event = self.events[UUID(json.loads(body)["delivery_id"])]
            assert first == f"POST {event.path} HTTP/1.1"
            assert headers["content-type"] == "application/json" and body == event.body
            timestamp = headers["x-babilus-timestamp"]
            assert abs(int(timestamp) - int(time.time())) <= 30
            expected = hmac.digest(
                event.secret.encode(), timestamp.encode() + b"." + body, "sha256"
            )
            assert hmac.compare_digest(expected.hex(), headers["x-babilus-signature"])
            event.calls += 1
            if event.hold:
                await asyncio.wait_for(event.hold.wait(), 8)
            port = writer.get_extra_info("sockname")[1]
            # Keep redirects local, even if a client incorrectly follows them.
            location = (
                f"Location: http://127.0.0.1:{port}/forbidden\r\n"
                if event.status == 307
                else ""
            )
            writer.write(
                (
                    f"HTTP/1.1 {event.status} Result\r\n"
                    + location
                    + "Content-Length: 0\r\nConnection: close\r\n\r\n"
                ).encode()
            )
            await writer.drain()
        except (
            ConnectionError,
            asyncio.IncompleteReadError,
            TimeoutError,
            AssertionError,
            KeyError,
            TypeError,
            ValueError,
        ) as error:
            self.failures.append(type(error).__name__)
        finally:
            writer.close()

    async def seed(
        self,
        db,
        keys,
        *,
        job=None,
        callback="https://receiver.invalid/başarı?x=1&y=2",
        status=204,
        hold=False,
        problem=None,
        failed=False,
    ):
        event = Event(
            job or "job_" + uuid4().hex[:12], "/ba%C5%9Far%C4%B1?x=1&y=2", status
        )
        if hold:
            event.pause()
        self.events[event.delivery] = event
        context = compact([event.job, "normal", callback])
        key = HKDF(
            algorithm=hashes.SHA256(), length=32, salt=None, info=b"jobs/v1/callback/v1"
        ).derive(base64.b64decode(keys["job_key"]))
        nonce = secrets.token_bytes(12)
        blob = nonce + AESGCM(key).encrypt(nonce, event.secret.encode(), context)
        version = "v1"
        async with db.transaction():
            await db.execute(
                """
                INSERT INTO jobs(id,tenant_id,job_type,status,payload_json,result_json,callback_url,run_id,completed_at)
                VALUES($1,'normal','content.enrich',$2,'{}','{"ok":true}',$3,$4,now())
                ON CONFLICT (id) DO UPDATE SET run_id=excluded.run_id,result_json=excluded.result_json,
                    callback_url=excluded.callback_url,status=excluded.status
                """,
                event.job,
                "failed" if failed else "completed",
                callback,
                event.run,
            )
            await db.execute(
                """
                INSERT INTO job_usage_events(run_id,job_id,tenant_id,date,request_count,cloud_tokens,gpu_seconds)
                VALUES($1,$2,'normal',current_date,1,0,0)
                """,
                event.run,
                event.job,
            )
            if problem != "missing":
                await db.execute(
                    """
                    INSERT INTO job_callback_secrets(job_id,key_version,ciphertext,expires_at)
                    VALUES($1,'v1',$2,now()+interval '1 hour')
                    ON CONFLICT (job_id) DO UPDATE SET ciphertext=excluded.ciphertext
                    """,
                    event.job,
                    blob,
                )
            if problem == "missing":
                blob = version = None
            elif problem == "tampered":
                blob = blob[:-1] + bytes([blob[-1] ^ 1])
            elif problem == "unknown-version":
                version = "other"
            await db.execute(
                """
                INSERT INTO job_deliveries(delivery_id,run_id,job_id,callback_url,body,key_version,ciphertext)
                VALUES($1,$2,$3,$4,$5,$6,$7)
                """,
                event.delivery,
                event.run,
                event.job,
                callback,
                event.body,
                version,
                blob,
            )
        return event


async def wait_for(check, description):
    try:
        async with asyncio.timeout(6):
            while not (result := await check()):
                await asyncio.sleep(0.015)
            return result
    except TimeoutError:
        raise AssertionError(f"outbox timeout during {description}") from None


async def waiting(event, count=1):
    async def seen():
        return event.calls == count

    await wait_for(seen, "receiver arrival")


async def state(db, event, expected, attempts):
    async def read():
        row = await db.fetchrow(
            """
            SELECT *,extract(epoch FROM next_attempt_at-clock_timestamp()) AS delay
            FROM job_deliveries WHERE delivery_id=$1""",
            event.delivery,
        )
        return row if row["state"] == expected and row["attempts"] == attempts else None

    row = await wait_for(read, f"{expected} attempt {attempts}")
    assert (row["finished_at"] is None) == (expected == "pending")
    if expected == "delivered":
        assert row["key_version"] is None and row["ciphertext"] is None
    if expected != "pending":
        assert row["claim_id"] is None
    return row


async def secret_exists(db, event):
    return await db.fetchval(
        "SELECT EXISTS(SELECT FROM job_callback_secrets WHERE job_id=$1)", event.job
    )


async def inspect_result(db, event, expected, attempts):
    raw = await db.fetchval("SELECT result_json FROM jobs WHERE id=$1", event.job)
    assert json.loads(raw) == {
        "ok": True,
        "_delivery": {
            "state": expected,
            "callback_attempts": attempts,
            "delivery_id": str(event.delivery),
            "callback_delivered": expected == "delivered",
        },
    }


async def exhaust(db, event):
    for attempt, delay in enumerate((1, 3, 10), 1):
        row = await state(db, event, "pending", attempt)
        assert delay - 1 < row["delay"] <= delay
        assert row["claim_id"] is None
        await inspect_result(db, event, "pending", attempt)
        await db.execute(
            "UPDATE job_deliveries SET next_attempt_at=clock_timestamp() WHERE delivery_id=$1",
            event.delivery,
        )
    await state(db, event, "exhausted", 4)
    await inspect_result(db, event, "exhausted", 4)


async def check_retries(service, keys, receiver):
    db = service[2]
    for issue in ("missing", "tampered", "unknown-version"):
        bad = await receiver.seed(db, keys, problem=issue)
        await exhaust(db, bad)
        assert not bad.calls
        if issue == "missing":
            assert not await retry(service, keys, bad.delivery)
    foreign = await receiver.seed(db, keys, callback="https://other.invalid/blocked")
    await exhaust(db, foreign)
    assert not foreign.calls

    # Recovery can clear both copies of the signing material as soon as
    # the retry window closes. Never try to reopen it on the same delivery.
    expired = await receiver.seed(db, keys, status=503)
    await exhaust(db, expired)
    assert await secret_exists(db, expired)
    await db.execute(
        "UPDATE job_callback_secrets SET expires_at=now()-interval '1 hour' WHERE job_id=$1",
        expired.job,
    )
    assert not await retry(service, keys, expired.delivery)
    await state(db, expired, "exhausted", 4)
    assert expired.calls == 4

    redirect = await receiver.seed(db, keys, status=307)
    await exhaust(db, redirect)
    assert redirect.calls == 4 and not receiver.failures
    assert await secret_exists(db, redirect)
    release = redirect.pause()
    redirect.status = 204
    assert await retry(service, keys, redirect.delivery)
    await waiting(redirect, 5)
    await inspect_result(db, redirect, "pending", 0)
    release.set()
    await state(db, redirect, "delivered", 1)
    await inspect_result(db, redirect, "delivered", 1)
    assert not await secret_exists(db, redirect)
    assert not await retry(service, keys, redirect.delivery)
    print(
        "outbox: 1/3/10 retries, exhaustion, signed redelivery, invalid keys, origin and redirects OK"
    )


async def wait_for_blocked_writer(db):
    async def blocked():
        # A retry subprocess can connect after the transaction has begun.
        await db.execute("SELECT pg_stat_clear_snapshot()")
        return await db.fetchval("""
            SELECT EXISTS(SELECT FROM pg_stat_activity
              WHERE datname=current_database() AND pg_backend_pid()=ANY(pg_blocking_pids(pid)))""")

    await wait_for(blocked, "delivery writer waiting for a row lock")


async def check_fencing(db, keys, receiver):
    # The schema permits an inconsistent job/run reference. It must not be
    # signed or block the delivery of unrelated jobs.
    async with db.transaction():
        inconsistent = await receiver.seed(db, keys)
        independent = await receiver.seed(db, keys)
        await db.execute(
            "UPDATE job_usage_events SET job_id=$1 WHERE run_id=$2",
            independent.job,
            inconsistent.run,
        )
        await db.execute(
            "UPDATE job_deliveries SET next_attempt_at=now()-interval '1 hour' WHERE delivery_id=$1",
            inconsistent.delivery,
        )
    await state(db, independent, "delivered", 1)
    assert not inconsistent.calls
    assert (await state(db, inconsistent, "pending", 0))["claim_id"] is None
    await db.execute(
        "UPDATE job_usage_events SET job_id=$1 WHERE run_id=$2",
        inconsistent.job,
        inconsistent.run,
    )
    await state(db, inconsistent, "delivered", 1)

    wrong = await receiver.seed(db, keys, hold=True)
    await waiting(wrong)
    token = await db.fetchval(
        "UPDATE job_deliveries SET claim_id=gen_random_uuid() WHERE delivery_id=$1 RETURNING claim_id",
        wrong.delivery,
    )
    wrong.hold.set()
    # A second event synchronizes this assertion with the sole delivery loop.
    barrier = await receiver.seed(db, keys, failed=True)
    await state(db, barrier, "delivered", 1)
    assert await secret_exists(db, barrier)
    assert (await state(db, wrong, "pending", 0))["claim_id"] == token
    assert await secret_exists(db, wrong)
    await db.execute(
        "UPDATE job_deliveries SET next_attempt_at=clock_timestamp() WHERE delivery_id=$1",
        wrong.delivery,
    )
    await state(db, wrong, "delivered", 1)
    assert wrong.calls == 2

    expired = await receiver.seed(db, keys, hold=True)
    await waiting(expired)
    old = expired.hold
    current = expired.pause()
    async with db.transaction():
        deadline = await db.fetchval(
            """
            UPDATE job_deliveries SET next_attempt_at=clock_timestamp()+interval '500 milliseconds'
            WHERE delivery_id=$1 RETURNING next_attempt_at""",
            expired.delivery,
        )
        old.set()

        await wait_for_blocked_writer(db)
        assert await db.fetchval("SELECT clock_timestamp()<$1", deadline)
        await db.execute("SELECT pg_sleep_until($1)", deadline)
    await waiting(expired, 2)
    await state(db, expired, "pending", 0)
    assert await secret_exists(db, expired)
    current.set()
    await state(db, expired, "delivered", 1)
    print("outbox: wrong claim and lease expiring behind a row lock rejected")


async def check_order(service, keys, receiver):
    db = service[2]
    old = await receiver.seed(db, keys, hold=True)
    await waiting(old)
    new = await receiver.seed(db, keys, job=old.job, hold=True)
    # Another consumer may deliver unrelated jobs while this run is blocked.
    other = await receiver.seed(db, keys)
    await state(db, other, "delivered", 1)
    assert other.calls == old.calls == 1 and not new.calls
    old.hold.set()
    await state(db, old, "delivered", 1)
    await waiting(new)
    assert await secret_exists(db, new)
    assert json.loads(
        await db.fetchval("SELECT result_json FROM jobs WHERE id=$1", new.job)
    ) == {"ok": True}
    new.hold.set()
    await state(db, new, "delivered", 1)
    await inspect_result(db, new, "delivered", 1)
    assert new.calls == 1 and not await secret_exists(db, new)

    superseded = await receiver.seed(db, keys, status=503)
    await exhaust(db, superseded)
    # Commit a competing run while the retry command is waiting for the job.
    async with asyncio.TaskGroup() as pending, db.transaction():
        await db.fetchval("SELECT id FROM jobs WHERE id=$1 FOR UPDATE", superseded.job)
        command = pending.create_task(retry(service, keys, superseded.delivery))
        await wait_for_blocked_writer(db)
        newer = await receiver.seed(db, keys, job=superseded.job, hold=True)
    assert not command.result()
    await state(db, superseded, "exhausted", 4)
    await waiting(newer)
    newer.hold.set()
    await state(db, newer, "delivered", 1)
    assert superseded.calls == 4 and newer.calls == 1
    print(
        "outbox: concurrent consumers preserve run order and reject stale operator retries"
    )


def check_key_setup(name, prefix):
    with TemporaryDirectory() as directory:
        path = Path(directory) / f".{name}-keys.env"
        script = ROOT / f"deploy/install/init-{name}-keys.py"
        command = [sys.executable, script, directory]
        first = subprocess.run(command, capture_output=True, check=True)
        assert path.stat().st_mode & 0o777 == 0o600
        original = path.read_bytes()
        version, encoded = original.decode().splitlines()
        assert version == f"{prefix}_SECRET_ACTIVE_VERSION=v1"
        key = json.loads(encoded.removeprefix(f"{prefix}_SECRET_KEYS="))["v1"]
        assert len(base64.b64decode(key, validate=True)) == 32
        second = subprocess.run(command, capture_output=True, check=True)
        assert original == path.read_bytes()
        for output in (first, second):
            assert key.encode() not in output.stdout + output.stderr


async def main():
    check_key_setup("job", "JOB")
    check_key_setup("console", "CONSOLE")
    receiver = Receiver()
    server = await asyncio.start_server(receiver.handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    async with (
        server,
        fixed_worker() as (worker, worker_port),
        gateways(worker_port) as (roles, keys, _),
    ):
        service = roles["fresh"]
        db = service[2]
        async with consume(service, keys, worker_port, port):
            await check_fencing(db, keys, receiver)
            await check_retries(service, keys, receiver)
            async with consume(service, keys, worker_port, port):
                await check_order(service, keys, receiver)
        assert not receiver.failures and not worker.calls
        assert await db.fetchval("SELECT count(*) FROM job_usage_events") == len(
            receiver.events
        )
        assert not await db.fetchval("SELECT EXISTS(SELECT FROM usage_daily)")


if __name__ == "__main__":
    asyncio.run(main())
