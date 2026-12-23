"""Exercise history and SSE through a private Unix socket. Never open a real Docker socket."""

import asyncio
import json
import struct
from urllib.parse import parse_qs, urlsplit

from tests.contract.client import ContractClient, record
from tests.fixtures.fixture import fixed_worker
from tests.parity.environment import gateways

ROOT = "/v1/admin/logs"
ID = "abcd" * 16
LINES = ["İlk kayıt", "رسالة ثانية"]


class LogSource:
    def __init__(self):
        self.closed = asyncio.Event()
        self.calls = 0
        self.errors = []

    async def __call__(self, reader, writer):
        try:
            raw = await reader.readuntil(b"\r\n\r\n")
            method, target, _ = raw.decode().split("\r\n")[0].split()
            assert method == "GET" and b"authorization:" not in raw.lower()
            self.calls += 1
            url = urlsplit(target)
            query = parse_qs(url.query)
            code = "200 OK"
            follow = False
            if url.path == "/containers/json":
                service = json.loads(query["filters"][0])["label"][0].split("=")[1]
                assert query["all"] == ["true"]
                record = {
                    "Id": ID if service == "gateway" else "d" * 64,
                    "State": "running",
                    "Names": ["/synthetic"],
                }
                data = json.dumps(
                    [record] if service in ("gateway", "valkey") else []
                ).encode()
            else:
                assert url.path in (
                    f"/containers/{ID}/logs",
                    "/containers/" + "d" * 64 + "/logs",
                )
                assert query["tail"] == ["2"]
                assert all(
                    query[k] == ["true"] for k in ("stderr", "stdout", "timestamps")
                )
                if ID not in url.path:
                    code = "500 broken"
                    data = b"private-marker"
                else:
                    follow = query.get("follow") == ["true"]
                    data = b""
                    for index, line in enumerate(LINES, 1):
                        encoded = (line + "\n").encode()
                        data += struct.pack(">BxxxI", index, len(encoded)) + encoded
            size = "" if follow else f"Content-Length: {len(data)}\r\n"
            writer.write(
                f"HTTP/1.1 {code}\r\nConnection: close\r\n{size}\r\n".encode() + data
            )
            await writer.drain()
            if follow:
                assert not await asyncio.wait_for(reader.read(1), 5)
                self.closed.set()
        except (
            ValueError,
            AssertionError,
            IndexError,
            KeyError,
            OSError,
            asyncio.IncompleteReadError,
        ) as exc:
            self.errors.append(type(exc).__name__)
        finally:
            writer.close()
            await writer.wait_closed()


async def run(source):
    async with (
        fixed_worker() as (worker, port),
        gateways(port, log_handler=source) as (roles, keys, _),
    ):
        observed = {}
        for name, (_, url, _, _) in roles.items():
            async with ContractClient(
                base_url=url, trust_env=False, timeout=5
            ) as client:
                headers = {"Authorization": "Bearer " + keys["admin"]}

                async def get(path, status, code=None, *, headers=headers, name=name):
                    response = await client.get(ROOT + path, headers=headers)
                    assert response.status_code == status, (
                        name,
                        path,
                        response.status_code,
                    )
                    assert "private-marker" not in response.text
                    value = response.json()
                    if code:
                        assert value["detail"]["error"]["code"] == code
                    return value

                for path in ("/services", "/gateway", "/gateway/stream"):
                    assert (await client.get(ROOT + path)).status_code == 401
                for suffix in ("", "/stream"):
                    await get("/invalid" + suffix, 404, "SERVICE_NOT_ALLOWED")
                    await get("/gateway" + suffix + "?tail=501", 422, "INVALID_REQUEST")
                if source is not None:
                    assert not source.calls
                services = (await get("/services", 200))["services"]
                assert len(services) == 13
                observed[name] = services
                if source is None:
                    assert all(item["status"] == "unavailable" for item in services)
                    for suffix in ("", "/stream"):
                        await get("/gateway" + suffix, 503, "DOCKER_LOGS_UNAVAILABLE")
                    continue
                for suffix in ("", "/stream"):
                    await get("/postgres" + suffix, 404, "CONTAINER_NOT_FOUND")
                    await get("/valkey" + suffix + "?tail=2", 502, "DOCKER_API_ERROR")
                assert await get("/GATEWAY?tail=2", 200) == {
                    "service": "gateway",
                    "container_id": ID[:12],
                    "tail": 2,
                    "lines": LINES,
                }
                source.closed.clear()
                async with client.stream(
                    "GET", ROOT + "/gateway/stream?tail=2", headers=headers
                ) as res:
                    assert res.status_code == 200
                    assert res.headers["x-accel-buffering"] == "no"
                    assert "no-cache" in res.headers["cache-control"]
                    lines = []
                    async for line in res.aiter_lines():
                        if line.startswith("data: "):
                            lines.append(json.loads(line[6:])["line"])
                            if len(lines) == 2:
                                break
                    assert lines == LINES
                    record(res, stream=line)
                await asyncio.wait_for(source.closed.wait(), 3)
                assert not source.errors and source.calls == 23, (
                    source.errors,
                    source.calls,
                )
                source.calls = 0
        assert not worker.calls
        assert observed["fresh"] == observed["upgraded"]


async def main():
    await run(None)
    await run(LogSource())
    print(
        "3 log endpoints: private socket, disabled, upstream errors, SSE and disconnect OK"
    )


if __name__ == "__main__":
    asyncio.run(main())
