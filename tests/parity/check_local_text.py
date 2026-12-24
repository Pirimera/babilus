"""Check local text from the public API to the Ollama and vLLM requests.

Every case runs twice: through the real llm-service and with the direct transport.
The recording comes from llm-service and holds engine requests and public results,
but nothing about the worker. Intended differences are listed with their case.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import socket
import sys
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import TemporaryFile

import httpx

from tests.contract.client import ContractClient, record
from tests.e2e.check_consumer import Pipeline
from tests.e2e.check_job_diagnostics import RECEIVER, SUBMIT, terminal
from tests.fixtures.engines import (
    Reply,
    answer,
    failure,
    listing,
    raw,
    synthetic_engines,
)
from tests.fixtures.fixture import HIDDEN, TEXT
from tests.parity.check_text import patch_policy
from tests.parity.compare import PATH, headers, normalize, response_events, totals
from tests.parity.consumer import consume
from tests.parity.environment import MODEL, ROOT, gateways

RECORDING = ROOT / "tests/fixtures/local_text.json"
FAST = "turkish-gemma-9b-t1"
FAST_NAME = "turkish-gemma-9b"
PINNED = "vllm:example/pinned"
MISSING = "unavailable"
SHOWN = "".join(TEXT)
HIDDEN_PARTS = ("<thi", "nk>", HIDDEN, "</think>\n")
GOOD = answer(*HIDDEN_PARTS, *TEXT)
NESTED = "<thi<think>x</think>nk>rest"
SILENT = Reply(end="hang")
BOTH = ("chat", "stream")
# Interrupted requests must release the engine within this time.
RELEASE_SECONDS = 1
MODES = ("unset", "ollama", "vllm", "auto")
PACKS = {
    "publishing.brief": {
        "status": "insufficient_evidence",
        "items": [],
        "missing": ["Tarih"],
    },
    "publishing.proofread": {"findings": []},
}
ENRICHED = {
    "primary_topic": "Gündem",
    "summary": "Haber",
    "urgency_score": 1,
    "sentiment": "mixed",
}


@dataclass(frozen=True)
class Case:
    name: str
    # Visible text. None: the request fails before any text is shown.
    shown: str | None = SHOWN
    api: str = "chat"
    routes: tuple[str, ...] = (MODEL,)
    ollama: tuple = ()
    vllm: tuple = ()
    models: Reply | None = None
    body: dict | None = None
    max_ms: int = 9000
    # The stream shows text and then reports an error.
    broken: bool = False
    # Whether an interrupted engine request was released. None: not interrupted.
    released: bool | None = None
    leave: bool = False
    # Fields that differ without the worker. Such a case compares only its requests.
    direct: dict | None = None


def protocol(engine):
    """Reply handling. The same answers reach each engine in its own format."""

    def case(name, reply, shown=None, apis=BOTH, **fields):
        for api in apis:
            yield Case(f"{name}/{api}", shown, api, **{engine: (reply,)}, **fields)

    def stream(name, reply, shown=None, **fields):
        return case(name, reply, shown, ("stream",), **fields)

    yield from case("answer", GOOD, SHOWN)
    yield from case("length", answer("cut short", reason="length"), "cut short")
    yield from case("no-usage", answer("one two", usage=None), "one two")
    yield from case(
        "options", GOOD, SHOWN, body={"temperature": 0.25, "max_tokens": 45}
    )
    yield from case("reasoning-only", answer(*HIDDEN_PARTS))
    yield from case("empty", answer(""))
    # A buffered answer passes the filter in the worker and again in the gateway,
    # which can leave an empty success. The direct transport rejects it.
    nested = {"shown": None}
    yield from case("nested-marker", answer(NESTED), "", ("chat",), direct=nested)
    yield from stream("nested-marker", answer(NESTED), "<think>rest")
    yield from case("http-error", failure())
    yield from case("error", answer(end="error"))
    yield from stream(
        "error-after-text", answer("shown", end="error"), "shown", broken=True
    )
    # Only streams compare the model name. A buffered reply is not checked.
    yield from case("wrong-model", answer("other", model="other"), "other", ("chat",))
    yield from stream("wrong-model", answer("other", model="other"))
    if engine == "ollama":
        latest = answer("tagged", model=FAST_NAME + ":latest")
        yield from case("latest-tag", latest, "tagged", routes=(FAST,))
        non_text = b'{"response":["%s"],"done":true}' % HIDDEN.encode()
    else:
        non_text = (
            b'{"choices":[{"delta":{"content":["%s"]},"finish_reason":"stop"}]}'
            % HIDDEN.encode()
        )
        yield from stream("no-finish", raw(b"", b"[DONE]"))
    yield from case("malformed", raw(b"{", b"{"))
    yield from case("invalid-utf8", raw(*[b'{"response":"\xff"}'] * 2))
    yield from stream("non-text", raw(non_text, non_text))
    yield from stream("bad-finish", answer(reason="load"))
    yield from stream("no-end", answer("shown", end="missing"), "shown", broken=True)
    yield from case("cut", answer("shown", end="cut"), apis=("chat",))
    yield from stream("cut", answer("shown", end="cut"), "shown", broken=True)
    yield from case("oversized", answer("x" * (24 << 20)), apis=("chat",))
    yield from stream("oversized-line", answer("x" * (1 << 20)))
    # Many frames may exceed the limit of a single one.
    long = ("y" * 900_000,) * 6
    yield from stream("long", answer(*long), "".join(long))
    yield from case(
        "deadline", answer(end="hang"), apis=("chat",), max_ms=700, released=True
    )
    yield from stream("deadline", answer(end="hang"), max_ms=700, released=True)
    yield from stream(
        "deadline-after-text",
        answer("shown", end="hang"),
        "shown",
        max_ms=700,
        broken=True,
        released=True,
    )
    # The buffered worker route does not notice that its caller has left.
    yield from case(
        "leave",
        answer(end="hang"),
        apis=("chat",),
        leave=True,
        released=False,
        direct={"released": True},
    )
    yield from stream("leave", answer(end="hang"), leave=True, released=True)
    yield from stream(
        "leave-after-text", answer("shown", end="hang"), leave=True, released=True
    )
    # Fallback uses the next route. It never repeats after visible text.
    routes = (MISSING, FAST)
    for name, first in (
        ("missing", failure(404)),
        ("reasoning-only", answer(*HIDDEN_PARTS)),
        ("cut", answer(end="cut")),
    ):
        for api in (*BOTH, "text"):
            yield Case(
                f"fallback-{name}/{api}",
                api=api,
                routes=routes,
                **{engine: (first, GOOD)},
            )
    yield from stream(
        "no-fallback-after-text",
        answer("shown", end="cut"),
        "shown",
        routes=routes,
        broken=True,
    )
    yield from case("text", GOOD, SHOWN, ("text",))
    for name, options in (
        ("json", {"response_format": "json", "temperature": 0.2, "max_tokens": 300}),
        ("json-alias", {"format": " JSON "}),
    ):
        yield from case(name, answer('{"a":"ş"}'), '{"a":"ş"}', ("text",), body=options)
    yield from case("reasoning-only", answer(*HIDDEN_PARTS), apis=("text",))
    enriched = json.dumps(ENRICHED, ensure_ascii=False)
    yield from case("enrich", answer(enriched), enriched, ("job",))
    # Only the review of one document sends its own reply schema to Ollama.
    for name, reply in PACKS.items():
        output = json.dumps(reply)
        yield from case(name, answer(output), output, ("pack",), body={"pack": name})


def selection(mode):
    """Which engine receives a request, and when another one may not replace it."""
    good, down = (GOOD,), (failure(),)
    listed, other = listing("other", MODEL), listing(MODEL + "-other")
    for api in BOTH:

        def case(name, shown=SHOWN, api=api, **fields):
            return Case(f"{name}/{api}", shown, api, **fields)

        yield case("pinned", routes=(PINNED,), vllm=good)
        yield case("pinned-down", None, routes=(PINNED,), vllm=down)
        if mode == "unset":
            yield case("registered", ollama=good)
        elif mode == "ollama":
            yield case("down", None, ollama=down)
            yield case("next-engine", routes=(PINNED, MODEL), vllm=down, ollama=good)
        elif mode == "vllm":
            yield case("down", None, vllm=down)
        else:
            yield case("listed", models=listed, vllm=good)
            yield case("listed-down", None, models=listed, vllm=down)
            yield case("other-listed", models=other, ollama=good)
            yield case("list-error", models=failure(500), ollama=good)
            yield case("list-malformed", models=Reply((b"{}",)), ollama=good)
    if mode == "auto":
        yield Case("list-silent/chat", models=SILENT, ollama=good, released=True)


def cases(mode):
    yield from selection(mode)
    if mode in ("ollama", "vllm"):
        yield from protocol(mode)


@asynccontextmanager
async def llm_service(listener, mode, engines):
    """The shipped worker source on a listener that outlives each restart."""
    env = {
        "PATH": os.defpath,
        "HOME": "/nonexistent",
        "LANG": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "LLM_MOCK": "false",
        "OLLAMA_URL": f"http://127.0.0.1:{engines.port}",
        "VLLM_LLM_URL": f"http://127.0.0.1:{engines.port}/v1",
    }
    if mode != "unset":
        env["LLM_ENGINE"] = mode
    fd = listener.fileno()
    with TemporaryFile() as log:
        proc = await asyncio.create_subprocess_exec(
            *(sys.executable, "-m", "uvicorn", "src.main:app"),
            *("--fd", str(fd), "--no-access-log"),
            cwd=ROOT / "workers/llm",
            env=env,
            pass_fds=(fd,),
            stdout=log,
            stderr=log,
        )

        def output():
            log.seek(0)
            return log.read().decode()

        try:
            url = f"http://127.0.0.1:{listener.getsockname()[1]}/ready"
            async with httpx.AsyncClient(trust_env=False, timeout=15) as client:
                try:
                    ready = (await client.get(url)).json()
                except httpx.HTTPError:
                    raise RuntimeError(
                        "llm-service did not start\n" + output()
                    ) from None
            expected = "ollama" if mode == "unset" else mode
            assert ready == {"ready": True, "mock": False, "engine_mode": expected}
            yield
        finally:
            if proc.returncode is None:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), 5)
                except TimeoutError:
                    proc.kill()
                    await proc.wait()
        # Engine errors can repeat the prompt, so neither may reach the log.
        assert HIDDEN not in output() and "Selam" not in output()


def compact(value):
    """Keep long synthetic text out of the recording."""
    if isinstance(value, dict):
        return {key: compact(item) for key, item in value.items()}
    if isinstance(value, list):
        return [compact(item) for item in value]
    if isinstance(value, str) and len(value) > 1000:
        digest = hashlib.sha256(value.encode()).hexdigest()
        return f"{len(value)} characters, sha256:{digest}"
    return value


async def chat(client, auth, case):
    body = {
        "messages": [
            {"role": "system", "content": " Kısa yanıt ver. "},
            {"role": "user", "content": "Selam"},
        ],
        "stream": case.api == "stream",
        **(case.body or {}),
    }
    async with client.stream("POST", PATH, headers=auth, json=body) as response:
        result = {"status": response.status_code}
        if case.api == "stream" and response.status_code == 200:
            _, events = await response_events(response, on_first_event=record)
            broken = "error" in events[-1]
            chunks = events[:-1]
            result["model"] = chunks[0]["model"]
            assert all(c["model"] == result["model"] for c in chunks)
            text = "".join(c["choices"][0]["delta"].get("content", "") for c in chunks)
            if broken:
                result |= events[-1]
            else:
                last = chunks[-1]
                result["finish_reason"] = last["choices"][0]["finish_reason"]
                result["usage"] = last["usage"]
            return result | {"text": text}, text, broken
        await response.aread()
        record(response)
        assert HIDDEN not in response.text
        data = response.json()
        if response.status_code != 200:
            return result | data, None, False
        return result | normalize(data), data["choices"][0]["message"]["content"], False


async def text(client, auth, case):
    body = {"tenant_id": "normal", "input": "Selam", "options": case.body or {}}
    response = await client.post("/v1/text/generate", headers=auth, json=body)
    assert HIDDEN not in response.text
    data = response.json()
    result = {"status": response.status_code, **data}
    if response.status_code != 200:
        return result, None, False
    for attempt in data["routing"]["attempts"]:
        attempt.pop("latency_ms", None)
    return result, data["output"], False


async def pack(client, auth, case):
    """A pinned pack with its shipped example."""
    name = case.body["pack"]
    path = f"/v1/capabilities/{name}"
    detail = (await client.get(path + "/versions/0.1.0", headers=auth)).json()
    response = await client.post(path + "/run", headers=auth, json=detail["example"])
    assert HIDDEN not in response.text
    data = response.json()
    data.pop("run_id", None)
    return {"status": response.status_code, **data}, case.shown, False


async def job(client, auth, case, receiver):
    """Queued enrichment, from admission to the signed delivery."""
    body = {
        "tenant_id": "normal",
        "job_type": "content.enrich",
        "callback_url": RECEIVER,
        "callback_secret": receiver.secret,
        "input_urls": [],
        "options": {"input": "Selam", "no_cache": True},
    }
    response = await client.post(SUBMIT, headers=auth, json=body)
    assert response.status_code == 202
    view = await terminal(client, auth, response.json()["job_id"])
    assert not receiver.errors
    result = view["result"]["enrichment"]
    for attempt in result["routing"]["attempts"]:
        attempt.pop("latency_ms", None)
    # Schema validation adds the optional lists that the engine left out.
    assert json.loads(result["output"]).items() >= ENRICHED.items()
    return {"status": 200, **result}, case.shown, False


async def leave(call, scenario):
    """Drop the public request while the engine is still working."""
    task = asyncio.create_task(call)
    try:
        await asyncio.wait_for(scenario.waiting.wait(), 5)
        # Let the text sent before the pause reach the client.
        await asyncio.sleep(0.05)
        assert not task.done()
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def run_case(case, client, auth, db, redis, engines, receiver):
    spec = {"max_ms": case.max_ms, "primary": None, "fallback": None}
    for slot, model in zip(("primary", "fallback"), case.routes, strict=False):
        spec[slot] = {"tier": "local", "model": model}
    await patch_policy(
        db,
        "normal",
        task_overrides=dict.fromkeys(
            ("chat_completions", "text_generate", "content_enrich"), spec
        ),
        # The recording must not follow edits to the shipped prompts.
        prompt_overrides={
            key: {"instruction": "Yaz ({locale})."}
            for key in ("text_generate", "content_enrich")
        },
        features={f"capability.{name}@0.1.0": True for name in PACKS},
    )
    if circuits := [key async for key in redis.scan_iter("provider_circuit:*")]:
        await redis.delete(*circuits)
    before = (await totals(db)).get("normal", (0, 0))[0]
    scenario = engines.prepare(ollama=case.ollama, vllm=case.vllm, models=case.models)
    if case.api == "job":
        call = job(client, auth, case, receiver)
    else:
        call = {"text": text, "pack": pack}.get(case.api, chat)(client, auth, case)
    entry = {}
    if case.leave:
        await leave(call, scenario)
    else:
        entry["result"], shown, broken = await call
        assert (shown, broken) == (case.shown, case.broken), "visible text"
        assert entry["result"]["status"] == (502 if case.shown is None else 200)
    # A request that never reached the engine cannot show that it was released.
    assert (case.released is not None) == scenario.waiting.is_set(), "engine wait"
    if case.released is not None:
        try:
            await asyncio.wait_for(scenario.closed.wait(), RELEASE_SECONDS)
        except TimeoutError:
            pass
        entry["released"] = scenario.closed.is_set()
        assert entry["released"] == case.released, "engine release"
        scenario.abort.set()
    assert not scenario.errors, scenario.errors
    # Every scripted reply was requested, and nothing else was.
    assert not any(scenario.replies.values()), "engine not called"
    assert (case.models is None) == (["vllm", "/v1/models"] not in scenario.requests)
    entry["charged"] = (await totals(db)).get("normal", (0, 0))[0] - before
    complete = not case.leave and case.shown is not None and not case.broken
    assert entry["charged"] == int(complete), "usage"
    entry["requests"] = scenario.requests
    return compact(entry)


async def run_mode(mode, service, keys, engines, port, settings, direct):
    _, url, db, redis = service
    auth = headers(keys["normal"])
    receiver = Pipeline()
    receiver.decline_first = False
    results = {}
    async with AsyncExitStack() as stack:
        client = await stack.enter_async_context(
            ContractClient(base_url=url, trust_env=False, timeout=15)
        )
        if any(case.api == "job" for case in cases(mode)):
            server = await asyncio.start_server(receiver.serve, "127.0.0.1", 0)
            await stack.enter_async_context(server)
            target = server.sockets[0].getsockname()[1]
            consumer = consume(service, keys, port, target, settings=settings)
            await stack.enter_async_context(consumer)
        for case in cases(mode):
            name = f"{mode}/{case.name}"
            assert name not in results, name
            if direct and case.direct:
                case = replace(case, **case.direct)
            try:
                results[name] = await run_case(
                    case, client, auth, db, redis, engines, receiver
                )
            except AssertionError as exc:
                raise AssertionError(name, *exc.args) from exc
    return results


async def through_worker():
    results = {}
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(64)
        port = listener.getsockname()[1]
        async with (
            synthetic_engines() as engines,
            # Database upgrades do not affect engine calls and have their own suites.
            gateways(port, include_upgraded=False) as (roles, keys, _),
        ):
            for mode in MODES:
                async with llm_service(listener, mode, engines):
                    results |= await run_mode(
                        mode, roles["fresh"], keys, engines, port, None, False
                    )
    return results


async def directly():
    """No worker process exists. The gateway and consumer read the engine setting."""
    results = {}
    async with synthetic_engines() as engines:
        for mode in MODES:
            settings = {"LOCAL_TEXT_TRANSPORT": "direct"}
            if mode != "unset":
                settings["LLM_ENGINE"] = mode
            async with gateways(
                engines.port, include_upgraded=False, settings=settings
            ) as (roles, keys, _):
                results |= await run_mode(
                    mode, roles["fresh"], keys, engines, engines.port, settings, True
                )
    return results


def compare(expected, actual):
    differences = [
        name
        for name in sorted(expected.keys() | actual.keys())
        if expected.get(name) != actual.get(name)
    ]
    for name in differences[:5]:
        for label, side in (("expected", expected), ("observed", actual)):
            value = json.dumps(side.get(name), ensure_ascii=False, sort_keys=True)
            print(f"{name} {label}: {value}", file=sys.stderr)
    assert not differences, f"{len(differences)} cases differ: {differences}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--record", action="store_true", help="replace the recording, then review it"
    )
    parser.add_argument(
        "--transport", choices=("worker", "direct"), help="run only one of the two"
    )
    args = parser.parse_args()
    if args.record and args.transport == "direct":
        parser.error("the recording comes from the worker")
    if args.transport != "direct":
        results = asyncio.run(through_worker())
        if args.record:
            document = json.dumps(results, ensure_ascii=False, indent=1, sort_keys=True)
            Path(RECORDING).write_text(document + "\n", encoding="utf-8")
        compare(json.loads(RECORDING.read_text(encoding="utf-8")), results)
        print(f"local text: {len(results)} cases match the recording")
    if args.transport == "worker":
        return

    recorded = json.loads(RECORDING.read_text(encoding="utf-8"))
    results = asyncio.run(directly())
    changed = {
        f"{mode}/{case.name}" for mode in MODES for case in cases(mode) if case.direct
    }
    for name in changed:
        # run_case has already checked the intended result of these cases.
        for side in (recorded, results):
            side[name] = {"requests": side[name]["requests"]}
    compare(recorded, results)
    print(
        f"direct local text: {len(results)} cases match, "
        f"{len(changed)} with an intended difference"
    )


if __name__ == "__main__":
    main()
