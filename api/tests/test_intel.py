"""Threat intelligence tailored to the organisation's stack (feature 13)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from app.services import intel

TODAY = datetime.now(UTC).date()
D = lambda n: (TODAY - timedelta(days=n)).isoformat()  # noqa: E731

POLICY = """# Remote access standard
Staff connect through the FortiGate SSL-VPN running FortiOS 7.2.4. Tickets are tracked in Jira.
File servers run Windows Server 2019. Our websites are not built on Drupal or WordPress.
"""


def _cpe(vendor, product, **ranges):
    return {"vendor": vendor, "product": product, "version": "*", **ranges}


@pytest.fixture
def feeds():
    from app.config import get_settings

    d = get_settings().data_dir / "threat-intel"
    d.mkdir(parents=True, exist_ok=True)
    kev = {
        "vulnerabilities": [
            # NVD has CPE data: exact match on fortinet:fortios, version range excludes 7.4 but not 7.2.4
            {"cveID": "CVE-2026-1000", "vendorProject": "Fortinet", "product": "FortiOS", "dateAdded": D(2),
             "dueDate": D(-19), "knownRansomwareCampaignUse": "Known", "vulnerabilityName": "FortiOS overflow"},
            # not analysed by NVD yet: KEV vendor/product name fallback
            {"cveID": "CVE-2026-1001", "vendorProject": "Atlassian", "product": "Jira Server and Data Center",
             "dateAdded": D(1), "dueDate": D(-20), "knownRansomwareCampaignUse": "Unknown",
             "vulnerabilityName": "Jira SSRF"},
            # unrelated product
            {"cveID": "CVE-2026-1002", "vendorProject": "Cisco", "product": "IOS XE", "dateAdded": D(3),
             "dueDate": D(-18), "knownRansomwareCampaignUse": "Unknown", "vulnerabilityName": "IOS XE"},
            # too old for a 30-day feed
            {"cveID": "CVE-2025-9999", "vendorProject": "Fortinet", "product": "FortiOS", "dateAdded": D(90),
             "dueDate": D(69), "knownRansomwareCampaignUse": "Unknown", "vulnerabilityName": "old"},
        ]
    }  # fmt: skip
    nvd = [
        {"cve": "CVE-2026-1000", "published": D(10) + "T00:00:00", "cvss": 9.8, "description": "FortiOS",
         "cpes": [_cpe("fortinet", "fortios", versionStartIncluding="7.2.0", versionEndExcluding="7.2.9")]},
        {"cve": "CVE-2026-2000", "published": D(5) + "T00:00:00", "cvss": 8.8, "description": "Windows Server bug",
         "cpes": [_cpe("microsoft", "windows_server_2019")]},
        {"cve": "CVE-2026-2001", "published": D(5) + "T00:00:00", "cvss": 5.0, "description": "low severity",
         "cpes": [_cpe("microsoft", "windows_server_2019")]},
        {"cve": "CVE-2026-2002", "published": D(4) + "T00:00:00", "cvss": 9.0, "description": "FortiOS 7.4 only",
         "cpes": [_cpe("fortinet", "fortios", versionStartIncluding="7.4.0", versionEndExcluding="7.4.5")]},
        {"cve": "CVE-2026-2003", "published": D(4) + "T00:00:00", "cvss": 9.0, "description": "Drupal",
         "cpes": [_cpe("drupal", "drupal")]},
    ]  # fmt: skip
    adv = [
        {"id": "FG-IR-26-1", "title": "FortiOS SSL-VPN heap overflow", "link": "https://x/1", "published": D(1),
         "summary": "", "source": "fortinet"},
        {"id": "MS-1", "title": "Exchange Server spoofing", "link": "https://x/2", "published": D(1), "summary": "",
         "source": "msrc"},
    ]  # fmt: skip
    (d / "kev.json").write_text(json.dumps(kev))
    (d / intel.NVD_FILE).write_text(json.dumps(nvd))
    (d / intel.ADVISORY_FILE).write_text(json.dumps(adv))
    intel.reset()
    yield d


def test_extract_products_versions_and_evidence():
    found = intel.extract(POLICY)
    assert {"fortigate", "jira", "windows-server", "drupal", "wordpress"} <= set(found)
    assert "windows" not in found  # "Windows Server" is not the desktop OS
    assert found["fortigate"]["versions"] == ["7.2.4"]
    assert found["windows-server"]["versions"] == ["2019"]
    assert "FortiGate SSL-VPN" in found["fortigate"]["evidence"][0]
    assert not intel.extract("Teams of five review chrome-plated parts")  # word boundaries, no false products


def test_version_ranges():
    c = _cpe("fortinet", "fortios", versionStartIncluding="7.2.0", versionEndExcluding="7.2.9")
    assert intel.version_affected(c, "7.2.4") and intel.version_affected(c, None)
    assert not intel.version_affected(c, "7.2.9") and not intel.version_affected(c, "7.4.1")
    assert intel.version_affected({"version": "2019"}, "2019") and not intel.version_affected({"version": "7.0"}, "7.2")


def test_match_uses_cpe_then_kev_names_and_advisories(feeds):
    stack = [
        {"product_id": "fortigate", "version": "7.2.4"},
        {"product_id": "jira"},
        {"product_id": "windows-server"},
    ]
    alerts = intel.match(stack, TODAY - timedelta(days=30))
    keys = [a.key for a in alerts]
    assert keys[:2] == ["kev:CVE-2026-1001:jira", "kev:CVE-2026-1000:fortigate"]  # KEV first, newest first
    by_key = {a.key: a for a in alerts}
    assert by_key["kev:CVE-2026-1000:fortigate"].matched_by == "nvd-cpe" and by_key[keys[1]].ransomware
    assert by_key["kev:CVE-2026-1001:jira"].matched_by == "kev-name"
    assert "nvd:CVE-2026-2000:windows-server" in by_key
    assert "nvd:CVE-2026-2001:windows-server" not in by_key  # below the CVSS floor
    assert "nvd:CVE-2026-2002:fortigate" not in by_key  # version 7.2.4 is outside 7.4.x
    assert "adv:FG-IR-26-1:fortigate" in by_key and not any("MS-1" in k for k in keys)
    assert not any("CVE-2026-1002" in k or "CVE-2025-9999" in k or "2003" in k for k in keys)
    unversioned = intel.match([{"product_id": "fortigate"}], TODAY - timedelta(days=30))
    assert "nvd:CVE-2026-2002:fortigate" in {a.key for a in unversioned}


def test_parse_rss_and_atom_and_refuse_entities():
    rss = b"""<rss><channel><item><title>FortiOS advisory</title><link>https://a/1</link>
    <guid>g1</guid><pubDate>Tue, 01 Dec 2026 10:00:00 GMT</pubDate><description>&lt;p&gt;x&lt;/p&gt;</description>
    </item></channel></rss>"""
    [item] = intel.parse_advisories(rss, "fortinet")
    assert item["id"] == "g1" and item["published"].startswith("2026-12-01T10:00")
    atom = b"""<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>e1</id><title>Cisco ASA</title>
    <link href="https://c/1"/><updated>2026-12-01T00:00:00Z</updated></entry></feed>"""
    assert intel.parse_advisories(atom, "cisco")[0]["link"] == "https://c/1"
    with pytest.raises(ValueError):
        intel.parse_advisories(b'<!DOCTYPE x [<!ENTITY a "b">]><rss>&a;</rss>', "evil")


def test_stack_feed_marks_and_metrics(client, make_client, feeds):
    assert client.post("/upload", files={"file": ("remote.md", POLICY.encode(), "text/markdown")}).status_code == 200
    detected = {d["product_id"]: d for d in client.get("/intel/stack/detect").json()}
    assert detected["fortigate"]["evidence"][0]["document"] == "remote.md"
    assert client.get("/intel/stack").json() == []
    r = client.put(
        "/intel/stack",
        json={"items": [{"product_id": "fortigate", "version": "7.2.4", "source": "document"}, {"product_id": "jira"}]},
    )
    assert [s["product_id"] for s in r.json()] == ["fortigate", "jira"]
    assert client.put("/intel/stack", json={"items": [{"product_id": "nope"}]}).status_code == 422
    feed = client.get("/intel/feed").json()
    ids = [a["item_id"] for a in feed["alerts"]]
    assert ids[:2] == ["CVE-2026-1001", "CVE-2026-1000"] and "FG-IR-26-1" in ids
    first = feed["alerts"][0]
    again = client.get("/intel/feed").json()["alerts"][0]
    assert again["id"] == first["id"] and again["first_shown_at"] == first["first_shown_at"]  # stored once
    assert client.post(f"/intel/alerts/{first['id']}/relevance", json={"relevant": True}).status_code == 200
    second = feed["alerts"][1]["id"]
    assert client.post(f"/intel/alerts/{second}/relevance", json={"relevant": False}).status_code == 200
    other = make_client(org_id="org_other")
    assert other.post(f"/intel/alerts/{first['id']}/relevance", json={"relevant": True}).status_code == 404
    assert other.get("/intel/feed").json()["alerts"] == []
    m = client.get("/intel/metrics").json()
    assert m["alerts_total"] == len(ids) and m["marked"] == 2 and m["relevance_precision"] == 0.5
    # KEV entries listed before the product joined the stack do not count towards latency
    assert m["kev_to_alert_samples"] == 0


def test_kev_latency_counts_listings_after_stack(feeds, client):
    from app.db import session_scope
    from app.models import StackItem

    client.put("/intel/stack", json={"items": [{"product_id": "jira"}]})
    with session_scope() as s:
        row = s.query(StackItem).filter_by(product_id="jira").one()
        row.created_at = datetime.now(UTC) - timedelta(days=5)
    client.get("/intel/feed")
    m = client.get("/intel/metrics").json()
    assert m["kev_to_alert_samples"] == 1 and 0 < m["kev_to_alert_hours_median"] < 48


def test_refresh_is_opt_in(client):
    assert client.post("/intel/refresh").status_code == 403


def test_catalog_is_valid():
    cat = intel.catalog()
    assert len(cat) > 100
    assert all(p.cpe or p.kev_vendor or p.category in {"saas", "cloud", "endpoint", "identity"} for p in cat.values())


def test_cpe_globs_cover_per_model_firmware():
    zyxel = intel.catalog()["zyxel"]
    assert intel.cpe_match({"cpes": [_cpe("zyxel", "usg_flex_100_firmware")]}, zyxel)
    assert not intel.cpe_match({"cpes": [_cpe("zyxelx", "usg")]}, zyxel)
