"""Prioritised remediation plan with a what-if simulator (feature 9).

Every control not fully in place becomes an action, scored on:

* **score gain**: points (0-100) the overall readiness score gains when the
  control is in place. Readiness is linear in each control's credit, so gains
  add up: the plan's projected score after each step is their running total.
* **expected annual loss reduction** from the FAIR simulation (feature 8),
* **ATT&CK techniques closed**: techniques that go from exposed to (partially)
  mitigated (feature 7),
* **effort**: hours of internal staff time (``data/remediation.json``, Cyber.AI's
  own estimates; overridable per request).

Actions are ordered by value per hour of effort. ``rank_by``: ``score`` (readiness
points, as Microsoft Secure Score ranks), ``risk`` (expected loss reduction) or
``balanced`` (default: each normalised to the largest single-action value, weighted
equally, so compliance paperwork does not crowd out controls that cut loss).
Quick wins are low-effort actions whose value is at least the median value.
"""

from __future__ import annotations

import csv
import io
import json
import statistics
from functools import lru_cache
from pathlib import Path

from app.services import controls, graph
from app.services.risk import fair

DATA = Path(__file__).resolve().parents[1] / "data" / "remediation.json"
CREDIT = {"yes": 1.0, "partial": 0.5}
SIMULATIONS = 4000


@lru_cache(maxsize=1)
def catalogue() -> dict:
    return json.loads(DATA.read_text())


def score(labels: dict[str, str]) -> tuple[float, list[dict]]:
    """Overall score (mean framework readiness, 0-100) and the per-framework readiness."""
    frameworks = controls.readiness("what-if", responses={c: {"label": lab} for c, lab in labels.items()})
    return 100 * sum(f["readiness"] for f in frameworks) / len(frameworks), frameworks


def _hours(cid: str, overrides: dict[str, float]) -> float:
    if cid in overrides:
        return float(overrides[cid])
    lo, hi = catalogue()["actions"][cid]["hours"]
    return (lo + hi) / 2


class _Context:
    """Shared state for a plan and its what-ifs: one simulation, so loss differences are exact."""

    def __init__(self, simulations: int = SIMULATIONS) -> None:
        self.sim = fair.Simulation(fair.default_scenarios(), n=simulations)
        self.graph = graph.load()

    def eal(self, labels: dict[str, str]) -> float:
        return float(self.sim.annual_losses(labels).sum(axis=1).mean())

    def exposed(self, labels: dict[str, str]) -> int:
        return sum(s == "exposed" for s in self.graph.technique_status(labels).values())


RANKINGS = ("balanced", "score", "risk")


def build(
    labels: dict[str, str],
    overrides: dict[str, float] | None = None,
    simulations: int = SIMULATIONS,
    rank_by: str = "balanced",
) -> dict:
    if rank_by not in RANKINGS:
        raise ValueError(f"rank_by must be one of {RANKINGS}")
    overrides = overrides or {}
    for cid in overrides:
        controls.control(cid)  # validates
    ctx = _Context(simulations)
    base_score, _ = score(labels)
    base_eal, base_exposed = ctx.eal(labels), ctx.exposed(labels)
    actions = []
    for c in controls.controls():
        cid = c["id"]
        if CREDIT.get(labels.get(cid, ""), 0.0) >= 1:
            continue
        fixed = {**labels, cid: "yes"}
        entry = catalogue()["actions"][cid]
        hours = _hours(cid, overrides)
        gain = score(fixed)[0] - base_score
        actions.append(
            {
                "control_id": cid,
                "domain": c["domain"],
                "title": c["title"],
                "action": entry["action"],
                "current": labels.get(cid, "unanswered"),
                "effort": entry["effort"] if cid not in overrides else _tier(hours),
                "kind": entry["kind"],
                "hours": hours,
                "score_gain": round(gain, 3),
                "eal_reduction": round(base_eal - ctx.eal(fixed), 2),
                "techniques_closed": base_exposed - ctx.exposed(fixed),
                "points_per_hour": round(gain / hours, 4) if hours else gain,
            }
        )
    max_gain = max((a["score_gain"] for a in actions), default=0) or 1.0
    max_eal = max((a["eal_reduction"] for a in actions), default=0) or 1.0
    for a in actions:
        g, r = a["score_gain"] / max_gain, max(a["eal_reduction"], 0) / max_eal
        a["value"] = round({"score": g, "risk": r, "balanced": (g + r) / 2}[rank_by], 4)
        a["value_per_hour"] = a["value"] / a["hours"] if a["hours"] else a["value"]
    median_value = statistics.median(a["value"] for a in actions) if actions else 0.0
    for a in actions:
        high = a["value"] >= median_value and a["value"] > 0
        a["category"] = (
            ("quick win" if a["effort"] == "low" else "major project")
            if high
            else ("fill-in" if a["effort"] == "low" else "deprioritise")
        )
    actions.sort(key=lambda a: (-a["value_per_hour"], -a["score_gain"], a["control_id"]))
    done, hours = dict(labels), 0.0
    for i, a in enumerate(actions, 1):
        done[a["control_id"]] = "yes"
        hours += a["hours"]
        a.update(rank=i, projected_score=round(score(done)[0], 2), cumulative_hours=hours)
    return {
        "score": round(base_score, 2),
        "expected_annual_loss": round(base_eal, 2),
        "exposed_techniques": base_exposed,
        "actions": actions,
        "quick_wins": [a["control_id"] for a in actions if a["category"] == "quick win"],
        "max_score": round(score({**labels, **{a["control_id"]: "yes" for a in actions}})[0], 2),
        "effort_note": catalogue()["note"],
        "simulations": simulations,
        "rank_by": rank_by,
    }


def _tier(hours: float) -> str:
    return "low" if hours <= 24 else "medium" if hours <= 80 else "high"


def simulate(
    labels: dict[str, str],
    completed: list[str],
    overrides: dict[str, float] | None = None,
    simulations: int = SIMULATIONS,
) -> dict:
    """Projected score, readiness, expected loss and exposure if ``completed`` actions are done."""
    for cid in completed:
        controls.control(cid)
    ctx = _Context(simulations)
    after = {**labels, **dict.fromkeys(completed, "yes")}
    before_score, _ = score(labels)
    after_score, frameworks = score(after)
    return {
        "completed": sorted(set(completed)),
        "score_before": round(before_score, 2),
        "score_after": round(after_score, 2),
        "frameworks": [
            {"framework": f["framework"], "name": f["name"], "readiness": f["readiness"]} for f in frameworks
        ],
        "expected_annual_loss_before": round(ctx.eal(labels), 2),
        "expected_annual_loss_after": round(ctx.eal(after), 2),
        "exposed_techniques_before": ctx.exposed(labels),
        "exposed_techniques_after": ctx.exposed(after),
        "hours": sum(_hours(c, overrides or {}) for c in set(completed) if CREDIT.get(labels.get(c, ""), 0) < 1),
    }


def issue(action: dict) -> dict:
    """A ticket for one action (GitHub issue fields; also used for the Jira CSV)."""
    body = "\n".join(
        [
            action["action"] + ".",
            "",
            f"- Control: {action['control_id']} ({action['title']})",
            f"- Current answer: {action['current']}",
            f"- Projected score gain: +{action['score_gain']:.1f} points",
            f"- Expected annual loss reduction (illustrative scenarios): ${action['eal_reduction']:,.0f}",
            f"- ATT&CK techniques closed: {action['techniques_closed']}",
            f"- Estimated effort: {action['effort']} (~{action['hours']:.0f} hours, {action['kind']})",
            "",
            "Generated by Cyber.AI's remediation plan.",
        ]
    )
    return {
        "title": f"[{action['control_id']}] {action['action']}",
        "body": body,
        "labels": ["security", f"domain:{action['domain']}", action["category"].replace(" ", "-")],
    }


def jira_csv(actions: list[dict]) -> str:
    """CSV for Jira's external-system import (Summary, Description, Priority, Labels)."""
    priority = {"quick win": "High", "major project": "High", "fill-in": "Medium", "deprioritise": "Low"}
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Summary", "Description", "Issue Type", "Priority", "Labels", "Original Estimate"])
    for a in actions:
        t = issue(a)
        labels = " ".join(lab.replace(":", "-") for lab in t["labels"])
        w.writerow([t["title"], t["body"], "Task", priority[a["category"]], labels, f"{a['hours']:.0f}h"])
    return out.getvalue()


def reset() -> None:
    catalogue.cache_clear()


def record_exports(tenant_id: str, items: list[tuple[str, str | None]], target: str) -> int:
    from app.db import session_scope
    from app.models import PlanExport

    controls.ensure_seeded()
    with session_scope() as session:
        for cid, ref in items:
            controls.control(cid)
            session.add(PlanExport(tenant_id=tenant_id, control_id=cid, target=target, reference=ref))
    return len(items)


def metrics(tenant_id: str, labels: dict[str, str]) -> dict:
    """Feature 9 metrics for one organisation.

    * ``exported_share``: open recommendations exported as tickets at least once
    * ``hours_to_first_fix``: from the first answer to the first control re-answered
      "yes" after an earlier answer that was not "yes" (None until that happens)
    """
    from sqlalchemy import select

    from app.db import session_scope
    from app.models import ControlResponse, PlanExport

    with session_scope() as session:
        exported = set(session.scalars(select(PlanExport.control_id).where(PlanExport.tenant_id == tenant_id)))
        history = session.execute(
            select(ControlResponse.control_id, ControlResponse.label, ControlResponse.created_at)
            .where(ControlResponse.tenant_id == tenant_id)
            .order_by(ControlResponse.id)
        ).all()
    open_actions = {c["id"] for c in controls.controls() if CREDIT.get(labels.get(c["id"], ""), 0.0) < 1}
    first_fix, seen_gap = None, set()
    for cid, label, at in history:
        if label != "yes":
            seen_gap.add(cid)
        elif cid in seen_gap:
            first_fix = at
            break
    hours = (first_fix - history[0][2]).total_seconds() / 3600 if first_fix else None
    return {
        "open_recommendations": len(open_actions),
        "exported": len(exported & open_actions),
        "exported_share": len(exported & open_actions) / len(open_actions) if open_actions else 0.0,
        "exported_total": len(exported),
        "hours_to_first_fix": round(hours, 2) if hours is not None else None,
    }
