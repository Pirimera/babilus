"""Offline workload checks. Never read a credential or contact a running gateway."""

import json
import subprocess
import sys
import unittest
from collections.abc import Iterator
from pathlib import Path

from tests.performance.workload import (
    BUCKETS,
    DAY,
    WEEK,
    Invalid,
    Record,
    capture,
    report,
)

START = 1_800_000_000
STEP = 300
PRIVATE = "private-marker"
MARKER = 'babilus_process_info{component="gateway"} 1'
EMPTY = MARKER + "\n"


def fixture(decimal: bool = False) -> str:
    """Python counters use decimal notation and Rust counters use integers."""
    labels = 'component="gateway",operation="chatCompletions"'
    lines = [
        MARKER,
        f"# {PRIVATE}",
        f'babilus_other{{tenant_id="{PRIVATE}"}} 1000',
        f'babilus_gateway_duration_ms_count{{component="gateway",operation="{PRIVATE}",status="2xx"}} 1000',
        f'babilus_gateway_duration_ms_count{{{labels},status="2xx"}} 20',
        f'babilus_gateway_duration_ms_count{{{labels},status="4xx"}} 5',
    ]
    for metric, first in (("duration", "500"), ("application", "20")):
        for bound in BUCKETS:
            n = 20 if bound == "+Inf" else 19 if int(bound) >= int(first) else 0
            lines.append(
                f'babilus_gateway_{metric}_ms_bucket{{{labels},status="2xx",le="{bound}"}} {n}'
            )
    for name, fields, count in (
        ("requests", 'mode="sse",result="completed"', 19),
        ("requests", 'mode="sse",result="cancelled"', 2),
        ("requests", 'mode="json",result="error"', 1),
        ("concurrency", 'mode="sse",upper="4"', 21),
        ("concurrency", 'mode="json",upper="1"', 1),
        ("token_lengths", 'mode="sse",part="prompt",upper="more"', 19),
        ("token_lengths", 'mode="sse",part="completion",upper="32"', 19),
    ):
        lines.append(
            f'babilus_chat_{name}_total{{component="gateway",{fields}}} {count}'
            + (".0" if decimal else "")
        )
    return "\n".join(lines) + "\n"


def sample(at: int = START, replica: int = 1) -> Record:
    return capture(fixture(True), "python", replica, 1, at)


def week(*, idle: bool = False) -> Iterator[str]:
    # Count only activity within the closed interval between the two scrapes.
    initial = sample()
    for offset in range(0, WEEK + STEP, STEP):
        for replica in (1, 2):
            factor = replica + (0 if idle else offset // DAY * replica)
            yield json.dumps(
                {
                    **initial,
                    "at": START + offset,
                    "replica": replica,
                    "counts": {k: v * factor for k, v in initial["counts"].items()},
                }
            )


class WorkloadTest(unittest.TestCase):
    def test_both_exporters_exclude_other_operations_and_unknown_metrics(self) -> None:
        reference = sample()
        candidate = capture(fixture(False), "rust", 1, 1, START)
        self.assertEqual(reference["counts"], candidate["counts"])
        self.assertNotIn(PRIVATE, json.dumps(reference))
        self.assertEqual(reference["counts"]["http.2xx"], 20)
        for invalid in (
            fixture() + MARKER,
            fixture().replace(MARKER, ""),
            fixture().replace(
                MARKER, 'babilus_process_info{component="job_consumer"} 1'
            ),
            fixture().replace(
                'result="completed"', f'result="completed",tenant="{PRIVATE}"'
            ),
            fixture().replace('upper="32"', 'upper="31"'),
            fixture().replace('upper="more"} 19', 'upper="more"} 18'),
            fixture().replace('le="1"} 0', 'le="1"} 1'),
            fixture().replace('le="+Inf"} 20', 'le="+Inf"} 19'),
            fixture().replace('le="1000"} 19', 'le="1000"} NaN'),
        ):
            with self.assertRaises(Invalid):
                capture(invalid, "python", 1, 1, START)

    def test_two_replicas_all_seven_days(self) -> None:
        result = report(week(), "python", 2, START, STEP)
        self.assertEqual(result["samples_per_replica"], 2017)
        self.assertEqual(result["daily_admitted"], [66] * 7)
        self.assertEqual(result["admitted"], 22 * 21)
        self.assertEqual(result["http_status"]["4xx"], 5 * 21)
        self.assertEqual(result["modes"]["json"]["outcomes"]["error"], 21)
        sse = result["modes"]["sse"]
        self.assertEqual(sse["outcomes"]["cancelled"], 42)
        self.assertEqual(sse["token_lengths"]["prompt"]["more"], 19 * 21)
        self.assertEqual(sse["concurrency"]["4"], 21 * 21)
        peak = result["replicas"][2]
        self.assertEqual(peak["highest_concurrency_band"], "4")
        self.assertEqual(peak["busiest_interval_admitted"], 44)
        self.assertEqual(peak["busiest_interval_end"], START + DAY)
        self.assertEqual(
            result["http_2xx_p95"]["application"],
            {"samples": 420, "above_ms": 10, "at_most_ms": 20},
        )
        self.assertEqual(result["http_2xx_p95"]["duration"]["at_most_ms"], 500)

    def test_gaps_restarts_and_tampering_fail_closed(self) -> None:
        first, second = sample(), sample(START + STEP)
        for bad, reason in (
            (first, "interval"),
            ({**second, "at": START + 2 * STEP}, "interval"),
            ({**second, "generation": 2}, "restarted"),
            ({**second, "runtime": "rust"}, "runtime"),
            ({**second, "counts": {}}, "disappeared"),
            ({**second, "counts": {**second["counts"], "http.4xx": 4}}, "reset"),
            (
                {**second, "counts": {**second["counts"], PRIVATE: 10}},
                "unexpected counter",
            ),
            (
                {**second, "counts": {**second["counts"], "http.4xx": True}},
                "invalid counter",
            ),
            ({**second, "replica": 2}, "unexpected replica"),
        ):
            with self.assertRaisesRegex(Invalid, reason):
                report(map(json.dumps, [first, bad]), "python", 1, START, STEP)
        with self.assertRaisesRegex(Invalid, "incomplete week"):
            report([json.dumps(first)], "python", 1, START, STEP)
        with self.assertRaisesRegex(Invalid, "missing replica"):
            report([json.dumps(first)], "python", 2, START, STEP)
        with self.assertRaisesRegex(Invalid, "no completed"):
            report(week(idle=True), "python", 2, START, STEP)

    def test_cli_never_echoes_input_on_failure(self) -> None:
        command = [
            sys.executable,
            str(Path(__file__).with_name("workload.py")),
            "--runtime",
            "rust",
        ]
        args = [
            *command,
            "capture",
            "--replica",
            "1",
            "--generation",
            "2",
            "--at",
            str(START),
        ]
        saved = subprocess.run(
            args, input=fixture(), text=True, capture_output=True, check=True
        )
        self.assertNotIn(PRIVATE, saved.stdout + saved.stderr)
        self.assertEqual(json.loads(saved.stdout)["generation"], 2)
        for invocation, raw in (
            (args, fixture().replace('result="completed"', f'result="{PRIVATE}"')),
            (
                [*command, "report", "--replicas", "1", "--start", str(START)],
                '{"' + PRIVATE + '":',
            ),
        ):
            result = subprocess.run(
                invocation, input=raw, text=True, capture_output=True, check=False
            )
            self.assertEqual(result.returncode, 1)
            self.assertEqual(result.stdout, "")
            self.assertNotIn(PRIVATE, result.stderr)


if __name__ == "__main__":
    unittest.main()
