"""Risk quantification: FAIR simulation and CVE prioritisation (feature 8)."""

from __future__ import annotations

import gzip
import json

import numpy as np
import pytest

from app.services.risk import fair, vulns

SMALL = 3000


def test_pert_respects_bounds_and_mode():
    rng = np.random.default_rng(0)
    x = fair.pert(rng, 10, 20, 100, 20000)
    assert x.min() >= 10 and x.max() <= 100
    assert abs(np.mean(x) - (10 + 4 * 20 + 100) / 6) < 1.0  # PERT mean


def test_poisson_inverse_matches_mean():
    rate = np.full(20000, 2.5)
    k = fair.Simulation._poisson_inverse(rate, np.random.default_rng(1).random(20000), 50)
    assert abs(k.mean() - 2.5) < 0.05


def test_controls_reduce_expected_loss_and_are_ranked():
    none = fair.assess({}, n=SMALL)
    some = fair.assess({"AUTH-01": "yes", "BCDR-01": "yes", "VULN-02": "yes"}, n=SMALL)
    assert some["total"]["expected_annual_loss"] < none["total"]["expected_annual_loss"]
    recs = none["recommendations"]
    assert recs == sorted(recs, key=lambda r: -r["eal_reduction"])
    assert none["top_fixes"]["expected_annual_loss_after"] < none["total"]["expected_annual_loss"]
    assert len(none["top_fixes"]["controls"]) == 3


def test_partial_answers_count_half():
    s = fair.default_scenarios()[0]
    sim = fair.Simulation((s,), n=100)
    cid, eff = next(iter(s.controls.items()))
    assert sim.control_factor(s, {cid: "partial"}) == pytest.approx(1 - eff / 2)


def test_results_are_reproducible_with_a_seed():
    a = fair.assess({}, n=SMALL, seed=3)["total"]["expected_annual_loss"]
    b = fair.assess({}, n=SMALL, seed=3)["total"]["expected_annual_loss"]
    assert a == b


def test_exceedance_curve_is_decreasing():
    curve = fair.assess({}, n=SMALL)["exceedance_curve"]
    probs = [p["probability"] for p in curve]
    assert probs == sorted(probs, reverse=True) and 0 < probs[0] <= 1


def test_assessment_endpoint_default_and_custom(client):
    body = client.post("/risk/assessment", json={"simulations": 2000}).json()
    assert body["calibrated"] is False and len(body["scenarios"]) == len(fair.default_scenarios())
    custom = {
        "simulations": 2000,
        "scenarios": [
            {
                "id": "x",
                "name": "Test",
                "tef": [1, 2, 3],
                "vulnerability": [0.5, 0.5, 0.5],
                "controls": {"AUTH-01": 1.0},
                "primary_loss": [1000, 1000, 1000],
            }
        ],
    }
    body = client.post("/risk/assessment", json=custom).json()
    assert body["calibrated"] and 800 < body["total"]["expected_annual_loss"] < 1200  # 2 x 0.5 x 1000
    client.post("/answer", json={"question": "MFA?", "answer": "Yes, enforced for everyone.", "control_id": "AUTH-01"})
    assert client.post("/risk/assessment", json=custom).json()["total"]["expected_annual_loss"] == 0
    bad = {**custom, "scenarios": [{**custom["scenarios"][0], "tef": [3, 2, 1]}]}
    assert client.post("/risk/assessment", json=bad).status_code == 422
    unknown = {**custom, "scenarios": [{**custom["scenarios"][0], "controls": {"NOPE": 0.5}}]}
    assert client.post("/risk/assessment", json=unknown).status_code == 422


@pytest.fixture
def intel(tmp_path):
    from app.config import get_settings

    d = get_settings().data_dir / "threat-intel"
    d.mkdir(parents=True, exist_ok=True)
    kev = {
        "catalogVersion": "test",
        "vulnerabilities": [
            {
                "cveID": "CVE-2023-0001",
                "dateAdded": "2024-01-02",
                "dueDate": "2024-01-23",
                "knownRansomwareCampaignUse": "Known",
            },
            {
                "cveID": "CVE-2023-0002",
                "dateAdded": "2024-02-02",
                "dueDate": "2024-02-23",
                "knownRansomwareCampaignUse": "Unknown",
            },
        ],
    }
    (d / "kev.json").write_text(json.dumps(kev))
    csv_text = "#model_version:test,score_date:2024-01-01\ncve,epss,percentile\n"
    csv_text += "CVE-2023-0001,0.02,0.80\nCVE-2023-0002,0.50,0.99\nCVE-2023-0003,0.90,0.999\nCVE-2023-0004,0.001,0.1\n"
    (d / "epss.csv.gz").write_bytes(gzip.compress(csv_text.encode()))
    vulns.reset()
    yield d
    vulns.reset()


def test_prioritise_kev_then_epss_then_cvss(intel):
    out = vulns.prioritise(
        [
            {"cve": "CVE-2023-0004", "cvss": 9.8},
            {"cve": "cve-2023-0003", "cvss": 5.0},
            {"cve": "CVE-2023-0002", "cvss": 7.0},
            {"cve": "CVE-2023-0001", "cvss": 4.0},
            {"cve": "CVE-2023-9999", "cvss": 6.0},
        ]
    )
    order = [f["cve"] for f in out["findings"]]
    assert order == ["CVE-2023-0001", "CVE-2023-0002", "CVE-2023-0003", "CVE-2023-0004", "CVE-2023-9999"]
    first = out["findings"][0]
    assert first["kev_ransomware"] and first["kev_due_date"] == "2024-01-23" and first["tier"].startswith("fix now")
    assert out["counts"] == {"total": 5, "kev": 2, "epss_at_least_10pct": 2, "missing_epss": 1}
    assert out["intel"]["kev_catalog"] == "test" and "score_date" in out["intel"]["epss"]


def test_rejects_non_cve(intel):
    with pytest.raises(ValueError):
        vulns.prioritise([{"cve": "not-a-cve"}])


def test_findings_endpoints(client, intel):
    body = client.post("/risk/findings", json={"findings": [{"cve": "CVE-2023-0003"}, {"cve": "CVE-2023-0001"}]}).json()
    assert [f["cve"] for f in body["findings"]] == ["CVE-2023-0001", "CVE-2023-0003"]
    csv_bytes = b"CVE,Asset,CVSS\nCVE-2023-0004,web01,9.8\nCVE-2023-0002,db01,7.5\n"
    body = client.post("/risk/findings/upload", files={"file": ("scan.csv", csv_bytes, "text/csv")}).json()
    assert body["findings"][0]["cve"] == "CVE-2023-0002" and body["findings"][0]["asset"] == "db01"
    assert client.post("/risk/findings", json={"findings": [{"cve": "x"}]}).status_code == 422
    assert client.post("/risk/intel/refresh").status_code == 403
    assert client.get("/risk/intel").json()["kev_entries"] == 2


def test_csv_upload_is_a_document_not_findings(client):
    # Since feature 19, /upload indexes CSV as a document; scan results are imported at /risk/findings/upload only.
    r = client.post("/upload", files={"file": ("scan.csv", b"cve\nCVE-2023-0001\n", "text/csv")})
    assert r.status_code == 200 and r.json()["parser"] == "csv"
