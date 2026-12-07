"""Human review and explanations (feature 17)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta


def _answer(client, cid: str, text: str) -> dict:
    r = client.post("/answer", json={"question": "Q?", "control_id": cid, "answer": text})
    assert r.status_code == 200, r.text
    return r.json()


def test_queue_shows_reasoning_confidence_and_orders_low_confidence_first(client):
    _answer(client, "AUTH-01", "Yes, MFA is enforced for all staff via Okta and reviewed quarterly.")
    _answer(client, "BCDR-01", "Partly, only some servers are backed up.")
    q = client.get("/review").json()
    assert [r["control_id"] for r in q] == ["BCDR-01", "AUTH-01"]  # lower confidence first
    auth = q[1]
    assert auth["label"] == "yes" and auth["reasoning"] and 0 < auth["confidence"] <= 1
    assert auth["method"] == "rules" and auth["answer"].startswith("Yes, MFA") and auth["question"]
    assert not auth["reviewed"] and auth["evidence"] == []


def test_accept_override_and_labelled_examples(client):
    _answer(client, "AUTH-01", "Yes, MFA is enforced for all staff via Okta and reviewed quarterly.")
    _answer(client, "BCDR-01", "Partly, only some servers are backed up.")
    assert client.post("/review/AUTH-01", json={"decision": "accepted"}).json()["decision"] == "accepted"
    assert client.post("/review/BCDR-01", json={"decision": "overridden"}).status_code == 422  # needs a label
    r = client.post(
        "/review/BCDR-01", json={"decision": "overridden", "label": "no", "comment": "Backups were never tested."}
    ).json()
    assert r["decision"] == "overridden" and r["ai"]["label"] == "partial" and r["label"] == "no"

    # the override is the score-bearing answer now
    readiness_label = {x["control_id"]: x for x in client.get("/review").json()}["BCDR-01"]
    assert readiness_label["label"] == "no" and readiness_label["method"] == "reviewer" and readiness_label["reviewed"]
    assert readiness_label["review"]["comment"] == "Backups were never tested."
    assert client.post("/review/BCDR-01", json={"decision": "accepted"}).status_code == 409
    assert client.post("/review/NET-01", json={"decision": "accepted"}).status_code == 404

    rows = [json.loads(line) for line in client.get("/review/labelled.jsonl").text.splitlines()]
    assert [(x["control_id"], x["label"], x["ai_label"], x["decision"]) for x in rows] == [
        ("AUTH-01", "yes", "yes", "accepted"),
        ("BCDR-01", "no", "partial", "overridden"),
    ]
    assert rows[1]["answer"] == "Partly, only some servers are backed up." and rows[1]["needs_follow_up"]
    assert {"id", "question", "domain", "maturity", "category"} <= rows[0].keys()  # eval answers format


def test_choosing_the_ai_label_counts_as_acceptance(client):
    _answer(client, "AUTH-01", "No, we do not use MFA.")
    r = client.post("/review/AUTH-01", json={"decision": "overridden", "label": "no"}).json()
    assert r["decision"] == "accepted"


def test_metrics_and_override_trend(client):
    from app.db import session_scope
    from app.models import ReviewDecision

    for cid in ("AUTH-01", "AUTH-02", "BCDR-01"):
        _answer(client, cid, "Partly, only for some teams.")
    client.post("/review/AUTH-01", json={"decision": "overridden", "label": "no"})
    client.post("/review/AUTH-02", json={"decision": "accepted"})
    with session_scope() as s:
        first = s.query(ReviewDecision).order_by(ReviewDecision.id).first()
        first.created_at = datetime.now(UTC) - timedelta(weeks=2)
    m = client.get("/review/metrics").json()
    assert m["decisions"] == m["labelled_examples"] == 2 and m["acceptance_rate"] == m["override_rate"] == 0.5
    assert m["override_rate_by_week"] == [
        {"weeks_ago": 2, "decisions": 1, "override_rate": 1.0},
        {"weeks_ago": 0, "decisions": 1, "override_rate": 0.0},
    ]


def test_review_is_per_tenant(client, make_client):
    _answer(client, "AUTH-01", "Yes, always.")
    other = make_client(org_id="org_other")
    assert other.get("/review").json() == []
    assert other.post("/review/AUTH-01", json={"decision": "accepted"}).status_code == 404


def test_override_rate_per_grading_model(client, monkeypatch):
    """Feature 29: each grade records the model that produced it; overrides are counted per model."""
    from app import telemetry
    from app.services import grading
    from app.services.grading.rules import Grade

    def sample(model, decision):
        return (
            telemetry.REGISTRY.get_sample_value(
                "cyberai_review_decisions_total", {"model": model, "ai_label": "partial", "decision": decision}
            )
            or 0.0
        )

    before = sample("grader-a.gguf", "overridden"), sample("rules", "accepted")
    monkeypatch.setattr(
        grading, "grade", lambda q, a, context=None: Grade("partial", 2, 0.8, method="local_llm", model="grader-a.gguf")
    )
    _answer(client, "AUTH-01", "Partly.")
    _answer(client, "AUTH-02", "Partly.")
    monkeypatch.undo()
    _answer(client, "BCDR-01", "Partly, only some servers are backed up.")  # the rules grader: no model file
    client.post("/review/AUTH-01", json={"decision": "overridden", "label": "no"})
    client.post("/review/AUTH-02", json={"decision": "accepted"})
    client.post("/review/BCDR-01", json={"decision": "accepted"})

    m = client.get("/review/metrics").json()["override_rate_by_model"]
    assert m == {
        "grader-a.gguf": {"decisions": 2, "overridden": 1, "override_rate": 0.5},
        "rules": {"decisions": 1, "overridden": 0, "override_rate": 0.0},
    }
    assert sample("grader-a.gguf", "overridden") == before[0] + 1
    assert sample("rules", "accepted") == before[1] + 1
    text = telemetry.prometheus_text().decode()
    assert 'cyberai_review_decisions_total{ai_label="partial",decision="overridden",model="grader-a.gguf"}' in text


def test_shadow_grading_compares_challenger_with_production(client, monkeypatch):
    """Feature 30: a challenger grades the same answers in the background; reviewers decide who was right."""
    from app import telemetry
    from app.config import get_settings
    from app.services import grading, shadow
    from app.services.grading import local_llm
    from app.services.grading.rules import Grade

    assert client.get("/review/shadow").json() == {"enabled": False, "comparisons": []}
    monkeypatch.setenv("SHADOW_GRADER_MODEL_FILE", "challenger.gguf")
    get_settings.cache_clear()
    production = Grade("partial", 2, 0.8, method="local_llm", model="prod.gguf")
    monkeypatch.setattr(grading, "grade", lambda q, a, context=None: production)
    monkeypatch.setattr(
        local_llm,
        "grade",
        lambda q, a, context=None, shadow=False: Grade("no", 0, 0.8, method="local_llm", model="challenger.gguf"),
    )
    _answer(client, "AUTH-01", "Partly.")
    _answer(client, "AUTH-02", "Partly.")
    assert shadow.wait_idle(10)
    client.post("/review/AUTH-01", json={"decision": "overridden", "label": "no"})  # the challenger was right

    (c,) = client.get("/review/shadow").json()["comparisons"]
    assert c == {
        "production_model": "prod.gguf",
        "shadow_model": "challenger.gguf",
        "graded": 2,
        "agreement": 0.0,
        "disagreements": {"partial->no": 2},
        "reviewed": 1,
        "production_accuracy": 0.0,
        "shadow_accuracy": 1.0,
    }
    assert (
        telemetry.REGISTRY.get_sample_value(
            "cyberai_shadow_grades_total",
            {"production_model": "prod.gguf", "shadow_model": "challenger.gguf", "agree": "no"},
        )
        >= 2
    )

    # Rules grades are not model output: no shadow. A full queue drops work instead of delaying users.
    assert not shadow.submit(1, "q", "a", None, Grade("yes", 3, 0.9))
    monkeypatch.setenv("SHADOW_QUEUE_SIZE", "0")
    get_settings.cache_clear()
    dropped = telemetry.REGISTRY.get_sample_value("cyberai_shadow_dropped_total") or 0
    assert not shadow.submit(1, "q", "a", None, production)
    assert telemetry.REGISTRY.get_sample_value("cyberai_shadow_dropped_total") == dropped + 1
