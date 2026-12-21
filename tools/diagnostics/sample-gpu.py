"""Publish one NVIDIA activity sample for a read-only gateway mount."""

from __future__ import annotations

import argparse
import os
import re
import secrets
import subprocess
import sys
from pathlib import Path

NAME = "nvidia-gpu.csv"
QUERY = "name,memory.total,memory.used,memory.free,utilization.gpu"
MODEL = re.compile(rb"(?:NVIDIA|Tesla|Quadro|GeForce|TITAN|NVS) [a-zA-Z0-9 .()+/_-]+")
COUNTER = re.compile(rb"(?:[0-9]{1,15}|N/A|\[N/A\]|Not Supported|\[Not Supported\])")


def collect() -> bytes:
    response = subprocess.run(
        [
            "/usr/bin/nvidia-smi",
            f"--query-gpu={QUERY}",
            "--format=csv,noheader,nounits",
        ],
        check=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=3,
        env={"PATH": os.defpath, "LC_ALL": "C"},
    ).stdout
    if len(response) > 8192 or not response.endswith(b"\n"):
        raise ValueError("Missing or oversized sample")
    rows = response.splitlines()
    if not 1 <= len(rows) <= 32:
        raise ValueError("Invalid sample size")
    for row in rows:
        name, *values = (part.strip() for part in row.split(b","))
        if (
            len(name) > 96
            or not MODEL.fullmatch(name)
            or len(values) != 4
            or not all(COUNTER.fullmatch(value) for value in values)
        ):
            raise ValueError("Invalid counters")
        if values[-1].isdigit() and int(values[-1]) > 100:
            raise ValueError("Invalid utilization")
        if all(v.isdigit() for v in values[:3]):
            total, used, free = map(int, values[:3])
            if total == 0 or used + free > total:
                raise ValueError("Invalid memory counters")
    return response


def publish(directory: Path, data: bytes) -> None:
    """Use an operator-owned directory, never a symlink or a user-selected filename."""
    if not directory.is_absolute() or ".." in directory.parts:
        raise ValueError("Expected an absolute directory")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parent = os.open("/", flags)
    try:
        for part in directory.parts[1:]:
            child = os.open(part, flags, dir_fd=parent)
            os.close(parent)
            parent = child
        info = os.fstat(parent)
        if info.st_uid != os.geteuid() or info.st_mode & 0o022:
            raise ValueError("Unsafe destination directory")
        temporary = f".gpu-{secrets.token_hex(16)}"
        fd = os.open(
            temporary,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o640,
            dir_fd=parent,
        )
        try:
            with os.fdopen(fd, "wb") as sample:
                sample.write(data)
            os.replace(temporary, NAME, src_dir_fd=parent, dst_dir_fd=parent)
        except BaseException:
            os.unlink(temporary, dir_fd=parent)
            raise
    finally:
        os.close(parent)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "directory", type=Path, help=f"Absolute destination directory for {NAME}"
    )
    args = parser.parse_args()
    try:
        publish(args.directory, collect())
    except (OSError, subprocess.SubprocessError, ValueError):
        print("GPU sample unavailable", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
