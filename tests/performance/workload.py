"""Sanitize one gateway scrape or summarize a complete week, without network access."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any, TypedDict, cast

DAY = 86_400
WEEK = 7 * DAY
MODES = ("json", "sse")
RESULTS = ("completed", "cancelled", "error")
PARTS = ("prompt", "completion")
CONCURRENCY = ["1", "2", "4", "8", "16", "32", "64", "more"]
TOKENS = [
    "0",
    "32",
    "128",
    "512",
    "1024",
    "2048",
    "4096",
    "8192",
    "16384",
    "32768",
    "more",
]
BUCKETS = [
    "1",
    "5",
    "10",
    "20",
    "50",
    "100",
    "250",
    "500",
    "1000",
    "2500",
    "5000",
    "10000",
    "30000",
    "60000",
    "300000",
    "+Inf",
]
HTTP = ["1xx", "2xx", "3xx", "4xx", "5xx", "cancelled", "error", "incomplete", "other"]
LATENCIES = ("duration", "application")
RUNTIMES = ("python", "rust")


class Record(TypedDict):
    runtime: str
    replica: int
    generation: int
    at: int
    counts: dict[str, int]


def series() -> dict[str, dict[frozenset[str], str]]:
    """Only fixed labels and field names can reach the saved sample."""
    allowed: dict[str, dict[frozenset[str], str]] = {}

    def add(name: str, key: str, **labels: str) -> None:
        labels["component"] = "gateway"
        fields = frozenset(f'{k}="{v}"' for k, v in labels.items())
        allowed.setdefault("babilus_" + name, {})[fields] = key

    add("process_info", "gateway")
    for mode in MODES:
        for result in RESULTS:
            add("chat_requests_total", f"{mode}.{result}", mode=mode, result=result)
        for band in CONCURRENCY:
            add(
                "chat_concurrency_total",
                f"{mode}.concurrency.{band}",
                mode=mode,
                upper=band,
            )
        for part in PARTS:
            for band in TOKENS:
                add(
                    "chat_token_lengths_total",
                    f"{mode}.{part}.{band}",
                    mode=mode,
                    part=part,
                    upper=band,
                )
    for status in HTTP:
        add(
            "gateway_duration_ms_count",
            f"http.{status}",
            operation="chatCompletions",
            status=status,
        )
    for metric in LATENCIES:
        for bound in BUCKETS:
            add(
                f"gateway_{metric}_ms_bucket",
                f"{metric}.{bound}",
                operation="chatCompletions",
                status="2xx",
                le=bound,
            )
    return allowed


SERIES = series()
KEYS = {key for fields in SERIES.values() for key in fields.values()} - {"gateway"}


class Invalid(ValueError):
    """All errors have fixed text. Never echo untrusted input or request labels."""


def check(valid: bool, reason: str) -> None:
    if not valid:
        raise Invalid(reason)


def validate(counts: dict[str, int]) -> None:
    for mode in MODES:
        results = sum(counts.get(f"{mode}.{k}", 0) for k in RESULTS)
        overlaps = sum(counts.get(f"{mode}.concurrency.{k}", 0) for k in CONCURRENCY)
        check(results == overlaps, "inconsistent chat concurrency")
        for part in PARTS:
            samples = sum(counts.get(f"{mode}.{part}.{k}", 0) for k in TOKENS)
            check(
                samples == counts.get(f"{mode}.completed", 0), "incomplete token bands"
            )
    for metric in LATENCIES:
        bins = [counts.get(f"{metric}.{bound}") for bound in BUCKETS]
        if "http.2xx" not in counts:
            check(all(n is None for n in bins), "missing HTTP count")
        else:
            last = 0
            for n in bins:
                if n is None or n < last:
                    raise Invalid("incomplete or inconsistent latency buckets")
                last = n
            check(last == counts["http.2xx"], "inconsistent latency count")


def capture(
    exposition: str, runtime: str, replica: int, generation: int, at: int
) -> Record:
    check(
        runtime in RUNTIMES and all(0 < n < 2**63 for n in (replica, generation, at)),
        "invalid scrape metadata",
    )
    counts: dict[str, int] = {}
    for line in exposition.splitlines():
        name, _, rest = line.partition("{")
        if name not in SERIES:
            continue
        raw, _, number = rest.partition("} ")
        labels = raw.split(",")
        if name.startswith("babilus_gateway_"):
            if 'operation="chatCompletions"' not in labels:
                continue
            if name.endswith("_bucket") and 'status="2xx"' not in labels:
                continue
        key = SERIES[name].get(frozenset(labels))
        if key is None or key in counts or len(labels) != len(set(labels)):
            raise Invalid("unexpected or duplicate metric")
        check(bool(re.fullmatch(r"[0-9]{1,19}(?:\.0+)?", number)), "invalid counter")
        counts[key] = int(number.split(".")[0])
    check(counts.pop("gateway", None) == 1, "missing gateway process marker")
    validate(counts)
    return {
        "runtime": runtime,
        "replica": replica,
        "generation": generation,
        "at": at,
        "counts": counts,
    }


def unique(fields: list[tuple[str, Any]]) -> dict[str, Any]:
    obj = dict(fields)
    check(len(obj) == len(fields), "duplicate field")
    return obj


def read_record(line: str, runtime: str, replicas: int) -> Record:
    sample = json.loads(line, object_pairs_hook=unique)
    fields = {"runtime", "at", "replica", "generation", "counts"}
    check(isinstance(sample, dict) and sample.keys() == fields, "invalid record")
    check(sample["runtime"] == runtime, "unexpected runtime")
    for field_name in ("replica", "generation", "at"):
        value = sample[field_name]
        check(type(value) is int and 0 < value < 2**63, "invalid scrape metadata")
    check(sample["replica"] <= replicas, "unexpected replica")
    counts = sample["counts"]
    check(isinstance(counts, dict) and counts.keys() <= KEYS, "unexpected counter")
    check(
        all(type(v) is int and 0 <= v < 2**64 for v in counts.values()),
        "invalid counter",
    )
    validate(counts)
    return cast(Record, sample)


@dataclass
class Process:
    generation: int
    latest: dict[str, int] = field(default_factory=dict)
    samples: int = 0
    busiest: int = 0
    busiest_end: int | None = None
    peak: int = -1

    def observe(self, sample: Record, expected: int) -> dict[str, int]:
        check(sample["at"] == expected, "missing, duplicate or out-of-order interval")
        check(sample["generation"] == self.generation, "process restarted")
        counts = sample["counts"]
        check(
            all(counts.get(k, -1) >= v for k, v in self.latest.items()),
            "counter reset or series disappeared",
        )
        delta = (
            {key: n - self.latest.get(key, 0) for key, n in counts.items()}
            if self.samples
            else {}
        )
        validate(delta)
        self.latest = counts
        self.samples += 1
        requests = admitted(delta)
        if requests > self.busiest:
            self.busiest = requests
            self.busiest_end = expected
        for i, band in enumerate(CONCURRENCY):
            if any(delta.get(f"{mode}.concurrency.{band}", 0) for mode in MODES):
                self.peak = max(i, self.peak)
        return delta


def admitted(counts: dict[str, int]) -> int:
    return sum(
        counts.get(f"{mode}.{result}", 0) for mode in MODES for result in RESULTS
    )


def p95(counts: Counter[str], metric: str) -> dict[str, int | None]:
    # A coarse histogram cannot certify a 5% latency threshold. Keep its bounds.
    n = counts["http.2xx"]
    lower: int | None = None
    for bound in BUCKETS:
        upper = int(bound) if bound != "+Inf" else None
        if counts[f"{metric}.{bound}"] * 100 >= n * 95:
            return {"samples": n, "above_ms": lower, "at_most_ms": upper}
        lower = upper
    raise Invalid("invalid percentile")


def report(
    lines: Iterable[str], runtime: str, replicas: int, start: int, step: int
) -> dict[str, Any]:
    check(
        runtime in RUNTIMES
        and start > 0
        and replicas > 0
        and 0 < step <= 300
        and DAY % step == 0,
        "invalid schedule",
    )
    processes: dict[int, Process] = {}
    total: Counter[str] = Counter()
    daily = [0] * 7
    for line in lines:
        record = read_record(line, runtime, replicas)
        replica = record["replica"]
        if replica not in processes:
            processes[replica] = Process(record["generation"])
        state = processes[replica]
        at = record["at"]
        check(start <= at <= start + WEEK, "sample outside seven-day window")
        delta = state.observe(record, start + state.samples * step)
        if delta:
            total.update(delta)
            daily[(at - start - 1) // DAY] += admitted(delta)
    check(len(processes) == replicas, "missing replica")
    check(
        all(p.samples == WEEK // step + 1 for p in processes.values()),
        "incomplete week",
    )
    check(
        sum(total[f"{mode}.completed"] for mode in MODES) > 0 and total["http.2xx"] > 0,
        "no completed chat traffic",
    )
    return {
        "runtime": runtime,
        "start": start,
        "end": start + WEEK,
        "step_seconds": step,
        "samples_per_replica": WEEK // step + 1,
        "daily_admitted": daily,
        "admitted": admitted(total),
        "modes": {
            mode: {
                "outcomes": {result: total[f"{mode}.{result}"] for result in RESULTS},
                "concurrency": {
                    band: total[f"{mode}.concurrency.{band}"] for band in CONCURRENCY
                },
                "token_lengths": {
                    part: {band: total[f"{mode}.{part}.{band}"] for band in TOKENS}
                    for part in PARTS
                },
            }
            for mode in MODES
        },
        "http_status": {status: total[f"http.{status}"] for status in HTTP},
        "http_2xx_p95": {metric: p95(total, metric) for metric in LATENCIES},
        "replicas": {
            key: {
                "busiest_interval_end": p.busiest_end,
                "busiest_interval_admitted": p.busiest,
                "highest_concurrency_band": CONCURRENCY[p.peak]
                if p.peak >= 0
                else None,
            }
            for key, p in sorted(processes.items())
        },
    }


def main() -> int:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--runtime", choices=RUNTIMES, required=True)
    commands = cli.add_subparsers(dest="command", required=True)
    take = commands.add_parser(
        "capture",
        help="Convert one successful /metrics response on stdin to one JSON line",
    )
    take.add_argument("--replica", type=int, required=True)
    take.add_argument("--generation", type=int, required=True)
    take.add_argument(
        "--at", type=int, required=True, help="scheduled UTC scrape time (Unix seconds)"
    )
    summarize = commands.add_parser(
        "report", help="Validate a contiguous week of saved JSON lines on stdin"
    )
    summarize.add_argument("--replicas", type=int, required=True)
    summarize.add_argument(
        "--start",
        type=int,
        required=True,
        help="first scheduled UTC scrape time (Unix seconds)",
    )
    summarize.add_argument(
        "--step", type=int, default=60, help="scrape period in seconds (default 60)"
    )
    args = cli.parse_args()
    result: Record | dict[str, Any]
    try:
        if args.command == "capture":
            raw = sys.stdin.buffer.read(8 * 1024 * 1024 + 1)
            check(len(raw) <= 8 * 1024 * 1024, "oversized scrape")
            result = capture(
                raw.decode(), args.runtime, args.replica, args.generation, args.at
            )
        else:
            result = report(
                sys.stdin, args.runtime, args.replicas, args.start, args.step
            )
    except Invalid as exc:
        print(f"Workload unavailable ({exc})", file=sys.stderr)
        return 1
    except (ValueError, OSError, RecursionError):
        print("Workload unavailable (invalid input)", file=sys.stderr)
        return 1
    print(json.dumps(result, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
