"""Reports for executives and for engineers (feature 15).

One report model, three formats (PDF, Word, Excel):

* **Executive summary**: letter grade, a radar chart of the 12 domains, readiness
  per framework, expected annual loss (feature 8), the top 5 actions (feature 9)
  and ATT&CK exposure (feature 7).
* **Technical appendix**: every control with the answer given, its grade, and
  for controls answered yes or partial, the two passages in the organisation's
  own documents that best support it, with citations (document, section, page).

The Excel workbook keeps the layout of the original notebook export: one row per
question with its answer, risk level (colour-coded), reasoning and
recommendation, plus summary and plan sheets.

Letter grades are Cyber.AI's own bands over the overall score (mean framework
readiness, 0-100): A >= 85, B >= 70, C >= 55, D >= 40, otherwise F.
"""

from __future__ import annotations

import io
import math
import time
import unicodedata
from datetime import UTC, datetime
from statistics import quantiles

from app.services import controls

GRADES = ((85, "A"), (70, "B"), (55, "C"), (40, "D"), (0, "F"))
CREDIT = {"yes": 1.0, "partial": 0.5}
RISK_LEVEL = {"yes": "Low", "partial": "Medium", "no": "High", "unknown": "High", None: "Not assessed"}
DOMAIN_NAMES = {  # short labels for the radar chart
    "application_security": "Application security",
    "authentication": "Authentication",
    "cloud_security": "Cloud security",
    "compliance": "Compliance",
    "data_security": "Data security",
    "disaster_recovery_and_business_continuity": "Recovery and continuity",
    "identity_and_access_management": "Identity and access",
    "incident_response": "Incident response",
    "network_security": "Network security",
    "physical_security": "Physical security",
    "security_monitoring_and_logging": "Monitoring and logging",
    "vulnerability_management": "Vulnerability management",
}


def letter(score: float) -> str:
    return next(g for floor, g in GRADES if score >= floor)


def domain_name(d: str) -> str:
    return DOMAIN_NAMES.get(d, d.replace("_", " ").capitalize())


# ---------------------------------------------------------------- report model


def domain_scores(labels: dict[str, str]) -> list[dict]:
    """Score per domain, 0-100: mean credit of its controls (yes 1, partial 0.5, else 0)."""
    by_domain: dict[str, list[float]] = {}
    answered: dict[str, int] = {}
    for c in controls.controls():
        by_domain.setdefault(c["domain"], []).append(CREDIT.get(labels.get(c["id"], ""), 0.0))
        answered[c["domain"]] = answered.get(c["domain"], 0) + (c["id"] in labels)
    return [
        {
            "domain": d,
            "name": domain_name(d),
            "score": round(100 * sum(v) / len(v), 1),
            "answered": answered[d],
            "controls": len(v),
        }
        for d, v in by_domain.items()
    ]


def build(tenant_id: str, org_name: str = "Your organisation", evidence: bool = True, simulations: int = 4000) -> dict:
    from app.services import graph, knowledge, plan
    from app.services.risk import fair

    started = time.perf_counter()
    responses = controls.latest_responses(tenant_id)
    answers = controls.latest_answers(tenant_id)
    labels = {cid: r["label"] for cid, r in responses.items()}
    library = controls.controls()
    overall, frameworks = plan.score(labels)

    domains = domain_scores(labels)

    risk = fair.assess(labels, n=simulations)
    actions = plan.build(labels, simulations=simulations)["actions"][:5]
    exposure = graph.load().exposure(labels, limit=10)

    appendix = []
    has_docs = evidence and bool(knowledge.list_documents(tenant_id))
    for c in library:
        r = responses.get(c["id"])
        cites = []
        if has_docs and r is not None and r["label"] in CREDIT:  # evidence for what is claimed in place
            for h in knowledge.search(tenant_id, c["question"], k=2):
                cites.append(
                    {
                        "document": h.chunk.meta.get("filename", ""),
                        "section": h.chunk.section,
                        "page": h.chunk.page,
                        "start": h.chunk.start,
                        "end": h.chunk.end,
                        "text": " ".join(h.chunk.text.split())[:400],
                    }
                )
        appendix.append(
            {
                "control_id": c["id"],
                "domain": domain_name(c["domain"]),
                "title": c["title"],
                "question": c["question"],
                "label": r["label"] if r else None,
                "risk_level": RISK_LEVEL[r["label"] if r else None],
                "confidence": r.get("confidence") if r else None,
                "method": r.get("method") if r else None,
                "answer": answers.get(c["id"], {}).get("answer"),
                "mappings": c["mappings"],
                "recommendation": plan.catalogue()["actions"].get(c["id"], {}).get("action")
                if (r is None or r["label"] != "yes")
                else None,
                "evidence": cites,
            }
        )
    return {
        "organisation": org_name,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "score": round(overall, 1),
        "grade": letter(overall),
        "answered": len(labels),
        "controls": len(library),
        "domains": domains,
        "frameworks": [
            {
                "framework": f["framework"],
                "name": f.get("name", f["framework"]),
                "readiness": round(100 * f["readiness"], 1),
            }
            for f in frameworks
        ],
        "risk": {
            "expected_annual_loss": risk["total"]["expected_annual_loss"],
            "p90": risk["total"]["p90"],
            "probability_of_any_loss": risk["total"]["probability_of_any_loss"],
            "after_top_fixes": risk["top_fixes"]["expected_annual_loss_after"],
            "top_fix_controls": risk["top_fixes"]["controls"],
            "note": "Illustrative scenario ranges; replace with your own estimates before quoting (see /risk).",
        },
        "actions": [
            {
                k: a[k]
                for k in (
                    "rank",
                    "control_id",
                    "title",
                    "action",
                    "effort",
                    "hours",
                    "score_gain",
                    "eal_reduction",
                    "category",
                )
            }
            for a in actions
        ],
        "exposure": exposure["counts"],
        "top_exposed": [
            {"id": t["id"], "name": t["name"], "groups": t.get("groups", 0)} for t in exposure["exposed"][:5]
        ],
        "appendix": appendix,
        "build_seconds": round(time.perf_counter() - started, 3),
    }


# ---------------------------------------------------------------- radar geometry


def radar_points(scores: list[float], cx: float, cy: float, radius: float, scale: float = 100.0) -> list[tuple]:
    n = len(scores)
    return [
        (
            cx + radius * (s / scale) * math.sin(2 * math.pi * i / n),
            cy - radius * (s / scale) * math.cos(2 * math.pi * i / n),
        )
        for i, s in enumerate(scores)
    ]


def radar_png(domains: list[dict], size: int = 900) -> bytes:
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (int(size * 1.5), size), "white")
    draw = ImageDraw.Draw(img)
    cx, cy = size * 0.75, size / 2
    radius = size * 0.30
    font = ImageFont.load_default(size=int(size * 0.022))
    n = len(domains)
    for ring in (25, 50, 75, 100):
        draw.polygon(radar_points([ring] * n, cx, cy, radius), outline=(210, 214, 220))
    for (x, y), d in zip(radar_points([100] * n, cx, cy, radius), domains, strict=True):
        draw.line([(cx, cy), (x, y)], fill=(210, 214, 220))
        lx, ly = cx + (x - cx) * 1.08, cy + (y - cy) * 1.08
        text = f"{d['name']} {d['score']:.0f}"
        w = draw.textlength(text, font=font)
        dx = x - cx
        left = lx - w / 2 if abs(dx) < 1 else (lx if dx > 0 else lx - w)
        draw.text((left, ly - size * 0.012), text, fill=(30, 41, 59), font=font)
    pts = radar_points([d["score"] for d in domains], cx, cy, radius)
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(overlay).polygon(pts, fill=(37, 99, 235, 70), outline=(37, 99, 235, 255))
    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


# ---------------------------------------------------------------- renderers


def _money(x: float) -> str:
    return f"${x / 1e6:.2f}M" if x >= 1e6 else f"${x / 1e3:.0f}k"


def _latin1(text: str | None) -> str:
    """Core PDF fonts are Latin-1: map typographic characters and drop the rest."""
    if not text:
        return ""
    table = {
        "–": "-",
        "—": "-",
        "‘": "'",
        "’": "'",
        "“": '"',
        "”": '"',
        "•": "-",
        "…": "...",
        "→": "->",
        "≥": ">=",
        "≤": "<=",
        " ": " ",
    }
    text = "".join(table.get(ch, ch) for ch in text)
    text = unicodedata.normalize("NFKD", text)
    return text.encode("latin-1", "ignore").decode("latin-1")


def to_pdf(r: dict) -> tuple[bytes, dict]:
    from fpdf import FPDF

    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(True, margin=15)
    pdf.set_title(_latin1(f"{r['organisation']} security assessment"))
    sections = charts = 0

    def heading(text: str, size: int = 14) -> None:
        nonlocal sections
        sections += 1
        pdf.set_font("Helvetica", "B", size)
        pdf.cell(0, 10, _latin1(text), new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 10)

    pdf.add_page()
    pdf.set_font("Helvetica", "B", 20)
    pdf.cell(0, 12, _latin1(f"{r['organisation']}: security assessment"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 6, f"Generated {r['generated_at'][:10]} by Cyber.AI", new_x="LMARGIN", new_y="NEXT")
    heading("Executive summary")
    pdf.set_font("Helvetica", "B", 40)
    pdf.cell(30, 20, r["grade"])
    pdf.set_font("Helvetica", "", 11)
    pdf.multi_cell(
        0,
        6,
        _latin1(
            f"Overall score {r['score']:.0f}/100 ({r['answered']} of {r['controls']} controls answered). "
            f"Expected annual loss {_money(r['risk']['expected_annual_loss'])} (1 year in 10: more than "
            f"{_money(r['risk']['p90'])}). {r['exposure']['exposed']} ATT&CK techniques are left exposed."
        ),
        new_x="LMARGIN",
        new_y="NEXT",
    )
    # radar
    charts += 1
    cx, cy, rad = 105, pdf.get_y() + 62, 45
    n = len(r["domains"])
    pdf.set_draw_color(200, 205, 212)
    for ring in (25, 50, 75, 100):
        pdf.polygon(radar_points([ring] * n, cx, cy, rad))
    pdf.set_font("Helvetica", "", 7)
    for (x, y), d in zip(radar_points([100] * n, cx, cy, rad), r["domains"], strict=True):
        pdf.line(cx, cy, x, y)
        lx, ly = cx + (x - cx) * 1.06, cy + (y - cy) * 1.06 + 1
        label = _latin1(f"{d['name']} {d['score']:.0f}")
        w = pdf.get_string_width(label)
        dx = x - cx
        pdf.text(lx - w / 2 if abs(dx) < 0.5 else (lx if dx > 0 else lx - w), ly + (2 if y > cy + 1 else 0), label)
    pdf.set_draw_color(37, 99, 235)
    pdf.set_fill_color(191, 208, 250)
    pdf.set_line_width(0.6)
    pdf.polygon(radar_points([d["score"] for d in r["domains"]], cx, cy, rad), style="DF")
    pdf.set_line_width(0.2)
    pdf.set_y(cy + rad + 18)

    heading("Top 5 actions", 12)
    with pdf.table(col_widths=(8, 22, 90, 20, 25), text_align=("CENTER", "LEFT", "LEFT", "RIGHT", "RIGHT")) as t:
        t.row(["#", "Control", "Action", "Effort", "Score gain"])
        for a in r["actions"]:
            t.row(
                [
                    str(a["rank"]),
                    a["control_id"],
                    _latin1(a["action"]),
                    f"{a['hours']:.0f} h",
                    f"+{a['score_gain']:.1f}",
                ]
            )
    pdf.ln(4)
    heading("Readiness by framework", 12)
    with pdf.table(col_widths=(120, 40), text_align=("LEFT", "RIGHT")) as t:
        t.row(["Framework", "Readiness"])
        for f in r["frameworks"]:
            t.row([_latin1(f["name"]), f"{f['readiness']:.0f}%"])
    pdf.ln(2)
    pdf.set_font("Helvetica", "I", 8)
    pdf.multi_cell(0, 4, _latin1(r["risk"]["note"]), new_x="LMARGIN", new_y="NEXT")

    pdf.add_page()
    heading("Technical appendix: evidence for each control")
    for c in r["appendix"]:
        pdf.set_font("Helvetica", "B", 9)
        pdf.multi_cell(
            0,
            5,
            _latin1(f"{c['control_id']} {c['title']} - {c['label'] or 'not answered'} ({c['risk_level']} risk)"),
            new_x="LMARGIN",
            new_y="NEXT",
        )
        pdf.set_font("Helvetica", "", 8)
        pdf.multi_cell(0, 4, _latin1(f"Q: {c['question']}"), new_x="LMARGIN", new_y="NEXT")
        if c["answer"]:
            pdf.multi_cell(0, 4, _latin1(f"A: {c['answer'][:600]}"), new_x="LMARGIN", new_y="NEXT")
        for e in c["evidence"]:
            where = ", ".join(x for x in (e["document"], e["section"], f"p. {e['page']}" if e["page"] else "") if x)
            pdf.multi_cell(0, 4, _latin1(f"Evidence ({where}): {e['text'][:300]}"), new_x="LMARGIN", new_y="NEXT")
        if c["recommendation"]:
            pdf.multi_cell(0, 4, _latin1(f"Recommendation: {c['recommendation']}"), new_x="LMARGIN", new_y="NEXT")
        refs = "; ".join(f"{k}: {', '.join(v)}" for k, v in c["mappings"].items())
        pdf.multi_cell(0, 4, _latin1(f"Maps to {refs}"), new_x="LMARGIN", new_y="NEXT")
        pdf.ln(1)
    return bytes(pdf.output()), {"sections": sections, "charts": charts, "pages": pdf.page_no()}


def to_docx(r: dict) -> tuple[bytes, dict]:
    from docx import Document
    from docx.shared import Inches, Pt

    doc = Document()
    sections = charts = 0

    def heading(text: str, level: int = 1) -> None:
        nonlocal sections
        sections += 1
        doc.add_heading(text, level)

    doc.add_heading(f"{r['organisation']}: security assessment", 0)
    doc.add_paragraph(f"Generated {r['generated_at'][:10]} by Cyber.AI")
    heading("Executive summary")
    p = doc.add_paragraph()
    run = p.add_run(f"Grade {r['grade']}")
    run.bold, run.font.size = True, Pt(28)
    doc.add_paragraph(
        f"Overall score {r['score']:.0f}/100 ({r['answered']} of {r['controls']} controls answered). Expected annual "
        f"loss {_money(r['risk']['expected_annual_loss'])} (1 year in 10: more than {_money(r['risk']['p90'])}). "
        f"Fixing {', '.join(r['risk']['top_fix_controls'])} would bring it to {_money(r['risk']['after_top_fixes'])}. "
        f"{r['exposure']['exposed']} ATT&CK techniques are left exposed."
    )
    doc.add_picture(io.BytesIO(radar_png(r["domains"])), width=Inches(6.0))
    charts += 1
    heading("Top 5 actions", 2)
    t = doc.add_table(rows=1, cols=5)
    t.style = "Light Grid Accent 1"
    for cell, text in zip(t.rows[0].cells, ["#", "Control", "Action", "Effort", "Score gain"], strict=True):
        cell.text = text
    for a in r["actions"]:
        row = t.add_row().cells
        for cell, text in zip(
            row,
            [str(a["rank"]), a["control_id"], a["action"], f"{a['hours']:.0f} h", f"+{a['score_gain']:.1f}"],
            strict=True,
        ):
            cell.text = text
    heading("Readiness by framework", 2)
    t = doc.add_table(rows=1, cols=2)
    t.style = "Light Grid Accent 1"
    t.rows[0].cells[0].text, t.rows[0].cells[1].text = "Framework", "Readiness"
    for f in r["frameworks"]:
        row = t.add_row().cells
        row[0].text, row[1].text = f["name"], f"{f['readiness']:.0f}%"
    doc.add_paragraph(r["risk"]["note"]).italic = True
    doc.add_page_break()
    heading("Technical appendix: evidence for each control")
    for c in r["appendix"]:
        doc.add_heading(f"{c['control_id']} {c['title']}: {c['label'] or 'not answered'}", 3)
        doc.add_paragraph(f"Question: {c['question']}")
        if c["answer"]:
            doc.add_paragraph(f"Answer: {c['answer']}")
        for e in c["evidence"]:
            where = ", ".join(x for x in (e["document"], e["section"], f"p. {e['page']}" if e["page"] else "") if x)
            doc.add_paragraph(f"{e['text']} ({where})", style="Intense Quote")
        if c["recommendation"]:
            doc.add_paragraph(f"Recommendation: {c['recommendation']}")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue(), {"sections": sections, "charts": charts}


def to_xlsx(r: dict) -> tuple[bytes, dict]:
    from openpyxl import Workbook
    from openpyxl.chart import RadarChart, Reference
    from openpyxl.styles import Alignment, Font, PatternFill

    fills = {
        "High": PatternFill(start_color="FFCCCC", end_color="FFCCCC", fill_type="solid"),
        "Medium": PatternFill(start_color="FFEBB5", end_color="FFEBB5", fill_type="solid"),
        "Low": PatternFill(start_color="D5E8D4", end_color="D5E8D4", fill_type="solid"),
    }
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws.append([f"{r['organisation']}: security assessment", r["generated_at"][:10]])
    ws["A1"].font = Font(bold=True, size=14)
    for row in (
        ["Grade", r["grade"]],
        ["Overall score", r["score"]],
        ["Expected annual loss", round(r["risk"]["expected_annual_loss"])],
        ["Annual loss, 1 year in 10", round(r["risk"]["p90"])],
        ["ATT&CK techniques exposed", r["exposure"]["exposed"]],
        [],
        ["Domain", "Score"],
    ):
        ws.append(row)
    first = ws.max_row + 1
    for d in r["domains"]:
        ws.append([d["name"], d["score"]])
    chart = RadarChart()
    chart.type, chart.style, chart.title = "filled", 26, "Score by domain"
    chart.add_data(Reference(ws, min_col=2, min_row=first - 1, max_row=ws.max_row), titles_from_data=True)
    chart.set_categories(Reference(ws, min_col=1, min_row=first, max_row=ws.max_row))
    chart.y_axis.delete = True
    ws.add_chart(chart, "D2")
    ws.column_dimensions["A"].width = 30

    # The original notebook layout, one row per question.
    q = wb.create_sheet("Risk Assessment Report")
    q.append(["Control", "Question", "Answer", "Risk Level", "Status", "Confidence", "Evidence", "Recommendations"])
    for c in r["appendix"]:
        ev = " | ".join(f"{e['document']}: {e['text'][:200]}" for e in c["evidence"])
        q.append(
            [
                c["control_id"],
                c["question"],
                c["answer"] or "",
                c["risk_level"],
                c["label"] or "",
                c["confidence"],
                ev,
                c["recommendation"] or "",
            ]
        )
        if c["risk_level"] in fills:
            for cell in q[q.max_row]:
                cell.fill = fills[c["risk_level"]]
    for col, width in zip("ABCDEFGH", (10, 50, 50, 11, 10, 11, 60, 50), strict=True):
        q.column_dimensions[col].width = width
    for row in q.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")

    p = wb.create_sheet("Top actions")
    p.append(["Rank", "Control", "Action", "Effort", "Hours", "Score gain", "Expected loss reduction ($)", "Category"])
    for a in r["actions"]:
        p.append(
            [
                a["rank"],
                a["control_id"],
                a["action"],
                a["effort"],
                a["hours"],
                a["score_gain"],
                round(a["eal_reduction"]),
                a["category"],
            ]
        )
    for header in (ws, q, p):
        for cell in header[1 if header is not ws else 8]:
            cell.font = Font(bold=True)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue(), {"sections": 3, "charts": 1}


RENDERERS = {"pdf": to_pdf, "docx": to_docx, "xlsx": to_xlsx}
MEDIA = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


def render(r: dict, fmt: str) -> tuple[bytes, dict]:
    if fmt not in RENDERERS:
        raise ValueError(f"format must be one of {sorted(RENDERERS)}")
    started = time.perf_counter()
    data, info = RENDERERS[fmt](r)
    info["render_seconds"] = round(time.perf_counter() - started, 3)
    return data, info


# ---------------------------------------------------------------- metrics


def record(tenant_id: str, fmt: str, seconds: float, info: dict) -> int:
    from app.db import session_scope
    from app.models import ReportRun

    with session_scope() as session:
        row = ReportRun(
            tenant_id=tenant_id, format=fmt, seconds=seconds, sections=info["sections"], charts=info["charts"]
        )
        session.add(row)
        session.flush()
        return row.id


def feedback(tenant_id: str, score: int) -> None:
    from app.db import session_scope
    from app.models import ReportFeedback

    with session_scope() as session:
        session.add(ReportFeedback(tenant_id=tenant_id, score=score))


def metrics(tenant_id: str) -> dict:
    """Generation time (p95), sections and charts per report, and NPS from users' 0-10 ratings."""
    from sqlalchemy import select

    from app.db import session_scope
    from app.models import ReportFeedback, ReportRun

    with session_scope() as session:
        runs = session.scalars(select(ReportRun).where(ReportRun.tenant_id == tenant_id)).all()
        scores = [f.score for f in session.scalars(select(ReportFeedback).where(ReportFeedback.tenant_id == tenant_id))]
    secs = sorted(r.seconds for r in runs)
    p95 = (quantiles(secs, n=20)[-1] if len(secs) > 1 else secs[0]) if secs else None
    return {
        "reports": len(runs),
        "by_format": {f: sum(r.format == f for r in runs) for f in RENDERERS},
        "seconds_p95": round(p95, 3) if p95 is not None else None,
        "sections_mean": round(sum(r.sections for r in runs) / len(runs), 1) if runs else None,
        "charts_mean": round(sum(r.charts for r in runs) / len(runs), 1) if runs else None,
        "ratings": len(scores),
        "nps": round(100 * (sum(s >= 9 for s in scores) - sum(s <= 6 for s in scores)) / len(scores))
        if scores
        else None,
    }
