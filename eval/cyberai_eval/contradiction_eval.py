"""Feature 10: detecting contradictions between policy documents and assessment answers.

Planted pairs: each synthetic policy document states every control as fully,
partially or not in place (or omits it), and each questionnaire answer has a
gold label. Pairing a document's statement about a control with an answer about
the same control plants a contradiction whenever the two disagree (for
example, policy "MFA for everyone" with the answer "contractors use passwords
only"). Answers of "unknown" never contradict.

* tuning split: documents 0-59 with the templated answer bank (``answers.jsonl``)
* test split: documents 60-299 with the handwritten held-out answers (``heldout.jsonl``)

Each document contributes ``--per-doc`` controls drawn at random (fixed seed),
each with one random answer for that control. Three settings:

* ``gold``: the premise is the document's own passage for the control
* ``e2e``: the premise is retrieved from the whole document (BM25, pre-fill
  relevance gate); controls with no relevant passage cannot be flagged
* ``e2e-hybrid``: the same with hybrid search and cross-encoder reranking (the
  default when the local embedding models are enabled)

Systems: ``labels`` (rules grader on the policy passage vs. on the answer),
``nli`` (DeBERTa-v3 cross-encoders, ONNX), and ``either`` / ``both``. For
each model and method the NLI threshold is chosen on the tuning split (best F1)
and applied unchanged to the test split.

    python -m cyberai_eval.contradiction_eval --out reports/contradictions.json
"""

from __future__ import annotations

import argparse
import json
import random
import time
from pathlib import Path

from cyberai_eval import answers as answers_mod
from cyberai_eval import metrics as m
from cyberai_eval import synth
from cyberai_eval.paths import ANSWERS_PATH, HELDOUT_ANSWERS_PATH, SYNTH_DIR
from cyberai_eval.systems import API_DIR  # noqa: F401  (puts the API on sys.path)
from cyberai_eval.tasks import STATE_TO_LABEL

MODELS = ("cross-encoder/nli-deberta-v3-xsmall", "cross-encoder/nli-deberta-v3-small")
GRID = [round(x * 0.05, 2) for x in range(1, 20)]


def items(docs: list[dict], bank: list[dict], per_doc: int, seed: int) -> list[dict]:
    by_control: dict[str, list[dict]] = {}
    for a in bank:
        by_control.setdefault(a["control_id"], []).append(a)
    rng = random.Random(seed)
    out = []
    for doc in docs:
        candidates = sorted(c for c in doc["control_states"] if c in by_control)
        for cid in rng.sample(candidates, min(per_doc, len(candidates))):
            ans = rng.choice(by_control[cid])
            state = doc["control_states"][cid]
            passage = " ".join(p["text"] for p in doc["passages"] if p.get("control_id") == cid)
            policy_claim = state != "omitted"
            gold = policy_claim and ans["label"] != "unknown" and STATE_TO_LABEL[state] != ans["label"]
            out.append(
                {
                    "doc": doc,
                    "control_id": cid,
                    "question": ans["question"],
                    "answer": ans["answer"],
                    "answer_gold": ans["label"],
                    "state": state,
                    "gold_passage": passage,
                    "gold": gold,
                    "shortfall": gold and ans["label"] in ("no", "partial") and state in ("full", "partial"),
                }
            )
    return out


def score_items(rows: list[dict], setting: str) -> list[dict]:
    """Model-independent parts (premises, labels) plus every model's contradiction score."""
    from app.services import contradictions, grading
    from app.services.retrieval import HybridIndex, chunk_text

    indexes: dict[str, HybridIndex] = {}
    scored = []
    for r in rows:
        if setting == "gold":
            premises = [r["gold_passage"]] if r["gold_passage"] else []
        else:
            doc = r["doc"]
            mode = "hybrid_rerank" if setting == "e2e-hybrid" else "bm25"
            if doc["doc_id"] not in indexes:
                indexes[doc["doc_id"]] = HybridIndex(chunk_text(doc["text"], doc["doc_id"]), dense=mode != "bm25")
            hits = contradictions._relevant(r["question"], indexes[doc["doc_id"]].search(r["question"], k=3, mode=mode))
            premises = [h.chunk.text for h in hits]
        answer_label = grading.grade(r["question"], r["answer"], strategy="rules").label
        out = {k: r[k] for k in ("control_id", "state", "answer_gold", "gold", "shortfall")}
        out["has_policy"] = bool(premises)
        out["answer_label"] = answer_label
        out["scores"] = {}
        for repo in MODELS:
            f = contradictions.check(
                r["question"],
                r["answer"],
                answer_label,
                premises,
                method="either",
                threshold=2.0,
                model=contradictions.nli(repo),
            )
            out["scores"][repo] = f.contradiction
            out["label_gap"] = f.label_gap
        scored.append(out)
    return scored


def decide(row: dict, model: str | None, method: str, threshold: float) -> bool:
    if not row["has_policy"]:
        return False
    nli_hit = model is not None and row["scores"][model] >= threshold
    return {
        "nli": nli_hit,
        "labels": row["label_gap"],
        "either": nli_hit or row["label_gap"],
        "both": nli_hit and row["label_gap"],
    }[method]


def evaluate(rows: list[dict], model: str | None, method: str, threshold: float) -> dict:
    gold = [r["gold"] for r in rows]
    pred = [decide(r, model, method, threshold) for r in rows]
    prf = m.precision_recall_f1(gold, pred)
    short = [p for r, p in zip(rows, pred, strict=True) if r["shortfall"]]
    return {
        **prf,
        "shortfall_recall": m.mean([float(x) for x in short]) if short else 0.0,
        "flagged_per_100_answers": 100 * sum(pred) / len(pred),
    }


def run(per_doc: int, seed: int, settings: tuple[str, ...]) -> dict:
    corpus = synth.load_corpus(SYNTH_DIR)
    tune = items(corpus[:60], answers_mod.load_answers(ANSWERS_PATH), per_doc, seed)
    test = items(corpus[60:], answers_mod.load_answers(HELDOUT_ANSWERS_PATH), per_doc, seed)
    report = {"per_doc": per_doc, "seed": seed, "models": list(MODELS), "settings": {}}
    for setting in settings:
        started = time.perf_counter()
        t_rows, h_rows = score_items(tune, setting), score_items(test, setting)
        seconds = (time.perf_counter() - started) / (len(t_rows) + len(h_rows))
        systems = {
            "labels": {
                "threshold": None,
                "tune": evaluate(t_rows, None, "labels", 0),
                "test": evaluate(h_rows, None, "labels", 0),
            }
        }
        for repo in MODELS:
            short = repo.split("-")[-1]
            for method in ("nli", "either", "both"):
                best = max(GRID, key=lambda t: (evaluate(t_rows, repo, method, t)["f1"], t))
                systems[f"{method}-{short}"] = {
                    "threshold": best,
                    "tune": evaluate(t_rows, repo, method, best),
                    "test": evaluate(h_rows, repo, method, best),
                }
        report["settings"][setting] = {
            "tune_pairs": len(t_rows),
            "test_pairs": len(h_rows),
            "tune_contradictions": sum(r["gold"] for r in t_rows),
            "test_contradictions": sum(r["gold"] for r in h_rows),
            "test_with_policy_evidence": sum(r["has_policy"] for r in h_rows),
            "seconds_per_pair": seconds,
            "systems": systems,
        }
    return report


def to_markdown(report: dict) -> str:
    lines = ["# Policy-practice contradiction detection", ""]
    for setting, s in report["settings"].items():
        lines += [
            f"## Setting: {setting}",
            "",
            f"Test: {s['test_pairs']} policy/answer pairs, {s['test_contradictions']} planted contradictions; "
            f"{s['test_with_policy_evidence']} with policy text found. Tuning: {s['tune_pairs']} pairs "
            f"({s['tune_contradictions']} contradictions). {1000 * s['seconds_per_pair']:.0f} ms per pair (all models).",
            "",
            "| System | Threshold | Precision | Recall | F1 | Shortfall recall | Flags / 100 answers |",
            "|---|---|---|---|---|---|---|",
        ]
        for name, v in s["systems"].items():
            t = v["test"]
            th = "-" if v["threshold"] is None else f"{v['threshold']:.2f}"
            lines.append(
                f"| {name} | {th} | {t['precision']:.3f} | {t['recall']:.3f} | {t['f1']:.3f} | "
                f"{t['shortfall_recall']:.3f} | {t['flagged_per_100_answers']:.1f} |"
            )
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--per-doc", type=int, default=6)
    p.add_argument("--seed", type=int, default=10)
    p.add_argument("--settings", nargs="+", default=["gold", "e2e"])
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    report = run(a.per_doc, a.seed, tuple(a.settings))
    md = to_markdown(report)
    print(md)
    if a.out:
        a.out.write_text(json.dumps(report, indent=2) + "\n")
        a.out.with_suffix(".md").write_text(md)


if __name__ == "__main__":
    main()
