"""Download the pinned vision model into a volume and verify size and SHA-256.

Runs once inside the vLLM image with the volume mounted at /models. Only standard
library modules are used. An interrupted download continues with the next run.
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ORIGIN = "https://huggingface.co"
CHUNK = 8 * 1024 * 1024
ATTEMPTS = 5


def digest(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def verified(path: Path, item: dict[str, object]) -> bool:
    return (
        path.is_file()
        and path.stat().st_size == item["size"]
        and digest(path) == item["sha256"]
    )


def download(url: str, target: Path, size: int) -> None:
    for attempt in range(1, ATTEMPTS + 1):
        done = target.stat().st_size if target.exists() else 0
        if done >= size:
            return
        request = urllib.request.Request(url)
        if done:
            request.add_header("Range", f"bytes={done}-")
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                if done and response.status != 206:
                    target.unlink()
                    done = 0
                with target.open("ab") as output:
                    while done < size and (data := response.read(CHUNK)):
                        output.write(data[: size - done])
                        done += len(data)
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            print(f"Attempt {attempt} stopped: {type(exc).__name__}", flush=True)
        if done < size:
            time.sleep(attempt)
    if not target.exists() or target.stat().st_size != size:
        sys.exit(f"Download incomplete: {target.name}")


def main(manifest: Path, root: Path) -> None:
    lock = json.loads(manifest.read_text(encoding="utf-8"))
    final = root / lock["id"]
    final.mkdir(parents=True, exist_ok=True)
    for item in lock["files"]:
        name = item["name"]
        path = final / name
        if not verified(path, item):
            partial = final / f"{name}.{item['sha256'][:12]}.partial"
            url = f"{ORIGIN}/{lock['repository']}/resolve/{lock['revision']}/{name}"
            download(url, partial, item["size"])
            if not verified(partial, item):
                partial.unlink()
                sys.exit(f"Unexpected content: {name}")
            partial.chmod(0o644)
            partial.replace(path)
        print(f"{name} verified", flush=True)
    # The engine reads every weight file in this directory.
    known = {item["name"] for item in lock["files"]}
    for path in final.iterdir():
        if path.name not in known:
            print(f"Unexpected file: {path.name}")
            sys.exit(1)
    print(f"{lock['id']} is ready")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
