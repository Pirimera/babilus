"""Private Unix-socket stores and catalog snapshot for offline local runs."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import time
from contextlib import ExitStack
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def environment(root: Path) -> dict[str, str]:
    return {"PATH": os.defpath, "HOME": str(root), "LANG": "C.UTF-8", "TZ": "UTC"}


def stores(root: Path, role: str, stack: ExitStack) -> None:
    pg_bin = Path(
        os.environ.get("PG_BIN")
        or subprocess.check_output(["pg_config", "--bindir"], text=True).strip()
    ).resolve()
    # Releases run Valkey. A local Redis serves the same commands.
    chosen = os.environ.get("VALKEY_SERVER")
    server = (
        shutil.which(chosen)
        if chosen
        else shutil.which("valkey-server") or shutil.which("redis-server")
    )
    if not server or not all(
        (pg_bin / name).is_file() for name in ("initdb", "pg_ctl")
    ):
        raise RuntimeError("PostgreSQL server tools and valkey-server are required")
    directory = root / role
    directory.mkdir(mode=0o700)
    env = environment(root)
    if lib := os.getenv("PILOT_LIB"):
        env["LD_LIBRARY_PATH"] = lib

    def pg(tool: str, *args: str | Path) -> None:
        subprocess.run(
            [str(pg_bin / tool), "-D", directory / "pg", *args],
            check=True,
            env=env,
            cwd=directory,
            stdout=subprocess.DEVNULL,
        )

    pg("initdb", "-A", "trust", "-U", "pilot", "--no-locale", "-E", "UTF8")
    pg(
        "pg_ctl",
        "-w",
        "-l",
        directory / "pg.log",
        "-o",
        f"-c listen_addresses='' -c unix_socket_directories={directory} -c timezone=UTC",
        "start",
    )
    stack.callback(pg, "pg_ctl", "-m", "fast", "-w", "stop")
    redis = subprocess.Popen(
        [
            str(Path(server).absolute()),
            "--port",
            "0",
            "--unixsocket",
            directory / "redis.sock",
            "--unixsocketperm",
            "700",
            "--save",
            "",
            "--appendonly",
            "no",
        ],
        cwd=directory,
        env=env,
        stdout=subprocess.DEVNULL,
    )
    stack.callback(stop, redis)
    deadline = time.monotonic() + 5
    while not (directory / "redis.sock").is_socket():
        if redis.poll() is not None or time.monotonic() >= deadline:
            raise RuntimeError("Redis did not start")
        time.sleep(0.01)


def stop(proc: subprocess.Popen[bytes]) -> None:
    if proc.poll() is None:
        proc.send_signal(signal.SIGTERM)
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def snapshot(root: Path) -> None:
    """Copy source and catalog files, excluding tenant seeds, local keys and data."""

    def copy(source: Path, destination: Path) -> None:
        if source.resolve(strict=True) != source:
            raise RuntimeError("Refusing linked files in the isolated checkout")
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)

    for area in ("schema", "migrations"):
        for source in (ROOT / "database" / area).glob("*.sql"):
            copy(source, root / source.relative_to(ROOT))
    for area in ("models", "prompts", "schemas", "voices", "providers", "devices"):
        for source in (ROOT / "config" / area).glob(
            "*.json" if area == "schemas" else "*.yaml"
        ):
            copy(source, root / source.relative_to(ROOT))
