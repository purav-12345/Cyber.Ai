"""ATT&CK / D3FEND knowledge graph (feature 7)."""

from __future__ import annotations

import os

import pytest

from app.services import graph


@pytest.fixture
def g():
    return graph.load()


def test_graph_size_and_coverage(g):
    s = g.stats()
    assert s["nodes"]["Control"] == 48 and s["nodes"]["Technique"] > 600 and s["nodes"]["Group"] > 100
    assert s["edges"]["MITIGATES"] > 1000 and s["edges"]["IMPLEMENTS"] >= 32
    assert 0 < s["techniques_mitigated_by_library"] <= s["techniques_with_attack_mitigation"] <= s["techniques"]
    assert s["controls_mapped"] == 32


def test_mapping_only_uses_real_mitigations(g):
    for cid, mids in g.control_mitigations.items():
        assert cid in g.controls
        assert all(m in g.mitigations for m in mids)


def test_mfa_mitigates_valid_accounts(g):
    impact = g.impact_of_missing("AUTH-01")
    ids = {t["id"] for t in impact["techniques_mitigated"]}
    assert {"T1078", "T1110"} <= ids
    assert impact["mitigations"][0]["id"] == "M1032"
    assert impact["mitigations"][0]["d3fend"][0]["id"] == "D3-MFA"


def test_nothing_answered_exposes_every_in_scope_technique(g):
    counts = g.exposure({})["counts"]
    assert counts["mitigated"] == 0 and counts["exposed"] == len(g.in_scope_techniques())


def test_answers_move_techniques_from_exposed_to_mitigated(g):
    before = g.technique_status({})
    after = g.technique_status({"AUTH-01": "yes", "VULN-02": "partial"})
    assert before["T1078"] == "exposed" and after["T1078"] == "mitigated"
    assert after["T1190"] == "partially_mitigated"  # Exploit Public-Facing Application, patching is partial


def test_other_controls_can_cover_for_a_missing_one(g):
    everything = dict.fromkeys(g.controls, "yes")
    alone = g.impact_of_missing("AUTH-01", {})
    covered = g.impact_of_missing("AUTH-01", everything)
    assert len(alone["techniques_opened"]) == len(alone["techniques_mitigated"])
    assert len(covered["techniques_opened"]) < len(alone["techniques_opened"])


def test_exposure_lists_paths_and_groups(g):
    top = g.exposure({}, limit=3)["exposed"]
    assert len(top) == 3 and top[0]["groups"] >= top[-1]["groups"]
    assert all("->" in p for p in top[0]["path"])


@pytest.mark.parametrize(
    ("question", "control"),
    [
        ("What breaks if MFA is missing?", "AUTH-01"),
        ("what happens if we stop patching", "VULN-02"),
        ("we have no EDR on laptops", "LOG-04"),
    ],
)
def test_ask_resolves_the_control(g, question, control):
    r = g.ask(question)
    assert control in r["controls"] and r["answer"]


def test_ask_about_a_technique(g):
    r = g.ask("How is T1078 mitigated?", {"AUTH-01": "yes"})
    assert "M1032" in r["answer"] and "AUTH-01" in r["controls"] and "mitigated" in r["answer"]


def test_ask_without_match(g):
    assert g.ask("tell me a joke about penguins")["controls"] == []


def test_unknown_control():
    with pytest.raises(graph.controls.UnknownControl):
        graph.load().impact_of_missing("NOPE-1")


def test_graph_endpoints(client):
    assert client.get("/graph/stats").json()["backend"] == "memory"
    assert client.get("/graph/controls/AUTH-01/impact").json()["mitigations"][0]["id"] == "M1032"
    assert client.get("/graph/controls/NOPE/impact").status_code == 404
    assert client.post("/graph/ask", json={"question": "What breaks without patching?"}).json()["controls"] == [
        "VULN-02"
    ]
    client.post(
        "/answer", json={"question": "MFA?", "answer": "Yes, MFA is enforced everywhere.", "control_id": "AUTH-01"}
    )
    exposed = {t["id"] for t in client.get("/graph/exposure?limit=500").json()["exposed"]}
    assert "T1078" not in exposed and "T1190" in exposed


@pytest.mark.skipif(not os.getenv("NEO4J_TEST_URI"), reason="needs a Neo4j server (NEO4J_TEST_URI)")
def test_neo4j_matches_in_memory_graph(monkeypatch):
    from app.config import get_settings

    monkeypatch.setenv("NEO4J_URI", os.environ["NEO4J_TEST_URI"])
    monkeypatch.setenv("NEO4J_PASSWORD", os.getenv("NEO4J_TEST_PASSWORD", ""))
    get_settings.cache_clear()
    counts = graph.sync_to_neo4j()
    g = graph.load()
    assert counts == {"nodes": g.stats()["total_nodes"], "edges": g.stats()["total_edges"]}
    assert graph.sync_to_neo4j() == counts  # idempotent
    for labels in ({}, {"AUTH-01": "yes", "VULN-02": "yes", "LOG-04": "partial"}):
        in_neo4j = {r["id"] for r in graph.exposed_via_neo4j(labels)}
        assert in_neo4j == {t for t, s in g.technique_status(labels).items() if s == "exposed"}


@pytest.mark.skipif(not os.getenv("NEO4J_TEST_URI"), reason="needs a Neo4j server (NEO4J_TEST_URI)")
def test_exposure_endpoint_uses_neo4j(client, monkeypatch):
    from app.config import get_settings

    monkeypatch.setenv("NEO4J_URI", os.environ["NEO4J_TEST_URI"])
    monkeypatch.setenv("NEO4J_PASSWORD", os.getenv("NEO4J_TEST_PASSWORD", ""))
    get_settings.cache_clear()
    body = client.get("/graph/exposure?limit=500").json()
    assert body["backend"] == "neo4j"
    assert body["counts"]["exposed"] == len(graph.load().in_scope_techniques())
