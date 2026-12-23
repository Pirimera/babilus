"""Run inside the disposable LLM worker. Only numeric observations leave the container."""

from __future__ import annotations

import http.client
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

ENGINE = "ollama:11434"
WORKER = "127.0.0.1:8010"


def get(path: str) -> dict[str, Any]:
    connection = http.client.HTTPConnection(ENGINE, timeout=4)
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        data = response.read(1048577)
        if response.status != 200 or len(data) > 1048576:
            raise ValueError("Invalid engine response")
        document = json.loads(data)
        if not isinstance(document, dict):
            raise TypeError("Expected an engine document")
        return document
    finally:
        connection.close()


def model_info(tag: str, digest: str, quantization: str, *, loaded: bool) -> int:
    models = get("/api/ps" if loaded else "/api/tags")["models"]
    if not isinstance(models, list) or len(models) != 1:
        raise ValueError("Expected one model in the qualification store")
    model = models[0]
    if (
        model["name"] != tag
        or model["digest"] != digest
        or model["details"]["quantization_level"] != quantization
    ):
        raise ValueError("Model identity mismatch")
    if not loaded:
        return 0
    size = model["size_vram"]
    if type(size) is not int or size <= 0 or size != model["size"]:
        raise ValueError("Model not fully resident on GPUs")
    return size


def infer(
    model: str,
    tag: str,
    *,
    disconnect: bool = False,
    start: threading.Barrier | None = None,
) -> tuple[int, int, int]:
    stream = disconnect or start is not None
    payload = json.dumps(
        {
            "model": model,
            "ollama_model": tag,
            "input": "List positive integers in order from 1 to 1000, one per line."
            if stream
            else "Reply with the word READY.",
            "options": {"max_tokens": 1024 if disconnect else 128 if stream else 16},
            "timeout_seconds": 180,
        }
    )
    connection = http.client.HTTPConnection(WORKER, timeout=185)
    try:
        if start:
            start.wait(5)
        connection.request(
            "POST",
            "/infer/stream" if stream else "/infer",
            payload,
            {"Content-Type": "application/json"},
        )
        response = connection.getresponse()
        if response.status != 200:
            raise ValueError("Worker rejected inference")
        if not stream:
            document = json.loads(response.read(65536))
            if not (
                document["status"] == "completed"
                and document["engine"] == "ollama"
                and document["model"] == model
                and not document.get("mock")
                and isinstance(document["output"], str)
                and document["output"].strip()
                and document["usage"]["output_tokens"] > 0
            ):
                raise ValueError("Invalid inference")
            return 0, 0, document["usage"]["output_tokens"]
        first = last = 0
        for _ in range(2048):
            frame = json.loads(response.readline(65536))
            if frame.get("done") is True:
                if (
                    last <= first
                    or not first
                    or frame["model"] != model
                    or frame["finish_reason"] not in ("stop", "length")
                    or frame["usage"]["output_tokens"] < 2
                ):
                    raise ValueError("Invalid completion")
                return first, last, frame["usage"]["output_tokens"]
            if not isinstance(frame.get("content"), str) or not frame["content"]:
                raise ValueError("Invalid delta")
            last = time.monotonic_ns()
            first = first or last
            if disconnect:
                response.close()
                return first, last, 0
        raise ValueError("Missing stream end")
    finally:
        connection.close()


def load(model: str, tag: str) -> dict[str, int]:
    barrier = threading.Barrier(2)
    started = time.monotonic_ns()
    with ThreadPoolExecutor(max_workers=2) as workers:
        left, right = [
            f.result()
            for f in [
                workers.submit(infer, model, tag, start=barrier) for _ in range(2)
            ]
        ]
    overlap = min(left[1], right[1]) - max(left[0], right[0])
    if overlap <= 0:
        raise ValueError("No concurrent token delivery")
    duration = time.monotonic_ns() - started
    infer(model, tag, disconnect=True)
    recovery = time.monotonic_ns()
    infer(model, tag)
    return {
        "parallel_tokens": left[2] + right[2],
        "overlap_ns": overlap,
        "parallel_ms": duration // 1_000_000,
        "after_disconnect_ms": (time.monotonic_ns() - recovery) // 1_000_000,
    }


def probe(
    phase: str, model: str, tag: str, digest: str, quantization: str
) -> dict[str, int]:
    # Engine startup can trail the container's transition to running.
    for attempt in range(30):
        try:
            model_info(tag, digest, quantization, loaded=False)
            break
        except (OSError, http.client.HTTPException):
            if attempt == 29:
                raise
            time.sleep(1)
    if phase == "load":
        metrics = load(model, tag)
    else:
        started = time.monotonic_ns()
        infer(model, tag)
        metrics = {"inference_ms": (time.monotonic_ns() - started) // 1_000_000}
    metrics["vram_bytes"] = model_info(tag, digest, quantization, loaded=True)
    return metrics


if __name__ == "__main__":
    print(json.dumps(probe(*sys.argv[1:])))
