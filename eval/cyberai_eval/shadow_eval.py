"""Feature 30: what shadow grading reports, and what it costs the live request.

Replays the 118 hand-written held-out answers through the API as
override_monitor_eval does (a reviewer who knows the true label reviews every
grade), with the production cascade grading on the q4_k_m model. Two arms:

* ``shadow off``: production only (before feature 30).
* ``shadow on``: a q5_k_m challenger grades every answer the production model
  graded, in a background thread, after the response is sent.

Reports ``GET /review/shadow`` (agreement and both models' accuracy on the
reviewed answers), the accuracy of each model measured directly from the gold
labels, the ``POST /answer`` latency in both arms, and dropped shadow grades.
The challenger runs on the same 4 CPUs as production, so the latency cost here
is an upper bound for a server with spare cores.

    python -m cyberai_eval.shadow_eval --out reports/shadow.json
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import tempfile
import time
from pathlib import Path

from cyberai_eval.answers import load_answers
from cyberai_eval.paths import HELDOUT_ANSWERS_PATH
from cyberai_eval.systems import API_DIR  # noqa: F401  (puts the API on sys.path)

CHALLENGER = "qwen2.5-1.5b-instruct-q5_k_m.gguf"


def _pct(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))]


def replay(shadow: bool) -> dict:
    from fastapi.testclient import TestClient

    os.environ.update(
        {
            "AUTH_DISABLED": "1",
            "RATE_LIMIT_PER_MINUTE": "1000000",
            "DATA_DIR": tempfile.mkdtemp(prefix="shadow-"),
            "ENABLE_LLM": "0",
            "GRADE_CACHE_SIZE": "0",  # the second arm must not reuse the first arm's grades
            "SHADOW_GRADER_MODEL_FILE": CHALLENGER if shadow else "",
        }
    )
    from app import db
    from app.config import get_settings
    from app.main import app
    from app.services import shadow as shadow_mod
    from app.services.grading import local_llm

    get_settings.cache_clear()
    db.reset()
    local_llm.reset()
    client = TestClient(app)
    local_llm.load_model()  # model loading is not part of a request
    if shadow:
        local_llm.load_shadow()
    answers = load_answers(HELDOUT_ANSWERS_PATH)
    answer_ms, methods = [], {}
    started = time.perf_counter()
    for a in answers:
        t = time.perf_counter()
        r = client.post(
            "/answer", json={"question": a["question"], "answer": a["answer"], "control_id": a["control_id"]}
        )
        answer_ms.append(1000 * (time.perf_counter() - t))
        r.raise_for_status()
        grade = r.json()["grade"]
        right = grade["label"] == a["label"]
        methods.setdefault(grade["method"], []).append(right)
        body = {"decision": "accepted"} if right else {"decision": "overridden", "label": a["label"]}
        client.post(f"/review/{a['control_id']}", json=body).raise_for_status()
    replay_s = time.perf_counter() - started
    shadow_mod.wait_idle(timeout=3600)
    drained_s = time.perf_counter() - started
    out = {
        "shadow": shadow,
        "answers": len(answers),
        "answer_ms_median": round(statistics.median(answer_ms)),
        "answer_ms_p95": round(_pct(answer_ms, 0.95)),
        "replay_seconds": round(replay_s, 1),
        "seconds_until_shadow_done": round(drained_s, 1),
        "graded_by": {m: {"answers": len(v), "accuracy": round(sum(v) / len(v), 4)} for m, v in methods.items()},
    }
    if shadow:
        out["review_shadow"] = client.get("/review/shadow").json()
        from app import telemetry

        out["dropped"] = sum(
            s.value
            for fam in telemetry.REGISTRY.collect()
            for s in fam.samples
            if s.name == "cyberai_shadow_dropped_total"
        )
    return out


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    report = {"challenger": CHALLENGER, "arms": [replay(False), replay(True)]}
    print(json.dumps(report, indent=2))
    if a.out:
        a.out.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
