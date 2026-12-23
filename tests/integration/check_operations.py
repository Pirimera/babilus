"""Exercise F4.1 over loopback, including failures of the harness's private stores."""

import asyncio
from pathlib import Path

import asyncpg

from tests.contract.client import ContractClient
from tests.parity.environment import gateways

FLAG = "platform:maintenance_mode"
PRIVATE = "private-request-marker"


async def ready(client, *, postgres="ok", redis="ok", maintenance=False):
    response = await client.get("/ready")
    expected = {
        "ready": postgres == redis == "ok" and not maintenance,
        "maintenance_mode": maintenance,
        "device_profile": "dev-local",
        "deploy_target": "dev",
        "dependencies": {"redis": redis, "postgres": postgres},
        "gpu": {"available": False, "count": 0, "mock": False},
    }
    assert response.status_code == 200, response.status_code
    assert response.json() == expected, response.json()


async def scrape(client, keys):
    response = await client.get(
        "/metrics", headers={"Authorization": f"Bearer {keys['admin']}"}
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain; version=0.0.4")
    assert PRIVATE not in response.text
    assert all(token not in response.text for token in keys.values())
    assert 'babilus_process_info{component="gateway"} 1\n' in response.text
    return response.text


async def check_metrics(client, keys):
    for authorization in (None, "Basic wrong", f"Bearer {keys['normal']}"):
        headers = {} if authorization is None else {"Authorization": authorization}
        response = await client.get("/metrics", headers=headers)
        assert response.status_code == 401
        assert response.json()["detail"]["error"] == {
            "code": "UNAUTHORIZED",
            "message": "Invalid admin key",
        }

    response = await client.get(
        f"/health?id={PRIVATE}", headers={"X-Request-ID": PRIVATE}
    )
    assert response.status_code == 200 and response.json() == {"status": "ok"}
    await ready(client)
    # Exercise an authenticated operation with no credentials. The invalid body
    # cannot reach a worker or change any tenant state.
    response = await client.post("/v1/chat/completions", json={})
    assert response.status_code == 401
    text = await scrape(client, keys)
    assert await scrape(client, keys) == text
    assert "getMetrics" not in text
    for op, status in (
        ("getHealth", "2xx"),
        ("getReady", "2xx"),
        ("chatCompletions", "4xx"),
    ):
        labels = f'component="gateway",operation="{op}",status="{status}"'
        sums = {}
        for name in ("duration", "application", "send"):
            prefix = f"babilus_gateway_{name}_ms"
            assert f"# TYPE {prefix} histogram\n" in text
            assert f"{prefix}_count{{{labels}}} 1\n" in text
            start = f"{prefix}_bucket{{{labels},"
            counts = [
                int(line.rsplit(" ", 1)[-1])
                for line in text.splitlines()
                if line.startswith(start)
            ]
            assert sorted(counts) == counts and len(counts) == 16
            assert f'{start}le="+Inf"}} 1\n' in text
            sums[name] = float(
                text.split(f"{prefix}_sum{{{labels}}} ", 1)[1].splitlines()[0]
            )
        assert 0 <= sums["application"] <= sums["duration"]
        assert 0 <= sums["send"] <= sums["duration"]


async def verify_private_stores(role, db, redis):
    # No caller-provided DSNs or machine-wide services may participate.
    record = await db.fetchrow(
        """SELECT current_database() AS db, current_user AS role,
                  current_setting('data_directory') AS path, inet_server_addr() AS host"""
    )
    directory = Path(record["path"]).resolve()
    root = directory.parent.parent
    if not (
        record["db"] == record["role"] == "pilot"
        and record["host"] is None
        and root.parent == Path("/tmp")
        and root.name.startswith("babilus-chat-")
        and directory == root / role / "pg"
        and redis.connection_pool.connection_kwargs.get("path")
        == str(root / role / "redis.sock")
    ):
        raise RuntimeError("Only private pilot stores are allowed")
    return directory.parent


async def check_redis(client, redis):
    for raw, active in (("1", True), ("TRUE", True), ("Yes", True), ("0", False)):
        await redis.set(FLAG, raw)
        await ready(client, maintenance=active)
    # Simulate a broken maintenance read despite a successful PING.
    await redis.delete(FLAG)
    await redis.rpush(FLAG, PRIVATE)
    try:
        await ready(client, redis="down")
    finally:
        await redis.delete(FLAG)
    await ready(client)

    # A stalled dependency must not block liveness or produce a healthy result.
    await redis.client_pause(3500)
    stalled = asyncio.create_task(ready(client, redis="down"))
    try:
        await asyncio.sleep(0.1)
        async with asyncio.timeout(1):
            assert (await client.get("/health")).json() == {"status": "ok"}
        await asyncio.wait_for(stalled, 2.9)
    finally:
        await redis.client_unpause()
        await asyncio.gather(stalled, return_exceptions=True)
    await ready(client)
    # Drop the gateway's existing connection, then wait for re-establishment.
    assert await redis.execute_command(
        "CLIENT", "KILL", "TYPE", "normal", "SKIPME", "yes"
    )
    async with asyncio.timeout(8):
        while not (await client.get("/ready")).json()["ready"]:
            await asyncio.sleep(0.1)
    await ready(client)


async def check_postgres(client, db, socket_directory):
    admin = await asyncpg.connect(
        host=str(socket_directory), user="pilot", database="postgres"
    )
    try:
        await admin.execute("ALTER DATABASE pilot ALLOW_CONNECTIONS false")
        try:
            await admin.execute(
                """SELECT pg_terminate_backend(pid, 1000) FROM pg_stat_activity
                   WHERE datname='pilot' AND pid<>$1 AND backend_type='client backend'""",
                db.get_server_pid(),
            )
            await ready(client, postgres="down")
            assert (await client.get("/health")).json() == {"status": "ok"}
        finally:
            await admin.execute("ALTER DATABASE pilot ALLOW_CONNECTIONS true")
    finally:
        await admin.close()
    await ready(client)


async def check_gateway(role, context, keys):
    _, url, db, redis = context
    socket_directory = await verify_private_stores(role, db, redis)
    async with ContractClient(base_url=url, trust_env=False, timeout=5) as client:
        await check_metrics(client, keys)
        await check_redis(client, redis)
        await check_postgres(client, db, socket_directory)
        await scrape(client, keys)
        assert not await db.fetchval("SELECT EXISTS(SELECT FROM usage_daily)")
    print(f"{role}: liveness, readiness, dependency recovery, admin and metrics passed")


async def run():
    async with gateways(44555) as (roles, keys, _), asyncio.TaskGroup() as group:
        for role, context in roles.items():
            group.create_task(check_gateway(role, context, keys))


if __name__ == "__main__":
    asyncio.run(run())
