"""Feature 29: does the live override-rate metric track grading accuracy, per model?

Replays the 118 hand-written held-out answers through the API (``POST /answer``
with the answer's control) and has a "reviewer" who knows the true label
review every grade (``POST /review/{control}``): accept when the AI label is
right, override with the true label when it is wrong. Then reads
``cyberai_review_decisions_total`` from ``GET /metrics``.

If monitoring works, each model's override rate on ``/metrics`` equals its
error rate on the answers it graded, measured directly from the same grades.
The replay is an evaluation, not production traffic: real reviewers see mostly
low-confidence grades (feature 17), so live override rates will be higher than
these.

Arms: the rules grader alone (``ENABLE_LLM_GRADER=0``) and the production
cascade (rules, then the local 1.5B model when the rules are not confident).

    python -m cyberai_eval.override_monitor_eval --out reports/override-monitoring.json
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import tempfile
import time
from collections import defaultdict
from pathlib import Path

from cyberai_eval.answers import load_answers
from cyberai_eval.paths import HELDOUT_ANSWERS_PATH
from cyberai_eval.systems import API_DIR  # noqa: F401  (puts the API on sys.path)

METRIC = "cyberai_review_decisions_total"


def _samples() -> dict[tuple[str, str], float]:
    """(model, decision) -> count, summed over AI labels, from the Prometheus registry."""
    from app import telemetry

    out: dict[tuple[str, str], float] = defaultdict(float)
    for family in telemetry.REGISTRY.collect():
        for s in family.samples:
            if s.name == METRIC:
                out[(s.labels["model"], s.labels["decision"])] += s.value
    return out


def replay(arm: str, llm: bool) -> dict:
    from fastapi.testclient import TestClient

    os.environ.update(
        {
            "AUTH_DISABLED": "1",
            "RATE_LIMIT_PER_MINUTE": "1000000",
            "DATA_DIR": tempfile.mkdtemp(prefix="override-"),
            "ENABLE_LLM_GRADER": "1" if llm else "0",
            "ENABLE_LLM": "0",  # canned follow-up questions: the follow-up writer is not under test
            "METRICS_TOKEN": "override-eval",  # /metrics is off without a token
        }
    )
    from app import db
    from app.config import get_settings
    from app.main import app

    get_settings.cache_clear()
    db.reset()
    client = TestClient(app)
    answers = load_answers(HELDOUT_ANSWERS_PATH)
    before = _samples()
    graded: dict[str, list[bool]] = defaultdict(list)  # model -> AI label correct?
    review_ms, answer_ms = [], []
    for a in answers:
        t = time.perf_counter()
        r = client.post(
            "/answer", json={"question": a["question"], "answer": a["answer"], "control_id": a["control_id"]}
        )
        answer_ms.append(1000 * (time.perf_counter() - t))
        r.raise_for_status()
        grade = r.json()["grade"]
        model = grade["method"] if grade["method"] != "local_llm" else _llm_model()
        right = grade["label"] == a["label"]
        graded[model].append(right)
        body = {"decision": "accepted"} if right else {"decision": "overridden", "label": a["label"]}
        t = time.perf_counter()
        client.post(f"/review/{a['control_id']}", json=body).raise_for_status()
        review_ms.append(1000 * (time.perf_counter() - t))
    after = _samples()
    metrics_text = client.get("/metrics", headers={"Authorization": "Bearer override-eval"}).text
    per_model = {}
    for model, right in sorted(graded.items()):
        over = after[(model, "overridden")] - before[(model, "overridden")]
        acc = after[(model, "accepted")] - before[(model, "accepted")]
        per_model[model] = {
            "grades": len(right),
            "error_rate_measured_directly": round(1 - sum(right) / len(right), 4),
            "override_rate_from_metrics": round(over / (over + acc), 4) if over + acc else None,
            "decisions_counted": int(over + acc),
        }
    total_right = [x for v in graded.values() for x in v]
    return {
        "arm": arm,
        "answers": len(answers),
        "accuracy": round(sum(total_right) / len(total_right), 4),
        "per_model": per_model,
        "metric_exposed": f"{METRIC}{{" in metrics_text,
        "review_post_ms_median": round(statistics.median(review_ms), 2),
        "answer_post_ms_median": round(statistics.median(answer_ms), 1),
        "review_api": client.get("/review/metrics").json()["override_rate_by_model"],
    }


def _llm_model() -> str:
    from app.services.grading import local_llm

    return local_llm.model_name()


def to_markdown(r: dict) -> str:
    lines = [
        "# Reviewer-override monitoring (feature 29)",
        "",
        "Replay of the 118 hand-written held-out answers: every grade reviewed by a reviewer who knows the "
        "true label. The override rate read from `/metrics` should equal the error rate measured directly.",
        "",
        "| Arm | Model | Grades | Error rate (direct) | Override rate (/metrics) |",
        "|---|---|---|---|---|",
    ]
    for arm in r["arms"]:
        for model, m in arm["per_model"].items():
            lines.append(
                f"| {arm['arm']} | `{model}` | {m['grades']} | {m['error_rate_measured_directly']:.1%} | "
                f"{m['override_rate_from_metrics']:.1%} |"
            )
    lines += ["", "| Arm | Overall accuracy | Median `POST /review` | Median `POST /answer` |", "|---|---|---|---|"]
    lines += [
        f"| {a['arm']} | {a['accuracy']:.1%} | {a['review_post_ms_median']} ms | {a['answer_post_ms_median']} ms |"
        for a in r["arms"]
    ]
    return "\n".join(lines) + "\n"


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path)
    p.add_argument("--rules-only", action="store_true", help="skip the cascade arm (no local LLM)")
    a = p.parse_args()
    arms = [replay("rules grader", llm=False)]
    if not a.rules_only:
        arms.append(replay("cascade (production)", llm=True))
    report = {"arms": arms}
    md = to_markdown(report)
    print(md)
    if a.out:
        a.out.write_text(json.dumps(report, indent=2) + "\n")
        a.out.with_suffix(".md").write_text(md)


if __name__ == "__main__":
    main()
