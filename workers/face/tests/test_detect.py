"""Face worker tests."""

import asyncio
import base64
import threading
from unittest.mock import Mock

import cv2
import httpx
import numpy as np
import pytest
from brain_shared import image_inference, media
from brain_shared.app_factory import create_worker_app
from fastapi.testclient import TestClient
from src import main
from src.detect import detect_faces


def test_detect_faces_on_blank_image() -> None:
    image = np.zeros((64, 64, 3), dtype=np.uint8)
    ok, encoded = cv2.imencode(".jpg", image)
    assert ok
    assert detect_faces(encoded.tobytes()) == []


def _input() -> str:
    ok, encoded = cv2.imencode(".jpg", np.zeros((64, 64, 3), dtype=np.uint8))
    assert ok
    return base64.b64encode(encoded).decode()


def test_worker_rejects_url_and_oversize_before_decode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(main, "MOCK", False)
    detect = Mock(return_value=[])
    monkeypatch.setattr(main, "detect_faces", detect)
    with TestClient(main.app) as http:
        invalid = http.post("/infer", json={"image_url": "https://example.invalid"})
        assert invalid.json()["status"] == "failed"
        monkeypatch.setattr(media, "MAX_IMAGE_PIXELS", 4095)
        oversized = http.post("/infer", json={"image_base64": _input()})
        assert oversized.json()["status"] == "failed"
    detect.assert_not_called()


def test_cancelled_cpu_work_retains_slot_until_native_function_exits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(main, "MOCK", False)
    release = threading.Event()

    async def run() -> None:
        loop = asyncio.get_running_loop()
        entered = asyncio.Event()
        exited = asyncio.Event()

        def detect(data: bytes) -> list:
            loop.call_soon_threadsafe(entered.set)
            assert release.wait(timeout=3)
            loop.call_soon_threadsafe(exited.set)
            return []

        monkeypatch.setattr(main, "detect_faces", detect)
        app, _ = create_worker_app(service=main.SERVICE, mock_env="FACE_MOCK")
        app.post("/infer")(main.infer)
        monkeypatch.setenv("IMAGE_INFERENCE_CONCURRENCY", "1")
        image_inference.guard(app, main.SERVICE)
        payload = {"image_base64": _input()}
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://worker"
        ) as http:
            task = asyncio.create_task(http.post("/infer", json=payload))
            try:
                await entered.wait()
                task.cancel()
                await asyncio.sleep(0)
                assert (await http.get("/health")).json()["status"] == "ok"
                assert (await http.post("/infer", json=payload)).status_code == 503
                assert not task.done()
            finally:
                release.set()
                with pytest.raises(asyncio.CancelledError):
                    await task
            assert exited.is_set()
            result = await http.post("/infer", json=payload)
            assert result.json()["faces"] == []

    asyncio.run(asyncio.wait_for(run(), timeout=2))
