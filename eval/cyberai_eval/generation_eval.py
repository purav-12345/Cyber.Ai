"""Feature 11: do generated policies close the gaps Cyber.AI itself detects?

No ground truth exists for "a good policy", so this checks what can be checked
automatically, with Cyber.AI's own detectors (independent of the templates):

* coverage (feature 6): is the generated policy's domain still flagged as a gap?
* pre-fill (feature 2): run the generated policy through pre-fill; how many of
  the domain's controls get a confident "yes" draft with a citation?

Tabletop exercises: for every held-out organisation (true control states),
how many stages use a technique the organisation is exposed to, how widely
used those techniques are, and how many different scenarios are produced.

Expert ratings (1-5) and drafting time saved come from reviewers through
``POST /generate/documents/{id}/review``; they are not simulated here.

    python -m cyberai_eval.generation_eval --out reports/generation.json
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from cyberai_eval import metrics as m
from cyberai_eval import synth
from cyberai_eval.paths import SYNTH_DIR
from cyberai_eval.systems import API_DIR  # noqa: F401  (puts the API on sys.path)
from cyberai_eval.tasks import STATE_TO_LABEL


def policies(modes: tuple[str, ...]) -> dict:
    from app.services import controls, coverage, generation, prefill
    from app.services.retrieval import HybridIndex, chunk_text

    details = generation.OrgDetails(org_name="Example Ltd", industry="professional services")
    rows = []
    for d in controls.library()["domains"]:
        doc = generation.policy(d["id"], details)
        chunks = chunk_text(doc["markdown"], d["id"])
        row = {"domain": d["id"], "words": doc["words"]}
        for method in ("keyword", "hybrid"):
            result = {c.domain: c for c in coverage.analyse_chunks(chunks, method)}
            row[f"coverage_{method}_gap"] = result[d["id"]].is_gap
        cs = [c for c in controls.controls() if c["domain"] == d["id"]]
        for mode in modes:
            index = HybridIndex(chunks, dense=mode != "bm25")
            drafts = prefill.draft_from_index(index, cs, mode=mode, grade_strategy="rules")
            row[f"prefill_{mode}_yes"] = sum(x.status == "drafted" and x.label == "yes" for x in drafts) / len(cs)
        rows.append(row)
    summary = {k: m.mean([float(r[k]) for r in rows]) for k in rows[0] if k not in ("domain",)}
    return {"domains": rows, "mean": summary}


def tabletops(docs: list[dict]) -> dict:
    from app.services import generation

    exposed, groups, chains = [], [], Counter()
    for doc in docs:
        labels = {cid: STATE_TO_LABEL[s] for cid, s in doc["control_states"].items()}
        chain = generation.attack_chain(labels)
        exposed.append(sum(s["status"] == "exposed" for s in chain) / len(chain))
        groups.append(m.mean([s["groups"] for s in chain]))
        chains[" > ".join(s["technique"] for s in chain)] += 1
    return {
        "organisations": len(docs),
        "share_of_stages_exposed": m.mean(exposed),
        "mean_groups_per_technique": m.mean(groups),
        "distinct_scenarios": len(chains),
        "most_common": chains.most_common(3),
    }


def to_markdown(r: dict) -> str:
    p = r["policies"]
    modes = [k.removeprefix("prefill_").removesuffix("_yes") for k in p["mean"] if k.startswith("prefill_")]
    lines = [
        "# Generated policies and tabletop exercises",
        "",
        "| Domain | Words | Gap (keyword) | Gap (hybrid) | " + " | ".join(f"Pre-fill yes ({x})" for x in modes) + " |",
        "|---|---|---|---|" + "---|" * len(modes),
    ]
    for d in p["domains"]:
        lines.append(
            f"| {d['domain']} | {d['words']} | {'yes' if d['coverage_keyword_gap'] else 'no'} | "
            f"{'yes' if d['coverage_hybrid_gap'] else 'no'} | "
            + " | ".join(f"{d[f'prefill_{x}_yes']:.0%}" for x in modes)
            + " |"
        )
    t = r["tabletops"]
    lines += [
        "",
        f"Tabletops for {t['organisations']} organisations: {t['share_of_stages_exposed']:.1%} of stages use a "
        f"technique the organisation is exposed to; techniques are used by {t['mean_groups_per_technique']:.0f} known "
        f"groups on average; {t['distinct_scenarios']} distinct scenarios.",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--modes", nargs="+", default=["bm25", "hybrid_rerank"])
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    docs = synth.load_corpus(SYNTH_DIR)[60:]
    report = {"policies": policies(tuple(a.modes)), "tabletops": tabletops(docs)}
    md = to_markdown(report)
    print(md)
    if a.out:
        a.out.write_text(json.dumps(report, indent=2) + "\n")
        a.out.with_suffix(".md").write_text(md)


if __name__ == "__main__":
    main()
