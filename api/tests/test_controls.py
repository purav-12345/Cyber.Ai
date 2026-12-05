"""Control library, framework mappings and readiness."""

from __future__ import annotations

import json

import pytest

from app.services import controls


def test_catalogues_have_official_sizes():
    sizes = {fid: len(cat["requirements"]) for fid, cat in controls.catalogues().items()}
    assert sizes == {"nist_csf_2_0": 106, "iso_27001_2022": 93, "cis_v8": 153, "soc2": 38}


def test_every_mapping_points_to_a_real_requirement():
    ids = {fid: {r["id"] for r in cat["requirements"]} for fid, cat in controls.catalogues().items()}
    for c in controls.library()["controls"]:
        assert set(c["mappings"]) == set(controls.FRAMEWORK_ORDER), c["id"]
        for fid, refs in c["mappings"].items():
            assert set(refs) <= ids[fid], (c["id"], fid, set(refs) - ids[fid])
        assert sum(len(v) for v in c["mappings"].values()) >= 3, c["id"]


def test_library_matches_evaluation_controls():
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "eval"))
    from cyberai_eval.controls import CONTROLS

    lib = {c["id"]: c for c in controls.library()["controls"]}
    assert set(lib) == {c.id for c in CONTROLS}
    assert all(lib[c.id]["question"] == c.question for c in CONTROLS)


def test_copyrighted_catalogues_hold_identifiers_and_own_descriptions_only():
    for fid in ("iso_27001_2022", "cis_v8", "soc2"):
        cat = controls.catalogues()[fid]
        assert "not reproduced" in cat["source_note"]
        assert all(len(r["title"]) <= 80 for r in cat["requirements"])


def test_frameworks_endpoint(client):
    body = client.get("/frameworks").json()["frameworks"]
    by_id = {f["id"]: f for f in body}
    assert by_id["nist_csf_2_0"]["requirements"] == 106
    assert 0 < by_id["iso_27001_2022"]["coverage"] <= 1
    assert all(f["controls"] > 0 for f in body)


def test_controls_filter_by_framework(client):
    all_controls = client.get("/controls").json()["controls"]
    cis = client.get("/controls", params={"framework": "cis_v8"}).json()["controls"]
    assert len(all_controls) == 48 and 0 < len(cis) < 48
    assert all(c["mappings"]["cis_v8"] for c in cis)
    assert client.get("/controls", params={"framework": "pci"}).status_code == 404


def test_readiness_starts_at_zero(client):
    report = client.get("/readiness").json()["frameworks"]
    assert [f["framework"] for f in report] == list(controls.FRAMEWORK_ORDER)
    assert all(f["readiness"] == 0 and f["assessed_controls"] == 0 for f in report)


def test_one_answer_counts_towards_every_framework(client):
    r = client.post(
        "/answer",
        json={"question": "MFA?", "answer": "Yes, enforced for all remote and admin access.", "control_id": "AUTH-01"},
    )
    assert r.status_code == 200
    report = {f["framework"]: f for f in client.get("/readiness").json()["frameworks"]}
    assert all(report[fid]["assessed_controls"] == 1 for fid in controls.FRAMEWORK_ORDER)
    assert all(report[fid]["readiness"] > 0 for fid in controls.FRAMEWORK_ORDER)
    detail = client.get("/readiness", params={"detail": True}).json()["frameworks"]
    csf = next(f for f in detail if f["framework"] == "nist_csf_2_0")
    pr_aa_03 = next(r for r in csf["requirement_status"] if r["id"] == "PR.AA-03")
    assert pr_aa_03["status"] in ("met", "partial") and "AUTH-01" in pr_aa_03["controls"]
    assert any(r["status"] == "not_covered" for r in csf["requirement_status"])


def test_latest_answer_wins_and_partial_counts_half(client):
    for answer in ("Yes, everywhere.", "Only for administrators."):
        client.post("/answer", json={"question": "MFA?", "answer": answer, "control_id": "AUTH-01"})
    soc2 = next(f for f in controls.readiness("org_test", detail=True) if f["framework"] == "soc2")
    cc66 = next(r for r in soc2["requirement_status"] if r["id"] == "CC6.6")
    # CC6.6 maps to several controls; only AUTH-01 is answered (partial = 0.5)
    assert 0 < cc66["score"] < 0.5 and cc66["status"] == "partial"


def test_readiness_is_full_when_every_control_is_in_place():
    responses = {c["id"]: {"label": "yes"} for c in controls.library()["controls"]}
    for f in controls.readiness("t", responses=responses):
        assert f["readiness"] == 1.0 and f["met_requirements"] == f["covered_requirements"]


def test_unknown_control_rejected(client):
    r = client.post("/answer", json={"question": "Q?", "answer": "yes", "control_id": "NOPE-1"})
    assert r.status_code == 404


def test_responses_are_encrypted_and_tenant_scoped(make_client):
    from app.config import get_settings

    a = make_client(org_id="org_a")
    a.post("/answer", json={"question": "Q", "answer": "Yes SECRETANSWERMARKER", "control_id": "AUTH-02"})
    b_report = make_client(org_id="org_b").get("/readiness").json()["frameworks"]
    assert all(f["assessed_controls"] == 0 for f in b_report)
    db_files = [p for p in get_settings().data_dir.rglob("*.db")]
    assert db_files and all(b"SECRETANSWERMARKER" not in p.read_bytes() for p in db_files)


@pytest.mark.parametrize("path", ["control_library.json", "frameworks/nist_csf_2_0.json"])
def test_data_files_are_valid_json(path):
    assert json.loads((controls.DATA_DIR / path).read_text())
