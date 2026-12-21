"""Time a fresh virtual environment and the synthetic demo. No user identity or logs."""

import json
import platform
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def measure():
    report = {"simulation": True, "machine": platform.machine(), "steps": []}
    with tempfile.TemporaryDirectory() as directory:
        venv = Path(directory) / "tools"
        for step, args in [
            (
                "sync",
                [
                    sys.executable,
                    "-I",
                    "tools/dev/sync-python.py",
                    "tools",
                    "--dev",
                    "--environment",
                    str(venv),
                ],
            ),
            ("build", ["cargo", "build", "--locked", "--workspace", "--release"]),
            ("demo", [str(venv / "bin/python"), "-I", "tools/dev/demo.py", "--json"]),
        ]:
            started = time.monotonic()
            try:
                result = subprocess.run(
                    args,
                    check=False,
                    cwd=ROOT,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    timeout=600 if step in ("sync", "build") else 60,
                )
                code = result.returncode
                if not code and step == "demo":
                    demo = json.loads(result.stdout)
                    if (
                        demo.get("simulation") is not True
                        or demo["denied"]["http"] != 404
                        or demo["source_refs"] != ["notice@2"]
                        or demo["job"]["callback_verified"] is not True
                    ):
                        code = "unexpected_result"
            except subprocess.TimeoutExpired:
                code = "timeout"
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                code = "invalid_environment_or_result"
            report["steps"].append(
                {
                    "step": step,
                    "seconds": round(time.monotonic() - started, 3),
                    "exit": code,
                }
            )
            if code:
                break
    return report


if __name__ == "__main__":
    result = measure()
    print(json.dumps(result))
    raise SystemExit(int(bool(result["steps"][-1]["exit"])))
