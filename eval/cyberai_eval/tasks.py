"""Evaluation tasks. Each returns a JSON-serialisable result dict."""

from __future__ import annotations

import time
from collections import defaultdict

from cyberai_eval import metrics as m
from cyberai_eval.controls import CONTROLS_BY_ID, DOMAINS


def gap_detection(system, docs: list[dict]) -> dict:
    """Domain-level gap detection: does the system flag the domains a document fails to cover?"""
    gold, pred = [], []
    per_domain: dict[str, tuple[list, list]] = defaultdict(lambda: ([], []))
    started = time.perf_counter()
    for doc in docs:
        predicted = system.domain_gaps(doc["text"])
        for domain in DOMAINS:
            g = doc["domains"][domain]["is_gap"]
            p = domain in predicted
            gold.append(g)
            pred.append(p)
            per_domain[domain][0].append(g)
            per_domain[domain][1].append(p)
    elapsed = time.perf_counter() - started
    overall = m.precision_recall_f1(gold, pred)
    macro = m.mean([m.precision_recall_f1(g, p)["f1"] for g, p in per_domain.values()])
    return {
        "n_docs": len(docs),
        "n_pairs": len(gold),
        "gap_rate": sum(gold) / len(gold),
        "micro": overall,
        "macro_f1": macro,
        "accuracy": m.accuracy(gold, pred),
        "per_domain_f1": {d: round(m.precision_recall_f1(*per_domain[d])["f1"], 4) for d in DOMAINS},
        "seconds_per_doc": elapsed / max(len(docs), 1),
    }


def answer_grading(system, answers: list[dict]) -> dict:
    """Does the system recognise answers that need a follow-up, and grade them correctly?"""
    outputs = [system.grade(a["question"], a["answer"]) for a in answers]
    gold_fu = [a["needs_follow_up"] for a in answers]
    pred_fu = [bool(o["needs_follow_up"]) for o in outputs]
    result = {
        "n_answers": len(answers),
        "follow_up_detection": m.precision_recall_f1(gold_fu, pred_fu),
        "follow_up_accuracy": m.accuracy(gold_fu, pred_fu),
        "per_category_accuracy": {},
    }
    by_cat: dict[str, list[bool]] = defaultdict(list)
    for a, p in zip(answers, pred_fu, strict=True):
        by_cat[a["category"]].append(a["needs_follow_up"] == p)
    result["per_category_accuracy"] = {c: round(sum(v) / len(v), 4) for c, v in sorted(by_cat.items())}

    if all("label" in o for o in outputs):
        gold_l = [a["label"] for a in answers]
        pred_l = [o["label"] for o in outputs]
        result["label_accuracy"] = m.accuracy(gold_l, pred_l)
        result["label_kappa"] = m.cohen_kappa(gold_l, pred_l)
    if outputs and all("maturity" in o for o in outputs):
        pairs = [
            (a["maturity"], o["maturity"])
            for a, o in zip(answers, outputs, strict=True)
            if a["maturity"] is not None and o["maturity"] is not None
        ]
        if pairs:
            result["maturity_qwk"] = m.quadratic_weighted_kappa([p[0] for p in pairs], [p[1] for p in pairs], 0, 5)
            result["maturity_mae"] = m.mean([abs(p[0] - p[1]) for p in pairs])
    return result


def retrieval(system, docs: list[dict], k: int = 5, controls_per_doc: int | None = None) -> dict:
    """Given a control's question, does the system retrieve the passage that answers it?"""
    recalls1, recalls_k, rrs, ndcgs = [], [], [], []
    started = time.perf_counter()
    n_queries = 0
    for doc in docs:
        evidence = {p["control_id"]: p["id"] for p in doc["passages"] if p["control_id"]}
        control_ids = sorted(evidence)
        if controls_per_doc:
            control_ids = control_ids[:controls_per_doc]
        for cid in control_ids:
            relevant = {evidence[cid]}
            ranked = system.retrieve(doc, CONTROLS_BY_ID[cid].question, k)
            recalls1.append(m.recall_at_k(relevant, ranked, 1))
            recalls_k.append(m.recall_at_k(relevant, ranked, k))
            rrs.append(m.reciprocal_rank(relevant, ranked))
            ndcgs.append(m.ndcg_at_k(relevant, ranked, k))
            n_queries += 1
    elapsed = time.perf_counter() - started
    return {
        "n_queries": n_queries,
        "k": k,
        "recall_at_1": m.mean(recalls1),
        f"recall_at_{k}": m.mean(recalls_k),
        "mrr": m.mean(rrs),
        f"ndcg_at_{k}": m.mean(ndcgs),
        "ms_per_query": 1000 * elapsed / max(n_queries, 1),
    }


def real_seeded_gaps(system, real_docs: list[dict]) -> dict:
    """Real documents: does removing a covered domain's paragraphs make the system flag it?

    * ``seeded_gap_recall``: share of variants (one per covered domain) where the
      removed domain is flagged as a gap. Exact by construction.
    * ``false_gap_rate``: share of covered domains (silver label) flagged as gaps
      in the unmodified documents.
    """
    from cyberai_eval.real import seeded_variant

    flagged_removed, false_flags, covered_total = [], 0, 0
    started = time.perf_counter()
    for doc in real_docs:
        covered = [d for d, v in doc["domains"].items() if v["present"]]
        original_gaps = system.domain_gaps(doc["text"])
        false_flags += sum(d in original_gaps for d in covered)
        covered_total += len(covered)
        for domain in covered:
            variant, removed = seeded_variant(doc["text"], domain)
            if removed == 0:
                continue
            flagged_removed.append(domain in system.domain_gaps(variant))
    return {
        "n_docs": len(real_docs),
        "n_variants": len(flagged_removed),
        "seeded_gap_recall": m.mean([float(x) for x in flagged_removed]),
        "false_gap_rate": false_flags / covered_total if covered_total else 0.0,
        "covered_domains": covered_total,
        "seconds": time.perf_counter() - started,
    }


_GENERIC_HEADINGS = {
    "purpose",
    "scope",
    "policy",
    "definitions",
    "overview",
    "introduction",
    "references",
    "revision history",
    "contents",
    "table of contents",
    "authority",
    "applicability",
}


def real_section_retrieval(system, real_docs: list[dict], per_doc: int = 10, k: int = 5) -> dict:
    """Real documents, proxy labels: a section heading is the query, its chunks are relevant.

    The heading text itself is not part of any chunk, so a system has to match the
    section's content. Generic headings ("Purpose", "Scope", ...) and sections
    without body text are skipped. Labels are exact given the chunker's sections,
    but the task is easier than a user's question; read it as a check that the
    ranking transfers to real writing, not as an absolute score.
    """
    import re

    from app.services.retrieval import HybridIndex, chunk_text

    recalls, rrs, n = [], [], 0
    started = time.perf_counter()
    for doc in real_docs:
        chunks = chunk_text(doc["text"], doc["doc_id"])
        by_section: dict[str, set[str]] = {}
        for c in chunks:
            if c.section:
                by_section.setdefault(c.section.split(" > ")[-1], set()).add(c.id)
        queries = []
        for heading, ids in by_section.items():
            query = re.sub(r"^[\d.]+\s*", "", heading).strip()
            if len(query.split()) >= 2 and query.lower() not in _GENERIC_HEADINGS and len(ids) < len(chunks) / 2:
                queries.append((query, ids))
        if not queries:
            continue
        index = HybridIndex(chunks, dense=system.mode != "bm25")
        for query, relevant in queries[:per_doc]:
            ranked = [h.chunk.id for h in index.search(query, k=k, mode=system.mode)]
            recalls.append(1.0 if relevant & set(ranked) else 0.0)
            rrs.append(m.reciprocal_rank(relevant, ranked))
            n += 1
    return {
        "n_queries": n,
        "hit_at_5": m.mean(recalls),
        "mrr": m.mean(rrs),
        "ms_per_query": 1000 * (time.perf_counter() - started) / max(n, 1),
    }


STATE_TO_LABEL = {"full": "yes", "partial": "partial", "absent": "no", "omitted": "no"}


def prefill(system, docs: list[dict]) -> dict:
    """Draft answers from a policy, then ask only about the rest.

    Gold answer per control comes from the document's control state (full = yes,
    partial = partial, absent = no, omitted = no). An omitted control has no
    evidence in the document, so any draft for it is a false-evidence error.
    """
    drafted = correct = omitted_total = omitted_drafted = asked = 0
    per_state: dict[str, list[int]] = {s: [0, 0] for s in STATE_TO_LABEL}  # [drafted, correct]
    started = time.perf_counter()
    n_controls = 0
    for doc in docs:
        for d in system.draft(doc):
            state = doc["control_states"][d.control_id]
            n_controls += 1
            if state == "omitted":
                omitted_total += 1
            if d.status != "drafted":
                asked += 1
                continue
            drafted += 1
            ok = d.label == STATE_TO_LABEL[state]
            correct += ok
            per_state[state][0] += 1
            per_state[state][1] += ok
            if state == "omitted":
                omitted_drafted += 1
    return {
        "n_docs": len(docs),
        "n_controls": n_controls,
        "auto_answered_share": drafted / n_controls if n_controls else 0.0,
        "draft_accuracy": correct / drafted if drafted else 0.0,
        "false_evidence_rate": omitted_drafted / omitted_total if omitted_total else 0.0,
        "questions_per_assessment": asked / len(docs) if docs else 0.0,
        "final_accuracy_if_user_answers_rest": (correct + asked) / n_controls if n_controls else 0.0,
        "draft_accuracy_by_state": {s: (v[1] / v[0] if v[0] else None) for s, v in per_state.items()},
        "drafts_by_state": {s: v[0] for s, v in per_state.items()},
        "ms_per_document": 1000 * (time.perf_counter() - started) / max(len(docs), 1),
    }
