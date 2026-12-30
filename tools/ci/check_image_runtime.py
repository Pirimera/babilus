"""Run inside a production Python image before installing test dependencies."""

import asyncio
import os
import subprocess
import sys
from importlib import import_module
from importlib.metadata import version
from importlib.util import find_spec
from pathlib import Path


def check_training() -> None:
    from training.config import get_training_targets
    from training.fine_tune import runner

    # Feedback ingestion imports the database driver only when exporting.
    import_module("asyncpg")
    if Path(runner.__file__).resolve() != Path("/app/training/fine_tune/runner.py"):
        raise SystemExit("Unexpected training entry point")
    if Path("/app/training/tests").exists():
        raise SystemExit("Training tests leaked into the runtime image")
    if not os.access("/app/data", os.W_OK):
        raise SystemExit("Training data directory must be writable")
    if not get_training_targets().get("rewrite_tone", {}).get("base"):
        raise SystemExit("Missing training configuration")


def check_worker(role: str) -> None:
    if role == "tts":
        os.environ["TTS_MOCK"] = "false"

    from src import main

    if Path(main.__file__).resolve() != Path("/app/src/main.py"):
        raise SystemExit("Unexpected worker entry point")
    if main.SERVICE != os.environ["SERVICE_NAME"]:
        raise SystemExit("Image service name does not match the worker")
    if main.SERVICE != f"{role}-service" or not callable(main.app):
        raise SystemExit(f"Unexpected app for {role}")

    if role in {"vlm", "face", "ocr", "video", "transform"}:
        from PIL import features

        for feature in ("jpg", "zlib", "webp", "avif", "libtiff", "freetype2"):
            if not features.check(feature):
                raise SystemExit(f"Missing Pillow feature: {feature}")

    if role == "tts":
        ready = next(route for route in main.app.routes if route.path == "/ready")
        status = asyncio.run(ready.endpoint())
        if status != {"ready": True, "mock": False, "engine": "espeak-ng"}:
            raise SystemExit("Speech engine unavailable")
    elif role == "face":
        import numpy as np
        from src import models

        if version("opencv-python-headless") != "4.14.0.94":
            raise SystemExit("Unexpected OpenCV version")
        # Importing the module loads both networks. Run them once.
        blank = np.zeros((160, 160, 3), dtype=np.uint8)
        landmarks = np.array(
            [40, 40, 80, 80, 60, 70, 100, 70, 80, 90, 65, 105, 95, 105, 1],
            dtype=np.float32,
        )
        if len(models.detect(blank)) or models.embed(blank, landmarks).size != 128:
            raise SystemExit("Face models unavailable")
    elif role == "ocr":
        result = subprocess.run(
            ["tesseract", "--list-langs"],
            text=True,
            capture_output=True,
            check=True,
            timeout=10,
        )
        if not {"tur", "eng"}.issubset(result.stdout.splitlines()):
            raise SystemExit("Tesseract requires Turkish and English data")
    elif role in {"transform", "video"}:
        subprocess.run(
            ["ffmpeg", "-version"], capture_output=True, check=True, timeout=10
        )


def check_runtime(role: str) -> None:
    if os.geteuid() == 0:
        raise SystemExit("Image must run as a non-root user")
    if sys.version_info[:2] != (3, 11):
        raise SystemExit("Expected Python 3.11")
    dev_only = {"pytest", "ruff", "pip_audit", "httpx2"}
    if role in {"tts", "image-gen"}:
        dev_only.add("httpx")
    for module in dev_only:
        if find_spec(module) is not None:
            raise SystemExit(f"Unexpected development dependency {module}")
    if role == "training":
        check_training()
    else:
        check_worker(role)
    print(f"{role} runtime OK (Python {sys.version.split()[0]})")


if __name__ == "__main__":
    check_runtime(sys.argv[1])
