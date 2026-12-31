"""Tesseract admission and output handling, without external services."""

from __future__ import annotations

import asyncio
import base64
import io
import shutil
from unittest.mock import AsyncMock, patch

import pypdfium2 as pdfium
import pytest
from babilus_shared import async_process
from babilus_shared.media import MediaTooLargeError
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from src import main, ocr_engine
from src.ocr_engine import extract_text


def _image() -> bytes:
    with io.BytesIO() as buffer:
        Image.new("RGB", (10, 10), color="white").save(buffer, format="PNG")
        return buffer.getvalue()


def _pdf(pages: int = 1, width: int = 100, height: int = 100) -> bytes:
    with pdfium.PdfDocument.new() as pdf, io.BytesIO() as buffer:
        for _ in range(pages):
            pdf.new_page(width, height).close()
        pdf.save(buffer)
        return buffer.getvalue()


@pytest.mark.parametrize("text", ["", "  hello world  "])
def test_extract_text_image(text: str) -> None:
    ocr = AsyncMock(return_value=text.encode())
    with patch.object(async_process, "run_process", ocr):
        result = asyncio.run(extract_text(_image()))
    expected = [{"detected_text": text.strip(), "confidence": 0.85}] if text else []
    assert result == expected
    assert ocr.await_args.args == (["tesseract", "stdin", "stdout", "-l", "tur+eng"],)
    assert ocr.await_args.kwargs["input_bytes"].startswith(b"\x89PNG")
    assert ocr.await_args.kwargs["timeout"] == 30.0


def test_large_image_keeps_full_resolution_with_a_larger_deadline() -> None:
    size = (6000, 4000)
    with Image.new("L", size, "white") as image, io.BytesIO() as buf:
        image.save(buf, format="PNG", compress_level=1)
        data = buf.getvalue()

    ocr = AsyncMock(return_value=b"small print")
    with patch.object(async_process, "run_process", ocr):
        result = asyncio.run(extract_text(data))

    ocr.assert_awaited_once()
    args = ocr.await_args.kwargs
    assert args["timeout"] == 60.0
    assert args["max_output_bytes"] == ocr_engine.MAX_TEXT_BYTES
    with Image.open(io.BytesIO(args["input_bytes"])) as staged:
        assert staged.size == size
    assert result[0]["detected_text"] == "small print"


@pytest.mark.parametrize(
    ("pixels", "seconds"),
    [(12_000_000, 30.0), (18_000_000, 45.0), (36_000_000, 90.0), (50_000_000, 90.0)],
)
def test_image_timeout_is_bounded(pixels: int, seconds: float) -> None:
    assert ocr_engine._image_timeout(pixels) == seconds


def test_timeout_is_a_failure_without_retry_or_empty_success(monkeypatch) -> None:
    monkeypatch.setattr(main, "MOCK", False)
    encoded = base64.b64encode(_image()).decode("ascii")
    ocr = AsyncMock(side_effect=TimeoutError)
    with patch.object(async_process, "run_process", ocr):
        response = TestClient(main.app).post("/infer", json={"image_base64": encoded})
    ocr.assert_awaited_once()
    assert response.json()["status"] == "failed"
    assert "text" not in response.json()


@pytest.mark.parametrize(
    "value", [{"image_base64": "eA=="}, {"image_url": "https://example.invalid"}]
)
def test_worker_rejects_unsupported_input(monkeypatch, value) -> None:
    monkeypatch.setattr(main, "MOCK", False)
    with patch.object(async_process, "run_process", AsyncMock()) as ocr:
        result = TestClient(main.app).post("/infer", json=value)
    assert result.json()["status"] == "failed"
    ocr.assert_not_called()


def test_pdf_worker_keeps_page_numbers_and_shares_output_budget(monkeypatch) -> None:
    monkeypatch.setattr(main, "MOCK", False)
    monkeypatch.setattr(ocr_engine, "MAX_PDF_PAGES", 2)
    monkeypatch.setattr(ocr_engine, "MAX_TEXT_BYTES", 20)
    encoded = base64.b64encode(_pdf(3)).decode()
    ocr = AsyncMock(side_effect=[b"\n", b"page text"])
    with patch.object(async_process, "run_process", ocr):
        result = TestClient(main.app).post(
            "/infer", json={"image_base64": encoded, "locale": "en"}
        )
    assert result.json()["text"] == [
        {"detected_text": "page text", "confidence": 0.85, "page": 2},
    ]
    assert [call.kwargs["max_output_bytes"] for call in ocr.await_args_list] == [20, 19]
    assert [call.kwargs["timeout"] for call in ocr.await_args_list] == [30.0, 30.0]
    assert all(call.args[0][-1] == "eng" for call in ocr.await_args_list)


def test_pdf_pixel_budget_applies_before_render(monkeypatch) -> None:
    data = _pdf(width=100, height=100)
    monkeypatch.setattr(ocr_engine, "MAX_IMAGE_PIXELS", 39999)
    with (
        patch.object(pdfium.PdfPage, "render") as render,
        pytest.raises(MediaTooLargeError),
    ):
        asyncio.run(extract_text(data))
    render.assert_not_called()


def test_cancel_stops_pdf_after_active_page() -> None:
    async def run() -> None:
        started = asyncio.Event()

        async def block(*args, **kwargs) -> None:
            started.set()
            await asyncio.Future()

        ocr = AsyncMock(side_effect=block)
        with patch.object(async_process, "run_process", ocr):
            task = asyncio.create_task(extract_text(_pdf(3)))
            await started.wait()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        ocr.assert_awaited_once()

    asyncio.run(asyncio.wait_for(run(), timeout=2))


@pytest.mark.skipif(
    not shutil.which("tesseract"), reason="Requires Tesseract with English data"
)
@pytest.mark.parametrize("format", ["PNG", "PDF"])
def test_real_tesseract_reads_staged_media(monkeypatch, format: str) -> None:
    monkeypatch.setattr(main, "MOCK", False)
    with Image.new("RGB", (520, 120), "white") as image, io.BytesIO() as out:
        ImageDraw.Draw(image).text(
            (24, 24), "BABILUS OCR 42", fill="black", font_size=52
        )
        image.save(out, format=format)
        encoded = base64.b64encode(out.getvalue()).decode("ascii")
    with TestClient(main.app) as worker:
        response = worker.post("/infer", json={"image_base64": encoded, "locale": "en"})
    [hit] = response.json()["text"]
    assert "BABILUS" in hit["detected_text"] and "42" in hit["detected_text"]
    assert hit.get("page") == (1 if format == "PDF" else None)
