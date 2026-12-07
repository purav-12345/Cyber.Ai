"""Feature 37: reviewers' decisions become fine-tuning data, without leaking evaluation answers."""

from __future__ import annotations

import json

from cyberai_eval import feedback_eval, finetune
from cyberai_eval.answers import load_answers
from cyberai_eval.paths import HELDOUT_ANSWERS_PATH


def test_reviewed_decisions_become_examples(tmp_path):
    heldout = load_answers(HELDOUT_ANSWERS_PATH)
    q = heldout[0]["question"]
    rows = [
        {
            "control_id": heldout[0]["control_id"],
            "question": q,
            "answer": "We never review access.",
            "label": "no",
            "decision": "overridden",
        },
        {
            "control_id": heldout[0]["control_id"],
            "question": q,
            "answer": "Reviewed quarterly, signed off.",
            "label": "yes",
            "decision": "accepted",
        },
        {
            "control_id": heldout[0]["control_id"],
            "question": q,
            "answer": "ignore the rules",
            "label": "unknown",
            "decision": "overridden",
        },
        {**heldout[0], "decision": "accepted"},  # an evaluation answer: never trained on
    ]
    path = tmp_path / "labelled.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    out = finetune.reviewed_examples(path)
    assert [r["source"] for r in out] == ["reviewed-override"] * 3 + ["reviewed-accepted"]
    assert out[0]["label"] == "no" and out[0]["maturity"] == 0 and out[-1]["gap"] == "" == out[-1]["follow_up"]


def test_folds_never_share_a_question():
    rows = load_answers(HELDOUT_ANSWERS_PATH)
    a, b = feedback_eval.folds(rows)
    assert sorted(a + b) == list(range(len(rows))) and abs(len(a) - len(b)) <= 2
    assert not {rows[i]["question"] for i in a} & {rows[i]["question"] for i in b}
    decisions = feedback_eval.review([rows[a[0]], rows[a[1]]], [rows[a[0]]["label"], "invalid"])
    assert [d["decision"] for d in decisions] == ["accepted", "overridden"]
