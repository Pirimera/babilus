"""Replace all priority lanes from PostgreSQL with writers and consumers stopped."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from collections.abc import Callable
from uuid import uuid4

import asyncpg
from redis.asyncio import Redis
from redis.exceptions import RedisError

from tools.database.keys import SecretUnavailable, read_keys, settings
from tools.database.migrations import MigrationError, _check_key_versions, migrate

PRIORITIES = ("critical", "high", "normal", "low")


class RebuildError(RuntimeError):
    """A safe operator diagnostic."""


async def _stage(
    conn: asyncpg.Connection, redis: Redis, staging: dict[str, str]
) -> dict[str, int]:
    """Build private, expiring lanes in bounded pages before any visible write."""
    counts = dict.fromkeys(staging, 0)
    cursor = await conn.cursor(
        "SELECT id, priority, admission_seq FROM jobs WHERE status='queued' ORDER BY admission_seq"
    )
    while rows := await cursor.fetch(500):
        lanes: dict[str, dict[str, float]] = {}
        for row in rows:
            seq = row["admission_seq"]
            if not 1 <= seq < 2**53:
                raise RebuildError("Invalid admission sequence")
            priority = row["priority"] if row["priority"] in PRIORITIES else "normal"
            lanes.setdefault(f"queue:jobs:v2:{priority}", {})[row["id"]] = float(seq)
        async with redis.pipeline(transaction=True) as pipe:
            for lane, scores in lanes.items():
                counts[lane] += len(scores)
                pipe.zadd(staging[lane], scores, nx=True)
                pipe.expire(staging[lane], 3600)
            await pipe.execute()
    return counts


async def rebuild_queue(conn: asyncpg.Connection, redis: Redis) -> int:
    """Atomically switch the ready lanes only after verifying all staged entries."""
    batch = uuid4().hex
    staging = {
        f"queue:jobs:v2:{p}": f"queue:jobs:v2:{p}:rebuild:{batch}" for p in PRIORITIES
    }
    async with conn.transaction():
        # Reject concurrent writers and repairs rather than publishing an outdated snapshot.
        await conn.execute("LOCK TABLE jobs IN EXCLUSIVE MODE NOWAIT")
        if await conn.fetchval(
            "SELECT EXISTS(SELECT FROM jobs WHERE status='processing')"
        ):
            raise RebuildError("Drain processing jobs before rebuilding the queue")
        async with redis.pipeline(transaction=True) as swap:
            await swap.watch(*staging)
            counts = await _stage(conn, redis, staging)
            await swap.watch(*staging.values())
            for lane, key in staging.items():
                if await redis.zcard(key) != counts[lane]:
                    raise RebuildError("Staged queue did not match PostgreSQL")
            begin: Callable[[], None] = swap.multi
            begin()
            for lane, key in staging.items():
                if counts[lane]:
                    swap.rename(key, lane)
                    swap.persist(lane)
                else:
                    swap.unlink(lane)
            await swap.execute()
            return sum(counts.values())


async def _run() -> int:
    dsn = os.environ.get("DATABASE_URL")
    url = os.environ.get("VALKEY_URL") or os.environ.get("REDIS_URL")
    if not dsn or not url:
        raise RebuildError("Set DATABASE_URL and VALKEY_URL explicitly")
    versions = list(read_keys(settings))
    conn = await asyncpg.connect(dsn)
    try:
        if await migrate(conn):
            raise RebuildError("Apply pending schema migrations first")
        await _check_key_versions(conn, versions)
        async with Redis.from_url(url) as redis:
            return await rebuild_queue(conn, redis)
    finally:
        await conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", required=True)
    parser.parse_args()
    try:
        total = asyncio.run(_run())
    except (RebuildError, MigrationError, SecretUnavailable) as exc:
        print(exc, file=sys.stderr)
        return 1
    except (
        asyncpg.PostgresError,
        asyncpg.InterfaceError,
        RedisError,
        OSError,
        ValueError,
        RuntimeError,
    ) as exc:
        print(f"Queue rebuild failed ({type(exc).__name__})", file=sys.stderr)
        return 1
    print(f"Rebuilt priority lanes with {total} queued jobs")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
