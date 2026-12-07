"""Generate missing policies and tabletop exercises (feature 11).

Policies are filled from Cyber.AI's own templates (``data/policy_templates.json``):
one normative statement set per control, references to the framework
requirements each control maps to, and an annex listing the controls not yet in
place with the remediation plan's actions. Nothing is sent to a model, so the
output is deterministic and reviewable.

Tabletop exercises follow the structure of CISA's Tabletop Exercise Packages
(objectives, scenario, modules with injects and discussion questions, hotwash).
The scenario is an attack chain through ATT&CK tactics built from the
techniques the organisation is actually exposed to (feature 7): at each stage
the technique with no implemented mitigation that the most known threat groups
use. Each module asks about the specific missing controls that would have
stopped that step.
"""

from __future__ import annotations

import io
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

from app.services import controls, graph

DATA = Path(__file__).resolve().parents[1] / "data"
FRAMEWORK_NAMES = {
    "iso_27001_2022": "ISO/IEC 27001:2022",
    "nist_csf_2_0": "NIST CSF 2.0",
    "cis_v8": "CIS Controls v8",
    "soc2": "SOC 2",
}
CREDIT = {"yes": 1.0, "partial": 0.5}


@lru_cache(maxsize=1)
def templates() -> dict:
    return json.loads((DATA / "policy_templates.json").read_text())


@lru_cache(maxsize=1)
def remediation() -> dict:
    return json.loads((DATA / "remediation.json").read_text())["actions"]


def _clean(value: str, limit: int = 120) -> str:
    """User-supplied details go into documents: one line, no markup, bounded length."""
    return re.sub(r"[\r\n\t<>#*_`\[\]|]+", " ", value).strip()[:limit]


@dataclass
class OrgDetails:
    org_name: str = "the Organisation"
    industry: str = ""
    framework: str = "iso_27001_2022"
    security_owner: str = "the Information Security Lead"
    it_owner: str = "the IT Manager"
    hr_owner: str = "HR"
    engineering_owner: str = "the Head of Engineering"
    privacy_owner: str = "the Data Protection Officer"
    bc_owner: str = "the Operations Manager"
    facilities_owner: str = "the Facilities Manager"
    ir_team: str = "the Information Security Lead, the IT Manager and a member of senior management"
    report_contact: str = "the IT service desk"
    effective_date: str = field(default_factory=lambda: date.today().isoformat())

    def values(self) -> dict[str, str]:
        v = {k: _clean(str(x), 200) for k, x in asdict(self).items()}
        if self.framework not in FRAMEWORK_NAMES:
            raise ValueError(f"framework must be one of {sorted(FRAMEWORK_NAMES)}")
        v["framework"] = FRAMEWORK_NAMES[self.framework]
        try:
            effective = date.fromisoformat(self.effective_date)
        except ValueError as exc:
            raise ValueError("effective_date must be YYYY-MM-DD") from exc
        v["review_date"] = (effective + timedelta(days=365)).isoformat()
        return v


def _fill(text: str, values: dict[str, str]) -> str:
    out = re.sub(r"\{(\w+)\}", lambda m: values.get(m.group(1), m.group(0)), text)
    return out[:1].upper() + out[1:]


def _references(control: dict, framework: str) -> list[str]:
    return list(control["mappings"].get(framework, []))


def template_coverage() -> list[dict]:
    """Per domain: share of controls with policy statements, and of mapped requirements referenced."""
    out = []
    for d in controls.library()["domains"]:
        cs = [c for c in controls.controls() if c["domain"] == d["id"]]
        stmts = templates()["domains"].get(d["id"], {}).get("statements", {})
        with_text = [c for c in cs if stmts.get(c["id"])]
        reqs = {(f, r) for c in cs for f, refs in c["mappings"].items() for r in refs}
        referenced = {(f, r) for c in with_text for f, refs in c["mappings"].items() for r in refs}
        out.append(
            {
                "domain": d["id"],
                "title": d["title"],
                "controls": len(cs),
                "controls_with_statements": len(with_text),
                "statements": sum(len(stmts.get(c["id"], [])) for c in cs),
                "mapped_requirements": len(reqs),
                "requirements_referenced": len(referenced),
            }
        )
    return out


def policy(domain: str, details: OrgDetails, labels: dict[str, str] | None = None) -> dict:
    """A policy for one domain as structured sections plus Markdown."""
    tpl = templates()["domains"].get(domain)
    if tpl is None:
        raise KeyError(domain)
    v = details.values()
    labels = labels or {}
    cs = [c for c in controls.controls() if c["domain"] == domain]
    statements = []
    for i, c in enumerate(cs, 1):
        refs = _references(c, details.framework)
        statements.append(
            {
                "number": f"4.{i}",
                "control_id": c["id"],
                "heading": c["title"],
                "requirements": [_fill(s, v) for s in tpl["statements"][c["id"]]],
                "references": refs,
            }
        )
    gaps = [
        {
            "control_id": c["id"],
            "status": labels.get(c["id"], "not assessed"),
            "action": remediation()[c["id"]]["action"],
        }
        for c in cs
        if CREDIT.get(labels.get(c["id"], ""), 0.0) < 1
    ]
    common = templates()["common"]
    doc = {
        "domain": domain,
        "title": f"{v['org_name']} {tpl['title']}",
        "sections": [
            {"heading": "1. Purpose", "paragraphs": [_fill(tpl["purpose"], v)]},
            {"heading": "2. Scope", "paragraphs": [_fill(tpl["scope"], v)]},
            {"heading": "3. Roles and responsibilities", "bullets": [_fill(r, v) for r in tpl["roles"]]},
            {"heading": "4. Policy statements", "statements": statements},
            {"heading": "5. Exceptions", "paragraphs": [_fill(common["exceptions"], v)]},
            {"heading": "6. Enforcement", "paragraphs": [_fill(common["enforcement"], v)]},
            {"heading": "7. Review", "paragraphs": [_fill(common["review"], v)]},
        ],
        "implementation_gaps": gaps,
        "framework": v["framework"],
        "status": "DRAFT - review before approval",
    }
    doc["markdown"] = policy_markdown(doc)
    doc["words"] = len(re.findall(r"\w+", doc["markdown"]))
    return doc


def policy_markdown(doc: dict) -> str:
    lines = [f"# {doc['title']}", "", f"*{doc['status']}*", ""]
    for s in doc["sections"]:
        lines += [f"## {s['heading']}", ""]
        lines += [p + "\n" for p in s.get("paragraphs", [])]
        lines += [f"- {b}" for b in s.get("bullets", [])]
        if s.get("bullets"):
            lines.append("")
        for st in s.get("statements", []):
            lines += [f"### {st['number']} {st['heading']}", ""]
            lines += [f"- {r}" for r in st["requirements"]]
            if st["references"]:
                lines += ["", f"*{doc['framework']}: {', '.join(st['references'])}*"]
            lines.append("")
    if doc["implementation_gaps"]:
        lines += [
            "## Annex A. Implementation gaps (from the assessment)",
            "",
            "| Control | Current status | Action to meet this policy |",
            "|---|---|---|",
        ]
        lines += [f"| {g['control_id']} | {g['status']} | {g['action']} |" for g in doc["implementation_gaps"]]
        lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------- tabletop exercises

STAGES = (
    ("Initial access", ("initial-access",)),
    ("Execution and persistence", ("execution", "persistence")),
    ("Privilege escalation and credential theft", ("credential-access", "privilege-escalation")),
    ("Discovery and lateral movement", ("lateral-movement", "discovery")),
    ("Objective", ("exfiltration", "impact", "collection")),
)

INJECTS = {
    "Initial access": "{time}: A user reports something unusual. Investigation later shows the attacker got in "
    "through {technique} ({tid}).",
    "Execution and persistence": "{time}: An endpoint shows activity nobody can explain. The attacker is running "
    "code and making sure they keep access, using {technique} ({tid}).",
    "Privilege escalation and credential theft": "{time}: An administrator account signs in from an unusual "
    "location. The attacker has gained higher privileges through {technique} ({tid}).",
    "Discovery and lateral movement": "{time}: Several servers record logins from a workstation that does not "
    "normally connect to them. The attacker is moving through the network with {technique} ({tid}).",
    "Objective": "{time}: The attacker reaches their goal using {technique} ({tid}). Customers or staff start to "
    "notice the effects.",
}

QUESTIONS = {
    "Initial access": [
        "How would we find out this had happened? Who would notice first?",
        "Who decides whether this is an incident, and how are they contacted out of hours?",
    ],
    "Execution and persistence": [
        "Which logs or tools would show this activity, and who is watching them?",
        "Can we isolate an affected machine quickly? Who has the authority to do it?",
    ],
    "Privilege escalation and credential theft": [
        "How quickly can we disable or reset a compromised privileged account?",
        "Which systems would we have to assume are compromised now?",
    ],
    "Discovery and lateral movement": [
        "What stops one compromised machine from reaching our most important systems?",
        "At what point do we bring in outside help (insurer, incident response firm, law enforcement)?",
    ],
    "Objective": [
        "Who must we notify, by when, and who approves the message?",
        "Can we restore the affected systems and data? How long would it take, and have we tested it?",
    ],
}

HOTWASH = [
    "What worked well in our response?",
    "Which decisions were hardest to make, and why?",
    "What will we change, who owns each change, and by when?",
]


def _groups_using(g: graph.Graph, t: str) -> set[str]:
    """Groups that use the technique or any of its sub-techniques."""
    out = set(g.technique_groups.get(t, ()))
    for sub, info in g.techniques.items():
        if info.get("parent") == t:
            out |= g.technique_groups.get(sub, set())
    return out


def attack_chain(labels: dict[str, str]) -> list[dict]:
    g = graph.load()
    status = g.technique_status(labels)
    chain = []
    used: set[str] = set()
    weight_of = {"exposed": 1.0, "partially_mitigated": 0.5, "mitigated": 0.2}
    for stage, tactics in STAGES:
        # Most-used technique, discounted when the organisation already mitigates it and
        # slightly when it belongs to the stage's secondary tactics.
        scored = {
            t: len(_groups_using(g, t))
            * weight_of[status[t]]
            * max((1.0, 0.8, 0.5)[i] for i, tac in enumerate(tactics) if tac in info["tactics"])
            for t, info in g.techniques.items()
            if info.get("parent") is None
            and set(info["tactics"]) & set(tactics)
            and status.get(t) in weight_of
            and t not in used
        }
        best = max(scored, key=lambda t: (scored[t], t)) if scored else None
        if best is None:
            continue
        used.add(best)
        mids = g.technique_mitigations.get(best, set())
        weight: dict[str, int] = {}
        for mid in mids:
            for cid in g.mitigation_controls.get(mid, ()):
                if CREDIT.get(labels.get(cid, ""), 0.0) < 1:
                    weight[cid] = weight.get(cid, 0) + 1
        missing = sorted(weight, key=lambda c: (-weight[c], c))
        chain.append(
            {
                "stage": stage,
                "technique": best,
                "name": g.techniques[best]["name"],
                "status": status[best],
                "groups": len(_groups_using(g, best)),
                "missing_controls": missing,
                "url": f"https://attack.mitre.org/techniques/{best}/",
            }
        )
    return chain


def tabletop(details: OrgDetails, labels: dict[str, str]) -> dict:
    v = details.values()
    g = graph.load()
    chain = attack_chain(labels)
    techniques = {c["technique"] for c in chain}
    group_hits = {gid: len(techniques & {t.split(".")[0] for t in grp["uses"]}) for gid, grp in g.groups.items()}
    similar = sorted(
        (gid for gid, n in group_hits.items() if n >= 2), key=lambda x: (-group_hits[x], g.groups[x]["name"])
    )
    modules = []
    for i, step in enumerate(chain):
        questions = list(QUESTIONS[step["stage"]])
        for cid in step["missing_controls"][:3]:
            c = controls.control(cid)
            questions.append(
                f"Our assessment recorded {cid} ({c['title'].lower()}) as '{labels.get(cid, 'not assessed')}'. "
                "Would it have stopped or revealed this step? What would it take to put it in place?"
            )
        modules.append(
            {
                "module": i + 1,
                "stage": step["stage"],
                "inject": INJECTS[step["stage"]].format(
                    time=["Day 1, 09:15", "Day 1, 14:30", "Day 2, 08:05", "Day 2, 16:40", "Day 3, 07:30"][i],
                    technique=step["name"],
                    tid=step["technique"],
                ),
                "technique": step,
                "discussion_questions": questions,
            }
        )
    doc = {
        "title": f"{v['org_name']} tabletop exercise: {' → '.join(s['name'] for s in chain)}",
        "objectives": [
            f"Test {v['org_name']}'s incident response plan against an attack built from the techniques it is "
            "currently least protected against.",
            "Confirm who makes which decisions, and how quickly, at each stage of an incident.",
            "Agree owners and dates for the gaps the discussion exposes.",
        ],
        "participants": [
            v["security_owner"],
            v["it_owner"],
            v["privacy_owner"],
            "a member of senior management",
            "a facilitator and a note-taker",
        ],
        "assumptions": [
            "The scenario is fictional and built from MITRE ATT&CK;"
            " any resemblance to a real incident is coincidental.",
            "There is no hidden agenda: the aim is to find gaps, not to assess individuals.",
            "Answer as the organisation is today, not as it is planned to be.",
        ],
        "scenario": "An attacker targets "
        + (f"a {v['industry']} organisation such as " if v["industry"] else "")
        + f"{v['org_name']}. Each module adds an inject; discuss the questions before moving on.",
        "threat_context": [
            {"group": g.groups[gid]["name"], "id": gid, "techniques_in_scenario": group_hits[gid]}
            for gid in similar[:5]
        ],
        "modules": modules,
        "hotwash": HOTWASH,
        "references": [s["url"] for s in chain]
        + ["https://www.cisa.gov/resources-tools/services/cisa-tabletop-exercise-packages"],
        "duration_minutes": 30 + 20 * len(modules),
    }
    doc["markdown"] = tabletop_markdown(doc)
    doc["words"] = len(re.findall(r"\w+", doc["markdown"]))
    return doc


def tabletop_markdown(doc: dict) -> str:
    lines = [f"# {doc['title']}", "", f"Duration: about {doc['duration_minutes']} minutes", "", "## Objectives", ""]
    lines += [f"- {o}" for o in doc["objectives"]]
    lines += ["", "## Participants", ""] + [f"- {p}" for p in doc["participants"]]
    lines += ["", "## Assumptions", ""] + [f"- {a}" for a in doc["assumptions"]]
    lines += ["", "## Scenario", "", doc["scenario"], ""]
    if doc["threat_context"]:
        lines += ["Known threat groups that use several techniques in this scenario: "]
        lines += [
            f"- {t['group']} ({t['id']}): {t['techniques_in_scenario']} of the techniques"
            for t in doc["threat_context"]
        ]
        lines.append("")
    for m in doc["modules"]:
        t = m["technique"]
        lines += [
            f"## Module {m['module']}: {m['stage']}",
            "",
            f"**Inject.** {m['inject']}",
            "",
            f"ATT&CK: [{t['technique']} {t['name']}]({t['url']}), used by {t['groups']} known groups; "
            f"status in your assessment: {t['status'].replace('_', ' ')}.",
            "",
            "Discussion questions:",
            "",
        ]
        lines += [f"{i}. {q}" for i, q in enumerate(m["discussion_questions"], 1)]
        lines.append("")
    lines += ["## Hotwash", ""] + [f"- {h}" for h in doc["hotwash"]]
    lines += ["", "## References", ""] + [f"- {r}" for r in doc["references"]] + [""]
    return "\n".join(lines)


# ---------------------------------------------------------------- export


def to_docx(markdown: str) -> bytes:
    """A Word document from the generated Markdown (headings, bullets, numbered items, tables, text)."""
    from docx import Document

    document = Document()
    rows: list[list[str]] = []

    def flush_table() -> None:
        if not rows:
            return
        table = document.add_table(rows=len(rows), cols=len(rows[0]))
        table.style = "Table Grid"
        for r, row in enumerate(rows):
            for c, cell in enumerate(row):
                table.cell(r, c).text = cell
        rows.clear()

    for line in markdown.splitlines():
        if line.startswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if not all(set(c) <= {"-"} for c in cells):
                rows.append(cells)
            continue
        flush_table()
        text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", line).replace("**", "").strip("*")
        if line.startswith("### "):
            document.add_heading(text[4:], level=3)
        elif line.startswith("## "):
            document.add_heading(text[3:], level=2)
        elif line.startswith("# "):
            document.add_heading(text[2:], level=1)
        elif line.startswith("- "):
            document.add_paragraph(text[2:], style="List Bullet")
        elif re.match(r"^\d+\. ", line):
            document.add_paragraph(text.split(". ", 1)[1], style="List Number")
        elif text.strip():
            document.add_paragraph(text)
    flush_table()
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def reset() -> None:
    templates.cache_clear()
    remediation.cache_clear()


# ---------------------------------------------------------------- records and metrics


def record(tenant_id: str, kind: str, domain: str | None, words: int) -> int:
    from app.db import session_scope
    from app.models import GeneratedDocument

    with session_scope() as session:
        row = GeneratedDocument(tenant_id=tenant_id, kind=kind, domain=domain, words=words)
        session.add(row)
        session.flush()
        return row.id


def review(tenant_id: str, document_id: int, rating: int, hours_to_draft: float | None) -> None:
    from datetime import UTC, datetime

    from app.db import session_scope
    from app.models import GeneratedDocument

    with session_scope() as session:
        row = session.get(GeneratedDocument, document_id)
        if row is None or row.tenant_id != tenant_id:
            raise KeyError(document_id)
        row.rating, row.hours_to_draft, row.reviewed_at = rating, hours_to_draft, datetime.now(UTC)


def metrics(tenant_id: str) -> dict:
    """Generated documents, reviewers' ratings (1-5) and their estimates of drafting time saved."""
    from sqlalchemy import select

    from app.db import session_scope
    from app.models import GeneratedDocument

    with session_scope() as session:
        rows = session.scalars(select(GeneratedDocument).where(GeneratedDocument.tenant_id == tenant_id)).all()
        rated = [r.rating for r in rows if r.rating is not None]
        hours = [r.hours_to_draft for r in rows if r.hours_to_draft is not None]
        return {
            "policies_generated": sum(r.kind == "policy" for r in rows),
            "exercises_generated": sum(r.kind == "tabletop" for r in rows),
            "domains_with_policy": sorted({r.domain for r in rows if r.kind == "policy" and r.domain}),
            "reviews": len(rated),
            "mean_rating": round(sum(rated) / len(rated), 2) if rated else None,
            "estimated_drafting_hours_saved": round(sum(hours), 1) if hours else None,
        }
