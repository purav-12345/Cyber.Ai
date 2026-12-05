"""Assessment history, trends and industry benchmarks (feature 16)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.services import controls, history
from app.services.grading.rules import Grade


def _answer(tenant: str, label: str, domain: str | None = None) -> None:
    for c in controls.controls():
        if domain is None or c["domain"] == domain:
            controls.record_response(tenant, c["id"], "answer", Grade(label=label, maturity=None, confidence=0.9))


def test_snapshots_and_changes(client):
    assert client.post("/history/snapshots").status_code == 422  # nothing answered yet
    _answer("org_test", "no")
    first = client.post("/history/snapshots").json()
    assert first["created"] and first["score"] == 0 and first["answered"] == 48
    again = client.post("/history/snapshots").json()
    assert not again["created"] and again["id"] == first["id"]  # unchanged answers: no duplicate

    _answer("org_test", "yes", domain="incident_response")
    _answer("org_test", "partial", domain="authentication")
    second = client.post("/history/snapshots").json()
    assert second["created"] and second["score"] > 0
    h = client.get("/history").json()
    assert len(h["snapshots"]) == 2 and h["snapshots"][1]["change"] == second["score"]
    top = h["latest_changes"]["domains"]
    assert top[0]["domain"] == "incident_response" and top[0]["before"] == 0 and top[0]["after"] == 100
    assert top[0]["direction"] == "improved" and not top[0]["within_noise"]
    auth = next(d for d in top if d["domain"] == "authentication")
    assert auth["change"] == 50
    assert all(d["within_noise"] for d in top if d["change"] == 0)
    assert h["min_change"] == 14 and h["min_change_domain"] == 50


def test_profile_validation(client):
    assert client.get("/history/profile").json()["industry"] is None
    assert client.put("/history/profile", json={"industry": "casino", "size": "small"}).status_code == 422
    assert client.put("/history/profile", json={"industry": "retail", "size": "huge"}).status_code == 422
    p = client.put("/history/profile", json={"industry": "retail", "size": "small"}).json()
    assert p == {"industry": "retail", "size": "small", "share_benchmark": True}


def _peer(i: int, industry: str, size: str, label: str, share: bool = True) -> None:
    t = f"tenant-{i}"
    _answer(t, label)
    history.set_profile(t, industry, size, share)
    history.save_snapshot(t)


def test_benchmark_needs_enough_peers_and_widens(client):
    _answer("org_test", "partial")
    client.post("/history/snapshots")
    assert client.get("/history/benchmark").json() == {
        "available": False,
        "reason": "Set your industry and size first.",
    }
    client.put("/history/profile", json={"industry": "retail", "size": "small"})

    for i in range(4):
        _peer(i, "retail", "small", "yes")
    _peer(9, "retail", "small", "yes", share=False)  # opted out: never counted
    b = client.get("/history/benchmark").json()
    assert not b["available"] and b["min_peers"] == 5

    _peer(4, "retail", "large", "no")  # 5 retail peers, but only 4 of them small
    b = client.get("/history/benchmark").json()
    assert b["available"] and b["level"] == "industry" and b["peers"] == 5
    assert b["peer_mean"] == round((4 * 100 + 0) / 5, 1) and b["percentile"] == 20 and b["peer_mean_ci95"] > 0
    assert len(b["domains"]) == 12 and all(d["peer_median"] == 100 for d in b["domains"])

    _peer(5, "retail", "small", "no")
    b = client.get("/history/benchmark").json()
    assert b["level"] == "industry and size" and b["peers"] == 5 and "retail" in b["group"]
    assert "tenant-" not in str(b)  # only aggregates, no peer identities


def test_metrics(client):
    from app.db import session_scope
    from app.models import AssessmentSnapshot

    _answer("org_test", "no")
    client.post("/history/snapshots")
    _answer("org_test", "yes")
    client.post("/history/snapshots")
    with session_scope() as s:
        first = s.query(AssessmentSnapshot).filter_by(tenant_id="org_test").order_by(AssessmentSnapshot.id).first()
        first.created_at = datetime.now(UTC) - timedelta(days=30)
    for i in range(5):
        _peer(i, "energy", "large", "partial")
    m = client.get("/history/metrics").json()
    assert m["assessments"] == 2 and m["score_change_last"] == 100 and m["score_change_total"] == 100
    assert m["benchmark_groups"] == 0 and m["benchmark_groups_total"] == 1  # org_test has no profile
    assert m["organisations_assessed"] == 6 and m["repeat_rate"] == round(1 / 6, 3)


def test_history_is_per_tenant(client, make_client):
    _answer("org_test", "yes")
    client.post("/history/snapshots")
    other = make_client(org_id="org_other")
    assert other.get("/history").json()["snapshots"] == []
