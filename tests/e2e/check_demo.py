"""Run the checkout demo with hostile inherited settings and disposable stores."""

import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.lib.deployment import host_platform

ROOT = Path(__file__).resolve().parents[2]
COMMAND = [sys.executable, "-I", str(ROOT / "tools/dev/demo.py")]


def exercise(directory: Path) -> None:
    marker = "synthetic-private-marker"
    env = os.environ | {
        "DATABASE_URL": "postgresql://invalid.invalid/db",
        "VALKEY_URL": "redis://invalid.invalid",
        "PLATFORM_ADMIN_KEY": "x",
        "JOB_SECRET_KEYS": marker,
        "CALLBACK_SECRET_TTL_SECONDS": marker,
        "BABILUS_CONFIG_DIR": str(directory),
        "DEVICE_PROFILE": "demo",
        "LLM_SERVICE_URL": "https://invalid.invalid",
        "OPENAI_API_KEY": marker,
        "HTTP_PROXY": "http://invalid.invalid",
        "PYTHONPATH": str(directory),
    }
    (directory / ".env").write_text("BABILUS_DEPLOYMENT_PROFILE=demo\n")
    (directory / "sitecustomize.py").write_text(f"raise SystemExit('{marker}')\n")
    run = subprocess.run(
        [*COMMAND, "--json"],
        cwd=directory,
        env=env,
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert marker not in run.stdout + run.stderr
    assert run.returncode == 0 and not run.stderr, run.returncode
    report = json.loads(run.stdout)
    assert report["profile"] == "demo" and report["platform"] == host_platform()
    assert report["simulation"] is True and report["model"] == "fixed-response"
    assert report["summary"].startswith("[DEMO • SABİT YANIT]")
    assert report["denied"] == {"http": 404, "reason": "TASK_DISABLED"}
    assert (
        report["source_refs"] == ["notice@2"] and report["review_status"] == "required"
    )
    assert (
        report["external_actions"] is False
        and report["without_correction"] == "insufficient_evidence"
    )
    assert report["job"] == {
        "type": "content.enrich",
        "initial": "queued",
        "status": "completed",
        "callback_verified": True,
    }
    assert all(
        word not in run.stdout
        for word in ("secret", "api_key", "Authorization", "postgresql://", "127.0.0.1")
    )
    assert {path.name for path in directory.iterdir()} == {".env", "sitecustomize.py"}


def check_connections(directory: Path) -> None:
    # Exercise the audit events without sending a packet. The hook lasts until exit.
    from tools.dev.demo import local_only

    local_only(directory, 12345)
    sys.audit("socket.connect", None, ("127.0.0.1", 12345))
    sys.audit("socket.connect", None, str(directory / "redis.sock"))
    for event, args in (
        ("socket.connect", (None, ("127.0.0.1", 5432))),
        ("socket.connect", (None, ("192.0.2.1", 443))),
        ("socket.connect", (None, "/tmp/redis.sock")),
        ("socket.getaddrinfo", ("provider.invalid", 443)),
    ):
        try:
            sys.audit(event, *args)
        except PermissionError:
            continue
        raise AssertionError("demo permitted a non-fixture connection")


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        exercise(Path(temp))
        check_connections(Path(temp))
    print(
        "Offline demo: denial, source removal, simulated model, queue and signed delivery passed"
    )
