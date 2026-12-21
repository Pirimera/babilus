"""Compare real HTTP admission, vector validation and usage without a model download."""

import asyncio

from tests.contract.client import ContractClient
from tests.fixtures.fixture import Worker, encode
from tests.parity.compare import headers, totals
from tests.parity.environment import gateways


class Embeddings(Worker):
    def __init__(self):
        super().__init__()
        self.prompts = []
        self.reply = b"{}"

    async def respond(self, reader, writer, first, payload, start):
        assert first == b"post /api/embeddings http/1.1"
        assert payload["model"] == "nomic-embed-text"
        self.prompts.append(payload["prompt"])
        writer.write(
            b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
            b"Content-Length: %d\r\n\r\n" % len(self.reply) + self.reply
        )
        await writer.drain()
        return True


async def exercise(client, worker, key, db, redis):
    vector = [0.25, -1] + [0] * 766
    results = []
    worker.prompts.clear()

    async def ask(status, tenant="normal", text="Kitap", **fields):
        res = await client.post(
            "/v1/text/embed",
            headers=headers(key[tenant]),
            json={"input": text, "tenant_id": tenant, **fields},
        )
        assert res.status_code == status, (res.status_code, status)
        assert "never-echo" not in res.text
        results.append(res.json())
        return res

    await ask(403, "denied")
    await ask(400, text=" \t")
    await ask(422, options=[])
    await redis.set("platform:maintenance_mode", "1")
    await ask(503)
    await redis.delete("platform:maintenance_mode")
    assert not worker.prompts

    for patch in [
        {"embedding": []},
        {"embedding": [0] * 768},
        {"embedding": [1e-90] * 768},
        {"embedding": [1e90] * 768},
        {"embedding": [True] * 768},
        {"mock": True},
        {"model": "other"},
        {"status": "bad"},
        {"source": "mock"},
        {"dimensions": 2},
        {"error": "never-echo"},
        {"done": False},
        {"dimensions": None},
    ]:
        worker.reply = encode({"embedding": vector, **patch})
        await ask(503)
    worker.reply = b'{"embedding":[],"embedding":' + encode(vector) + b"}"
    await ask(503)
    assert not await totals(db)
    worker.reply = encode({"embedding": vector})
    long = "şمرحبا" * 4500
    await ask(200, text="  " + long)
    assert worker.prompts[-1] == long[:24000]
    worker.reply = encode(
        {"embedding": vector, "model": "nomic-embed-text", "dimensions": 768}
    )
    await ask(200, "limited")
    before = len(worker.prompts)
    await ask(429, "limited")
    assert len(worker.prompts) == before
    assert await totals(db) == {"limited": (1, 0), "normal": (1, 0)}
    return results, worker.prompts.copy()


async def main():
    worker = Embeddings()
    server = await asyncio.start_server(worker.handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    async with server, gateways(port) as (roles, keys, _):
        outputs = {}
        for role, (_, url, db, redis) in roles.items():
            async with ContractClient(base_url=url, trust_env=False) as client:
                outputs[role] = await exercise(client, worker, keys, db, redis)
                print(role, len(outputs[role][0]), "embedding cases")
        assert worker.errors == 0
        assert outputs["upgraded"] == outputs["fresh"]


if __name__ == "__main__":
    asyncio.run(main())
