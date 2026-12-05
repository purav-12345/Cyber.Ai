"""Policy-practice contradictions (feature 10)."""

from __future__ import annotations

import numpy as np
import pytest

from app.services import contradictions

POLICY = """# Access Control Policy

## Authentication

Multi-factor authentication is required for remote access and for all privileged accounts, with no exceptions.
Passwords must be at least 14 characters long and are stored with a salted hash.

## Backups

Backups are performed regularly (daily) and are stored offline or immutably.
"""


class FakeNLI:
    """Contradiction probability 0.9 when the answer mentions passwords only, else 0.05."""

    labels = ["contradiction", "entailment", "neutral"]

    def contradiction(self, premises, hypotheses):
        return np.array([0.9 if "password" in h.lower() and "only" in h.lower() else 0.05 for h in hypotheses])


def test_sentences():
    assert contradictions.sentences("One rule applies. Two: more!\n- bullet item\n* x") == [
        "One rule applies.",
        "Two: more!",
        "bullet item",
    ]


def test_nli_flags_the_conflicting_pair():
    f = contradictions.check(
        "Is MFA required?",
        "Admins use MFA. Contractors log in with passwords only.",
        "partial",
        ["Multi-factor authentication is required for everyone. Logs are kept."],
        control_id="AUTH-01",
        method="nli",
        threshold=0.5,
        model=FakeNLI(),
    )
    assert f.flagged and f.method == "nli" and f.contradiction == pytest.approx(0.9)
    assert f.answer_sentence == "Contractors log in with passwords only."
    assert f.policy_sentence.startswith("Multi-factor")
    assert "contradicts" in f.reason


@pytest.mark.parametrize(
    ("method", "nli_hit", "label_gap", "expected"),
    [
        ("nli", True, False, True),
        ("labels", True, False, False),
        ("either", False, True, True),
        ("both", True, False, False),
        ("both", True, True, True),
    ],
)
def test_methods_combine_signals(method, nli_hit, label_gap, expected):
    answer = "Passwords only." if nli_hit else "We do this."
    # policy text grades as "yes"; answer label decides the label gap
    f = contradictions.check(
        "Is MFA required?",
        answer,
        "partial" if label_gap else "yes",
        ["Multi-factor authentication is required for all users and enforced everywhere."],
        method=method,
        threshold=0.5,
        model=FakeNLI(),
    )
    assert f.flagged is expected


def test_no_policy_text_means_no_check():
    f = contradictions.check("Is MFA required?", "Passwords only.", "no", [], method="nli", model=FakeNLI())
    assert not f.flagged and f.policy_label is None and f.reason == "no relevant policy text"


def test_falls_back_to_labels_without_the_model():
    f = contradictions.check("Is MFA required?", "No.", "no", ["MFA is required for all users."], method="either")
    assert f.method == "labels" and f.contradiction == 0.0
    with pytest.raises(ValueError):
        contradictions.check("q", "a", "no", ["p"], method="magic")


def test_answer_reports_policy_conflict(client):
    assert client.post("/upload", files={"file": ("policy.md", POLICY.encode(), "text/markdown")}).status_code == 200
    q = "Is multi-factor authentication required for remote and privileged access?"
    conflict = client.post(
        "/answer", json={"question": q, "answer": "No, we do not use MFA anywhere yet.", "control_id": "AUTH-01"}
    ).json()["policy_conflict"]
    assert conflict["control_id"] == "AUTH-01" and conflict["label_gap"] and conflict["policy_label"] == "yes"
    assert conflict["citation"]["document"] == "policy.md"
    agree = client.post(
        "/answer",
        json={
            "question": q,
            "answer": "Yes, MFA is enforced for all remote and privileged access.",
            "control_id": "AUTH-01",
        },
    ).json()
    assert agree["policy_conflict"] is None

    client.post(
        "/answer",
        json={
            "question": "Are backups stored offline or immutably?",
            "answer": "No, backups are only on the same server.",
            "control_id": "BCDR-01",
        },
    )
    body = client.get("/contradictions").json()
    assert body["checked"] == 2 and body["methods_used"] == ["labels"]
    assert [c["control_id"] for c in body["contradictions"]] == ["BCDR-01"]


def test_contradictions_are_per_tenant(make_client):
    a, b = make_client(org_id="org_a"), make_client(org_id="org_b")
    a.post("/upload", files={"file": ("policy.md", POLICY.encode(), "text/markdown")})
    a.post("/answer", json={"question": "MFA?", "answer": "No MFA at all.", "control_id": "AUTH-01"})
    assert b.get("/contradictions").json() == {
        "checked": 0,
        "with_policy_evidence": 0,
        "contradictions": [],
        "methods_used": [],
    }
