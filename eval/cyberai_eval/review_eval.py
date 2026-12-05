"""Feature 17: is the grader's confidence good enough to route answers to human review?

On the hand-written held-out answers (never used for tuning):

* **Calibration.** Accuracy per confidence band, and expected calibration error
  (ECE). If confidence is calibrated, a reviewer who checks low-confidence
  grades first finds most errors early.
* **Review routing.** For each review threshold t, analysts review every grade
  with confidence < t. Measured: the share of grades reviewed, the share of
  grading errors caught, and the accuracy after review (reviewers assumed
  correct).
* **Explanations.** Share of grades that come with at least one reasoning cue.

Override and acceptance rates come from real reviewers (``GET /review/metrics``)
and are not simulated.

    python -m cyberai_eval.review_eval --strategies rules cascade --out reports/review.json
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from cyberai_eval.answers import load_answers
from cyberai_eval.paths import HELDOUT_ANSWERS_PATH
from cyberai_eval.systems import API_DIR  # noqa: F401  (puts the API on sys.path)

BANDS = (0.0, 0.6, 0.7, 0.8, 0.9, 1.01)
THRESHOLDS = (0.6, 0.7, 0.8, 0.9, 1.01)


def graded(rows: list[dict], strategy: str) -> list[dict]:
    from app.services import grading

    out = []
    for r in rows:
        g = grading.grade(r["question"], r["answer"], strategy=strategy)
        out.append({"gold": r["label"], "label": g.label, "confidence": g.confidence, "cues": len(g.cues)})
    return out


def calibration(items: list[dict]) -> dict:
    bands, ece = [], 0.0
    for lo, hi in zip(BANDS, BANDS[1:], strict=False):
        sel = [x for x in items if lo <= x["confidence"] < hi]
        if not sel:
            continue
        acc = sum(x["label"] == x["gold"] for x in sel) / len(sel)
        conf = sum(x["confidence"] for x in sel) / len(sel)
        ece += len(sel) / len(items) * abs(acc - conf)
        bands.append({"band": f"{lo:.1f}-{min(hi, 1.0):.1f}", "n": len(sel), "accuracy": acc, "mean_confidence": conf})
    return {"bands": bands, "ece": ece}


def routing(items: list[dict]) -> list[dict]:
    errors = [x for x in items if x["label"] != x["gold"]]
    out = []
    for t in THRESHOLDS:
        reviewed = [x for x in items if x["confidence"] < t]
        caught = [x for x in errors if x["confidence"] < t]
        rest = [x for x in items if x["confidence"] >= t]
        out.append(
            {
                "threshold": t,
                "reviewed_share": len(reviewed) / len(items),
                "errors_caught": len(caught) / len(errors) if errors else None,
                "accuracy_after_review": 1 - (len(errors) - len(caught)) / len(items),
                "accuracy_not_reviewed": sum(x["label"] == x["gold"] for x in rest) / len(rest) if rest else None,
            }
        )
    return out


def evaluate(strategy: str) -> dict:
    rows = load_answers(HELDOUT_ANSWERS_PATH)
    started = time.perf_counter()
    items = graded(rows, strategy)
    return {
        "strategy": strategy,
        "answers": len(items),
        "accuracy": sum(x["label"] == x["gold"] for x in items) / len(items),
        "with_reasoning": sum(x["cues"] > 0 for x in items) / len(items),
        "calibration": calibration(items),
        "routing": routing(items),
        "seconds": time.perf_counter() - started,
    }


def to_markdown(results: list[dict], deployed: float) -> str:
    pct = lambda x: "n/a" if x is None else f"{x:.1%}"  # noqa: E731
    lines = ["# Human review: confidence, routing and explanations", ""]
    for r in results:
        lines += [
            f"## {r['strategy']} grader ({r['answers']} hand-written held-out answers)",
            "",
            f"Accuracy {pct(r['accuracy'])}; grades with at least one reasoning cue {pct(r['with_reasoning'])}; "
            f"expected calibration error {r['calibration']['ece']:.3f}.",
            "",
            "| Confidence | Answers | Accuracy | Mean confidence |",
            "|---|---|---|---|",
        ]
        lines += [
            f"| {b['band']} | {b['n']} | {pct(b['accuracy'])} | {b['mean_confidence']:.2f} |"
            for b in r["calibration"]["bands"]
        ]
        lines += [
            "",
            "| Review grades with confidence below | Share reviewed | Errors caught | Accuracy after review | "
            "Accuracy of grades not reviewed |",
            "|---|---|---|---|---|",
        ]
        for x in r["routing"]:
            t = "all (1.0)" if x["threshold"] > 1 else f"{x['threshold']}"
            if abs(x["threshold"] - deployed) < 1e-9:
                t += " (deployed)"
            lines.append(
                f"| {t} | {pct(x['reviewed_share'])} | {pct(x['errors_caught'])} | {pct(x['accuracy_after_review'])} | "
                f"{pct(x['accuracy_not_reviewed'])} |"
            )
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--strategies", nargs="+", default=["rules"], choices=("rules", "cascade", "llm"))
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    from app.config import get_settings

    results = [evaluate(s) for s in a.strategies]
    md = to_markdown(results, get_settings().grader_confidence_threshold)
    print(md)
    if a.out:
        a.out.write_text(json.dumps(results, indent=2) + "\n")
        a.out.with_suffix(".md").write_text(md)


if __name__ == "__main__":
    main()
