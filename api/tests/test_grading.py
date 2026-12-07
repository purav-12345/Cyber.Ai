"""Answer grading: rules, the local-LLM cascade and the /answer endpoint."""

from __future__ import annotations

import json

import pytest

from app.services import grading
from app.services.grading import local_llm, rules

Q = "Is multi-factor authentication required for remote access?"


@pytest.mark.parametrize(
    ("answer", "label"),
    [
        ("Yes", "yes"),
        ("Yes, it is enforced for all users and audited every quarter.", "yes"),
        ("We never make exceptions to MFA.", "yes"),
        ("No", "no"),
        ("We don't have MFA.", "no"),
        ("There is no policy for that.", "no"),
        ("We're planning to roll it out next quarter.", "no"),
        ("Not yet, budget was approved for next year.", "no"),
        ("Only for administrators at the moment.", "partial"),
        ("It's done informally, nothing is written down.", "partial"),
        ("The VPN has it, but the webmail does not have MFA.", "partial"),
        ("I'm not sure, I'd need to check with IT.", "unknown"),
        ("", "unknown"),
    ],
)
def test_rules_labels(answer, label):
    assert rules.grade(Q, answer).label == label


def test_rules_maturity_rises_with_evidence():
    plain = rules.grade(Q, "Yes, it is required.")
    measured = rules.grade(Q, "Yes, it is required and reviewed quarterly.")
    optimised = rules.grade(Q, "Yes, enforced and continuously monitored, 99% enrolment tracked.")
    assert plain.maturity == 3 and measured.maturity == 4 and optimised.maturity == 5


def test_needs_follow_up_and_dict():
    g = rules.grade(Q, "Only for admins.")
    d = g.to_dict()
    assert d["needs_follow_up"] is True and d["method"] == "rules" and d["cues"]
    assert rules.grade(Q, "Yes").needs_follow_up is False


def test_descriptive_answers_have_low_confidence():
    assert rules.grade(Q, "Duo on the VPN.").confidence < 0.7


class FakeLlama:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    def create_chat_completion(self, **kwargs):
        self.calls.append(kwargs)
        return {"choices": [{"message": {"content": json.dumps(self.payload)}}]}


@pytest.fixture
def fake_llm(monkeypatch):
    def install(payload):
        from app.services.retrieval import models

        fake = FakeLlama(payload)
        monkeypatch.setattr(local_llm, "load_model", lambda: fake)
        models._caches()["grade"].data.clear()  # a new fake model: earlier grades no longer apply
        return fake

    return install


def test_cascade_uses_llm_only_when_rules_unsure(fake_llm):
    fake = fake_llm({"label": "partial", "maturity": 2, "reason": "Admins excluded."})
    confident = grading.grade(Q, "No", strategy="cascade")
    assert confident.method == "rules" and not fake.calls
    unsure = grading.grade(Q, "Duo on the VPN.", strategy="cascade", context="Policy text")
    assert unsure.method == "local_llm" and unsure.label == "partial" and unsure.maturity == 2
    prompt = fake.calls[0]["messages"][-1]["content"]
    assert "Policy text" in prompt and fake.calls[0]["temperature"] == 0.0


def test_llm_output_is_sanitised(fake_llm):
    fake_llm({"label": "unknown", "maturity": 4, "reason": "x"})
    assert grading.grade(Q, "hmm", strategy="llm").maturity is None
    # Output outside the schema is rejected (feature 22) and the rules grade is kept.
    for bad in ({"label": "yes", "maturity": 9, "reason": "x"}, {"label": "maybe", "maturity": 1, "reason": "x"}):
        fake_llm(bad)
        assert grading.grade(Q, "hmm", strategy="llm").method == "rules"


def test_cascade_falls_back_to_rules_without_model(monkeypatch):
    def unavailable():
        raise local_llm.LocalLLMUnavailable("no model")

    monkeypatch.setattr(local_llm, "load_model", unavailable)
    g = grading.grade(Q, "Duo on the VPN.", strategy="cascade")
    assert g.method == "rules" and g.label == "yes"


def test_default_strategy_follows_settings(monkeypatch, fake_llm):
    fake = fake_llm({"label": "no", "maturity": 0, "reason": "x"})
    assert grading.grade(Q, "Duo on the VPN.").method == "rules"  # grader disabled in tests
    monkeypatch.setenv("ENABLE_LLM_GRADER", "1")
    from app.config import get_settings

    get_settings.cache_clear()
    assert grading.grade(Q, "Duo on the VPN.").method == "local_llm" and fake.calls


def test_answer_endpoint_grades_and_cites(client, pdf_bytes, monkeypatch):
    from app.services import llm

    monkeypatch.setattr(llm, "generate_follow_up_question", lambda reason, sources=None: "Which systems lack it?")
    doc = pdf_bytes("Multi-factor authentication is required for all remote access.")
    client.post("/upload", files={"file": ("p.pdf", doc, "application/pdf")})
    r = client.post("/answer", json={"question": Q, "answer": "Only for administrators."}).json()
    assert r["grade"]["label"] == "partial" and r["grade"]["maturity"] == 2
    assert r["follow_up_question"] == "Which systems lack it?"
    assert r["evidence"][0]["document"] == "p.pdf"


def test_finetuned_grader_returns_gap_and_follow_up(fake_llm, monkeypatch, client):
    monkeypatch.setenv("GRADER_PROMPT", "finetuned")
    from app.config import get_settings

    get_settings.cache_clear()
    fake = fake_llm(
        {
            "label": "partial",
            "maturity": 2,
            "gap": "Domain admins are not covered.",
            "follow_up": "When will MFA be enforced for domain admins?",
        }
    )
    g = grading.grade(Q, "Duo on the VPN only.", strategy="llm", context="Policy text")
    assert g.label == "partial" and g.cues[0] == "Domain admins are not covered."
    assert g.follow_up == "When will MFA be enforced for domain admins?"
    assert g.to_dict()["follow_up"] == g.follow_up
    msgs = fake.calls[0]["messages"]
    assert msgs[0]["content"] == local_llm.STUDENT_PROMPT and "Policy text" not in msgs[-1]["content"]
    # Extra or missing fields are rejected and the rules grade is kept.
    fake_llm({"label": "yes", "maturity": 3, "reason": "x"})
    assert grading.grade(Q, "hmm", strategy="llm").method == "rules"
    fake_llm({"label": "yes", "maturity": 3, "gap": "", "follow_up": "", "note": "x"})
    assert grading.grade(Q, "hmm", strategy="llm").method == "rules"
    # A "yes" carries no follow-up question.
    fake_llm({"label": "yes", "maturity": 4, "gap": "", "follow_up": "Anything else?"})
    assert grading.grade(Q, "hmm", strategy="llm").follow_up == ""


def test_assessment_uses_the_finetuned_follow_up(fake_llm, monkeypatch, client):
    monkeypatch.setenv("GRADER_PROMPT", "finetuned")
    monkeypatch.setenv("ENABLE_LLM_GRADER", "1")
    from app.config import get_settings

    get_settings.cache_clear()
    fake_llm({"label": "no", "maturity": 1, "gap": "Only planned.", "follow_up": "Who owns the MFA rollout plan?"})
    r = client.post("/answer", json={"question": Q, "answer": "We are evaluating vendors for it."})
    assert r.status_code == 200, r.text
    assert r.json()["follow_up_question"] == "Who owns the MFA rollout plan?"


def test_grader_file_is_pinned_and_models_can_be_prefetched(monkeypatch):
    """Feature 32: the GGUF comes from a pinned revision (offline-capable); fetch_models lists every model."""
    import huggingface_hub

    from app import fetch_models
    from app.config import get_settings

    calls = []
    monkeypatch.setattr(huggingface_hub, "hf_hub_download", lambda *a, **kw: calls.append((a, kw)) or "/m/x.gguf")
    assert local_llm.model_file("Qwen/Qwen2.5-1.5B-Instruct-GGUF", "q4.gguf") == "/m/x.gguf"
    assert calls[0][1]["revision"] == get_settings().grader_model_revision and len(calls[0][1]["revision"]) == 40

    for var in ("ENABLE_DENSE", "ENABLE_RERANK", "ENABLE_NLI", "ENABLE_INJECTION_CLASSIFIER", "ENABLE_LLM_GRADER"):
        monkeypatch.setenv(var, "1")
    monkeypatch.setenv("SHADOW_GRADER_MODEL_FILE", "q5.gguf")
    get_settings.cache_clear()
    names = [name for name, _ in fetch_models.plan()]
    assert [n.split()[0] for n in names] == ["embeddings", "reranker", "injection", "NLI", "grader", "shadow"]


@pytest.mark.parametrize(
    "passage",
    [
        "- Systems are not scanned for vulnerabilities.",
        "- Laptops and USB drives are not encrypted.",
        "- Logs are not monitored and nobody reviews alerts.",
        "- The portal has never been penetration tested.",
        "- No internal or external security audits have been performed in the last three years.",
        "3. No recovery time or recovery point objectives are defined.",
    ],
)
def test_rules_read_negated_policy_bullets(passage):
    """Policy passages: passive negations, and a "No ..." sentence behind a list marker."""
    assert rules.grade("Is this control in place?", passage).label == "no"


def test_rules_list_markers_do_not_change_affirmative_bullets():
    passage = "- The server room door is controlled by a key card and access is logged."
    g = rules.grade("Is physical access controlled?", passage)
    assert g.label == "yes"
