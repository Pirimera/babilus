"""Bounded Tesseract OCR for validated images and PDF pages."""

from __future__ import annotations

import asyncio
import io
import math
from collections.abc import Iterator
from contextlib import closing

import pypdfium2 as pdfium
from babilus_shared import async_process
from babilus_shared.media import MAX_IMAGE_PIXELS, MediaTooLargeError, run_media_sync
from PIL import Image

DEFAULT_LANG = "tur+eng"
MAX_PDF_PAGES = 10
PDF_RENDER_SCALE = 2.0
MAX_TEXT_BYTES = 1024 * 1024
_PAGE_TIMEOUT = 30.0
# Leave room for decoding and transport in the default 120-second request budget.
_MAX_IMAGE_TIMEOUT = 90.0
_SECONDS_PER_MEGAPIXEL = 2.5
# PDFium must never run concurrently, even with different documents.
_pdf_lock = asyncio.Lock()


def _lang_for_locale(locale: str) -> str:
    return DEFAULT_LANG if locale.startswith("tr") else "eng"


def _png(image: Image.Image) -> bytes:
    # Only pass newly encoded rasters to Tesseract, which also accepts file lists.
    with io.BytesIO() as out:
        if image.mode in ("RGB", "L"):
            image.save(out, format="PNG", compress_level=1)
        else:
            with image.convert("RGB") as converted:
                converted.save(out, format="PNG", compress_level=1)
        return out.getvalue()


def _image_timeout(pixels: int) -> float:
    # Tesseract scans the decoded raster. Shrinking large photos loses small text.
    seconds = pixels / 1_000_000 * _SECONDS_PER_MEGAPIXEL
    return min(_MAX_IMAGE_TIMEOUT, max(_PAGE_TIMEOUT, seconds))


def _image_png(data: bytes) -> tuple[bytes, int]:
    with Image.open(io.BytesIO(data)) as image:
        return _png(image), image.width * image.height


def _pdf_pages(data: bytes) -> Iterator[bytes]:
    with pdfium.PdfDocument(data) as document:
        for index in range(min(len(document), MAX_PDF_PAGES)):
            with closing(document[index]) as page:
                width, height = (
                    math.ceil(n * PDF_RENDER_SCALE) for n in page.get_size()
                )
                if min(width, height) <= 0 or width * height > MAX_IMAGE_PIXELS:
                    raise MediaTooLargeError("PDF page exceeds pixel limit")
                with (
                    closing(page.render(scale=PDF_RENDER_SCALE)) as bitmap,
                    bitmap.to_pil() as image,
                ):
                    rendered = _png(image)
            yield rendered
            del rendered


async def _ocr_page(
    png: bytes, locale: str, remaining: int, *, timeout: float = _PAGE_TIMEOUT
) -> bytes:
    return await async_process.run_process(
        ["tesseract", "stdin", "stdout", "-l", _lang_for_locale(locale)],
        input_bytes=png,
        max_output_bytes=remaining,
        timeout=timeout,
    )


def _hits(output: bytes, *, page: int | None = None) -> list[dict[str, object]]:
    text = output.decode("utf-8").strip()
    if not text:
        return []
    hit: dict[str, object] = {"detected_text": text, "confidence": 0.85}
    if page is not None:
        hit["page"] = page
    return [hit]


async def extract_text(data: bytes, locale: str = "tr") -> list[dict[str, object]]:
    if not data.startswith(b"%PDF-"):
        png, pixels = await run_media_sync(_image_png, data)
        output = await _ocr_page(
            png, locale, MAX_TEXT_BYTES, timeout=_image_timeout(pixels)
        )
        return _hits(output)

    pages = _pdf_pages(data)
    results: list[dict[str, object]] = []
    remaining = MAX_TEXT_BYTES
    try:
        for index in range(MAX_PDF_PAGES):
            async with _pdf_lock:
                png = await run_media_sync(next, pages, None)
            if png is None:
                break
            output = await _ocr_page(png, locale, remaining)
            del png
            remaining -= len(output)
            results.extend(_hits(output, page=index + 1))
    finally:
        async with _pdf_lock:
            await run_media_sync(pages.close)
    return results
