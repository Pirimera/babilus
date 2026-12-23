"""Compare effective chat plans and the worker actually reached by JSON and SSE."""

from __future__ import annotations

import asyncio
import json

import yaml

from tests.contract.client import ContractClient, record
from tests.fixtures.fixture import Worker
from tests.integration.check_voice_catalog import CHANNEL, admin, config_root
from tests.parity.check_text import patch_policy
from tests.parity.compare import (
    PATH,
    headers,
    normalize,
    request,
    response_events,
    totals,
    validate_stream,
)
from tests.parity.environment import MODEL, gateways

CATALOG = "/v1/admin/routing/catalog"
PREVIEW = "/v1/admin/routing/effective"
TASK = "chat_completions"
ALTERNATE = "qwen3-32b"
FAST = "turkish-gemma-9b-t1"
OLLAMA_NAMES = {
    MODEL: "qwen3:30b-a3b",
    ALTERNATE: "qwen3:32b",
    FAST: "turkish-gemma-9b",
}
CLOUD = {"tier": "cloud", "provider": "anthropic", "model": "claude-sonnet-4-6"}


def local(model):
    return {"tier": "local", "model": model}


class ChatWorker(Worker):
    def __init__(self):
        super().__init__()
        self.budgets = []
        self.names = dict(OLLAMA_NAMES)

    async def respond(self, reader, writer, first, payload, start):
        # The registry supplies the engine name. The model ID stays unchanged.
        assert payload["ollama_model"] == self.names.get(payload["model"])
        self.budgets.append(payload["timeout_seconds"])
        return await super().respond(reader, writer, first, payload, start)


async def run(role, service, keys, worker):
    _, url, db, redis = service
    root = config_root(redis)
    routing = root / "models/routing.yaml"
    devices = root / "devices/profiles.yaml"
    registry = root / "models/registry.yaml"
    original = {path: path.read_bytes() for path in (routing, devices, registry)}
    observations = []
    charged = 0
    auth = admin(keys)

    async def preview():
        response = await client.get(
            PREVIEW, headers=auth, params={"task": TASK, "tenant_id": "normal"}
        )
        assert response.status_code == 200, (role, "preview", response.status_code)
        return response.json()

    async def update(**patch):
        current = await client.get(CATALOG, headers=auth)
        assert current.status_code == 200
        changed = await client.put(
            CATALOG,
            headers=auth,
            json={"revision": current.json()["revision"], "sync_tasks": {TASK: patch}},
        )
        assert changed.status_code == 200, (role, "catalog", changed.status_code)

    async def reload_fixture(path, doc, model, stream=True):
        # Device profiles and legacy routing without an explicit primary have no editor.
        # Only edit the temporary snapshot and wait for the catalog invalidation listener.
        temp = path.with_suffix(".test")
        temp.write_text(yaml.safe_dump(doc, sort_keys=False))
        temp.replace(path)
        async with asyncio.timeout(4):
            while True:
                await redis.publish(CHANNEL, "routing")
                config = await preview()
                if config["primary"]["model"] == model and config["stream"] == stream:
                    break
                await asyncio.sleep(0.03)

    async def check(
        case,
        model,
        *,
        requested=None,
        timeout_ms=None,
        called=None,
        streams=(False, True),
        status=None,
    ):
        nonlocal charged
        for stream in streams:
            data = request(case, stream)
            if requested is not None:
                data["model"] = requested
            async with client.stream(
                "POST", PATH, headers=headers(keys["normal"]), json=data
            ) as response:
                expected_status = status or (200 if model else 502)
                assert response.status_code == expected_status, (
                    role,
                    case,
                    stream,
                    response.status_code,
                )
                if stream and expected_status == 200:
                    _, out = await response_events(response, on_first_event=record)
                    validate_stream(out, model=model)
                else:
                    out = json.loads(await response.aread())
                    record(response)
                    if expected_status == 200:
                        normalize(out)
                        assert out["model"] == model, (role, case, model, out["model"])
                    else:
                        expected_error = (
                            "FEATURE_DISABLED"
                            if expected_status == 403
                            else "INFERENCE_FAILED"
                        )
                        assert out["detail"]["error"]["code"] == expected_error
            calls = [(c[0], c[1]) for c in worker.calls.pop(case, [])]
            wanted = called if called is not None else ([model] if model else [])
            assert calls == [(m, stream) for m in wanted], (role, case, stream, calls)
            assert len(worker.budgets) == len(calls)
            if timeout_ms is not None:
                for seconds in worker.budgets:
                    assert timeout_ms * 0.45 < seconds * 1000 <= timeout_ms, (
                        role,
                        case,
                        timeout_ms,
                        seconds,
                    )
            worker.budgets.clear()
            charged += int(expected_status == 200)
            observations.append((case, stream, out, calls))

    try:
        async with ContractClient(base_url=url, trust_env=False, timeout=6) as client:
            await patch_policy(db, "normal", models={}, task_overrides={})
            initial = await preview()
            assert initial["primary"]["model"] == MODEL and initial["stream"]
            await check("catalog-default", MODEL, timeout_ms=initial["timeout_ms"])
            await update(primary=local(ALTERNATE), fallback=None, default_max_ms=2800)
            effective = await preview()
            assert (
                effective["primary"]["model"] == ALTERNATE
                and effective["timeout_ms"] == 2800
            )
            await check("catalog-edit", ALTERNATE, timeout_ms=2800)
            await check("requested", FAST, requested=" " + FAST + " ", timeout_ms=2800)
            await check("blank-request", ALTERNATE, requested=" ")
            await patch_policy(
                db,
                "normal",
                models={"llm": MODEL},
                latency_policy={"max_wait_seconds": 1.8},
            )
            await check("tenant-model", MODEL, timeout_ms=1800)
            # A new engine name applies to the next request, without a restart.
            changed = yaml.safe_load(original[registry])
            changed["registry"][MODEL]["ollama_tag"] = "site:7b"
            for doc, name in ((changed, "site:7b"), (None, OLLAMA_NAMES[MODEL])):
                temp = registry.with_suffix(".test")
                temp.write_bytes(
                    yaml.safe_dump(doc).encode() if doc else original[registry]
                )
                temp.replace(registry)
                worker.names[MODEL] = name
                await check("engine-name-" + name, MODEL)
            await check("requested-over-tenant", FAST, requested=FAST, timeout_ms=1800)

            async def override(**spec):
                await patch_policy(db, "normal", task_overrides={TASK: spec})

            await override(
                primary=local(ALTERNATE), fallback=local("qwen3:32b"), max_ms=1100
            )
            await check("override", ALTERNATE, requested=FAST, timeout_ms=1100)
            await check("fail", None, called=[ALTERNATE])
            await override(primary=local("unavailable"), fallback=local(MODEL))
            await check("retry", MODEL, requested=FAST, called=["unavailable", MODEL])
            await override(primary=CLOUD, fallback=None)
            await check("cloud-denied", None, requested=FAST)
            await patch_policy(
                db, "normal", cloud_fallback={"enabled": True, "allow_text": True}
            )
            await check("cloud-no-key", None, requested=FAST)
            await override(primary=CLOUD, fallback=local(MODEL))
            await check("no-key-fallback", MODEL, requested=FAST)
            await override(primary=None, fallback=None)
            await check("explicit-null", None, requested=FAST)
            await override(primary=local(MODEL), fallback=local(FAST), max_ms=300)
            await check("deadline", None, called=[MODEL], timeout_ms=300)
            await patch_policy(db, "normal", features={TASK: False})
            await check("denied-task", None, requested=ALTERNATE, status=403)
            await patch_policy(
                db,
                "normal",
                features={"text": True},
                models={},
                task_overrides={},
                latency_policy={},
            )
            await update(primary=local(MODEL), fallback=None, default_max_ms=3100)
            dev = yaml.safe_load(original[devices])
            profile = dev["profiles"]["dev-local"]
            profile["models"]["llm"] = FAST
            await reload_fixture(devices, dev, FAST)
            await check("device-model", FAST, timeout_ms=3100)
            profile["text_routing"] = {"primary": local(ALTERNATE)}
            await reload_fixture(devices, dev, ALTERNATE)
            await check("device-slot", ALTERNATE, requested=FAST)
            await override(primary=local(MODEL))
            await check("tenant-slot", MODEL, requested=FAST)
            await patch_policy(db, "normal", task_overrides={})
            await reload_fixture(devices, yaml.safe_load(original[devices]), MODEL)
            legacy = yaml.safe_load(routing.read_bytes())
            task = legacy["task_routing"]["sync"][TASK]
            task.pop("primary")
            await redis.set("models:production:llm", FAST)
            await reload_fixture(routing, legacy, FAST)
            await check("promoted", FAST)
            await redis.set("models:production:llm", ALTERNATE)
            await check("promoted-change", ALTERNATE)
            await redis.delete("models:production:llm")
            await check("registry-default", MODEL)
            task["stream"] = False
            await reload_fixture(routing, legacy, MODEL, False)
            await check("stream-disabled-json", MODEL, streams=(False,))
            await check("stream-disabled-sse", None, streams=(True,))
            assert await totals(db) == {"normal": (charged, 0)}
            scrape = await client.get("/metrics", headers=auth)
            assert scrape.status_code == 200
            metrics = {}
            for line in scrape.text.splitlines():
                if line.startswith(
                    (
                        "babilus_chat_requests_total{",
                        "babilus_chat_concurrency_total{",
                        "babilus_chat_token_lengths_total{",
                    )
                ):
                    labels, value = line.rsplit(" ", 1)
                    metrics[labels] = int(float(value))
            assert (
                metrics
                and sum(v for k, v in metrics.items() if 'result="completed"' in k)
                == charged
            )
    finally:
        for target, contents in original.items():
            target.write_bytes(contents)
    return observations, metrics


async def main():
    worker = ChatWorker()
    server = await asyncio.start_server(worker.handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    async with server, gateways(port) as (roles, keys, _):
        (upgraded, expected), (fresh, actual) = [
            await run(role, service, keys, worker) for role, service in roles.items()
        ]
    assert expected == actual, (expected, actual)
    assert not worker.errors
    for a, b in zip(upgraded, fresh, strict=True):
        assert a == b, (a, b)
    print(f"chat routing: {len(fresh)} matching JSON and SSE cases per gateway")


if __name__ == "__main__":
    asyncio.run(main())
