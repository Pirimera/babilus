"""Face worker tests."""

import asyncio
import base64
import threading
from pathlib import Path
from unittest.mock import Mock

import cv2
import httpx
import numpy as np
import pytest
from babilus_shared import image_inference, media
from babilus_shared.app_factory import create_worker_app
from fastapi.testclient import TestClient
from src import detect, main, models
from src.detect import detect_faces


def _photo(height: int, width: int) -> bytes:
    ok, encoded = cv2.imencode(".jpg", np.zeros((height, width, 3), dtype=np.uint8))
    assert ok
    return encoded.tobytes()


def test_models_run_on_blank_images() -> None:
    assert detect_faces(_photo(64, 64)) == []
    # The model returned random faces for these sizes on some runs only.
    for short in (1, 32, 33, 50):
        for long in (32, 640, 3000):
            for _ in range(3):
                assert detect_faces(_photo(short, long)) == []
                assert detect_faces(_photo(long, short)) == []
    face = np.array([8, 8, 40, 40, 20, 24, 40, 24, 30, 34, 22, 42, 38, 42, 1.0])
    vector = models.embed(np.zeros((64, 64, 3), dtype=np.uint8), face.astype("f4"))
    assert vector.shape == (128,)
    assert np.linalg.norm(vector) == pytest.approx(1)


@pytest.mark.parametrize(
    ("photo", "expected"),
    [((1, 3000), (1920, 33)), ((640, 32), (33, 640)), ((33, 640), (640, 33))],
)
def test_thin_images_are_extended_without_moving_faces(
    monkeypatch: pytest.MonkeyPatch,
    photo: tuple[int, int],
    expected: tuple[int, int],
) -> None:
    detector = Mock()
    detector.detect.return_value = 1, np.full((1, 15), 4, dtype=np.float32)
    monkeypatch.setattr(models, "_detector", lambda: detector)
    image = np.full((*photo, 3), 9, dtype=np.uint8)
    face = models.detect(image)[0]
    detector.setInputSize.assert_called_once_with(expected)
    sent = detector.detect.call_args.args[0]
    assert sent.shape[1::-1] == expected
    assert sent[0, 0, 0] == 9
    assert face[0] == pytest.approx(4 * max(1, max(photo) / 1920))


def test_boxes_are_scaled_to_the_photo_and_clipped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sizes = []

    class Detector:
        def setInputSize(self, size: tuple[int, int]) -> None:
            sizes.append(size)

        def detect(self, image: np.ndarray) -> tuple[int, np.ndarray]:
            assert image.shape[1::-1] == sizes[-1]
            rows = np.zeros((3, 15), dtype=np.float32)
            rows[0, :4] = 100, 50, 30, 40
            rows[1, :4] = -10, 900, 30, 200
            rows[2, :4] = 1950, 10, 20, 20
            return 1, rows

    detector = Detector()
    monkeypatch.setattr(models, "_detector", lambda: detector)
    monkeypatch.setattr(detect, "has_entries", lambda: False)
    faces = [face["bounding_box"] for face in detect_faces(_photo(2000, 3840))]
    assert sizes == [(1920, 1000)]
    assert faces == [
        {"x": 200, "y": 100, "width": 60, "height": 80},
        {"x": 0, "y": 1800, "width": 40, "height": 200},
    ]


def test_match_uses_the_detected_landmarks(monkeypatch: pytest.MonkeyPatch) -> None:
    row = np.arange(15, dtype=np.float32) + 1
    seen = []
    monkeypatch.setattr(models, "detect", lambda image: np.stack([row, row]))
    monkeypatch.setattr(detect, "has_entries", lambda: True)

    def embed(image: np.ndarray, face: np.ndarray) -> np.ndarray:
        seen.append(face.tolist())
        if len(seen) == 2:
            raise ValueError("degenerate face embedding")
        return face

    monkeypatch.setattr(models, "embed", embed)
    monkeypatch.setattr(detect, "match_embedding", lambda vector: {"id": "p"})
    faces = detect_faces(_photo(64, 64))
    assert seen == [row.tolist()] * 2
    # One face that cannot be matched must not hide the others.
    assert [face["celebrity"] for face in faces] == [{"id": "p"}, None]


def test_readiness_needs_the_model_files(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(main, "MOCK", False)
    with TestClient(main.app, raise_server_exceptions=False) as http:
        assert http.get("/ready").status_code == 200
        monkeypatch.setattr(models, "_DIR", tmp_path)
        models._detector.cache_clear()
        assert http.get("/ready").status_code == 500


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
