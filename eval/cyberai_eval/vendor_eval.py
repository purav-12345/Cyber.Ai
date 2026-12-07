"""Feature 14: vendor assessments.

1. **Importing a vendor's own questionnaire.** SIG and CAIQ are organised by
   frameworks, so each framework requirement title (ISO 27001 Annex A, NIST CSF
   2.0, CIS v8, SOC 2) stands in for a vendor questionnaire item, worded
   independently of Cyber.AI's questions. Correct = the item is matched to a
   control the library maps to that requirement. Items no control maps to
   should stay unmatched.
2. **Graded automatically.** Share of answers the grader is confident about
   (confidence >= the review threshold) and how accurate those grades are, on
   the template answers and the hand-written held-out answers.
3. **Lite vs full questionnaire.** For the held-out synthetic organisations
   (true labels), how well the 12-question lite score ranks them and matches the
   risk rating of the 48-question full score.

    python -m cyberai_eval.vendor_eval --out reports/vendors.json
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from cyberai_eval import metrics as m
from cyberai_eval import synth
from cyberai_eval.answers import load_answers
from cyberai_eval.paths import ANSWERS_PATH, HELDOUT_ANSWERS_PATH
from cyberai_eval.run import SPLITS, SYNTH_DIR
from cyberai_eval.systems import API_DIR  # noqa: F401  (puts the API on sys.path)
from cyberai_eval.tasks import STATE_TO_LABEL, _spearman

THRESHOLDS = {
    "bm25": (0.0, 2.5, 5.0, 7.5, 10.0),
    "hybrid": (0.0, 0.01, 0.02, 0.03),
    "hybrid_rerank": (-100.0, -8.0, -6.0, -4.0, -2.0),
}


def mapping(modes=("bm25", "hybrid", "hybrid_rerank")) -> dict:
    from app.services import controls, vendors

    gold: dict[tuple[str, str], set[str]] = {}
    for c in controls.controls():
        for fw, reqs in c["mappings"].items():
            for r in reqs:
                gold.setdefault((fw, r), set()).add(c["id"])
    items = []
    for fw, cat in controls.catalogues().items():
        for r in cat["requirements"]:
            items.append((fw, r["id"], r["title"], gold.get((fw, r["id"]), set())))
    out = {"items": len(items), "covered_items": sum(bool(x[3]) for x in items), "modes": {}}
    for mode in modes:
        vendors.map_question("warm-up", float("-inf"), mode)
        started = time.perf_counter()
        scored = [(fw, rid, vendors.map_question(title, float("-inf"), mode), g) for fw, rid, title, g in items]
        ms = 1000 * (time.perf_counter() - started) / len(items)
        curve = []
        for t in THRESHOLDS[mode]:
            mapped = [(fw, (cid if s > t else None), g) for fw, _, (cid, s), g in scored]
            covered = [x for x in mapped if x[2]]
            uncovered = [x for x in mapped if not x[2]]
            made = [x for x in mapped if x[1]]
            curve.append(
                {
                    "min_score": t,
                    "accuracy_on_covered": sum(x[1] in x[2] for x in covered) / len(covered),
                    "covered_left_unmatched": sum(x[1] is None for x in covered) / len(covered),
                    "uncovered_wrongly_matched": sum(x[1] is not None for x in uncovered) / len(uncovered)
                    if uncovered
                    else None,
                    "precision_of_matches": sum(x[1] in x[2] for x in made) / len(made) if made else None,
                }
            )
        default = vendors.MIN_MATCH_SCORE[mode]
        by_fw = {}
        for fw in sorted({x[0] for x in items}):
            covered = [x for x in scored if x[0] == fw and x[3]]
            by_fw[fw] = {
                "items": sum(x[0] == fw for x in scored),
                "covered": len(covered),
                "accuracy_on_covered": sum(x[2][0] in x[3] and x[2][1] > default for x in covered) / len(covered),
            }
        out["modes"][mode] = {"deployed_min_score": default, "curve": curve, "by_framework": by_fw, "ms_per_item": ms}
    return out


def auto_grading() -> dict:
    from app.config import get_settings
    from app.services import grading

    threshold = get_settings().grader_confidence_threshold
    out = {"threshold": threshold}
    for name, path in (("template", ANSWERS_PATH), ("handwritten_heldout", HELDOUT_ANSWERS_PATH)):
        rows = load_answers(path)
        graded = [(grading.grade(r["question"], r["answer"], strategy="rules"), r["label"]) for r in rows]
        auto = [(g, gold) for g, gold in graded if g.confidence >= threshold]
        out[name] = {
            "answers": len(rows),
            "graded_automatically": len(auto) / len(rows),
            "accuracy_of_automatic": m.mean([float(g.label == gold) for g, gold in auto]) if auto else None,
            "accuracy_of_rest": m.mean([float(g.label == gold) for g, gold in graded if g.confidence < threshold])
            if len(auto) < len(graded)
            else None,
        }
    return out


def lite_vs_full(docs: list[dict]) -> dict:
    from app.services import vendors

    credit = vendors.CREDIT
    lite_ids = [q["control_id"] for q in vendors.questionnaire("lite")]
    full_ids = [q["control_id"] for q in vendors.questionnaire("full")]
    lite, full, agree = [], [], []
    for d in docs:
        labels = {c: STATE_TO_LABEL[s] for c, s in d["control_states"].items()}
        s_lite = m.mean([credit.get(labels[c], 0.0) for c in lite_ids])
        s_full = m.mean([credit.get(labels[c], 0.0) for c in full_ids])
        lite.append(s_lite)
        full.append(s_full)
        for crit in ("low", "medium", "high"):
            agree.append(vendors.risk_rating(crit, s_lite) == vendors.risk_rating(crit, s_full))
    return {
        "organisations": len(docs),
        "spearman": _spearman(lite, full),
        "mean_abs_score_difference": m.mean([abs(a - b) for a, b in zip(lite, full, strict=True)]),
        "risk_rating_agreement": m.mean([float(x) for x in agree]),
    }


def to_markdown(r: dict) -> str:
    mp, ag, lf = r["mapping"], r["auto_grading"], r["lite_vs_full"]
    pct = lambda x: "n/a" if x is None else f"{x:.1%}"  # noqa: E731
    lines = [
        "# Vendor assessments",
        "",
        "## Importing a vendor's completed questionnaire",
        "",
        f"{mp['items']} framework requirement titles used as questionnaire items; {mp['covered_items']} are covered by "
        "a library control. The importer uses the document-search mode: the reranker when dense models are enabled "
        "(the default), BM25 otherwise.",
        "",
    ]
    for mode, res in mp["modes"].items():
        lines += [
            f"### {mode} ({res['ms_per_item']:.1f} ms per item)",
            "",
            "| Minimum match score | Correct control (covered items) | Covered items left unmatched | "
            "Uncovered items matched anyway | Precision of matches |",
            "|---|---|---|---|---|",
        ]
        for c in res["curve"]:
            marker = " (deployed)" if c["min_score"] == res["deployed_min_score"] else ""
            lines.append(
                f"| {c['min_score']}{marker} | {pct(c['accuracy_on_covered'])} | {pct(c['covered_left_unmatched'])} | "
                f"{pct(c['uncovered_wrongly_matched'])} | {pct(c['precision_of_matches'])} |"
            )
        lines += [
            "",
            "By framework (deployed threshold): "
            + ", ".join(
                f"{k} {pct(v['accuracy_on_covered'])} of {v['covered']}" for k, v in res["by_framework"].items()
            )
            + ".",
            "",
        ]
    lines += [
        "## Graded automatically",
        "",
        f"Rules grader, review threshold {ag['threshold']}.",
        "",
        "| Answers | n | Graded automatically | Accuracy of automatic grades | Accuracy of the rest |",
        "|---|---|---|---|---|",
    ]
    for name in ("template", "handwritten_heldout"):
        a = ag[name]
        lines.append(
            f"| {name} | {a['answers']} | {pct(a['graded_automatically'])} | {pct(a['accuracy_of_automatic'])} | "
            f"{pct(a['accuracy_of_rest'])} |"
        )
    lines += [
        "",
        "## Lite (12) vs full (48) questionnaire",
        "",
        f"On {lf['organisations']} held-out synthetic organisations: Spearman {lf['spearman']:.3f}, mean absolute score "
        f"difference {lf['mean_abs_score_difference']:.3f}, same risk rating {pct(lf['risk_rating_agreement'])} "
        "(over all three criticality levels).",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--split", default="holdout", choices=SPLITS)
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    first, last, _ = SPLITS[a.split]
    docs = synth.load_corpus(SYNTH_DIR)[first:last]
    report = {"mapping": mapping(), "auto_grading": auto_grading(), "lite_vs_full": lite_vs_full(docs)}
    md = to_markdown(report)
    print(md)
    if a.out:
        a.out.write_text(json.dumps(report, indent=2) + "\n")
        a.out.with_suffix(".md").write_text(md)


if __name__ == "__main__":
    main()
