"""Turn uploaded files into text with page offsets.

The built-in backend uses pypdf (per page), python-docx (headings and tables kept
as Markdown), openpyxl / csv for spreadsheets (rows as Markdown tables) and
Tesseract OCR for images and for PDF pages without a text layer (scanned pages,
rendered with pypdfium2). ``PARSER_BACKEND=docling`` switches
PDF and DOCX parsing to Docling's layout model, which preserves tables and
reading order better on complex layouts at a much higher cost (see the feature 3
PR for measurements).
"""

from __future__ import annotations

import io
import logging
import os
import re
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from app import telemetry
from app.config import get_settings


# Tesseract's OpenMP threads slow it down badly when the CPU is shared (measured: one scanned page took
# over 2 minutes with them and about 1 s without on a loaded 4-core host). Parallelism comes from
# PARSE_WORKERS instead. The limit is set only in the environment of the tesseract subprocess: set on
# this process, it would also cap llama.cpp's OpenMP threads and run the local models on one core.
class _TesseractEnv(Mapping):
    """os.environ, read live, with OMP_THREAD_LIMIT=1 unless already set."""

    def __getitem__(self, key: str) -> str:
        if key == "OMP_THREAD_LIMIT":
            return os.environ.get(key, "1")
        return os.environ[key]

    def __iter__(self):
        return iter({*os.environ, "OMP_THREAD_LIMIT"})

    def __len__(self) -> int:
        return len({*os.environ, "OMP_THREAD_LIMIT"})


def _pytesseract():
    import pytesseract

    pytesseract.pytesseract.environ = _TesseractEnv()  # pytesseract passes this mapping to subprocess
    return pytesseract


logger = logging.getLogger(__name__)


class ParseError(Exception):
    pass


@dataclass
class ParsedDocument:
    text: str
    page_starts: list[int] | None  # offset of each page; None when pages are unknown
    parser: str

    @property
    def pages(self) -> int | None:
        return len(self.page_starts) if self.page_starts else None


_SPACES = re.compile(r"[ \t\u00a0]+")
_PAGE_NUMBER = re.compile(r"\d+")


def _clean_line(line: str) -> str:
    return _SPACES.sub(" ", line).strip()


def _strip_running_lines(pages: list[str]) -> list[str]:
    """Normalise whitespace and drop running headers/footers.

    A line counts as a running header or footer when it appears (ignoring page
    numbers) in the first or last two lines of at least half the pages, on a
    document with three or more pages. Indexing it would make every page match
    the document title and push real answers down.
    """
    split = [[_clean_line(line) for line in page.splitlines()] for page in pages]
    if len(pages) >= 3:
        edges = Counter()
        for lines in split:
            non_empty = [x for x in lines if x]
            edges.update({_PAGE_NUMBER.sub("#", x) for x in non_empty[:2] + non_empty[-2:] if len(x) <= 120})
        running = {line for line, n in edges.items() if n >= max(2, len(pages) // 2)}
        split = [[x for x in lines if _PAGE_NUMBER.sub("#", x) not in running] for lines in split]
    return ["\n".join(lines) for lines in split]


def _join_pages(pages: list[str], parser: str) -> ParsedDocument:
    text, starts = "", []
    for page in _strip_running_lines(pages):
        if text:
            text += "\n\n"
        starts.append(len(text))
        text += page.strip()
    return ParsedDocument(text=text, page_starts=starts, parser=parser)


Progress = Callable[[float, str], None] | None

# a page with fewer characters than this has no usable text layer (scanned)
MIN_PAGE_CHARS = 20


def _ocr_page(pdf, index: int) -> str:
    pytesseract = _pytesseract()

    page = pdf[index]
    image = page.render(scale=get_settings().ocr_dpi / 72).to_pil()
    return pytesseract.image_to_string(image)


def _pdf(content: bytes, progress: Progress = None) -> ParsedDocument:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(content))
    pages = [(p.extract_text() or "") for p in reader.pages]
    scanned = [i for i, t in enumerate(pages) if len(t.strip()) < MIN_PAGE_CHARS]
    if not scanned or not get_settings().enable_ocr:
        return _join_pages(pages, "pypdf")
    try:
        import pypdfium2

        pdf = pypdfium2.PdfDocument(content)
        for n, i in enumerate(scanned, start=1):
            if progress:
                progress(n / (len(scanned) + 1), f"OCR page {i + 1} ({n} of {len(scanned)})")
            pages[i] = _ocr_page(pdf, i)
    except Exception as exc:
        if len(scanned) == len(pages):
            raise ParseError("This PDF is scanned and OCR is unavailable or failed") from exc
        logger.warning("OCR failed on %d scanned pages; keeping the text layer only", len(scanned))
        return _join_pages(pages, "pypdf")
    return _join_pages(pages, "pypdf+tesseract" if len(scanned) < len(pages) else "tesseract")


def _rows_markdown(rows: list[list]) -> list[str]:
    out = []
    for row in rows:
        cells = ["" if v is None else str(v).replace("|", "/").replace("\n", " ").strip() for v in row]
        if any(cells):
            out.append("| " + " | ".join(cells) + " |")
    return out


def _xlsx(content: bytes) -> ParsedDocument:
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    parts = []
    for ws in wb.worksheets:
        lines = _rows_markdown([list(r) for r in ws.iter_rows(values_only=True)])
        if lines:
            parts.append(f"## {ws.title}\n\n" + "\n".join(lines))
    wb.close()
    return ParsedDocument(text="\n\n".join(parts), page_starts=None, parser="openpyxl")


def _csv(content: bytes) -> ParsedDocument:
    import csv

    text = content.decode("utf-8-sig", errors="replace")
    rows = list(csv.reader(io.StringIO(text)))
    return ParsedDocument(text="\n".join(_rows_markdown(rows)), page_starts=None, parser="csv")


def _docx(content: bytes) -> ParsedDocument:
    import docx

    document = docx.Document(io.BytesIO(content))
    lines: list[str] = []
    for block in document.element.body.iterchildren():
        tag = block.tag.rsplit("}", 1)[-1]
        if tag == "p":
            para = docx.text.paragraph.Paragraph(block, document)
            text = para.text.strip()
            if not text:
                continue
            style = (para.style.name or "").lower() if para.style is not None else ""
            if style.startswith("heading") and style[-1:].isdigit():
                lines.append(f"{'#' * int(style[-1])} {text}")
            elif style.startswith("list"):
                lines.append(f"- {text}")
            else:
                lines.append(text)
        elif tag == "tbl":
            table = docx.table.Table(block, document)
            for row in table.rows:
                lines.append("| " + " | ".join(c.text.strip() for c in row.cells) + " |")
    return ParsedDocument(text="\n\n".join(lines), page_starts=None, parser="python-docx")


def _image(content: bytes) -> ParsedDocument:
    try:
        pytesseract = _pytesseract()
        from PIL import Image

        text = pytesseract.image_to_string(Image.open(io.BytesIO(content)))
    except Exception as exc:
        raise ParseError("OCR is unavailable or failed") from exc
    return ParsedDocument(text=text, page_starts=[0], parser="tesseract")


def _docling(content: bytes, extension: str) -> ParsedDocument:  # pragma: no cover - optional heavy dependency
    import tempfile

    from docling.document_converter import DocumentConverter

    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / f"document{extension}"
        path.write_bytes(content)
        result = DocumentConverter().convert(str(path))
    return ParsedDocument(text=result.document.export_to_markdown(), page_starts=None, parser="docling")


@telemetry.traced(
    "parse", lambda content, extension, *a, **k: {"file.extension": extension, "file.bytes": len(content)}
)
def parse(content: bytes, extension: str, progress: Progress = None) -> ParsedDocument:
    """Parse validated upload bytes (see ``uploads.read_validated``).

    ``progress(fraction, message)`` is called during slow steps (OCR).
    """
    try:
        if extension in (".pdf", ".docx") and get_settings().parser_backend == "docling":
            parsed = _docling(content, extension)
        elif extension == ".pdf":
            parsed = _pdf(content, progress)
        elif extension == ".xlsx":
            parsed = _xlsx(content)
        elif extension == ".csv":
            parsed = _csv(content)
        elif extension == ".docx":
            parsed = _docx(content)
        elif extension in (".png", ".jpg", ".jpeg"):
            parsed = _image(content)
        else:
            parsed = ParsedDocument(text=content.decode("utf-8", errors="replace"), page_starts=None, parser="text")
    except ParseError:
        raise
    except Exception as exc:
        raise ParseError(f"Could not parse {extension} document") from exc
    if not parsed.text.strip():
        raise ParseError("No text could be extracted from this document")
    return parsed
