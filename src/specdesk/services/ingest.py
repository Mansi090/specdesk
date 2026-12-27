"""PDF bytes to a Document with one row of text per page."""

# pymupdf ships incomplete type hints, so calls into it are not checked in this file.
# mypy: disallow-untyped-calls=False

import asyncio
import hashlib
from collections.abc import Awaitable, Callable

import pymupdf
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from specdesk.models import Document, Page

MIN_TEXT_CHARS = 30  # fewer than this usually means a scan with only a stamp or page number
OCR_DPI = 200
OCR_MAX_PIXELS = 7000  # longest side; a PDF can declare a page big enough to exhaust memory
OCR_TIMEOUT_S = 60

_render_lock = asyncio.Lock()  # pymupdf must not run in two threads at once


class InvalidPdfError(Exception):
    """The file itself is the problem, so retrying cannot help. The message is shown to users."""


async def ingest_pdf(
    session: AsyncSession,
    data: bytes,
    code: str,
    title: str,
    on_page: Callable[[int], Awaitable[None]] | None = None,
) -> Document:
    """Extract every page. Safe to call twice with the same bytes. The caller commits."""
    # pymupdf and hashing block, so they run in a thread. Each call is awaited before the
    # next starts because pymupdf must never be used from two threads at once.
    sha256 = await asyncio.to_thread(lambda: hashlib.sha256(data).hexdigest())
    existing = await session.scalar(select(Document).where(Document.sha256 == sha256))
    if existing:
        existing.pdf = data  # documents loaded before PDFs were stored do not have it yet
        return existing

    pdf = await asyncio.to_thread(_open, data)
    try:
        document = Document(
            code=code, title=title, sha256=sha256, page_count=pdf.page_count, pdf=data
        )
        for number in range(1, pdf.page_count + 1):
            text, used_ocr = await _read_page(pdf, number)
            document.pages.append(Page(number=number, text=text, used_ocr=used_ocr))
            if on_page:
                await on_page(number)
    finally:
        pdf.close()

    # Written in one go at the end, so slow OCR never holds database locks.
    session.add(document)
    await session.flush()
    return document


def _open(data: bytes) -> pymupdf.Document:
    try:
        pdf = pymupdf.open(stream=data, filetype="pdf")
    except pymupdf.FileDataError as error:
        raise InvalidPdfError("This PDF is damaged and could not be opened.") from error
    if pdf.needs_pass:
        raise InvalidPdfError("This PDF is password protected.")
    if pdf.page_count == 0:
        raise InvalidPdfError("This PDF has no pages.")
    return pdf


async def _read_page(pdf: pymupdf.Document, number: int) -> tuple[str, bool]:
    text = await asyncio.to_thread(_page_text, pdf, number)
    if len(text) >= MIN_TEXT_CHARS:
        return text, False
    image = await asyncio.to_thread(_page_image, pdf, number)
    ocr_text = await _ocr(image)
    # A nearly blank page is also short on text; keep the original if OCR found nothing more.
    return (ocr_text, True) if len(ocr_text) > len(text) else (text, False)


def _page_text(pdf: pymupdf.Document, number: int) -> str:
    # pymupdf counts from 0. Postgres text cannot store NUL, which some PDFs contain.
    return str(pdf[number - 1].get_text()).replace("\x00", "").strip()


def _page_image(pdf: pymupdf.Document, number: int) -> bytes:
    page = pdf[number - 1]
    longest_side = max(page.rect.width, page.rect.height)  # in points, 72 per inch
    zoom = min(OCR_DPI / 72, OCR_MAX_PIXELS / longest_side)
    pixmap = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csGRAY)
    return bytes(pixmap.tobytes("png"))


async def _ocr(image: bytes) -> str:
    process = await asyncio.create_subprocess_exec(
        "tesseract", "stdin", "stdout", "-l", "eng", "--dpi", str(OCR_DPI),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )  # fmt: skip
    try:
        async with asyncio.timeout(OCR_TIMEOUT_S):
            stdout, stderr = await process.communicate(image)
    finally:
        # On timeout or cancellation tesseract would otherwise keep running on its own.
        if process.returncode is None:
            process.kill()
            await process.wait()
    if process.returncode != 0:
        raise RuntimeError(f"tesseract failed: {stderr.decode(errors='replace')[:200]}")
    return stdout.decode(errors="replace").replace("\x00", "").strip()


async def page_image(data: bytes, number: int) -> bytes:
    """One page as a PNG, so a reader can check an answer against the original."""
    async with _render_lock:
        pdf = await asyncio.to_thread(_open, data)
        try:
            return await asyncio.to_thread(_page_image, pdf, number)
        finally:
            pdf.close()
