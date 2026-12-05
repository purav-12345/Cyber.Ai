"""Remediation plan and what-if simulator (feature 9)."""

from __future__ import annotations

import csv
import io

import pytest

from app.services import controls, plan

N = 1000  # simulations: enough for ordering checks, fast in tests


def test_catalogue_covers_every_control():
    actions = plan.catalogue()["actions"]
    assert set(actions) == {c["id"] for c in controls.controls()}
    assert all(a["effort"] in ("low", "medium", "high") and a["hours"][0] <= a["hours"][1] for a in actions.values())


def test_score_gains_add_up_to_the_projected_score():
    labels = {"AUTH-01": "partial", "BCDR-01": "yes"}
    p = plan.build(labels, simulations=N)
    assert "BCDR-01" not in {a["control_id"] for a in p["actions"]}
    assert p["actions"][-1]["projected_score"] == pytest.approx(p["max_score"], abs=0.05)
    assert p["max_score"] == pytest.approx(100.0)
    auth = next(a for a in p["actions"] if a["control_id"] == "AUTH-01")
    assert auth["current"] == "partial"
    full = next(a for a in plan.build({}, simulations=N)["actions"] if a["control_id"] == "AUTH-01")
    assert auth["score_gain"] == pytest.approx(full["score_gain"] / 2, rel=0.01)  # partial earns half


@pytest.mark.parametrize("rank_by", plan.RANKINGS)
def test_ordering_is_value_per_hour(rank_by):
    actions = plan.build({}, simulations=N, rank_by=rank_by)["actions"]
    per_hour = [a["value_per_hour"] for a in actions]
    assert per_hour == sorted(per_hour, reverse=True)
    assert [a["rank"] for a in actions] == list(range(1, len(actions) + 1))
    hours = [a["cumulative_hours"] for a in actions]
    assert hours == sorted(hours)


def test_quick_wins_are_low_effort_and_high_value():
    p = plan.build({}, simulations=N)
    assert p["quick_wins"]
    median = sorted(a["value"] for a in p["actions"])[len(p["actions"]) // 2 - 1]
    for a in p["actions"]:
        if a["control_id"] in p["quick_wins"]:
            assert a["effort"] == "low" and a["value"] >= median


def test_effort_overrides_change_order():
    base = plan.build({}, simulations=N)
    last = base["actions"][-1]["control_id"]
    moved = plan.build({}, {last: 0.5}, simulations=N)
    assert moved["actions"][0]["control_id"] == last and moved["actions"][0]["effort"] == "low"
    with pytest.raises(controls.UnknownControl):
        plan.build({}, {"NOPE-1": 3})
    with pytest.raises(ValueError):
        plan.build({}, rank_by="vibes")


def test_simulate_improves_everything():
    s = plan.simulate({}, ["AUTH-01", "BCDR-01", "VULN-02"], simulations=N)
    assert s["score_after"] > s["score_before"]
    assert s["expected_annual_loss_after"] < s["expected_annual_loss_before"]
    assert s["exposed_techniques_after"] < s["exposed_techniques_before"]
    assert s["hours"] > 0 and len(s["frameworks"]) == 4
    none = plan.simulate({}, [], simulations=N)
    assert none["score_after"] == none["score_before"] and none["hours"] == 0


def test_issue_and_jira_csv():
    actions = plan.build({}, simulations=N)["actions"][:3]
    issue = plan.issue(actions[0])
    assert issue["title"].startswith(f"[{actions[0]['control_id']}]") and "Projected score gain" in issue["body"]
    rows = list(csv.DictReader(io.StringIO(plan.jira_csv(actions))))
    assert len(rows) == 3 and rows[0]["Issue Type"] == "Task" and rows[0]["Priority"] in ("High", "Medium", "Low")
    assert not any(r["Summary"][0] in "=+-@" for r in rows)  # no spreadsheet formula injection


def test_endpoints(client):
    body = client.get("/plan").json()
    assert body["rank_by"] == "balanced" and len(body["actions"]) == 48
    assert client.get("/plan", params={"rank_by": "risk"}).json()["rank_by"] == "risk"
    assert client.get("/plan", params={"rank_by": "x"}).status_code == 422
    custom = client.post("/plan", json={"effort_overrides": {"PHY-03": 1}}).json()
    assert custom["actions"][0]["control_id"] == "PHY-03"
    assert client.post("/plan", json={"effort_overrides": {"PHY-03": -1}}).status_code == 422
    assert client.post("/plan", json={"effort_overrides": {"NOPE": 1}}).status_code == 422
    sim = client.post("/plan/simulate", json={"completed": ["AUTH-01"]}).json()
    assert sim["score_after"] > sim["score_before"]
    assert client.post("/plan/simulate", json={"completed": ["NOPE"]}).status_code == 422


def test_exports_and_metrics(make_client):
    client = make_client(org_id="org_plan")
    m = client.get("/plan/metrics").json()
    assert m == {
        "open_recommendations": 48,
        "exported": 0,
        "exported_share": 0.0,
        "exported_total": 0,
        "hours_to_first_fix": None,
    }
    r = client.get("/plan/export/jira.csv", params={"controls": "AUTH-01,bcdr-01"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert len(list(csv.DictReader(io.StringIO(r.text)))) == 2
    assert client.get("/plan/export/jira.csv", params={"controls": "NOPE"}).status_code == 422
    issues = client.get("/plan/issues", params={"controls": "VULN-02"}).json()["issues"]
    assert issues[0]["control_id"] == "VULN-02" and issues[0]["labels"][0] == "security"
    rec = {"target": "github", "items": [{"control_id": "VULN-02", "reference": "https://github.com/o/r/issues/1"}]}
    assert client.post("/plan/exports", json=rec).json() == {"recorded": 1}
    assert client.post("/plan/exports", json={"target": "email", "items": []}).status_code == 422
    m = client.get("/plan/metrics").json()
    assert m["exported"] == 3 and m["exported_share"] == pytest.approx(3 / 48)

    # first fix: a control answered "no", later "yes"
    q = {"question": "MFA?", "control_id": "AUTH-01"}
    client.post("/answer", json={**q, "answer": "No, we do not use MFA."})
    assert client.get("/plan/metrics").json()["hours_to_first_fix"] is None
    client.post("/answer", json={**q, "answer": "Yes, MFA is now enforced for all users and admins."})
    m = client.get("/plan/metrics").json()
    assert m["hours_to_first_fix"] is not None and m["hours_to_first_fix"] >= 0
    assert m["open_recommendations"] == 47


def test_tenants_do_not_share_exports(make_client):
    a, b = make_client(org_id="org_a"), make_client(org_id="org_b")
    a.post("/plan/exports", json={"target": "jira", "items": [{"control_id": "AUTH-01"}]})
    assert b.get("/plan/metrics").json()["exported_total"] == 0
