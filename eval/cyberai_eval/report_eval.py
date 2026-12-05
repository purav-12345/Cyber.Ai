"""Feature 15: generated reports.

For held-out synthetic organisations, each organisation's policy document is
indexed and its true control states recorded as answers. Then the report is
built and rendered in each format exactly as `GET /reports/download/{fmt}`
does. Measured:

* generation time (build + render) per format: median and p95;
* sections and charts per report, PDF pages, file size;
* every file re-opened with its own library (valid file);
* evidence: for controls answered yes or partial, whether a cited passage
  overlaps the passage the generator wrote for that control.

NPS needs real readers and is not simulated.

    python -m cyberai_eval.report_eval --limit 40 --out reports/reports.json
"""

from __future__ import annotations

import argparse
import io
import json
import os
import statistics
import tempfile
import time
from pathlib import Path

from cyberai_eval import synth
from cyberai_eval.run import SPLITS, SYNTH_DIR
from cyberai_eval.tasks import STATE_TO_LABEL

FORMATS = ("pdf", "docx", "xlsx")


def _setup(mode: str) -> None:
    os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="cyberai-report-eval-")
    os.environ["DATA_ENCRYPTION_KEY"] = ""  # a throwaway key is generated in DATA_DIR
    os.environ["ENABLE_DENSE"] = "0" if mode == "bm25" else "1"
    os.environ["ENABLE_RERANK"] = "1" if mode == "hybrid_rerank" else "0"


def _valid(fmt: str, data: bytes) -> bool:
    try:
        if fmt == "pdf":
            from pypdf import PdfReader

            return len(PdfReader(io.BytesIO(data)).pages) > 0
        if fmt == "docx":
            from docx import Document

            return bool(Document(io.BytesIO(data)).paragraphs)
        from openpyxl import load_workbook

        return len(load_workbook(io.BytesIO(data)).sheetnames) == 3
    except Exception:
        return False


def _pct(xs: list[float], q: int) -> float:
    return statistics.quantiles(xs, n=100)[q - 1] if len(xs) > 1 else xs[0]


def evaluate(docs: list[dict], mode: str) -> dict:
    from app.services import controls, knowledge, reports
    from app.services.grading.rules import Grade
    from app.services.parsing import ParsedDocument

    times = {f: [] for f in FORMATS}
    build_s, sections, charts, pages, sizes, valid = [], {f: [] for f in FORMATS}, [], [], {f: [] for f in FORMATS}, []
    claimed = hits = cited_controls = 0
    for i, d in enumerate(docs):
        tenant = f"eval-{i}"
        parsed = ParsedDocument(text=d["text"], page_starts=None, parser="markdown")
        knowledge.add_document(tenant, f"doc-{i}", f"{d['doc_id']}.md", "md", len(d["text"]), parsed)
        for cid, state in d["control_states"].items():
            label = STATE_TO_LABEL[state]
            controls.record_response(
                tenant, cid, f"{d['org']}: {state}", Grade(label=label, maturity=None, confidence=1)
            )
        gold = {}
        for p in d["passages"]:
            if p["control_id"]:
                gold.setdefault(p["control_id"], []).append((p["start"], p["end"]))
        for fmt in FORMATS:
            started = time.perf_counter()
            r = reports.build(tenant, d["org"])
            built = time.perf_counter() - started
            data, info = reports.render(r, fmt)
            times[fmt].append(time.perf_counter() - started)
            sections[fmt].append(info["sections"])
            sizes[fmt].append(len(data))
            valid.append(_valid(fmt, data))
            if fmt == "pdf":
                pages.append(info["pages"])
                charts.append(info["charts"])
                build_s.append(built)
                for c in r["appendix"]:
                    if c["label"] not in ("yes", "partial"):
                        continue
                    claimed += 1
                    cited_controls += bool(c["evidence"])
                    spans = gold.get(c["control_id"], [])
                    hits += any(e["start"] < end and start < e["end"] for e in c["evidence"] for start, end in spans)
        print(f"{i + 1}/{len(docs)} {mode} pdf {times['pdf'][-1]:.2f}s", flush=True)
    return {
        "mode": mode,
        "organisations": len(docs),
        "build_seconds_median": statistics.median(build_s),
        "by_format": {
            f: {
                "seconds_median": statistics.median(times[f]),
                "seconds_p95": _pct(times[f], 95),
                "sections_mean": statistics.mean(sections[f]),
                "bytes_median": statistics.median(sizes[f]),
            }
            for f in FORMATS
        },
        "charts_per_report": statistics.mean(charts),
        "pdf_pages_median": statistics.median(pages),
        "files_valid": sum(valid) / len(valid),
        "evidence": {
            "controls_claimed_in_place": claimed,
            "with_citation": cited_controls / claimed,
            "citation_overlaps_gold_passage": hits / claimed,
        },
    }


def to_markdown(r: dict) -> str:
    lines = [
        "# Generated reports",
        "",
        f"{r['organisations']} held-out synthetic organisations, search mode `{r['mode']}`. Time is build "
        "(scores, loss simulation, plan, evidence search) plus rendering, as in `GET /reports/download/{fmt}`.",
        "",
        "| Format | Median time | p95 time | Sections | Median size |",
        "|---|---|---|---|---|",
    ]
    for f, x in r["by_format"].items():
        lines.append(
            f"| {f} | {x['seconds_median']:.2f} s | {x['seconds_p95']:.2f} s | {x['sections_mean']:.1f} | "
            f"{x['bytes_median'] / 1024:.0f} KB |"
        )
    ev = r["evidence"]
    lines += [
        "",
        f"Charts per report: {r['charts_per_report']:.0f} (domain radar). PDF pages (median): {r['pdf_pages_median']:.0f}. "
        f"Files that re-open with their own library: {r['files_valid']:.0%}. Building the report content takes "
        f"{r['build_seconds_median']:.2f} s (median) of the total.",
        "",
        f"Evidence: {ev['controls_claimed_in_place']} controls answered yes or partial; {ev['with_citation']:.1%} have "
        f"a citation, and for {ev['citation_overlaps_gold_passage']:.1%} a cited passage overlaps the passage written "
        "for that control.",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--split", default="holdout", choices=SPLITS)
    p.add_argument("--limit", type=int, default=40)
    p.add_argument("--mode", default="bm25", choices=("bm25", "hybrid", "hybrid_rerank"))
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    _setup(a.mode)
    from cyberai_eval.systems import API_DIR  # noqa: F401  (puts the API on sys.path)

    first, last, _ = SPLITS[a.split]
    docs = synth.load_corpus(SYNTH_DIR)[first:last][: a.limit]
    report = evaluate(docs, a.mode)
    md = to_markdown(report)
    print(md)
    if a.out:
        a.out.write_text(json.dumps(report, indent=2) + "\n")
        a.out.with_suffix(".md").write_text(md)


if __name__ == "__main__":
    main()
