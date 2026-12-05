"""Human review of labels, so agreement (Cohen's kappa) can be reported honestly.

    python -m cyberai_eval.review sample --n 50     # writes review/review_sheet.csv
    # fill the `human_label` column (yes / partial / no / unknown, or present / absent)
    python -m cyberai_eval.review score              # kappa between reviewer and dataset labels

The sheet mixes answer-grading items (labels from construction) and real-document
domain labels (silver, automatic). Agreement on the second group is what turns
the silver labels into reviewed ground truth.
"""

from __future__ import annotations

import argparse
import csv
import random
from pathlib import Path

from cyberai_eval import answers as answers_mod
from cyberai_eval.metrics import cohen_kappa
from cyberai_eval.paths import ANSWERS_PATH, EVAL_DIR
from cyberai_eval.real import load_real

SHEET = EVAL_DIR / "review" / "review_sheet.csv"
FIELDS = ["item_id", "kind", "question_or_domain", "content", "dataset_label", "human_label", "notes"]


def sample(n: int, seed: int = 7) -> Path:
    rng = random.Random(seed)
    rows = []
    answer_items = answers_mod.load_answers(ANSWERS_PATH)
    for a in rng.sample(answer_items, k=min(n // 2, len(answer_items))):
        rows.append(
            {
                "item_id": a["id"],
                "kind": "answer",
                "question_or_domain": a["question"],
                "content": a["answer"],
                "dataset_label": a["label"],
            }
        )
    real = load_real()
    pairs = [(d, dom, v) for d in real for dom, v in d["domains"].items()]
    for doc, domain, v in rng.sample(pairs, k=min(n - len(rows), len(pairs))):
        rows.append(
            {
                "item_id": f"{doc['doc_id']}::{domain}",
                "kind": "real_domain",
                "question_or_domain": domain,
                "content": f"data/real/text/{doc['doc_id']}.txt",
                "dataset_label": "present" if v["present"] else "absent",
            }
        )
    SHEET.parent.mkdir(parents=True, exist_ok=True)
    with SHEET.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow({**{k: "" for k in FIELDS}, **row})
    print(f"wrote {len(rows)} items to {SHEET}")
    return SHEET


def score(path: Path = SHEET) -> dict:
    with path.open(encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if r["human_label"].strip()]
    result = {}
    for kind in sorted({r["kind"] for r in rows}):
        group = [r for r in rows if r["kind"] == kind]
        human = [r["human_label"].strip().lower() for r in group]
        data = [r["dataset_label"].strip().lower() for r in group]
        agreement = sum(h == d for h, d in zip(human, data, strict=True)) / len(group)
        result[kind] = {"n": len(group), "agreement": round(agreement, 3), "kappa": round(cohen_kappa(human, data), 3)}
    print(result)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["sample", "score"])
    parser.add_argument("--n", type=int, default=50)
    args = parser.parse_args()
    sample(args.n) if args.command == "sample" else score()


if __name__ == "__main__":
    main()
