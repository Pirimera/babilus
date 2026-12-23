"""Transform worker tests."""

import asyncio
import base64
import io
from unittest.mock import AsyncMock

import pytest
from babilus_shared import ffmpeg_frames
from babilus_shared.media import primary_url
from PIL import Image
from src import main
from src.thumbnail import _thumbnail_size, render_thumbnail


def test_primary_url_from_dicts() -> None:
    assert (
        primary_url([{"url": "https://example.com/a.jpg"}])
        == "https://example.com/a.jpg"
    )
    assert primary_url([{"role": "x"}, {"url": "https://b/c.png"}]) == "https://b/c.png"
    assert primary_url([]) is None


def test_thumbnail_size_defaults() -> None:
    assert _thumbnail_size({}, {}) == (400, 300)


def test_thumbnail_size_from_options() -> None:
    options = {"transform": {"thumbnail": {"width": 800, "height": 600}}}
    assert _thumbnail_size(options, {}) == (800, 600)


def _png() -> bytes:
    image = io.BytesIO()
    Image.new("RGB", (64, 48), "red").save(image, "PNG")
    return image.getvalue()


def test_render_thumbnail_produces_jpeg() -> None:
    out = asyncio.run(render_thumbnail(_png(), 64, 48))
    with Image.open(io.BytesIO(out)) as image:
        assert image.format == "JPEG" and image.size == (64, 48)
        image.verify()


def test_reuses_supplied_image_and_drops_source_url(monkeypatch) -> None:
    monkeypatch.setattr(main, "MOCK", False)
    fetch = AsyncMock()
    monkeypatch.setattr("src.thumbnail.download_source", fetch)
    result = asyncio.run(
        main.infer(
            {
                "job_id": "known",
                "image_base64": base64.b64encode(_png()).decode(),
                "input_urls": [{"url": "https://example.test/private"}],
            }
        )
    )
    fetch.assert_not_called()
    assert result["status"] == "completed"
    assert "source_url" not in result and "private" not in str(result)
    assert result["storage_hint"] == "thumbnails/known.jpg"


def test_thumbnail_rejects_excessive_dimensions_before_download(monkeypatch) -> None:
    fetch = AsyncMock()
    monkeypatch.setattr(main, "MOCK", False)
    monkeypatch.setattr("src.thumbnail.download_source", fetch)
    options = {"transform": {"thumbnail": {"width": 50000, "height": 50000}}}
    result = asyncio.run(
        main.infer({"options": options, "input_urls": ["https://example.test"]})
    )
    assert result["status"] == "failed"
    fetch.assert_not_called()


def test_ffmpeg_rejects_external_media_references_and_decode_overflow(
    monkeypatch,
) -> None:
    data = b"ffconcat version 1.0\nfile 'file:///nonexistent'\n"
    with pytest.raises(ValueError):
        asyncio.run(render_thumbnail(data, 64, 48))
    monkeypatch.setattr(ffmpeg_frames, "MAX_IMAGE_PIXELS", 100)
    with pytest.raises(ValueError):
        asyncio.run(render_thumbnail(_png(), 8, 8))
