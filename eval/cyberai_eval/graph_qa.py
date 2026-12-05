"""Feature 7: graph answers vs. plain retrieval on "what does control X protect against?".

For every library control that maps to ATT&CK mitigations, two questions are
asked (one from the control's title, one from its questionnaire wording). The
gold answer is the set of ATT&CK techniques its mitigations mitigate, per the
ATT&CK STIX data (the control -> mitigation mapping is Cyber.AI's own and is
not under test here).

* ``graph``: resolve the control from the question, traverse
  Control -> Mitigation -> Technique.
* ``retrieval-k``: the plain-RAG alternative. Index one page per technique as
  attack.mitre.org shows it (name, description, and its mitigations table with
  each mitigation's name and guidance) with the feature 3 hybrid search, and
  answer with the top-k techniques. k = 10, and k = |gold| (an oracle that knows
  how many techniques to return).

Needs the full ATT&CK bundle (not committed):

    python -m cyberai_eval.graph_qa --attack enterprise-attack.json --out reports/graph-qa.json
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from cyberai_eval import metrics as m
from cyberai_eval.systems import API_DIR  # noqa: F401  (puts the API on sys.path)


def technique_pages(bundle: dict) -> dict[str, str]:
    def active(o: dict) -> bool:
        return not o.get("revoked") and not o.get("x_mitre_deprecated")

    def aid(o: dict) -> str | None:
        return next(
            (r["external_id"] for r in o.get("external_references", []) if r.get("source_name") == "mitre-attack"), None
        )

    objs = [o for o in bundle["objects"] if active(o)]
    by_id = {o["id"]: o for o in objs}
    pages = {aid(o): [o["name"], o.get("description", "")] for o in objs if o["type"] == "attack-pattern" and aid(o)}
    for r in objs:
        if r["type"] == "relationship" and r["relationship_type"] == "mitigates":
            mit, tech = by_id.get(r["source_ref"]), by_id.get(r["target_ref"])
            if mit and tech and aid(tech) in pages:
                pages[aid(tech)].append(f"Mitigation {aid(mit)} {mit['name']}: {r.get('description', '')}")
    return {t: "\n".join(parts) for t, parts in pages.items()}


def questions(g) -> list[dict]:
    out = []
    for cid, mids in g.control_mitigations.items():
        if not mids:
            continue
        gold = {t for mid in mids for t in g.mitigations[mid]["mitigates"]}
        c = g.controls[cid]
        out.append(
            {
                "control": cid,
                "question": f"Which attack techniques does {c['title'].lower()} protect against?",
                "gold": gold,
            }
        )
        out.append(
            {
                "control": cid,
                "question": f"What attacks are we exposed to if the answer to '{c['question']}' is no?",
                "gold": gold,
            }
        )
    return out


def _prf(gold: set[str], pred: list[str]) -> tuple[float, float, float]:
    tp = len(gold & set(pred))
    p = tp / len(pred) if pred else 0.0
    r = tp / len(gold) if gold else 0.0
    return p, r, (2 * p * r / (p + r) if p + r else 0.0)


def run(bundle: dict) -> dict:
    from app.services import graph
    from app.services.retrieval import HybridIndex
    from app.services.retrieval.chunking import Chunk

    g = graph.load()
    qs = questions(g)
    pages = technique_pages(bundle)
    chunks = [Chunk(id=t, doc_id=t, text=text, start=0, end=len(text)) for t, text in pages.items()]
    started = time.perf_counter()
    index = HybridIndex(chunks)
    index_seconds = time.perf_counter() - started
    systems: dict[str, list[tuple[float, float, float]]] = {"graph": [], "retrieval-k10": [], "retrieval-k-oracle": []}
    resolved = []
    timings = {k: 0.0 for k in systems}
    for q in qs:
        t0 = time.perf_counter()
        answer = g.ask(q["question"])
        pred = [t["id"] for r in answer["results"] for t in r.get("techniques_mitigated", [])]
        timings["graph"] += time.perf_counter() - t0
        resolved.append(q["control"] in answer["controls"][:1])
        systems["graph"].append(_prf(q["gold"], list(dict.fromkeys(pred))))
        for name, k in (("retrieval-k10", 10), ("retrieval-k-oracle", len(q["gold"]))):
            t0 = time.perf_counter()
            hits = index.search(q["question"], k=k, mode="hybrid_rerank", candidates=max(20, k))
            timings[name] += time.perf_counter() - t0
            systems[name].append(_prf(q["gold"], [h.chunk.id for h in hits]))
    return {
        "n_questions": len(qs),
        "n_controls": len({q["control"] for q in qs}),
        "mean_gold_size": m.mean([len(q["gold"]) for q in qs]),
        "graph_control_resolution_accuracy": m.mean([float(x) for x in resolved]),
        "retrieval_index_seconds": round(index_seconds, 1),
        "systems": {
            name: {
                "precision": m.mean([x[0] for x in vals]),
                "recall": m.mean([x[1] for x in vals]),
                "f1": m.mean([x[2] for x in vals]),
                "ms_per_question": 1000 * timings[name] / len(qs),
            }
            for name, vals in systems.items()
        },
        "graph_stats": g.stats(),
    }


def to_markdown(report: dict) -> str:
    s = report["graph_stats"]
    lines = [
        "# Knowledge graph: graph answers vs plain retrieval",
        "",
        f"{report['n_questions']} questions about {report['n_controls']} controls; on average "
        f"{report['mean_gold_size']:.1f} ATT&CK techniques per answer. The graph resolved the intended control "
        f"first in {report['graph_control_resolution_accuracy']:.1%} of questions.",
        "",
        "| System | Precision | Recall | F1 | ms / question |",
        "|---|---|---|---|---|",
    ]
    for name, v in report["systems"].items():
        lines.append(
            f"| {name} | {v['precision']:.3f} | {v['recall']:.3f} | {v['f1']:.3f} | {v['ms_per_question']:.1f} |"
        )
    lines += [
        "",
        f"Graph: {s['total_nodes']} nodes, {s['total_edges']} edges. {s['techniques_mitigated_by_library']} of "
        f"{s['techniques']} ATT&CK techniques ({s['share_of_techniques_mitigated_by_library']:.1%}) have at least one "
        f"mitigation implemented by a library control ({s['share_of_mitigable_techniques_covered']:.1%} of the "
        f"{s['techniques_with_attack_mitigation']} techniques ATT&CK gives any mitigation). ATT&CK data modified "
        f"{s['attack_modified']}.",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--attack", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    report = run(json.loads(args.attack.read_text()))
    md = to_markdown(report)
    print(md)
    if args.out:
        args.out.write_text(json.dumps(report, indent=2, default=list) + "\n")
        args.out.with_suffix(".md").write_text(md)


if __name__ == "__main__":
    main()
