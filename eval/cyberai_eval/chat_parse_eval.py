"""Feature 19: parsing across file types, and chat latency.

**Parsing.** Each held-out synthetic policy is written out in every supported
format: plain text, Markdown, a text PDF (fpdf2), Word, Excel (one paragraph
per row), CSV, a scanned PDF (pages rendered as images, no text layer), a
degraded scan (skewed, blurred, speckled, JPEG-compressed pages) and a PNG of
the first page. Rendered pages are cleaner than most real scans, so the
degraded scan is the closer guide to real OCR quality. Each file goes through the upload parser. Measured per
format: share parsed successfully, word recall against the source text (share
of the source's words, as a multiset, found in the extracted text) and time.
The real policy PDFs are parsed too (success, characters, time); they are not
redistributed.

**Chat.** Questions (the library's control questions) are asked of a held-out
policy indexed for search. Time to first token and total time are measured for
the streamed local-LLM answer and for the extractive fallback.

    python -m cyberai_eval.chat_parse_eval --docs 20 --questions 30 --out reports/chat-parsing.json
"""

from __future__ import annotations

import argparse
import io
import json
import re
import statistics
import time
from collections import Counter
from pathlib import Path

from cyberai_eval import synth
from cyberai_eval.run import SPLITS, SYNTH_DIR
from cyberai_eval.systems import API_DIR  # noqa: F401  (puts the API on sys.path)

FORMATS = (".txt", ".md", ".pdf", ".docx", ".xlsx", ".csv", "scanned .pdf", "degraded scan .pdf", ".png")
REAL_RAW = Path(__file__).resolve().parents[1] / "data" / "real" / "raw"
WORD = re.compile(r"[a-z0-9]+")


def _words(text: str) -> Counter:
    return Counter(WORD.findall(text.lower()))


def recall(source: str, extracted: str) -> float:
    src, got = _words(source), _words(extracted)
    return sum(min(n, got[w]) for w, n in src.items()) / max(sum(src.values()), 1)


def _plain(md: str) -> str:
    return re.sub(r"^#+\s*", "", md, flags=re.M)


def _text_pdf(text: str) -> bytes:
    from fpdf import FPDF

    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=10)
    pdf.multi_cell(0, 5, text.encode("latin-1", "replace").decode("latin-1"))
    return bytes(pdf.output())


def _page_images(text: str, lines_per_page: int = 45) -> list:
    import textwrap

    from PIL import Image, ImageDraw, ImageFont

    font = ImageFont.load_default(size=28)
    lines = [w for para in text.split("\n") for w in (textwrap.wrap(para, 95) or [""])]
    pages = []
    for start in range(0, len(lines), lines_per_page):
        img = Image.new("L", (1700, 2200), 255)
        draw = ImageDraw.Draw(img)
        for i, line in enumerate(lines[start : start + lines_per_page]):
            draw.text((100, 100 + i * 44), line, fill=0, font=font)
        pages.append(img)
    return pages


def _degrade(img, seed: int):
    """A photocopy-like page: skewed by 1 degree, blurred, speckled and saved as JPEG."""
    import random

    from PIL import ImageFilter

    rng = random.Random(seed)
    img = img.rotate(rng.choice((-1.0, 1.0)), expand=False, fillcolor=255).filter(ImageFilter.GaussianBlur(1.2))
    px = img.load()
    for _ in range(img.width * img.height // 200):
        px[rng.randrange(img.width), rng.randrange(img.height)] = rng.choice((0, 255))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=40)
    buf.seek(0)
    from PIL import Image

    return Image.open(buf).convert("L")


def render(text: str, fmt: str) -> tuple[bytes, str]:
    """(file bytes, extension) for a document in one format."""
    plain = _plain(text)
    if fmt in (".txt", ".md"):
        return (plain if fmt == ".txt" else text).encode(), fmt
    if fmt == ".pdf":
        return _text_pdf(plain), ".pdf"
    if fmt == ".docx":
        from docx import Document

        doc = Document()
        for para in plain.split("\n"):
            if para.strip():
                doc.add_paragraph(para)
        buf = io.BytesIO()
        doc.save(buf)
        return buf.getvalue(), ".docx"
    if fmt == ".xlsx":
        from openpyxl import Workbook

        wb = Workbook()
        for para in plain.split("\n"):
            if para.strip():
                wb.active.append([para])
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue(), ".xlsx"
    if fmt == ".csv":
        import csv

        buf = io.StringIO()
        writer = csv.writer(buf)
        for para in plain.split("\n"):
            if para.strip():
                writer.writerow([para])
        return buf.getvalue().encode(), ".csv"
    pages = _page_images(plain)
    buf = io.BytesIO()
    if fmt == "degraded scan .pdf":
        pages = [_degrade(p, seed) for seed, p in enumerate(pages)]
        fmt = "scanned .pdf"
    if fmt == "scanned .pdf":
        pages[0].save(buf, format="PDF", resolution=200, save_all=True, append_images=pages[1:])
        return buf.getvalue(), ".pdf"
    pages[0].save(buf, format="PNG")
    return buf.getvalue(), ".png"


def parsing_eval(docs: list[dict]) -> dict:
    from app.services import parsing

    out = {}
    for fmt in FORMATS:
        ok, recalls, secs = 0, [], []
        for d in docs:
            data, ext = render(d["text"], fmt)
            source = _plain(d["text"])
            if fmt == ".png":  # only the first page is in the image
                source = "\n".join(_first_page_lines(source))
            started = time.perf_counter()
            try:
                parsed = parsing.parse(data, ext)
                ok += 1
                recalls.append(recall(source, parsed.text))
            except parsing.ParseError:
                pass
            secs.append(time.perf_counter() - started)
        out[fmt] = {
            "documents": len(docs),
            "parsed": ok / len(docs),
            "word_recall_mean": statistics.mean(recalls) if recalls else None,
            "word_recall_min": min(recalls) if recalls else None,
            "seconds_median": statistics.median(secs),
        }
        print(fmt, out[fmt], flush=True)
    return out


def _first_page_lines(text: str, lines_per_page: int = 45) -> list[str]:
    import textwrap

    lines = [w for para in text.split("\n") for w in (textwrap.wrap(para, 95) or [""])]
    return lines[:lines_per_page]


def real_pdfs() -> dict:
    from app.services import parsing

    files = sorted(REAL_RAW.glob("*.pdf")) if REAL_RAW.exists() else []
    ok, chars, secs, parsers = 0, [], [], Counter()
    for f in files:
        started = time.perf_counter()
        try:
            parsed = parsing.parse(f.read_bytes(), ".pdf")
            ok += 1
            chars.append(len(parsed.text))
            parsers[parsed.parser] += 1
        except parsing.ParseError:
            pass
        secs.append(time.perf_counter() - started)
    return {
        "documents": len(files),
        "parsed": ok / len(files) if files else None,
        "characters_median": statistics.median(chars) if chars else None,
        "seconds_median": statistics.median(secs) if secs else None,
        "seconds_max": max(secs) if secs else None,
        "parsers": dict(parsers),
    }


def chat_eval(doc: dict, questions: list[str], llm: bool) -> dict:
    import os

    from app.config import get_settings
    from app.services import chat, knowledge
    from app.services.parsing import ParsedDocument

    os.environ["ENABLE_CHAT_LLM"] = "1" if llm else "0"
    get_settings.cache_clear()
    import uuid

    tenant = f"chat-eval-{uuid.uuid4().hex[:8]}"
    knowledge.add_document(
        tenant, uuid.uuid4().hex, "policy.md", ".md", len(doc["text"]), ParsedDocument(doc["text"], None, "md")
    )
    session = chat.create_session(tenant, "eval")
    first, total, tokens, modes = [], [], [], Counter()
    for q in questions:
        n = 0
        for event, data in chat.answer_stream(tenant, "eval", session["id"], q):
            n += event == "token"
            if event == "done":
                first.append(data["first_token_ms"])
                total.append(data["total_ms"])
                modes[data["mode"]] += 1
        tokens.append(n)
        print(("llm" if llm else "extractive"), q[:50], data, flush=True)

    def p95(xs: list[float]) -> float:
        return statistics.quantiles(xs, n=20)[-1] if len(xs) > 1 else xs[0]

    return {
        "questions": len(questions),
        "modes": dict(modes),
        "first_token_ms_median": statistics.median(first),
        "first_token_ms_p95": p95(first),
        "total_ms_median": statistics.median(total),
        "total_ms_p95": p95(total),
        "tokens_median": statistics.median(tokens),
    }


def to_markdown(r: dict) -> str:
    pct = lambda x: "n/a" if x is None else f"{x:.1%}"  # noqa: E731
    lines = [
        "# Parsing across file types and chat latency",
        "",
        f"## Parsing ({r['parsing_documents']} held-out synthetic policies per format)",
        "",
        "| Format | Parsed | Word recall (mean) | Word recall (worst) | Median time |",
        "|---|---|---|---|---|",
    ]
    for fmt, x in r["parsing"].items():
        lines.append(
            f"| {fmt} | {pct(x['parsed'])} | {pct(x['word_recall_mean'])} | {pct(x['word_recall_min'])} | "
            f"{x['seconds_median']:.2f} s |"
        )
    rp = r["real_pdfs"]
    if rp["documents"]:
        lines += [
            "",
            f"Real policy PDFs: {rp['documents']} files, {pct(rp['parsed'])} parsed, median "
            f"{rp['characters_median']:,.0f} characters, median {rp['seconds_median']:.2f} s (slowest "
            f"{rp['seconds_max']:.1f} s); parsers used: {rp['parsers']}.",
        ]
    lines += [
        "",
        "## Chat",
        "",
        "| Answer | Questions | Time to first token (median) | p95 | Total time (median) | p95 |",
        "|---|---|---|---|---|---|",
    ]
    for name, c in r["chat"].items():
        lines.append(
            f"| {name} ({', '.join(f'{k} {v}' for k, v in c['modes'].items())}) | {c['questions']} | "
            f"{c['first_token_ms_median']:.0f} ms | {c['first_token_ms_p95']:.0f} ms | {c['total_ms_median']:.0f} ms | "
            f"{c['total_ms_p95']:.0f} ms |"
        )
    return "\n".join(lines) + "\n"


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--docs", type=int, default=20)
    p.add_argument("--questions", type=int, default=30)
    p.add_argument("--no-llm", action="store_true")
    p.add_argument("--reuse-parsing", action="store_true", help="keep the parsing results already in --out")
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    from app.services import controls

    first, last, _ = SPLITS["holdout"]
    docs = synth.load_corpus(SYNTH_DIR)[first:last][: a.docs]
    questions = [c["question"] for c in controls.controls()][: a.questions]
    if a.reuse_parsing and a.out and a.out.exists():  # re-measure chat only
        previous = json.loads(a.out.read_text())
        report = {k: previous[k] for k in ("parsing_documents", "parsing", "real_pdfs")} | {"chat": {}}
    else:
        report = {"parsing_documents": len(docs), "parsing": parsing_eval(docs), "real_pdfs": real_pdfs(), "chat": {}}
    report["chat"]["extractive"] = chat_eval(docs[0], questions, llm=False)
    if not a.no_llm:
        report["chat"]["local LLM, streamed"] = chat_eval(docs[0], questions, llm=True)
    md = to_markdown(report)
    print(md)
    if a.out:
        a.out.write_text(json.dumps(report, indent=2) + "\n")
        a.out.with_suffix(".md").write_text(md)


if __name__ == "__main__":
    main()
