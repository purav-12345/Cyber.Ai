"""Prioritise technical findings (CVEs) by exploitation evidence, not severity alone.

* CVSS: how bad exploitation would be (from the scanner / NVD).
* EPSS (FIRST): probability the CVE is exploited in the next 30 days.
* CISA KEV: CVEs known to be exploited in the wild, with remediation due dates.

Order: KEV entries first (known exploitation; ransomware-linked ones before the
rest), then by EPSS, with CVSS breaking ties. The KEV catalogue and EPSS scores
are public feeds cached in ``DATA_DIR/threat-intel`` by ``refresh()``; no
finding data is sent anywhere (both feeds are downloaded whole).
"""

from __future__ import annotations

import csv
import gzip
import io
import json
import re
import threading
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from app.config import get_settings

KEV_URL = "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json"
EPSS_URL = "https://epss.empiricalsecurity.com/epss_scores-current.csv.gz"
CVE_RE = re.compile(r"^CVE-\d{4}-\d{4,}$")
_lock = threading.Lock()
_cache: dict[str, object] = {}


def intel_dir() -> Path:
    path = get_settings().data_dir / "threat-intel"
    path.mkdir(parents=True, exist_ok=True)
    return path


def refresh(timeout: int = 120) -> dict:
    """Download the current KEV catalogue and EPSS scores (public, whole-file downloads)."""
    d = intel_dir()
    for url, name in ((KEV_URL, "kev.json"), (EPSS_URL, "epss.csv.gz")):
        if not url.startswith("https://"):
            raise ValueError(f"refusing non-https URL: {url}")
        data = urllib.request.urlopen(url, timeout=timeout).read()  # noqa: S310  # nosec B310 - https only, checked above
        (d / f"{name}.tmp").write_bytes(data)
        (d / f"{name}.tmp").replace(d / name)
    _cache.clear()
    return status()


def parse_kev(raw: bytes) -> dict[str, dict]:
    data = json.loads(raw)
    return {
        v["cveID"]: {
            "date_added": v.get("dateAdded"),
            "due_date": v.get("dueDate"),
            "ransomware": v.get("knownRansomwareCampaignUse") == "Known",
            "name": v.get("vulnerabilityName"),
        }
        for v in data.get("vulnerabilities", [])
    } | {"__version__": {"catalog": data.get("catalogVersion")}}


def parse_epss(raw: bytes) -> tuple[dict[str, tuple[float, float]], str]:
    text = gzip.decompress(raw).decode() if raw[:2] == b"\x1f\x8b" else raw.decode()
    lines = text.splitlines()
    meta = lines[0] if lines and lines[0].startswith("#") else ""
    rows = csv.DictReader(io.StringIO("\n".join(lines[1:] if meta else lines)))
    return {r["cve"]: (float(r["epss"]), float(r["percentile"])) for r in rows}, meta.lstrip("#")


def _load() -> tuple[dict, dict, dict]:
    with _lock:
        if "kev" not in _cache:
            d = intel_dir()
            kev = parse_kev((d / "kev.json").read_bytes()) if (d / "kev.json").exists() else {}
            epss, meta = parse_epss((d / "epss.csv.gz").read_bytes()) if (d / "epss.csv.gz").exists() else ({}, "")
            _cache.update(kev=kev, epss=epss, meta={"kev": kev.pop("__version__", {}), "epss": meta})
        return _cache["kev"], _cache["epss"], _cache["meta"]  # type: ignore[return-value]


def status() -> dict:
    kev, epss, meta = _load()
    return {
        "kev_entries": len(kev),
        "epss_scores": len(epss),
        "kev_catalog": meta["kev"].get("catalog"),
        "epss": meta["epss"],
    }


@dataclass
class Finding:
    cve: str
    asset: str = ""
    cvss: float | None = None
    epss: float | None = None
    epss_percentile: float | None = None
    kev: bool = False
    kev_ransomware: bool = False
    kev_due_date: str | None = None

    def priority_key(self) -> tuple:
        return (
            0 if self.kev else 1,
            0 if self.kev_ransomware else 1,
            -(self.epss or 0.0),
            -(self.cvss or 0.0),
            self.cve,
        )

    def tier(self) -> str:
        if self.kev:
            return "fix now: known exploited"
        if (self.epss or 0) >= 0.1:
            return "high: likely to be exploited"
        if (self.cvss or 0) >= 9.0:
            return "medium: critical severity, low exploitation likelihood"
        return "low"

    def to_dict(self, rank: int) -> dict:
        return {
            "rank": rank,
            "cve": self.cve,
            "asset": self.asset,
            "cvss": self.cvss,
            "epss": self.epss,
            "epss_percentile": self.epss_percentile,
            "kev": self.kev,
            "kev_ransomware": self.kev_ransomware,
            "kev_due_date": self.kev_due_date,
            "tier": self.tier(),
        }


def enrich(items: list[dict], kev: dict | None = None, epss: dict | None = None) -> list[Finding]:
    """Attach KEV and EPSS data (the cached feeds unless given) to findings."""
    if kev is None or epss is None:
        cached_kev, cached_epss, _ = _load()
        kev = cached_kev if kev is None else kev
        epss = cached_epss if epss is None else epss
    out = []
    for item in items:
        cve = str(item.get("cve", "")).strip().upper()
        if not CVE_RE.match(cve):
            raise ValueError(f"not a CVE id: {item.get('cve')!r}")
        cvss = item.get("cvss")
        e = epss.get(cve)
        k = kev.get(cve)
        out.append(
            Finding(
                cve=cve,
                asset=str(item.get("asset", ""))[:200],
                cvss=float(cvss) if cvss not in (None, "") else None,
                epss=e[0] if e else None,
                epss_percentile=e[1] if e else None,
                kev=k is not None,
                kev_ransomware=bool(k and k["ransomware"]),
                kev_due_date=k["due_date"] if k else None,
            )
        )
    return out


def prioritise(items: list[dict]) -> dict:
    findings = sorted(enrich(items), key=Finding.priority_key)
    return {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "intel": status(),
        "findings": [f.to_dict(i + 1) for i, f in enumerate(findings)],
        "counts": {
            "total": len(findings),
            "kev": sum(f.kev for f in findings),
            "epss_at_least_10pct": sum((f.epss or 0) >= 0.1 for f in findings),
            "missing_epss": sum(f.epss is None for f in findings),
        },
    }


def reset() -> None:
    _cache.clear()
