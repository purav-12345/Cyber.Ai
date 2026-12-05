"""Collaboration: team roles, assignments, due dates and reminders (feature 18)."""

from __future__ import annotations

from datetime import date, timedelta


def _answer(c, cid: str, text: str = "Yes, always, reviewed quarterly.") -> None:
    assert c.post("/answer", json={"question": "Q?", "control_id": cid, "answer": text}).status_code == 200


def test_roles(client, make_client):
    owner = client.post("/team/join", json={"name": "Alex"}).json()
    assert owner["role"] == "owner" and owner["name"] == "Alex"
    it = make_client(sub="user_it")
    assert it.post("/team/join", json={}).json()["role"] == "contributor"
    assert it.put("/team/members/user_test", json={"role": "viewer"}).status_code == 403  # not a manager
    assert client.put("/team/members/user_it", json={"role": "admin"}).json()["role"] == "admin"
    assert it.put("/team/members/user_test", json={"role": "viewer"}).status_code == 422  # the only owner
    assert it.put("/team/members/user_it", json={"role": "owner"}).status_code == 403  # admins cannot make owners
    assert client.put("/team/members/user_it", json={"role": "boss"}).status_code == 422
    assert [m["user_id"] for m in client.get("/team/members").json()] == ["user_test", "user_it"]
    assert make_client(org_id="org_other").get("/team/members").json() == []


def test_last_owner_cannot_step_down(client):
    client.post("/team/join", json={})
    r = client.put("/team/members/user_test", json={"role": "admin"})
    assert r.status_code == 422 and "owner" in r.json()["detail"]


def test_assign_domain_complete_by_answering_and_metrics(client, make_client):
    client.post("/team/join", json={"name": "Owner"})
    it, hr = make_client(sub="user_it"), make_client(sub="user_hr")
    it.post("/team/join", json={"name": "IT"})
    hr.post("/team/join", json={"name": "HR"})

    due = (date.today() + timedelta(days=2)).isoformat()
    net = client.post("/team/assignments", json={"assignee": "user_it", "domain": "network_security", "due": due})
    assert net.status_code == 200 and {a["domain"] for a in net.json()} == {"network_security"}
    n_net = len(net.json())
    late = (date.today() - timedelta(days=1)).isoformat()
    client.post("/team/assignments", json={"assignee": "user_hr", "control_ids": ["AUTH-01"], "due": late})
    assert it.post("/team/assignments", json={"assignee": "user_it", "control_ids": ["AUTH-01"]}).status_code == 403
    assert client.post("/team/assignments", json={"assignee": "nobody", "control_ids": ["AUTH-01"]}).status_code == 404
    assert client.post("/team/assignments", json={"assignee": "user_it", "domain": "astrology"}).status_code == 422

    mine = it.get("/team/assignments", params={"mine": True}).json()
    assert len(mine) == n_net and all(a["status"] == "open" for a in mine)
    assert len(it.get("/team/reminders").json()) == n_net  # due within 3 days
    assert [a["status"] for a in hr.get("/team/reminders").json()] == ["overdue"]

    first = mine[0]["control_id"]
    _answer(it, first)
    _answer(hr, "AUTH-01")
    status = {a["control_id"]: a["status"] for a in client.get("/team/assignments").json()}
    assert status[first] == "done" and status["AUTH-01"] == "done"
    assert len(it.get("/team/reminders").json()) == n_net - 1

    m = client.get("/team/metrics").json()
    assert m["people"] == 2 and m["answers_by_person"] == {"user_hr": 1, "user_it": 1}
    assert m["assigned_controls"] == n_net + 1 and m["assignments_open"] == n_net - 1
    assert m["with_assignments"] and m["assignment_hours_to_answer_median"] is not None


def test_reassigning_supersedes(client, make_client):
    client.post("/team/join", json={})
    make_client(sub="user_a").post("/team/join", json={})
    make_client(sub="user_b").post("/team/join", json={})
    client.post("/team/assignments", json={"assignee": "user_a", "control_ids": ["AUTH-01"]})
    client.post("/team/assignments", json={"assignee": "user_b", "control_ids": ["AUTH-01"]})
    open_ = client.get("/team/assignments").json()
    assert [(a["control_id"], a["assignee"]) for a in open_] == [("AUTH-01", "user_b")]


def test_viewers_cannot_be_assigned(client, make_client):
    client.post("/team/join", json={})
    make_client(sub="user_v").post("/team/join", json={})
    client.put("/team/members/user_v", json={"role": "viewer"})
    r = client.post("/team/assignments", json={"assignee": "user_v", "control_ids": ["AUTH-01"]})
    assert r.status_code == 422
