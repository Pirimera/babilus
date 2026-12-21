"""Exercise installed image code with the test files mounted read-only."""

import os
import sys
from importlib import import_module
from pathlib import Path

import pytest


class RequireAllTests:
    """Missing system packages must never turn an image test green via skipif."""

    def __init__(self) -> None:
        self.skipped: list[str] = []

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        if report.skipped:
            self.skipped.append(report.nodeid)

    def pytest_collectreport(self, report: pytest.CollectReport) -> None:
        if report.skipped:
            self.skipped.append(report.nodeid)


def main(role: str) -> None:
    project = "apps/training" if role == "training" else f"workers/{role}"
    os.chdir(Path(__file__).resolve().parents[2] / project)
    if role in {"tts", "image-gen"}:
        # TestClient uses httpx2. These services also declare httpx for test code.
        import_module("httpx")
        import_module("httpx2")

    # -P and importlib mode keep /source off sys.path. Run against /app.
    options = ["-q", "-rs", "-p", "no:cacheprovider", "--import-mode=importlib"]
    if role == "training":
        options.append("tests")
    required = RequireAllTests()
    status = pytest.main(options, plugins=[required])
    if status:
        raise SystemExit(status)
    if required.skipped:
        raise SystemExit(f"Skipped image tests: {required.skipped}")


if __name__ == "__main__":
    main(sys.argv[1])
