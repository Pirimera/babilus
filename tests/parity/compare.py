"""Exercise fresh and upgraded Rust instances through real sockets, using synthetic requests only."""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import platform
import sys
import time
from pathlib import Path

import httpx

from tests.fixtures.fixture import HIDDEN, TEXT, fixed_worker
from tests.parity.environment import MODEL, ROLES, gateways

PATH = "/v1/chat/completions"
LANGUAGES = ("Şehirde hava nasıl?", "How is the weather?", "كيف هو الطقس؟")


def request(case, stream=True):
    return {
        "messages": [
            {"role": "system", "content": case},
            {"role": "user", "content": "Hello"},
        ],
        "stream": stream,
    }


def headers(key):
    return {"Authorization": "Bearer " + key}


async def totals(db):
    return {
        r[0]: (r[1], r[2])
        for r in await db.fetch(
            "SELECT tenant_id,sum(request_count)::int,sum(cloud_tokens)::int FROM usage_daily GROUP BY tenant_id"
        )
    }


def normalize(item):
    if "error" in item:
        return item
    assert item.pop("id").startswith("chatcmpl-")
    assert item.pop("created") > 0
    return item


async def response_events(response, slow=False, *, on_first_event=None):
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["x-accel-buffering"] == "no"
    records = []
    first = None
    identity = None
    async for line in response.aiter_lines():
        if slow:
            await asyncio.sleep(0.003)
        if not line:
            continue
        assert HIDDEN not in line and line.startswith("data: ")
        if on_first_event and not records:
            on_first_event(response, stream=line)
        data = line[6:]
        if data == "[DONE]":
            records.append("done")
            continue
        obj = json.loads(data)
        if "error" not in obj:
            if not identity:
                identity = obj["id"]
            assert identity == obj["id"]
            if first is None and obj["choices"][0]["delta"].get("content", "").strip():
                first = time.perf_counter()
        records.append(normalize(obj))
    return first, records


def validate_stream(events, model=MODEL):
    assert events[-1] == "done" and len(events) >= 4
    assert events[0]["choices"][0]["delta"] == {"role": "assistant"}
    assert all(
        e["model"] == model and e["object"] == "chat.completion.chunk"
        for e in events[:-1]
    )
    assert "".join(
        e["choices"][0]["delta"]["content"] for e in events[1:-2]
    ) == "".join(TEXT)
    assert events[-2]["choices"][0]["finish_reason"] == "stop"
    assert events[-2]["choices"][0]["delta"] == {}


async def parity(client, db, redis, worker, keys):
    results = {}
    for case, tenant, status, stream, code in [
        ("sync", "normal", 200, False, None),
        ("stream", "normal", 200, True, None),
        ("slow-reader", "normal", 200, True, None),
        ("estimate", "normal", 200, True, None),
        ("custom", "normal", 200, False, None),
        ("fallback", "fallback", 200, True, None),
        ("sync-fallback", "fallback", 200, False, None),
        ("quota-start", "limited", 200, True, None),
        ("quota", "limited", 429, False, "QUOTA_EXCEEDED"),
        ("invalid", "normal", 422, False, "INVALID_REQUEST"),
        ("wrong-key", "absent", 401, True, "UNAUTHORIZED"),
        ("wrong-tenant", "normal", 403, True, "TENANT_MISMATCH"),
        ("disabled", "disabled", 403, True, "TENANT_DISABLED"),
        ("denied", "denied", 403, False, "FEATURE_DISABLED"),
        ("denied-task", "denied-task", 403, True, "FEATURE_DISABLED"),
        ("maintenance", "normal", 503, True, "MAINTENANCE_MODE"),
        ("blocked", "blocked", 502, True, "INFERENCE_FAILED"),
        ("fail", "normal", 502, True, "INFERENCE_FAILED"),
        ("corrupt", "normal", 200, True, "INFERENCE_FAILED"),
        ("model-change", "normal", 200, True, "INFERENCE_FAILED"),
        ("deadline", "deadline", 502, True, "INFERENCE_FAILED"),
        ("mid-deadline", "deadline", 200, True, "INFERENCE_FAILED"),
    ]:
        body = request(case, stream)
        if case == "invalid":
            body["max_tokens"] = 0
        if case == "custom":
            body.update(model="custom-model", temperature=0.25, max_tokens=12)
        if case == "wrong-tenant":
            body["tenant_id"] = "other"
        if case == "maintenance":
            await redis.set("platform:maintenance_mode", "true")
        async with client.stream(
            "POST", PATH, json=body, headers=headers(keys.get(tenant, "wrong"))
        ) as response:
            assert response.status_code == status, (case, response.status_code)
            if stream and status == 200:
                first, output = await response_events(response, case == "slow-reader")
                assert first
                if code:
                    assert output[-1]["error"]["code"] == code and "done" not in output
                else:
                    validate_stream(output)
            else:
                raw = await response.aread()
                assert HIDDEN.encode() not in raw
                output = json.loads(raw)
                if code:
                    assert output["detail"]["error"]["code"] == code
                else:
                    normalize(output)
                    assert output["choices"][0]["message"]["content"] == "".join(TEXT)
            if case == "maintenance":
                await redis.delete("platform:maintenance_mode")
        calls = [c[:3] for c in worker.calls.pop(case, [])]
        if tenant == "fallback":
            assert [c[0] for c in calls] == ["unavailable", MODEL]
        if status in (401, 403, 422, 429, 503) or case == "blocked":
            assert calls == []
        results[case] = (output, calls)
    # The failures and stalled reads above can open this model's circuit.
    # Exercise actual disconnects on a fresh circuit, independent of that state.
    await redis.delete(
        f"provider_circuit:failures:local:{MODEL}",
        f"provider_circuit:open_until:local:{MODEL}",
    )
    release = {}
    for case in ["disconnect-before", "disconnect"]:
        worker.started.clear()
        worker.released.clear()

        async def idle(case=case):
            async with client.stream(
                "POST", PATH, json=request(case), headers=headers(keys["normal"])
            ) as resp:
                async for _ in resp.aiter_bytes():
                    await asyncio.Event().wait()

        task = asyncio.create_task(idle())
        await asyncio.wait_for(worker.started.wait(), 2)
        await asyncio.sleep(0.04)
        start = time.perf_counter()
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await asyncio.wait_for(worker.released.wait(), 2)
        release[case] = round(1000 * (time.perf_counter() - start), 3)
        worker.calls.pop(case)
    charged = await totals(db)
    assert charged == {"normal": (5, 0), "fallback": (2, 0), "limited": (1, 0)}, charged
    return results, release


def cpu_seconds(pid):
    fields = Path(f"/proc/{pid}/stat").read_text().split()
    return (int(fields[13]) + int(fields[14])) / os.sysconf("SC_CLK_TCK")


def peak_kb(pid):
    return int(
        next(
            line
            for line in Path(f"/proc/{pid}/status").read_text().splitlines()
            if line.startswith("VmHWM:")
        ).split()[1]
    )


def distribution(values):
    values = sorted(values)
    return {
        f"p{q}": round(values[math.ceil(len(values) * q / 100) - 1] * 1000, 3)
        for q in [50, 95, 99]
    }


async def measure(client, key, db, pid, worker, count, concurrency):
    before = (await totals(db))["normal"][0]
    durations = []

    async def run(index):
        for n in range(index, count, concurrency):
            case = f"load-{n}"
            stream = n % 5 != 4
            body = request(case, stream)
            body["messages"][1]["content"] = (LANGUAGES[n % 3] + " ") * (
                1 if n % 2 else 128
            )
            start = time.perf_counter()
            async with client.stream(
                "POST", PATH, json=body, headers=headers(key)
            ) as response:
                assert response.status_code == 200
                if stream:
                    first, records = await response_events(response)
                    assert first is not None
                    validate_stream(records)
                else:
                    data = json.loads(await response.aread())
                    first = None
                    assert data["choices"][0]["message"]["content"] == "".join(TEXT)
                    assert data["model"] == MODEL
            end = time.perf_counter()
            [(model, is_stream, options, (w_start, w_end))] = worker.calls.pop(case)
            assert (model, is_stream, options) == (MODEL, stream, {"max_tokens": 4096})
            durations.append(
                (
                    end - start,
                    first - start if first else None,
                    (w_start - start) + (end - w_end),
                )
            )

    cpu = cpu_seconds(pid)
    start = time.perf_counter()
    await asyncio.gather(*(run(i) for i in range(concurrency)))
    elapsed = time.perf_counter() - start
    cpu = cpu_seconds(pid) - cpu
    assert (await totals(db))["normal"] == (before + count, 0)
    ttft = [s[1] for s in durations if s[1] is not None]
    return {
        "requests": count,
        "streams": len(ttft),
        "errors": 0,
        "requests_per_second": round(count / elapsed, 1),
        "streams_per_second": round(len(ttft) / elapsed, 1),
        "cpu_ms_per_request": round(1000 * cpu / count, 3),
        "peak_rss_kib": peak_kb(pid),
        "first_visible_ms": distribution(ttft),
        "total_ms": distribution([s[0] for s in durations]),
        "outside_worker_ms": distribution([s[2] for s in durations]),
    }


async def run(full):
    async with fixed_worker() as (worker, port), gateways(port) as (roles, keys, cpu):
        report = {
            "synthetic_only": True,
            "gateway_cpu": cpu,
            "architecture": platform.machine(),
            "python": platform.python_version(),
            "decision": "blocked",
            "release_ms": {},
            "rounds": [],
        }
        baseline = None
        clients = {
            name: httpx.AsyncClient(base_url=url, trust_env=False, timeout=8)
            for name, (_, url, _, _) in roles.items()
        }
        try:
            for name, (_, _, db, redis) in roles.items():
                outputs, release = await parity(clients[name], db, redis, worker, keys)
                if baseline is None:
                    baseline = outputs
                else:
                    assert list(outputs) == list(baseline)
                    for case in baseline:
                        assert outputs[case] == baseline[case], f"Parity error: {case}"
                report["release_ms"][name] = release
                report["parity_cases"] = len(outputs) + len(release)
                print(
                    f"{name}: {report['parity_cases']} cases OK",
                    file=sys.stderr,
                    flush=True,
                )
            for name, (pid, _, db, _) in roles.items():
                await measure(clients[name], keys["normal"], db, pid, worker, 40, 4)
            for index, concurrency in enumerate([1, 4, 16]):
                for lap in range(3 if full else 1):
                    order = ROLES if (lap + index) % 2 == 0 else ROLES[::-1]
                    for name in order:
                        pid, _, db, _ = roles[name]
                        stats = await measure(
                            clients[name],
                            keys["normal"],
                            db,
                            pid,
                            worker,
                            1000 if full else 20,
                            concurrency,
                        )
                        report["rounds"].append(
                            {
                                "role": name,
                                "concurrency": concurrency,
                                "round": lap + 1,
                                **stats,
                            }
                        )
                        print(
                            f"{name} c={concurrency} round={lap + 1} OK",
                            file=sys.stderr,
                            flush=True,
                        )
            return report
        finally:
            for client in clients.values():
                await client.aclose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--full", action="store_true")
    print(json.dumps(asyncio.run(run(parser.parse_args().full)), indent=2))
