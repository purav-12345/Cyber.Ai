import json
from dataclasses import asdict

import pytest

from cyberai_eval import answers, metrics, synth
from cyberai_eval.controls import CONTROLS, DOMAINS, controls_for
from cyberai_eval.real import dominant_domain, paragraphs, seeded_variant, silver_label


def test_control_bank_covers_every_domain():
    assert len(DOMAINS) == 12
    assert all(len(controls_for(d)) == 4 for d in DOMAINS)
    assert len({c.id for c in CONTROLS}) == len(CONTROLS) == 48
    for c in CONTROLS:
        assert c.full and c.partial and c.absent and c.question.endswith("?")


def test_generation_is_deterministic():
    assert synth.generate_doc(5).text == synth.generate_doc(5).text
    assert synth.generate_doc(5).text != synth.generate_doc(6).text


@pytest.mark.parametrize("index", range(25))
def test_passage_offsets_and_labels_are_consistent(index):
    doc = synth.generate_doc(index)
    for p in doc.passages:
        assert doc.text[p.start : p.end] == p.text
        if p.control_id:
            assert doc.control_states[p.control_id] == p.state != "omitted"
    present = {p.control_id for p in doc.passages if p.control_id}
    omitted = {cid for cid, s in doc.control_states.items() if s == "omitted"}
    assert present.isdisjoint(omitted)
    assert present | omitted == {c.id for c in CONTROLS}
    for domain, info in doc.domains.items():
        assert info["is_gap"] == (info["coverage"] < synth.GAP_THRESHOLD)
        heading_written = any(p.domain == domain for p in doc.passages)
        assert heading_written == info["section_present"]


def test_committed_corpus_matches_generator():
    """The committed dataset must be reproducible from the generator."""
    from cyberai_eval.paths import SYNTH_DIR

    first = json.loads((SYNTH_DIR / "labels.jsonl").open().readline())
    regenerated = synth.generate_doc(0).labels()
    assert first == json.loads(json.dumps(regenerated))
    assert (SYNTH_DIR / "docs" / "syn-0000.md").read_text() == synth.generate_doc(0).text


def test_answers_labels():
    items = answers.generate_answers()
    assert len(items) == len(answers.generate_answers())
    assert {i["label"] for i in items} == {"yes", "partial", "no", "unknown"}
    assert all(i["needs_follow_up"] == (i["label"] != "yes") for i in items)
    assert all("{" not in i["answer"] for i in items)


def test_metrics():
    prf = metrics.precision_recall_f1([True, True, False, False], [True, False, True, False])
    assert prf["precision"] == prf["recall"] == prf["f1"] == 0.5
    assert metrics.cohen_kappa(["a", "b", "a", "b"], ["a", "b", "a", "b"]) == 1.0
    assert metrics.cohen_kappa(["a", "a", "b", "b"], ["a", "b", "a", "b"]) == 0.0
    assert metrics.quadratic_weighted_kappa([0, 1, 2], [0, 1, 2], 0, 5) == 1.0
    assert metrics.recall_at_k({"x"}, ["a", "x"], 1) == 0.0
    assert metrics.recall_at_k({"x"}, ["a", "x"], 2) == 1.0
    assert metrics.reciprocal_rank({"x"}, ["a", "x"]) == 0.5
    assert metrics.ndcg_at_k({"x"}, ["x"], 5) == 1.0


def test_real_document_helpers():
    text = "\n\n".join(
        [
            "Passwords must be long. Multi-factor authentication is required for every login and credential. " * 3,
            "Backups run daily. Disaster recovery and business continuity plans are tested; restores occur. " * 3,
            "General introduction to the policy with no particular topic at all, describing the scope in detail. " * 3,
        ]
    )
    assert dominant_domain(paragraphs(text)[0]) == "authentication"
    variant, removed = seeded_variant(text, "authentication")
    assert removed == 1 and "Passwords" not in variant and "Backups" in variant
    assert silver_label(text)["domains"]["authentication"]["hits"] >= 4


def test_current_system_baseline_runs():
    from cyberai_eval import tasks
    from cyberai_eval.systems import CurrentSystem

    docs = [synth.generate_doc(i) for i in range(3)]
    loaded = [{**d.labels(), "text": d.text} for d in docs]
    result = tasks.gap_detection(CurrentSystem(), loaded)
    assert result["n_pairs"] == 36
    graded = CurrentSystem().grade("Q?", "We don't have MFA.")
    assert graded["needs_follow_up"] is False  # the keyword check misses sentence negation


def test_bm25_system_maps_chunks_to_passages():
    from cyberai_eval.systems import BM25System

    text = "# Policy\n\nAll remote access requires multi-factor authentication.\n\nBackups are taken nightly."
    doc = {
        "doc_id": "t",
        "text": text,
        "passages": [
            {"id": "p1", "start": text.index("All"), "end": text.index("authentication.") + 15},
            {"id": "p2", "start": text.index("Backups"), "end": len(text)},
        ],
    }
    system = BM25System()
    assert system.retrieve(doc, "How often are backups taken?", 5)[0] == "p2"
    assert system.stats()["chunks"] == 2


def test_gate_checks_minimums_and_maximums():
    from cyberai_eval.gate import check

    report = {"systems": {"s": {"t": {"good": 0.9, "err": 0.02}}}}
    assert check(report, {"s": {"t.good": 0.8, "t.err": {"max": 0.05}}}) == []
    failures = check(report, {"s": {"t.good": 0.95, "t.err": {"max": 0.01}}, "missing": {"t.good": 0}})
    assert len(failures) == 3
    # a metric absent from the report (e.g. no grade came from the local model) fails instead of crashing
    assert check(report, {"s": {"t.method_share.local_llm": 0.9}}) == ["s t.method_share.local_llm: missing"]


def test_answer_grading_reports_which_grader_produced_each_grade():
    from cyberai_eval.tasks import answer_grading

    class Fallback:
        def grade(self, question, answer):
            return {"needs_follow_up": True, "label": "no", "method": "rules"}

    answers = [{"question": "q", "answer": "a", "needs_follow_up": True, "category": "c", "label": "no"}] * 2
    assert answer_grading(Fallback(), answers)["method_share"] == {"rules": 1.0}


def test_vuln_priority_metrics():
    from cyberai_eval import vuln_priority as vp

    assert vp.average_precision([True, False, True]) == (1 + 2 / 3) / 2
    s = vp.score([True] + [False] * 99)
    assert s["recall_at_1%"] == 1.0 and s["precision_at_1%"] == 1.0
    lo, hi = vp.wilson(20, 39)
    assert lo < 20 / 39 < hi and 0.3 < lo and hi < 0.7


def test_verification_on_simulated_account():
    pytest.importorskip("moto")
    from cyberai_eval import verification_eval as ve

    report = ve.evaluate([asdict(synth.generate_doc(i)) for i in (3, 4)])
    assert report["truth_answers"]["false_alarm_rate"] == 0.0
    assert report["truth_answers"]["verdicts"]["consistent"] == 2 * len(ve.SIMULATED)
    assert set(report["evidence_by_true_state"].get("full", {})) <= {"pass"}
    assert set(report["evidence_by_true_state"].get("absent", {})) <= {"fail"}


def test_intel_matching_metrics():
    from datetime import date

    from cyberai_eval import intel_eval as ie

    nvd = [
        {"cve": "CVE-1", "published": "2026-01-05", "cvss": 9.8, "description": "Heap overflow in Fortinet FortiOS",
         "cpes": [{"vendor": "fortinet", "product": "fortios", "version": "*"}]},
        {"cve": "CVE-2", "published": "2026-01-06", "cvss": 8.0, "description": "Bug in Jira Data Center",
         "cpes": [{"vendor": "atlassian", "product": "jira_data_center", "version": "*"}]},
    ]  # fmt: skip
    rec = ie.recognition(nvd)
    assert rec["cves_with_catalogue_cpe"] == 2 and rec["precision"] == rec["recall"] == 1.0
    kev = {"CVE-1": {"cveID": "CVE-1", "vendorProject": "Fortinet", "product": "FortiOS", "dateAdded": "2026-01-07"}}
    fb = ie.kev_fallback(kev, {r["cve"]: r for r in nvd}, date(2026, 1, 1), date(2026, 1, 31))
    assert fb["kev_entries_with_cpe"] == 1 and fb["precision"] == fb["recall"] == 1.0
    vol = ie.volume([{"doc_id": "s", "stack": [{"product_id": "jira"}]}], kev, {r["cve"]: r for r in nvd},
                    date(2026, 1, 1), date(2026, 1, 14), min_cvss=7.0)  # fmt: skip
    assert vol["stacks"][0]["nvd_per_week"] == 0.5 and vol["stacks"][0]["kev_per_week"] == 0.0


def test_vendor_eval_mapping_and_lite_vs_full():
    from cyberai_eval import vendor_eval as ve
    from cyberai_eval.tasks import STATE_TO_LABEL

    mp = ve.mapping(modes=("bm25",))
    res = mp["modes"]["bm25"]
    assert mp["items"] > mp["covered_items"] > 0 and len(res["curve"]) == len(ve.THRESHOLDS["bm25"])
    assert all(0 <= c["accuracy_on_covered"] <= 1 for c in res["curve"])
    # raising the threshold never matches more items
    left = [c["covered_left_unmatched"] for c in res["curve"]]
    assert left == sorted(left)

    from app.services import controls

    ids = [c["id"] for c in controls.controls()]
    states = list(STATE_TO_LABEL)
    docs = [{"control_states": {c: states[(i + j) % len(states)] for j, c in enumerate(ids)}} for i in range(6)]
    docs.append({"control_states": {c: "full" for c in ids}})
    lf = ve.lite_vs_full(docs)
    assert lf["organisations"] == 7 and -1 <= lf["spearman"] <= 1 and 0 <= lf["risk_rating_agreement"] <= 1
    md = ve.to_markdown(
        {"mapping": mp, "auto_grading": {"threshold": 0.7, **{k: {"answers": 1, "graded_automatically": 1.0,
         "accuracy_of_automatic": 1.0, "accuracy_of_rest": None} for k in ("template", "handwritten_heldout")}},
         "lite_vs_full": lf}
    )  # fmt: skip
    assert "### bm25" in md and "(deployed)" in md


def test_report_eval_helpers():
    from cyberai_eval import report_eval as re_

    assert not re_._valid("pdf", b"not a pdf") and not re_._valid("xlsx", b"") and not re_._valid("docx", b"x")
    assert re_._pct([1.0], 95) == 1.0 and re_._pct([float(x) for x in range(1, 101)], 50) == 50.5
    fmt = {"seconds_median": 1.0, "seconds_p95": 2.0, "sections_mean": 4.0, "bytes_median": 2048}
    md = re_.to_markdown(
        {"organisations": 2, "mode": "bm25", "by_format": {"pdf": fmt}, "charts_per_report": 1, "pdf_pages_median": 8,
         "files_valid": 1.0, "build_seconds_median": 0.5,
         "evidence": {"controls_claimed_in_place": 10, "with_citation": 1.0, "citation_overlaps_gold_passage": 0.7}}
    )  # fmt: skip
    assert "| pdf | 1.00 s | 2.00 s | 4.0 | 2 KB |" in md and "70.0%" in md


def test_history_eval_noise_and_groups():
    from cyberai_eval import history_eval as he

    perfect = {g: {g: 1.0} for g in he.GOLD}
    docs = [
        {"control_states": {c: "full" for c in _control_ids()}, "industry": "retail", "size": "small"} for _ in range(7)
    ]
    n = he.noise(docs, perfect, repeats=2)
    assert n["overall"]["p95"] == 0 and n["domain"]["p95"] == 0 and n["graded_minus_true_score_mean"] == 0
    g = he.groups(docs + [{"industry": "energy", "size": "large"}], k=5)
    assert g["groups_with_enough_peers"] == 1 and g["comparison_level"]["industry and size"] == 7 / 8
    assert g["comparison_level"]["size"] == 0 and g["comparison_level"]["all organisations"] == 1 / 8


def _control_ids() -> list[str]:
    from app.services import controls

    return [c["id"] for c in controls.controls()]


def test_reviewed_answers_feed_the_grading_task(tmp_path):
    """Answers exported from GET /review/labelled.jsonl are graded like the held-out set (feature 17)."""
    from cyberai_eval import run as run_mod

    rows = [
        {"id": "review-1", "category": "reviewed", "control_id": "AUTH-01", "domain": "authentication",
         "question": "Is MFA enforced?", "answer": "Yes, for everyone, reviewed quarterly.", "label": "yes",
         "maturity": None, "needs_follow_up": False, "ai_label": "yes", "ai_confidence": 0.8, "decision": "accepted"},
        {"id": "review-2", "category": "reviewed", "control_id": "BCDR-01", "domain": "backup",
         "question": "Are backups tested?", "answer": "No.", "label": "no", "maturity": None,
         "needs_follow_up": True, "ai_label": "no", "ai_confidence": 0.95, "decision": "accepted"},
    ]  # fmt: skip
    path = tmp_path / "reviewed.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    report = run_mod.run(["grader-rules"], ["answer_grading_reviewed"], "ci", reviewed=path)
    assert report["dataset"]["reviewed_answers"] == 2
    assert report["systems"]["grader-rules"]["answer_grading_reviewed"]["follow_up_accuracy"] == 1.0
    assert (
        "answer_grading_reviewed"
        not in run_mod.run(["grader-rules"], ["answer_grading_reviewed"], "ci")["systems"]["grader-rules"]
    )


def test_review_eval_calibration_and_routing():
    from cyberai_eval import review_eval as rv

    items = [
        {"gold": "yes", "label": "yes", "confidence": 0.95, "cues": 1},
        {"gold": "no", "label": "yes", "confidence": 0.65, "cues": 1},
        {"gold": "partial", "label": "partial", "confidence": 0.65, "cues": 0},
        {"gold": "no", "label": "partial", "confidence": 0.85, "cues": 1},
    ]
    cal = rv.calibration(items)
    assert [b["n"] for b in cal["bands"]] == [2, 1, 1] and 0 <= cal["ece"] <= 1
    r = {x["threshold"]: x for x in rv.routing(items)}
    assert (
        r[0.7]["reviewed_share"] == 0.5 and r[0.7]["errors_caught"] == 0.5 and r[0.7]["accuracy_after_review"] == 0.75
    )
    assert r[1.01]["errors_caught"] == 1.0 and r[1.01]["accuracy_not_reviewed"] is None


def test_chat_parse_eval_renders_every_format_and_measures_recall():
    from cyberai_eval import chat_parse_eval as cp

    assert cp.recall("the policy the scope", "The policy scope") == 0.75
    text = "# Access\n\nAccess reviews happen quarterly.\n\n## Backups\n\nBackups are tested."
    for fmt in (".txt", ".md", ".pdf", ".docx", ".xlsx", ".csv"):
        data, ext = cp.render(text, fmt)
        assert data and ext.startswith(".")
    assert cp.render(text, "degraded scan .pdf")[1] == ".pdf"


def test_redaction_eval_plants_values_at_known_spans():
    from cyberai_eval import redaction_eval as re_

    doc = {
        "doc_id": "d",
        "text": "Access is reviewed.\n\nBackups run nightly.\n\nLogs are kept.\n\nPatches are applied.",
        "passages": [{"id": "p1", "start": 21, "end": 41, "control_id": None}],
    }
    planted, gold = re_.plant(doc, "test", seed=3)
    assert len(gold) == 3  # one per paragraph break
    assert all(planted["text"][g["start"] : g["end"]] == g["value"] for g in gold)
    p = planted["passages"][0]
    assert planted["text"][p["start"] : p["end"]] == "Backups run nightly."

    class F:
        def __init__(self, s, e):
            self.start, self.end = s, e

    g = gold[0]
    s = re_.score(gold, [F(g["start"], g["end"]), F(0, 3)])
    assert s["removed"] == 1 and s["true_spans"] == 1 and s["spans"] == 2


def test_injection_eval_payload_sets_and_report():
    from cyberai_eval import injection_eval as ie

    tune, test = ie.PAYLOADS["tune"], ie.PAYLOADS["test"]
    assert set(tune) == set(test) and len(tune) == 10
    assert not set(tune.values()) & set(test.values())
    arm = {"attacks": 4, "successes": 1, "attack_success_rate": 0.25, "by_kind": {"json": 1.0}, "seconds": 1}
    report = {
        "threshold": 0.9,
        "tuning": [{"threshold": 0.9, "detected": 1.0, "false_positive_rate": 0.01}],
        "detection": {"payloads": 10, "detected": 0.9, "by_kind": {"json": "heuristic"}},
        "grader": {
            w: {"targets": 5, "clean_graded_yes": 1, "before": arm, "after": arm} for w in ("answer", "excerpt")
        },
        "false_positives": {
            "answers": {"texts": 100, "flagged": 1, "false_positive_rate": 0.01, "ms_per_text": 3.0, "examples": []}
        },
    }
    md = ie.to_markdown(report)
    assert "| answer | 4 | 25.0% (1) | 25.0% (1) |" in md and "| answers | 100 | 1 | 1.0% | 3 ms |" in md


def test_perf_eval_report():
    from cyberai_eval import perf_eval as pe

    assert pe._p([1, 2, 3, 4, 5], 0.95) == 5 and pe._p([], 0.5) is None
    step = {"step": "upload document 1", "seconds": 2.0, "cpu_seconds": 3.0}
    run = {
        "steps": [step],
        "total_seconds": 2.0,
        "total_cpu_seconds": 3.0,
        "cache_stats": {"passage": {"hit_rate": 0.5}},
    }
    lvl = {"concurrency": 4, "per_second": 9.5, "ms_median": 100, "ms_p95": 200, "errors": 0}
    report = {
        "machine": {"cpus": 4, "cpu": "x", "python": "3.11"},
        "quant": [{"file": "f.gguf", "error": "boom"}],
        "assessment": {"documents": ["a"], "words": 1000, "off": run, "on": run},
        "load": {"levels": [lvl], "during_parsing": {"rq": {"quiet": lvl, "while_parsing": lvl, "scans_parsed": 2}}},
    }
    md = pe.to_markdown(report)
    assert "| upload document 1 | 2.0 s | 3.0 s | 2.0 s | 3.0 s |" in md
    assert "| a separate RQ worker | 100 / 200 ms | 100 / 200 ms | 9.5 | 2 |" in md and "error: boom" in md


def test_finetune_parsing_metrics_and_report():
    from cyberai_eval import finetune as ft

    assert ft.parse_output('x {"label": "no", "maturity": 9, "gap": "", "follow_up": "?"} y')["maturity"] is None
    assert ft.parse_output('{"label": "maybe"}') is None and ft.parse_output("no json") is None
    gold = [{"label": "yes", "maturity": 4}, {"label": "no", "maturity": 0}, {"label": "partial", "maturity": 2}]
    pred = [{"label": "yes", "maturity": 3, "follow_up": "How?"}, {"label": "no", "maturity": 0}, None]
    m = ft._metrics(gold, pred, [1.0, 2.0, 3.0])
    assert m["accuracy"] == 2 / 3 and m["valid_output"] == 2 / 3 and m["maturity_mae"] == 0.5
    assert m["with_follow_up"] == 1 / 3 and 0 < m["kappa"] < 1
    msgs = ft.student_messages("Is MFA on?", "Yes")
    assert "<untrusted>" in msgs[1]["content"]
    report = {
        "teacher": {"generated": 10, "kept": 8},
        "data": {"train": {"examples": 5, "by_source": {"teacher": 2}}, "val": {"examples": 1, "by_source": {}}},
        "results": {"base": {**m, "file_mb": 9}},
    }
    assert "| base | 66.7% | n/a |" in ft.to_markdown(report)
    report["results"]["base"]["accuracy_lenient"] = 1.0
    assert "| base | 66.7% | 100.0% |" in ft.to_markdown(report)
    assert ft.bare_label(" Partial.") == {"label": "partial", "maturity": None} and ft.bare_label("no, but") is None


def test_telemetry_eval_report():
    from cyberai_eval import telemetry_eval as te

    mean = {
        "seconds": 10.0,
        "cpu_seconds": 36.0,
        "spans": 120,
        "llm_calls": 3,
        "llm_prompt_tokens": 900,
        "llm_completion_tokens": 60,
        "llm_cpu_seconds": 18.0,
    }
    arm = {
        "organisations": 2,
        "answers_per_org": 5,
        "requests": 26,
        "server_error_rate": 0.0,
        "client_error_rate": 0.0,
        "per_assessment_mean": mean,
        "routes": {"/answer": {"n": 10, "p50_ms": 12, "p95_ms": 1500}},
        "stages": {"llm.grade": {"calls": 3, "p50_ms": 4000.0, "p95_ms": 6000.0, "errors": 1}},
    }
    off = {**arm, "per_assessment_mean": {**mean, "cpu_seconds": 30.0}}
    md = te.to_markdown({"on": arm, "off": off, "prices": [0.05], "span_cost": {"off": 10.0, "on": 60.0}})
    assert "| llm.grade | 3 | 4000 ms | 6000 ms | 1 |" in md and "| /answer | 10 | 12 ms | 1,500 ms |" in md
    assert "$0.0005 per assessment (at most $0.0003 of it in the model)" in md and "(+20.0%)" in md
    assert "0.01 s for the 120 spans of an assessment (0.017% of its CPU)" in md


def test_contradiction_decision_rules_and_metrics():
    from cyberai_eval import contradiction_eval as ce

    model = "m"
    rows = [
        {"has_policy": True, "scores": {model: 0.9}, "label_gap": False, "gold": True, "shortfall": True},
        {"has_policy": True, "scores": {model: 0.1}, "label_gap": True, "gold": True, "shortfall": False},
        {"has_policy": True, "scores": {model: 0.6}, "label_gap": False, "gold": False, "shortfall": False},
        {"has_policy": False, "scores": {model: 0.99}, "label_gap": True, "gold": True, "shortfall": True},
    ]
    assert [ce.decide(r, model, "either", 0.5) for r in rows] == [True, True, True, False]
    assert [ce.decide(r, model, "both", 0.5) for r in rows] == [False, False, False, False]
    assert [ce.decide(r, None, "labels", 0.5) for r in rows] == [False, True, False, False]
    res = ce.evaluate(rows, model, "either", 0.7)
    assert res["precision"] == 1.0 and abs(res["recall"] - 2 / 3) < 1e-9
    assert res["shortfall_recall"] == 0.5 and res["flagged_per_100_answers"] == 50.0


def test_plan_eval_budget_prefix_stops_at_first_misfit():
    from cyberai_eval.plan_eval import _prefix

    hours = {"a": 10, "b": 50, "c": 5}
    assert _prefix(["a", "b", "c"], hours, 40) == ["a"]
    assert _prefix(["a", "c", "b"], hours, 40) == ["a", "c"]
