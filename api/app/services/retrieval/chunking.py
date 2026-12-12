"""Structure-aware chunking that keeps headings, pages and character offsets.

Chunks follow the document's own structure (headings, paragraphs, list items)
instead of fixed-size windows, so each chunk is a coherent statement that can be
quoted as a citation. Every chunk records the section heading path it sits under,
its page (when known) and its exact character span in the source text.
"""

from __future__ import annotations

import bisect
import re
from dataclasses import dataclass, field

MAX_CHARS = 1000  # split longer blocks at sentence boundaries
MIN_CHARS = 40  # merge shorter blocks into the next one

_MD_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_NUMBERED_HEADING = re.compile(r"^(\d+(?:\.\d+){0,3})\.?\s+([A-Z][^.!?]{2,80})$")
_BULLET = re.compile(r"^\s*(?:[-*•▪◦]|\(?[a-z0-9]{1,3}[.)])\s+")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z(\"'])")


@dataclass
class Chunk:
    id: str
    doc_id: str
    text: str
    start: int
    end: int
    section: str = ""
    page: int | None = None
    meta: dict = field(default_factory=dict)

    def citation(self) -> dict:
        return {
            "chunk_id": self.id,
            "document_id": self.doc_id,
            "document": self.meta.get("filename", self.doc_id),
            "page": self.page,
            "section": self.section,
            "start": self.start,
            "end": self.end,
            "quote": self.text if len(self.text) <= 300 else self.text[:297] + "...",
        }


def _heading(line: str) -> tuple[int, str] | None:
    stripped = line.strip()
    if m := _MD_HEADING.match(stripped):
        return len(m.group(1)), m.group(2).strip()
    if m := _NUMBERED_HEADING.match(stripped):
        return m.group(1).count(".") + 2, f"{m.group(1)} {m.group(2).strip()}"
    if 3 < len(stripped) <= 70 and stripped.isupper() and re.search(r"[A-Z]{3}", stripped):
        return 2, stripped.title()
    return None


def _split_long(text: str, start: int) -> list[tuple[str, int]]:
    """Split a long block at sentence boundaries into pieces of at most MAX_CHARS."""
    pieces: list[tuple[str, int]] = []
    piece_start = 0
    last_cut = 0
    for m in _SENTENCE_END.finditer(text):
        if m.start() - piece_start > MAX_CHARS and last_cut > piece_start:
            pieces.append((text[piece_start:last_cut].strip(), start + piece_start))
            piece_start = last_cut
        last_cut = m.end()
    while len(text) - piece_start > MAX_CHARS:  # no sentence boundary: hard split
        pieces.append((text[piece_start : piece_start + MAX_CHARS], start + piece_start))
        piece_start += MAX_CHARS
    pieces.append((text[piece_start:].strip(), start + piece_start))
    return [(p, s) for p, s in pieces if p]


def chunk_text(
    text: str,
    doc_id: str,
    page_starts: list[int] | None = None,
    meta: dict | None = None,
) -> list[Chunk]:
    """Chunk ``text``. ``page_starts[i]`` is the offset where page ``i + 1`` begins."""
    blocks: list[tuple[str, int, str]] = []  # (text, start offset, section path)
    headings: list[tuple[int, str]] = []
    offset = 0
    current: list[tuple[str, int]] = []  # lines of the block being built

    def flush() -> None:
        if not current:
            return
        start = current[0][1]
        end = current[-1][1] + len(current[-1][0])
        body = text[start:end].strip()
        if body:
            lead = len(text[start:end]) - len(text[start:end].lstrip())
            blocks.append((body, start + lead, " > ".join(h for _, h in headings)))
        current.clear()

    for line in text.splitlines(keepends=True):
        content = line.rstrip("\n")
        if not content.strip():
            flush()
        elif heading := _heading(content):
            flush()
            level, title = heading
            headings[:] = [h for h in headings if h[0] < level] + [(level, title)]
        elif _BULLET.match(content):
            # Each list item is its own block; its wrapped lines (below) stay with it.
            flush()
            current.append((content, offset))
        else:
            current.append((content, offset))
        offset += len(line)
    flush()

    # Merge tiny blocks forward, split huge ones.
    merged: list[tuple[str, int, str]] = []
    carry: tuple[str, int, str] | None = None
    for body, start, section in blocks:
        if carry and carry[2] != section:
            merged.append(carry)  # never merge across a heading: the chunk would cite the wrong section
            carry = None
        if carry:
            gap_text = text[carry[1] : start + len(body)]
            body, start, section = gap_text.strip(), carry[1], carry[2]
            carry = None
        if len(body) < MIN_CHARS:
            carry = (body, start, section)
            continue
        merged.append((body, start, section))
    if carry:
        merged.append(carry)

    chunks: list[Chunk] = []
    for body, start, section in merged:
        for piece, piece_start in _split_long(body, start) if len(body) > MAX_CHARS else [(body, start)]:
            page = bisect.bisect_right(page_starts, piece_start) if page_starts else None
            chunks.append(
                Chunk(
                    id=f"{doc_id}:{len(chunks)}",
                    doc_id=doc_id,
                    text=piece,
                    start=piece_start,
                    end=piece_start + len(piece),
                    section=section,
                    page=page,
                    meta=dict(meta or {}),
                )
            )
    return chunks
