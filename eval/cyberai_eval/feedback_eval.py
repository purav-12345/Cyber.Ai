"""Feature 37: does training on reviewers' corrections make the fine-tuned grader better on new answers?

A 2-fold experiment on the 118 hand-written held-out answers, split by control
(no question appears in both folds). For each fold:

1. "Review" fold A: the current fine-tuned 0.5B grader (feature 24) grades it; a
   reviewer who knows the true label accepts right grades and overrides wrong
   ones. These decisions are written exactly as GET /review/labelled.jsonl
   exports them and go through ``finetune.reviewed_examples`` (overrides x3).
2. Continue the LoRA fine-tuning from that grader on the reviewed examples plus a
   replay sample of its original training data (so it does not forget).
3. Grade fold B, which neither the grader nor the training ever saw, before and after.

A control arm trains the same number of steps on the replay sample alone, so
the effect of the corrections is separated from the effect of more training.

    python -m cyberai_eval.feedback_eval --work ../finetune-work --out reports/feedback.json

The reviewer is simulated from the gold labels, so this measures the best case
of perfectly reliable reviews; real reviewers disagree with each other sometimes.
"""

from __future__ import annotations

import argparse
import json
import random
import shutil
import statistics
from pathlib import Path

from cyberai_eval import finetune
from cyberai_eval.answers import load_answers
from cyberai_eval.paths import HELDOUT_ANSWERS_PATH

REPLAY = 160


def folds(rows: list[dict]) -> list[list[int]]:
    """Two folds of row indices, by control, as even in size as a greedy split allows."""
    by: dict[str, list[int]] = {}
    for i, r in enumerate(rows):
        by.setdefault(r["control_id"], []).append(i)
    out: list[list[int]] = [[], []]
    for cid in sorted(by, key=lambda c: (-len(by[c]), c)):
        min(out, key=len).extend(by[cid])
    return [sorted(f) for f in out]


def review(rows: list[dict], predictions: list[str | None]) -> list[dict]:
    """The decisions a reviewer who knows the answer would record, in the labelled.jsonl format."""
    return [
        {
            "id": f"review-{r['id']}",
            "category": "reviewed",
            "control_id": r["control_id"],
            "question": r["question"],
            "answer": r["answer"],
            "label": r["label"],
            "maturity": r["maturity"],
            "ai_label": p,
            "decision": "accepted" if p == r["label"] else "overridden",
        }
        for r, p in zip(rows, predictions, strict=True)
    ]


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--work", type=Path, required=True, help="the feature 24 work folder (merged/, eval_partial.json)")
    p.add_argument("--epochs", type=float, default=2.0)
    p.add_argument("--lr", type=float, default=1e-4)
    p.add_argument("--out", type=Path)
    a = p.parse_args()

    rows = load_answers(HELDOUT_ANSWERS_PATH)
    champion = json.loads((a.work / "eval_partial.json").read_text())["finetuned-0.5b"]["predictions"]
    train_rows = [json.loads(x) for x in (finetune.DATA / "train.jsonl").open()]
    report: dict = {"answers": len(rows), "epochs": a.epochs, "lr": a.lr, "replay": REPLAY, "folds": []}
    for k, (fit, test) in enumerate(((0, 1), (1, 0))):
        idx = folds(rows)
        fit_rows, test_rows = [rows[i] for i in idx[fit]], [rows[i] for i in idx[test]]
        fold_dir = a.work / f"feedback-fold{k}"
        fold_dir.mkdir(parents=True, exist_ok=True)
        decisions = review(fit_rows, [champion[i] for i in idx[fit]])
        (fold_dir / "labelled.jsonl").write_text("".join(json.dumps(d) + "\n" for d in decisions))
        reviewed = finetune.reviewed_examples(fold_dir / "labelled.jsonl", exclude=test_rows)
        replay = random.Random(k).sample(train_rows, REPLAY)
        fold = {
            "fit_answers": len(fit_rows),
            "test_answers": len(test_rows),
            "overrides": sum(d["decision"] == "overridden" for d in decisions),
            "training_examples": len(reviewed) + REPLAY,
            "before": sum(champion[i] == rows[i]["label"] for i in idx[test]) / len(test_rows),
        }
        for arm, extra in (("with_reviews", reviewed), ("replay_only", [])):
            data = replay + extra
            if arm == "replay_only":  # same number of examples, so the same number of steps
                data = replay + random.Random(k + 10).sample(train_rows, len(reviewed))
            random.Random(k).shuffle(data)
            log = finetune.train(fold_dir / arm, epochs=a.epochs, lr=a.lr, base=str(a.work / "merged"), rows=data)
            result = finetune.eval_transformers(str(fold_dir / arm / "merged"), test_rows)
            shutil.rmtree(fold_dir / arm / "merged")  # 1.9 GB each; the LoRA adapter is kept
            fold[arm] = {
                "accuracy": result["accuracy"],
                "macro_f1": result["macro_f1"],
                "valid_output": result["valid_output"],
                "train_seconds": log["train_seconds"],
                "steps": log["steps"],
            }
            print(k, arm, fold[arm], flush=True)
        report["folds"].append(fold)
    n = [f["test_answers"] for f in report["folds"]]
    report["pooled"] = {
        "before": sum(f["before"] * m for f, m in zip(report["folds"], n, strict=True)) / sum(n),
        **{
            arm: sum(f[arm]["accuracy"] * m for f, m in zip(report["folds"], n, strict=True)) / sum(n)
            for arm in ("with_reviews", "replay_only")
        },
    }
    report["pooled"]["mean_train_seconds"] = statistics.mean(
        f[arm]["train_seconds"] for f in report["folds"] for arm in ("with_reviews", "replay_only")
    )
    print(json.dumps(report["pooled"], indent=2))
    if a.out:
        a.out.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
