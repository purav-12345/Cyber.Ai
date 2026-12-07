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
from cyberai_eval.paths import ANSWERS_PATH, HELDOUT_ANSWERS_PATH, REPORTS_DIR, SYNTH_DIR
from cyberai_eval.real import load_real
from cyberai_eval.systems import SYSTEMS

TASKS = (
    "gap_detection",
    "answer_grading",
    "answer_grading_heldout",
    "answer_grading_reviewed",
    "retrieval",
    "real_seeded_gaps",
    "real_section_retrieval",
    "prefill",
    "adaptive",
)
SPLITS = {
    # (first doc, last doc, retrieval controls per doc (None = all)).
    # "ci" doubles as the tuning set; "holdout" was never used for tuning.
    "ci": (0, 60, 8),
    "holdout": (60, None, None),
    "full": (0, None, None),
}


def _git_sha() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], text=True).strip()
    except Exception:
        return "unknown"


def run(
    system_names: list[str],
    task_names: list[str],
    split: str,
    limit_docs: int | None = None,
    limit_real: int | None = None,
    reviewed: Path | None = None,
) -> dict:
    """``limit_docs`` / ``limit_real`` keep the first N documents of the split (for slow systems)."""
    first, last, controls_per_doc = SPLITS[split]
    docs = synth.load_corpus(SYNTH_DIR)[first:last][:limit_docs]
    answer_items = answers_mod.load_answers(ANSWERS_PATH)
    heldout_answers = answers_mod.load_answers(HELDOUT_ANSWERS_PATH)
    # analysts' review decisions exported from GET /review/labelled.jsonl (feature 17)
    reviewed_answers = answers_mod.load_answers(reviewed) if reviewed else []
    real_docs = (load_real() if split in ("full", "holdout") else [])[:limit_real]
    report = {
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "git_sha": _git_sha(),
        "split": split
        if limit_docs is None and limit_real is None
        else f"{split} (first {limit_docs} synthetic, {limit_real} real docs)",
        "python": platform.python_version(),
        "dataset": {
            "synthetic_docs": len(docs),
            "answers": len(answer_items),
            "heldout_answers": len(heldout_answers),
            "reviewed_answers": len(reviewed_answers),
            "real_docs": len(real_docs),
        },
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
                "answer_grading_heldout": "grade",
                "answer_grading_reviewed": "grade",
                "retrieval": "retrieve",
                "real_seeded_gaps": "domain_gaps",
                "real_section_retrieval": "mode",
                "prefill": "draft",
                "adaptive": "assess",
            }[task]
            if (
                getattr(system, method, None) is None
                or (task.startswith("real_") and not real_docs)
                or (task == "answer_grading_reviewed" and not reviewed_answers)
            ):
                continue
            started = time.perf_counter()
            if task == "gap_detection":
                result[task] = tasks.gap_detection(system, docs)
            elif task == "real_seeded_gaps":
                result[task] = tasks.real_seeded_gaps(system, real_docs)
            elif task == "prefill":
                result[task] = tasks.prefill(system, docs)
            elif task == "adaptive":
                result[task] = tasks.adaptive(system, docs)
            elif task == "real_section_retrieval":
                result[task] = tasks.real_section_retrieval(system, real_docs)
            elif task == "answer_grading":
                result[task] = tasks.answer_grading(system, answer_items)
            elif task == "answer_grading_heldout":
                result[task] = tasks.answer_grading(system, heldout_answers)
            elif task == "answer_grading_reviewed":
                result[task] = tasks.answer_grading(system, reviewed_answers)
            else:
                result[task] = tasks.retrieval(system, docs, controls_per_doc=controls_per_doc)
                if hasattr(system, "stats"):
                    result[task].update(system.stats())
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
    retrieval_rows = [
        (n, r.get("retrieval", {}))
        for n, r in report["systems"].items()
        if r.get("retrieval") or r.get("real_section_retrieval")
    ]
    if retrieval_rows:
        lines += [
            "",
            "**Retrieval: which chunk answers a control's question?**",
            "",
            "| System | Recall@1 | Recall@5 | MRR | nDCG@5 | ms/query | Mean chunk chars "
            "| Real docs: section hit@5 | Real docs: section MRR | Real docs: ms/query |",
            "|---|---|---|---|---|---|---|---|---|---|",
        ]
        for name, rt in retrieval_rows:
            chars = rt.get("mean_chunk_chars")
            real = report["systems"][name].get("real_section_retrieval", {})
            real_ms = f"{real['ms_per_query']:.0f}" if real else "–"
            lines.append(
                f"| {name} | {f(rt.get('recall_at_1'))} | {f(rt.get('recall_at_5'))} | {f(rt.get('mrr'))} "
                f"| {f(rt.get('ndcg_at_5'))} | {rt.get('ms_per_query', 0):.1f} | {'–' if chars is None else f'{chars:.0f}'} "
                f"| {f(real.get('hit_at_5'))} | {f(real.get('mrr'))} | {real_ms} |"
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
    parser.add_argument("--limit-docs", type=int, default=None, help="first N synthetic documents of the split")
    parser.add_argument("--limit-real", type=int, default=None, help="first N real documents")
    parser.add_argument(
        "--reviewed", type=Path, default=None, help="answers labelled by reviewers (GET /review/labelled.jsonl)"
    )
    parser.add_argument("--track", action="store_true", help="log the run to MLflow (feature 36)")
    args = parser.parse_args()

    from cyberai_eval import tracking

    params = {
        "systems": ",".join(args.systems),
        "tasks": ",".join(args.tasks),
        "split": args.split,
        "synthetic_corpus": tracking.file_hash(SYNTH_DIR),
        "answers": tracking.file_hash(ANSWERS_PATH),
        "heldout_answers": tracking.file_hash(HELDOUT_ANSWERS_PATH),
        **tracking.grader_params(),
    }
    with tracking.run(f"eval {args.split}", params, {"kind": "evaluation"}, flag=args.track) as active:
        report = run(args.systems, args.tasks, args.split, args.limit_docs, args.limit_real, args.reviewed)
        out = args.out or REPORTS_DIR / f"{args.split}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        out.with_suffix(".md").write_text(to_markdown(report))
        if active is not None:
            tracking.log_report(report, [out, out.with_suffix(".md")])
    print(to_markdown(report))


if __name__ == "__main__":
    main()
