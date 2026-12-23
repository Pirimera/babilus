"""Vision requests of one gateway may share the GPU up to their configured limit."""

from __future__ import annotations

import asyncio

import httpx
import yaml

from tests.integration.check_gpu import HOLDER, KEY, replace
from tests.integration.check_operations import verify_private_stores
from tests.parity.check_vision import VisionWorker
from tests.parity.compare import headers
from tests.parity.environment import gateways


class SlowWorker(VisionWorker):
    def __init__(self):
        super().__init__()
        self.running = self.peak = 0

    async def infer(self, reader, payload):
        self.running += 1
        self.peak = max(self.peak, self.running)
        try:
            await asyncio.sleep(0.4)
            return await super().infer(reader, payload)
        finally:
            self.running -= 1


async def verify(service, worker, keys, port, limit):
    _, url, db, redis = service
    root = (await verify_private_stores("fresh", db, redis)).parent / "config"
    devices = root / "devices/profiles.yaml"
    config = yaml.safe_load(devices.read_bytes())
    profile = config["profiles"]["dev-local"]
    profile["gpu"]["count"] = 1
    profile["gpu_mutex"] = {"mode": "single_heavy"}
    replace(devices, config)
    body = {
        "image_url": f"http://127.0.0.1:{port}/media/image",
        "tasks": ["labels"],
        "tenant_id": "normal",
    }
    async with httpx.AsyncClient(
        base_url=url, headers=headers(keys["normal"]), trust_env=False, timeout=30
    ) as client:
        results = await asyncio.gather(
            *(client.post("/v1/vision/analyze", json=body) for _ in range(6))
        )
    assert [r.json()["status"] for r in results] == ["completed"] * 6
    assert len(worker.calls) == 6 and worker.peak == limit, (worker.peak, limit)
    # The last request gives back both locks.
    async with asyncio.timeout(4):
        while await redis.exists(KEY + "0") or await db.fetchval(HOLDER, 0):
            await asyncio.sleep(0.02)


async def main():
    for limit, settings in ((1, {}), (3, {"VISION_CONCURRENCY": "3"})):
        worker = SlowWorker()
        server = await asyncio.start_server(worker.handle, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        async with (
            server,
            gateways(port, media=True, timeout_ms=30_000, settings=settings) as (
                roles,
                keys,
                _,
            ),
        ):
            await verify(roles["fresh"], worker, keys, port, limit)
        assert not worker.errors
        print(f"Vision lease carried {limit} concurrent request(s)")


if __name__ == "__main__":
    asyncio.run(main())
