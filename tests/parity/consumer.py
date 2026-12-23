"""Start an isolated Rust consumer on one harness database, without administrator credentials."""

import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path

from tests.parity.environment import EXE, apply_remote, environment


def prepare(service, keys, worker_port):
    _, _, _, redis = service
    path = Path(redis.connection_pool.connection_kwargs["path"])
    root = path.parent.parent
    source = path.parent.name
    assert root.parent == Path("/tmp") and root.name.startswith("babilus-chat-")
    assert source in ("upgraded", "fresh") and path == root / source / "redis.sock"
    env = environment(root)
    env.update(
        BABILUS_TEST_DIR=str(root),
        BABILUS_TEST_WORKER_PORT=str(worker_port),
        BABILUS_TEST_SOURCE=source,
        JOB_SECRET_KEYS=json.dumps({"v1": keys["job_key"]}),
    )
    return root, env


async def retry(service, keys, delivery_id):
    root, env = prepare(service, keys, 49152)
    proc = await asyncio.create_subprocess_exec(
        str(EXE.with_name("babilus-consumer")),
        "--retry-delivery",
        str(delivery_id),
        cwd=root,
        env=env,
        stdout=asyncio.subprocess.PIPE,
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), 10)
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    assert proc.returncode == 0 and out.strip() in (b"true", b"false")
    return out.strip() == b"true"


@asynccontextmanager
async def consume(
    service,
    keys,
    worker_port,
    receiver_port,
    *,
    lease=3,
    attempts=3,
    concurrency=1,
    expect_kill=False,
    cloud_port=None,
    device_profile="dev-local",
    remote=None,
    stderr=None,
    settings=None,
):
    assert min(worker_port, receiver_port) >= 32768
    root, env = prepare(service, keys, worker_port)
    env.update(settings or {})
    if remote:
        apply_remote(env, remote)
    env.update(
        BABILUS_TEST_RECEIVER_PORT=str(receiver_port),
        BABILUS_TEST_DEVICE_PROFILE=device_profile,
        BABILUS_TEST_MEDIA="1",
        JOB_LEASE_SECONDS=str(lease),
        JOB_MAX_ATTEMPTS=str(attempts),
        JOB_CONSUMER_CONCURRENCY=str(concurrency),
        JOB_SHUTDOWN_SECONDS="3",
        JOB_RECOVERY_INTERVAL_SECONDS="1",
        JOB_ORPHAN_RECOVERY_MIN_AGE_SECONDS="1",
    )
    if cloud_port is not None:
        assert 32768 <= cloud_port <= 65535
        env["BABILUS_TEST_CLOUD_PORT"] = str(cloud_port)
    async with running(
        root,
        env,
        str(EXE.with_name("babilus-consumer")),
        expect_kill=expect_kill,
        stderr=stderr,
    ) as process:
        yield process


@asynccontextmanager
async def running(root, env, *command, expect_kill=False, stderr=None):
    process = await asyncio.create_subprocess_exec(
        *command,
        cwd=root,
        env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=stderr,
    )
    try:
        assert await asyncio.wait_for(process.stdout.readline(), 8) == b"ready\n"
        yield process
    finally:
        if process.returncode is None:
            process.terminate()
            try:
                await asyncio.wait_for(process.wait(), 6)
            except TimeoutError:
                process.kill()
                await process.wait()
                raise
        assert process.returncode == (-9 if expect_kill else 0), (
            f"Pilot consumer exit {process.returncode}"
        )
