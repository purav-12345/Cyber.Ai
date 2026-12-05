"""Adaptive questioning with a stopping rule (feature 4)."""

from __future__ import annotations

import numpy as np

from app.services import adaptive, controls


def _model():
    return adaptive.model()


def test_model_covers_the_control_library():
    m = _model()
    assert m.control_ids == [c["id"] for c in controls.controls()]
    assert np.isclose(m.pi.sum(), 1) and np.allclose(m.theta.sum(-1), 1) and np.allclose(m.phi.sum(-1), 1)


def test_first_question_and_uncertain_domains_without_answers():
    p = adaptive.plan({}, max_std=0.18)
    assert not p.done and p.answered == 0
    assert p.next_control in _model().control_ids
    assert len(p.control_estimates) == 48
    assert any(not d["confident"] for d in p.domain_estimates)


def test_answers_reduce_uncertainty_of_their_domain():
    m = _model()
    before = {d["domain"]: d["std"] for d in adaptive.plan({}, 0.18).domain_estimates}
    auth = [cid for cid, d in zip(m.control_ids, (m.domains[i] for i in m.didx), strict=True) if d == "authentication"]
    after = {d["domain"]: d["std"] for d in adaptive.plan(dict.fromkeys(auth[:2], "yes"), 0.18).domain_estimates}
    assert after["authentication"] < before["authentication"]


def test_all_answered_is_done_with_exact_scores():
    m = _model()
    answers = {cid: ("yes" if i % 2 else "no") for i, cid in enumerate(m.control_ids)}
    p = adaptive.plan(answers, max_std=0.0)
    assert p.done and p.next_control is None and p.control_estimates == {}
    assert all(d["std"] == 0 for d in p.domain_estimates)


def test_stops_early_and_never_asks_twice():
    m = _model()
    answers: dict[str, str] = {}
    while True:
        p = adaptive.plan(answers, max_std=0.18, m=m)
        if p.done:
            break
        assert p.next_control not in answers
        answers[p.next_control] = "no"  # an organisation with nothing in place
    assert len(answers) < 48


def test_risk_weights_steer_the_next_question():
    m = _model()
    domain_of = dict(zip(m.control_ids, (m.domains[i] for i in m.didx), strict=True))
    weights = dict.fromkeys(m.domains, 0.01) | {"physical_security": 100.0}
    assert domain_of[adaptive.plan({}, 0.18, weights=weights).next_control] == "physical_security"


def test_unknown_answers_count_as_no_credit():
    m = _model()
    assert (m.encode({m.control_ids[0]: "unknown"}) == m.encode({m.control_ids[0]: "no"})).all()


def test_fit_recovers_two_obvious_profiles():
    ids = [f"C{i}" for i in range(6)]
    doms = ["a", "a", "a", "b", "b", "b"]
    x = np.array([[0] * 6] * 30 + [[2] * 6] * 30)  # all yes / all no
    m = adaptive.AdaptiveModel(ids, doms, k=2).fit(x, iters=50)
    p = m.predictive(m.encode({"C0": "yes", "C3": "yes"}), 1)
    assert p[0] > 0.8


def test_round_trip_serialisation():
    m = _model()
    again = adaptive.AdaptiveModel.from_dict(m.to_dict())
    obs = m.encode({m.control_ids[0]: "partial"})
    assert np.allclose(m.domain_moments(obs)[0], again.domain_moments(obs)[0], atol=1e-5)


def test_next_endpoint_flow(client):
    body = client.get("/assessment/next").json()
    assert body["done"] is False and body["answered"] == 0 and body["total_controls"] == 48
    q = body["question"]
    assert q["id"] and q["question"]
    assert len(body["estimated_readiness"]) == 4
    r = client.post(
        "/answer", json={"question": q["question"], "answer": "Yes, fully in place.", "control_id": q["id"]}
    )
    assert r.status_code == 200
    body2 = client.get("/assessment/next").json()
    assert body2["answered"] == 1 and body2["question"]["id"] != q["id"]


def test_next_endpoint_prioritises_domains_missing_from_policies(client):
    from tests.test_coverage import POLICY  # well covers authentication, says nothing about cloud

    client.post("/upload", files={"file": ("p.md", POLICY.encode(), "text/markdown")})
    body = client.get("/assessment/next").json()
    assert "cloud_security" in body["priority_domains"]
    assert "authentication" not in body["priority_domains"]
