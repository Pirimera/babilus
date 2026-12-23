"""Run the PostgreSQL lease contract in a disposable local cluster."""

import asyncio
import json
import os
import subprocess
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

import asyncpg

from tests.parity.environment import ROOT, stores


async def check(root):
    async def connect(name):
        return await asyncpg.connect(
            host=str(root / "rust"), user="pilot", database=name
        )

    bootstrap = await connect("postgres")
    try:
        await bootstrap.execute("CREATE DATABASE pilot")
    finally:
        await bootstrap.close()
    db = await connect("pilot")
    try:
        await db.execute((ROOT / "database/schema/init.sql").read_text())
        await asyncio.to_thread(
            subprocess.run,
            [
                "cargo",
                "test",
                "--locked",
                "--offline",
                "-p",
                "babilus-jobs",
                "--test",
                "leases",
                "--",
                "--ignored",
                "--exact",
                "private_lease_contract",
            ],
            cwd=ROOT,
            env={**os.environ, "BABILUS_LEASE_TEST_ROOT": str(root)},
            check=True,
        )
        rows = await db.fetch(
            "SELECT job_id,run_id,delivery_id,body FROM job_deliveries ORDER BY job_id"
        )
        assert [row["job_id"] for row in rows] == ["success", "timeout"]
        for row in rows:
            body = json.loads(row["body"])
            assert (
                row["body"]
                == json.dumps(
                    body,
                    sort_keys=True,
                    ensure_ascii=False,
                    separators=(",", ":"),
                    allow_nan=False,
                ).encode()
            )
            assert body["job_id"] == body["tenant_id"] == row["job_id"]
            assert body["run_id"] == str(row["run_id"])
            assert body["delivery_id"] == str(row["delivery_id"])
            assert body["idempotency_key"] == "idem-" + row["job_id"]
            assert body["processing"] == {"language": "tr"}
            assert "private-input" not in str(body)
            if row["job_id"] == "success":
                assert (
                    body["status"] == "completed"
                    and body["metrics"]["duration_ms"] == 27
                )
                assert body["error"] is None and body["message"] == "örnek"
            else:
                assert (
                    body["status"] == "failed" and body["metrics"]["duration_ms"] == 0
                )
                assert (
                    body["error"]
                    == "stale processing lease expired (max attempts reached)"
                )
    finally:
        await db.close()


if __name__ == "__main__":
    with (
        TemporaryDirectory(dir="/tmp", prefix="babilus-leases-") as temp,
        ExitStack() as stack,
    ):
        path = Path(temp)
        stores(path, "rust", stack)
        asyncio.run(check(path))
    print(
        "Lease fencing, recovery, atomic usage, callback bytes and signing material passed"
    )
