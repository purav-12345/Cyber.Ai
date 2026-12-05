"""Run evaluation tasks for one or more systems and write JSON + Markdown reports.

python -m cyberai_eval.run --systems current --split full
python -m cyberai_eval.run --systems current --split ci --out reports/ci.json
"""

from __future__ import annotations

import argparse
import json
import platform
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

from cyberai_eval import answers as answers_mod
from cyberai_eval import synth, tasks
from cyberai_eval.paths import ANSWERS_PATH, REPORTS_DIR, SYNTH_DIR
from cyberai_eval.real import load_real
from cyberai_eval.systems import SYSTEMS

TASKS = ("gap_detection", "answer_grading", "retrieval", "real_seeded_gaps")
SPLITS = {
    # docs, retrieval controls per doc (None = all)
    "ci": (60, 8),
    "full": (None, None),
}


def _git_sha() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], text=True).strip()
    except Exception:
        return "unknown"


def run(system_names: list[str], task_names: list[str], split: str) -> dict:
    n_docs, controls_per_doc = SPLITS[split]
    docs = synth.load_corpus(SYNTH_DIR)[:n_docs]
    answer_items = answers_mod.load_answers(ANSWERS_PATH)
    real_docs = load_real() if split == "full" else []
    report = {
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "git_sha": _git_sha(),
        "split": split,
        "python": platform.python_version(),
        "dataset": {"synthetic_docs": len(docs), "answers": len(answer_items), "real_docs": len(real_docs)},
        "systems": {},
    }
    for name in system_names:
        system = SYSTEMS[name]()
        result = {"description": system.description}
        if hasattr(system, "questions_per_assessment"):
            result["questions_per_assessment"] = system.questions_per_assessment
        for task in task_names:
            method = {
                "gap_detection": "domain_gaps",
                "answer_grading": "grade",
                "retrieval": "retrieve",
                "real_seeded_gaps": "domain_gaps",
            }[task]
            if getattr(system, method, None) is None or (task == "real_seeded_gaps" and not real_docs):
                continue
            started = time.perf_counter()
            if task == "gap_detection":
                result[task] = tasks.gap_detection(system, docs)
            elif task == "real_seeded_gaps":
                result[task] = tasks.real_seeded_gaps(system, real_docs)
            elif task == "answer_grading":
                result[task] = tasks.answer_grading(system, answer_items)
            else:
                result[task] = tasks.retrieval(system, docs, controls_per_doc=controls_per_doc)
            result[task]["wall_seconds"] = round(time.perf_counter() - started, 2)
        report["systems"][name] = result
    return report


def to_markdown(report: dict) -> str:
    lines = [
        f"# Evaluation report ({report['split']} split, commit {report['git_sha']})",
        "",
        f"Dataset: {report['dataset']['synthetic_docs']} synthetic documents, "
        f"{report['dataset']['answers']} labelled answers, {report['dataset'].get('real_docs', 0)} real documents.",
        "",
        "| System | Gap F1 (micro) | Gap precision | Gap recall | Follow-up F1 | Follow-up accuracy "
        "| Label κ | Recall@5 | MRR | Real: seeded-gap recall | Real: false-gap rate |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]

    def f(value) -> str:
        return "–" if value is None else f"{value:.3f}"

    for name, r in report["systems"].items():
        gap = r.get("gap_detection", {}).get("micro", {})
        ag = r.get("answer_grading", {})
        rt = r.get("retrieval", {})
        rs = r.get("real_seeded_gaps", {})
        lines.append(
            f"| {name} | {f(gap.get('f1'))} | {f(gap.get('precision'))} | {f(gap.get('recall'))} "
            f"| {f(ag.get('follow_up_detection', {}).get('f1'))} | {f(ag.get('follow_up_accuracy'))} "
            f"| {f(ag.get('label_kappa'))} | {f(rt.get('recall_at_5'))} | {f(rt.get('mrr'))} "
            f"| {f(rs.get('seeded_gap_recall'))} | {f(rs.get('false_gap_rate'))} |"
        )
    for name, r in report["systems"].items():
        ag = r.get("answer_grading")
        if ag:
            lines += [
                "",
                f"**{name}: follow-up accuracy by answer type**",
                "",
                "| Answer type | Accuracy |",
                "|---|---|",
            ]
            lines += [f"| {c} | {v:.2f} |" for c, v in ag["per_category_accuracy"].items()]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--systems", nargs="+", default=["current"], choices=sorted(SYSTEMS))
    parser.add_argument("--tasks", nargs="+", default=list(TASKS), choices=TASKS)
    parser.add_argument("--split", default="full", choices=sorted(SPLITS))
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    report = run(args.systems, args.tasks, args.split)
    out = args.out or REPORTS_DIR / f"{args.split}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    out.with_suffix(".md").write_text(to_markdown(report))
    print(to_markdown(report))


if __name__ == "__main__":
    main()
