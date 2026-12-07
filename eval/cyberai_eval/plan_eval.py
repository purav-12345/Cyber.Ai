"""Feature 9: does the remediation plan's order get more done per hour than a flat list?

For every held-out synthetic organisation, its true control states give the
answers. Each ordering of the open actions is followed until an effort budget
(hours, from ``api/app/data/remediation.json``) runs out, stopping at the first
action that no longer fits. Measured at 40, 80 and 160 hours:

* readiness score points gained (0-100 scale),
* share of expected annual loss removed (FAIR, illustrative scenarios),
* ATT&CK techniques taken out of "exposed".

Orderings: the plan (``balanced``, ``score``, ``risk``); the flat list the app
showed before (every open control in questionnaire order); and random order
(mean of 5 seeds). Effort figures are the same estimates for every ordering, so
this measures ordering, not the accuracy of the estimates.

    python -m cyberai_eval.plan_eval --split holdout --out reports/plan.json
"""

from __future__ import annotations

import argparse
import json
import random
import time
from pathlib import Path

from cyberai_eval import metrics as m
from cyberai_eval import synth
from cyberai_eval.run import SPLITS, SYNTH_DIR
from cyberai_eval.tasks import STATE_TO_LABEL

BUDGETS = (40, 80, 160)
SIMULATIONS = 2000


def _prefix(order: list[str], hours: dict[str, float], budget: float) -> list[str]:
    done, used = [], 0.0
    for cid in order:
        if used + hours[cid] > budget:
            break
        done.append(cid)
        used += hours[cid]
    return done


def evaluate(docs: list[dict], seeds: int = 5) -> dict:
    from app.services import controls, plan

    library_order = [c["id"] for c in controls.controls()]
    results: dict[str, dict[int, dict[str, list[float]]]] = {}
    per_action_gain, quick_wins, qw_hours, qw_gain = [], [], [], []
    started = time.perf_counter()
    for doc in docs:
        labels = {cid: STATE_TO_LABEL[s] for cid, s in doc["control_states"].items()}
        ctx = plan._Context(SIMULATIONS)
        base_score, base_eal, base_exposed = plan.score(labels)[0], ctx.eal(labels), ctx.exposed(labels)
        orders: dict[str, list[list[str]]] = {}
        hours: dict[str, float] = {}
        for rank_by in plan.RANKINGS:
            p = plan.build(labels, simulations=SIMULATIONS, rank_by=rank_by)
            orders[f"plan-{rank_by}"] = [[a["control_id"] for a in p["actions"]]]
            hours.update({a["control_id"]: a["hours"] for a in p["actions"]})
            if rank_by == "balanced":
                per_action_gain.extend(a["score_gain"] for a in p["actions"])
                wins = [a for a in p["actions"] if a["category"] == "quick win"]
                quick_wins.append(len(wins))
                qw_hours.append(sum(a["hours"] for a in wins))
                qw_gain.append(sum(a["score_gain"] for a in wins))
        open_ids = orders["plan-balanced"][0]
        orders["flat-list"] = [[c for c in library_order if c in set(open_ids)]]
        orders["random"] = [random.Random(s).sample(open_ids, len(open_ids)) for s in range(seeds)]
        for name, variants in orders.items():
            for budget in BUDGETS:
                cell = results.setdefault(name, {}).setdefault(budget, {"score": [], "loss": [], "techniques": []})
                vals = {"score": [], "loss": [], "techniques": []}
                for order in variants:
                    after = {**labels, **dict.fromkeys(_prefix(order, hours, budget), "yes")}
                    vals["score"].append(plan.score(after)[0] - base_score)
                    vals["loss"].append((base_eal - ctx.eal(after)) / base_eal if base_eal else 0.0)
                    vals["techniques"].append(base_exposed - ctx.exposed(after))
                for k, v in vals.items():
                    cell[k].append(m.mean(v))
    return {
        "n_docs": len(docs),
        "budgets_hours": list(BUDGETS),
        "simulations": SIMULATIONS,
        "mean_score_gain_per_action": m.mean(per_action_gain),
        "quick_wins_per_org": m.mean(quick_wins),
        "quick_wins_hours": m.mean(qw_hours),
        "quick_wins_score_gain": m.mean(qw_gain),
        "orderings": {
            name: {str(b): {k: m.mean(v) for k, v in cell.items()} for b, cell in by_budget.items()}
            for name, by_budget in results.items()
        },
        "seconds_per_org": (time.perf_counter() - started) / max(len(docs), 1),
    }


def to_markdown(r: dict) -> str:
    lines = [
        "# Remediation plan: progress per hour of effort",
        "",
        f"{r['n_docs']} organisations. Mean projected score gain per action: {r['mean_score_gain_per_action']:.2f} "
        f"points. Quick wins per organisation: {r['quick_wins_per_org']:.1f}, worth "
        f"{r['quick_wins_score_gain']:.1f} points for {r['quick_wins_hours']:.0f} hours.",
        "",
        "| Ordering | " + " | ".join(f"{b} h: score / loss cut / techniques" for b in r["budgets_hours"]) + " |",
        "|---|" + "---|" * len(r["budgets_hours"]),
    ]
    for name, by_budget in r["orderings"].items():
        cells = [
            f"+{v['score']:.1f} / {v['loss']:.0%} / {v['techniques']:.0f}"
            for v in (by_budget[str(b)] for b in r["budgets_hours"])
        ]
        lines.append(f"| {name} | " + " | ".join(cells) + " |")
    return "\n".join(lines + [""])


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--split", default="holdout", choices=SPLITS)
    p.add_argument("--limit-docs", type=int)
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    first, last, _ = SPLITS[a.split]
    docs = synth.load_corpus(SYNTH_DIR)[first:last][: a.limit_docs]
    report = evaluate(docs)
    md = to_markdown(report)
    print(md)
    if a.out:
        a.out.write_text(json.dumps(report, indent=2) + "\n")
        a.out.with_suffix(".md").write_text(md)


if __name__ == "__main__":
    main()
