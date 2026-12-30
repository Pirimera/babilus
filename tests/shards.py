"""Split the regression suites into independent parts and prove that none is missing.

Each suite starts private stores and uses free local ports, so parts can run on
separate machines. New check_*.py files are found automatically.
"""

import argparse
import os
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATABASE = "tools/database"
# These suites compile and run Rust tests, so their part needs the toolchain.
RUST = ("tests.contract.check_admission", "tests.integration.check_leases")
NUMBERED = 5
PARTS = ("rust", *(str(i + 1) for i in range(NUMBERED)))

# Seconds on a GitHub runner in December 2026. Only the balance depends on them.
DEFAULT_SECONDS = 5
SECONDS = {
    DATABASE: 27,
    "tests.contract.check_contract": 7,
    "tests.e2e.check_app_access": 19,
    "tests.e2e.check_backlog": 7,
    "tests.e2e.check_capability_jobs": 15,
    "tests.e2e.check_consumer": 18,
    "tests.e2e.check_glossary_jobs": 10,
    "tests.e2e.check_job_diagnostics": 9,
    "tests.e2e.check_proofread_jobs": 36,
    "tests.integration.check_cloud_routes": 16,
    "tests.integration.check_console": 16,
    "tests.integration.check_delivery": 13,
    "tests.integration.check_gpu": 47,
    "tests.integration.check_hub": 13,
    "tests.integration.check_operations": 7,
    "tests.integration.check_platform": 35,
    "tests.integration.check_tenants": 3,
    "tests.integration.check_vision_lease": 73,
    "tests.integration.check_vllm_server": 7,
    "tests.parity.check_cloud_jobs": 4,
    "tests.parity.check_cloud": 14,
    "tests.parity.check_cloud_timeout": 9,
    "tests.parity.check_cpu_cloud": 11,
    "tests.parity.check_evaluate": 50,
    "tests.parity.check_evaluation_runs": 54,
    "tests.parity.check_glossary": 9,
    "tests.parity.check_local_text": 44,
    "tests.parity.check_profiles": 11,
    "tests.performance.check_capacity": 15,
}


def suites() -> list[str]:
    """Every suite in the order of a complete local run."""
    found = sorted(ROOT.glob("tests/*/check_*.py"))
    return [
        DATABASE,
        "tests.parity.compare",
        "tests.parity.compare_jobs",
        *(".".join(p.relative_to(ROOT).with_suffix("").parts) for p in found),
    ]


def select(part: str) -> list[str]:
    everything = suites()
    if part == "all":
        return everything
    if part not in PARTS:
        raise ValueError(f"Unknown part {part!r}")
    if part == "rust":
        return [name for name in everything if name in RUST]
    groups: list[list[str]] = [[] for _ in range(NUMBERED)]
    load = [0] * NUMBERED
    rest = [name for name in everything if name not in RUST]
    # Give the longest remaining suite to the part with the least work.
    for name in sorted(rest, key=lambda n: (-SECONDS.get(n, DEFAULT_SECONDS), n)):
        target = load.index(min(load))
        groups[target].append(name)
        load[target] += SECONDS.get(name, DEFAULT_SECONDS)
    return groups[int(part) - 1]


def run(part: str, results: Path) -> None:
    """Record a suite only after it passes. The first failure stops the part."""
    results.mkdir(parents=True, exist_ok=True)
    report = (results / f"contract-{part}").resolve()
    completed = results / f"completed-{part}"
    report.write_text("")
    completed.write_text("")
    env = {**os.environ, "BABILUS_CONTRACT_REPORT": str(report)}
    for name in select(part):
        print(f"Running {name}", flush=True)
        module = ["pytest", "-q", name] if name == DATABASE else [name]
        subprocess.run([sys.executable, "-m", *module], cwd=ROOT, env=env, check=True)
        with completed.open("a") as f:
            print(name, file=f)


def verify(results: Path) -> None:
    """Require every suite exactly once, then check the combined HTTP coverage."""
    passed = Counter(
        name
        for file in results.glob("completed-*")
        for name in file.read_text().splitlines()
    )
    expected = Counter(suites())
    if passed != expected:
        raise SystemExit(
            f"Missing suites: {sorted((expected - passed).elements())}. "
            f"Unexpected suites: {sorted((passed - expected).elements())}."
        )
    combined = (results / "coverage").resolve()
    combined.write_text(
        "".join(p.read_text() for p in sorted(results.glob("contract-*")))
    )
    subprocess.run(
        [sys.executable, "-m", "tests.contract.client"],
        cwd=ROOT,
        env={**os.environ, "BABILUS_CONTRACT_REPORT": str(combined)},
        check=True,
    )
    print(f"All {len(expected)} suites passed exactly once")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    runner = commands.add_parser("run")
    runner.add_argument("part", choices=("all", *PARTS))
    runner.add_argument("results", type=Path)
    commands.add_parser("verify").add_argument("results", type=Path)
    args = parser.parse_args()
    if args.command == "run":
        run(args.part, args.results)
    else:
        verify(args.results)


if __name__ == "__main__":
    main()
