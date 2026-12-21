"""Optional test against an explicitly supplied, isolated local worker. Concurrency is one."""

from __future__ import annotations

import argparse
import asyncio
import json
import platform
import sys
import time

import httpx

from tests.parity.compare import (
    PATH,
    cpu_seconds,
    distribution,
    headers,
    peak_kb,
    response_events,
    totals,
)
from tests.parity.environment import MODEL, ROLES, gateways

PROMPTS = (
    "Bir meyve adı yaz.",
    "Name one fruit.",
    "اذكر اسم فاكهة واحدة.",
)


async def sample(client, key, prompt, max_tokens):
    payload = {
        "messages": [{"role": "user", "content": prompt}],
        "stream": True,
        "max_tokens": max_tokens,
        "temperature": 0,
        "model": MODEL,
    }
    start = time.perf_counter()
    async with client.stream(
        "POST", PATH, json=payload, headers=headers(key)
    ) as response:
        if response.status_code != 200:
            raise RuntimeError(f"Gateway returned HTTP {response.status_code}")
        first, records = await response_events(response)
    end = time.perf_counter()
    if not first or records[-1] != "done" or records[-2].get("model") != MODEL:
        raise RuntimeError("Incomplete stream, no visible output or unexpected model")
    if records[0]["choices"][0]["delta"] != {"role": "assistant"}:
        raise RuntimeError("Missing assistant role")
    return first - start, end - start, records[-2]["usage"]["completion_tokens"]


async def run(args):
    if not (
        32768 <= args.worker_port <= 65535
        and 1 <= args.samples <= 1000
        and 1 <= args.max_tokens <= 512
    ):
        raise ValueError(
            "Check the isolated worker port, number of samples and token limit"
        )
    async with gateways(args.worker_port, timeout_ms=120000) as (roles, keys, cpu):
        report = {
            "representative": False,
            "decision": "blocked",
            "concurrency": 1,
            "gateway_cpu": cpu,
            "architecture": platform.machine(),
            "model": MODEL,
            "max_tokens": args.max_tokens,
            "samples_per_round": args.samples,
            "temperature": 0,
            "warmups_per_gateway": 1,
            "rounds": [],
        }
        clients = {
            name: httpx.AsyncClient(base_url=url, trust_env=False, timeout=130)
            for name, (_, url, _, _) in roles.items()
        }
        try:
            for name in ROLES:
                await sample(
                    clients[name], keys["normal"], "Name one color.", args.max_tokens
                )
                print(f"{name} warmup OK", file=sys.stderr, flush=True)
            for i in range(3):
                for name in ROLES if i % 2 == 0 else ROLES[::-1]:
                    pid, _, db, _ = roles[name]
                    before = (await totals(db))["normal"][0]
                    cpu_start = cpu_seconds(pid)
                    start = time.perf_counter()
                    samples = [
                        await sample(
                            clients[name],
                            keys["normal"],
                            PROMPTS[(i + j) % len(PROMPTS)],
                            args.max_tokens,
                        )
                        for j in range(args.samples)
                    ]
                    elapsed = time.perf_counter() - start
                    cpu_used = cpu_seconds(pid) - cpu_start
                    if (await totals(db))["normal"] != (before + args.samples, 0):
                        raise RuntimeError("Unexpected usage records")
                    report["rounds"].append(
                        {
                            "role": name,
                            "round": i + 1,
                            "streams": args.samples,
                            "errors": 0,
                            "first_visible_ms": distribution([s[0] for s in samples]),
                            "total_ms": distribution([s[1] for s in samples]),
                            "completion_tokens": sum(s[2] for s in samples),
                            "cpu_ms_per_request": round(
                                1000 * cpu_used / args.samples, 3
                            ),
                            "peak_rss_kib": peak_kb(pid),
                            "streams_per_second": round(args.samples / elapsed, 3),
                        }
                    )
                    print(f"{name} round={i + 1} OK", file=sys.stderr, flush=True)
            return report
        finally:
            for client in clients.values():
                await client.aclose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker-port", required=True, type=int)
    parser.add_argument("--samples", type=int, default=3)
    parser.add_argument("--max-tokens", type=int, default=32)
    print(json.dumps(asyncio.run(run(parser.parse_args())), indent=2))
