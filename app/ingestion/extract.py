"""Text extraction that keeps page, slide and section information."""

import asyncio
import io
import re
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

import pymupdf
from docx import Document as load_docx
from docx.table import Table as DocxTable
from pptx import Presentation

from app.config import Settings
from app.errors import AppError, CorruptFileError
from app.guardrails import PDF_LOCK

OcrFunction = Callable[[bytes], Awaitable[str]]

MIN_PAGE_CHARS = 20  # below this a page with images is treated as scanned
MAX_OCR_PAGES = 15
OCR_DPI = 150
HEADING = re.compile(r"^#{1,6}\s+(.*)")
# Symbol fonts map bullets to private-use code points that no browser can display.
PRIVATE_USE = re.compile("[-]")


@dataclass
class Segment:
    """A block of text that shares one source location."""

    text: str
    page: int | None = None
    section: str | None = None


@dataclass
class Extraction:
    """Result of reading a file."""

    segments: list[Segment] = field(default_factory=list)
    page_count: int | None = None


def format_table(rows: list[list[str]]) -> str:
    """Render a table as pipe separated rows so columns stay related."""
    lines = []
    for row in rows:
        cells = [" ".join((cell or "").split()) for cell in row]
        if any(cells):
            lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


async def extract_document(
    data: bytes, file_type: str, settings: Settings, ocr: OcrFunction
) -> Extraction:
    """Extract text from a validated file without blocking the event loop."""
    try:
        if file_type == "pdf":
            return await _extract_pdf(data, settings, ocr)
        readers = {"docx": _read_docx, "pptx": _read_pptx, "txt": _read_text, "md": _read_markdown}
        return await asyncio.to_thread(readers[file_type], data)
    except AppError:
        raise
    except Exception as error:
        raise CorruptFileError() from error


async def _extract_pdf(data: bytes, settings: Settings, ocr: OcrFunction) -> Extraction:
    pages, scans = await asyncio.to_thread(_read_pdf, data)
    limit = asyncio.Semaphore(settings.max_concurrency)

    async def recognise(number: int, png: bytes) -> None:
        async with limit:
            pages[number - 1] = await ocr(png)

    await asyncio.gather(*(recognise(number, png) for number, png in scans.items()))
    segments = [Segment(text, page=n) for n, text in enumerate(pages, start=1) if text.strip()]
    return Extraction(segments, page_count=len(pages))


def _read_pdf(data: bytes) -> tuple[list[str], dict[int, bytes]]:
    """Return the text of each page and renderings of pages that need OCR."""
    pages: list[str] = []
    scans: dict[int, bytes] = {}
    with PDF_LOCK, pymupdf.open(stream=data, filetype="pdf") as document:
        for number, page in enumerate(document, start=1):
            text = _page_text(page)
            if len(text.strip()) < MIN_PAGE_CHARS and page.get_images() and len(scans) < MAX_OCR_PAGES:
                scans[number] = page.get_pixmap(dpi=OCR_DPI).tobytes("png")
            pages.append(text)
    return _strip_repeated_lines(pages), scans


def _page_text(page: pymupdf.Page) -> str:
    """Combine text blocks and tables in reading order."""
    tables = page.find_tables().tables
    boxes = [pymupdf.Rect(table.bbox) for table in tables]
    parts = [(box.y0, format_table(table.extract())) for box, table in zip(boxes, tables)]
    for x0, y0, x1, y1, text, _, kind in page.get_text("blocks", sort=True):
        centre = pymupdf.Point((x0 + x1) / 2, (y0 + y1) / 2)
        if kind == 0 and not any(centre in box for box in boxes):
            parts.append((y0, text.strip()))
    ordered = sorted(parts, key=lambda part: part[0])
    return PRIVATE_USE.sub("•", "\n\n".join(text for _, text in ordered if text))


def _strip_repeated_lines(pages: list[str]) -> list[str]:
    """Remove running headers and footers found on most pages."""
    if len(pages) < 3:
        return pages

    def key(line: str) -> str:
        return re.sub(r"\d+", "#", line.strip())

    def edges(text: str) -> set[str]:
        lines = [line for line in text.splitlines() if line.strip()]
        return {key(line) for line in lines[:1] + lines[-1:]}

    counts = Counter(k for text in pages for k in edges(text))
    repeated = {k for k, count in counts.items() if count >= max(3, 0.6 * len(pages))}
    return [
        "\n".join(line for line in text.splitlines() if key(line) not in repeated).strip()
        for text in pages
    ]


class _Sections:
    """Group lines under the most recent heading."""

    def __init__(self) -> None:
        self.segments: list[Segment] = []
        self.title: str | None = None
        self.lines: list[str] = []

    def heading(self, title: str) -> None:
        self.flush()
        self.title = title
        self.lines.append(title)

    def flush(self) -> None:
        text = "\n".join(self.lines).strip()
        if text and text != self.title:  # skip headings that have no body
            self.segments.append(Segment(text, section=self.title))
        self.lines = []


def _read_docx(data: bytes) -> Extraction:
    sections = _Sections()
    for block in load_docx(io.BytesIO(data)).iter_inner_content():
        if isinstance(block, DocxTable):
            sections.lines.append(format_table([[c.text for c in row.cells] for row in block.rows]))
        elif block.text.strip():
            style = block.style.name if block.style else ""
            if style.startswith(("Heading", "Title")):
                sections.heading(block.text.strip())
            else:
                sections.lines.append(block.text.strip())
    sections.flush()
    return Extraction(sections.segments)


def _read_pptx(data: bytes) -> Extraction:
    slides = Presentation(io.BytesIO(data)).slides
    segments = []
    for number, slide in enumerate(slides, start=1):
        parts = []
        for shape in slide.shapes:
            if shape.has_text_frame:
                parts.append(shape.text_frame.text.strip())
            elif shape.has_table:
                parts.append(format_table([[c.text for c in row.cells] for row in shape.table.rows]))
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
            parts.append(slide.notes_slide.notes_text_frame.text.strip())
        title = slide.shapes.title.text.strip() if slide.shapes.title else None
        text = "\n".join(part for part in parts if part)
        if text:
            segments.append(Segment(text, page=number, section=title))
    return Extraction(segments, page_count=len(slides))


def _decode(data: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise CorruptFileError("The text encoding could not be read. Save the file as UTF-8.")


def _read_text(data: bytes) -> Extraction:
    text = _decode(data).strip()
    return Extraction([Segment(text)] if text else [])


def _read_markdown(data: bytes) -> Extraction:
    sections = _Sections()
    in_code = False
    for line in _decode(data).splitlines():
        in_code ^= line.lstrip().startswith("```")
        match = None if in_code else HEADING.match(line)
        if match:
            sections.heading(match.group(1).strip())
        else:
            sections.lines.append(line)
    sections.flush()
    return Extraction(sections.segments)
