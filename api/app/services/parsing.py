"""Turn uploaded files into text with page offsets.

The built-in backend uses pypdf (per page), python-docx (headings and tables kept
as Markdown) and Tesseract OCR for images. ``PARSER_BACKEND=docling`` switches
PDF and DOCX parsing to Docling's layout model, which preserves tables and
reading order better on complex layouts at a much higher cost (see the feature 3
PR for measurements).
"""

from __future__ import annotations

import io
import logging
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from app.config import get_settings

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


def _pdf(content: bytes) -> ParsedDocument:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(content))
    return _join_pages([(p.extract_text() or "") for p in reader.pages], "pypdf")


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
        import pytesseract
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


def parse(content: bytes, extension: str) -> ParsedDocument:
    """Parse validated upload bytes (see ``uploads.read_validated``)."""
    try:
        if extension in (".pdf", ".docx") and get_settings().parser_backend == "docling":
            parsed = _docling(content, extension)
        elif extension == ".pdf":
            parsed = _pdf(content)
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
        raise ParseError("No text could be extracted (scanned document without OCR?)")
    return parsed
