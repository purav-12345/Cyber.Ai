"""Threat intelligence tailored to the organisation's technology stack (feature 13).

1. **Stack.** Products are recognised in the organisation's documents with the
   aliases in ``data/tech_catalog.json`` ("FortiGate", "Windows Server 2019",
   "Jira" ...), with the sentence they came from. The organisation confirms or
   edits the list; only confirmed products are used.
2. **Feeds** (public, downloaded whole or by date window, cached in
   ``DATA_DIR/threat-intel``; nothing about the organisation is sent):
   * CISA Known Exploited Vulnerabilities (shared with feature 8)
   * NVD CVE API 2.0: recently published CVEs with their CPE configurations
   * vendor and CISA advisories from RSS / Atom feeds (``INTEL_ADVISORY_FEEDS``)
3. **Matching.** A CVE matches a product when NVD lists one of the product's
   CPE ``vendor:product`` pairs as vulnerable (and, when the organisation gave a
   version, the version is in the affected range). KEV entries NVD has not
   analysed yet fall back to KEV's vendor and product names. Advisories match on
   the product's aliases.

Each alert is stored once per organisation with the time it was first shown, so
the time from a KEV listing to the alert and users' relevance marks can be
measured.
"""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from fnmatch import fnmatchcase
from functools import lru_cache
from pathlib import Path

from defusedxml import ElementTree

from app.services.risk import vulns

CATALOG = Path(__file__).resolve().parents[1] / "data" / "tech_catalog.json"
NVD_API = "https://services.nvd.nist.gov/rest/json/cves/2.0"
NVD_FILE = "nvd-recent.json"
ADVISORY_FILE = "advisories.json"
MAX_FEED_BYTES = 20 * 1024 * 1024
_lock = threading.Lock()
_cache: dict[str, object] = {}


# ---------------------------------------------------------------- catalogue and stack extraction


@dataclass(frozen=True)
class Product:
    id: str
    name: str
    category: str
    pattern: re.Pattern
    cpe: frozenset[str]
    kev_vendor: re.Pattern | None
    kev_product: re.Pattern | None


@lru_cache(maxsize=1)
def catalog() -> dict[str, Product]:
    out = {}
    for p in json.loads(CATALOG.read_text())["products"]:
        alias = "|".join(f"(?:{a})" for a in p["aliases"])
        kev = p.get("kev")
        out[p["id"]] = Product(
            id=p["id"],
            name=p["name"],
            category=p["category"],
            pattern=re.compile(rf"(?<![\w-])(?:{alias})(?![\w-])", re.IGNORECASE),
            cpe=frozenset(p["cpe"]),
            kev_vendor=re.compile(kev["vendor"]) if kev else None,
            kev_product=re.compile(kev["product"]) if kev else None,
        )
    return out


# A version straight after the name: dotted ("FortiOS 7.2.4") or a year ("Windows Server 2019").
VERSION = re.compile(r"[ \t]*(?:v(?:ersion)?\.?[ \t]*)?(\d+\.\d+(?:\.\d+){0,2}|20\d\d)\b", re.IGNORECASE)


def _sentence(text: str, start: int, end: int) -> str:
    left = max(text.rfind(".", 0, start), text.rfind("\n", 0, start)) + 1
    right_candidates = [i for i in (text.find(".", end), text.find("\n", end)) if i != -1]
    right = min(right_candidates) if right_candidates else len(text)
    snippet = " ".join(text[left:right].split())
    return snippet[:240]


def extract(text: str) -> dict[str, dict]:
    """Products mentioned in ``text``: id -> {name, versions, mentions, evidence}."""
    found: dict[str, dict] = {}
    for p in catalog().values():
        for m in p.pattern.finditer(text):
            item = found.setdefault(
                p.id, {"product_id": p.id, "name": p.name, "versions": set(), "mentions": 0, "evidence": []}
            )
            item["mentions"] += 1
            v = re.search(r"\b(20\d\d|\d+\.\d+(?:\.\d+)*)\b", m.group(0)) or VERSION.match(text, m.end())
            if v:
                item["versions"].add(v.group(1))
            if len(item["evidence"]) < 3:
                item["evidence"].append(_sentence(text, m.start(), m.end()))
    for item in found.values():
        item["versions"] = sorted(item["versions"])
    return found


def extract_documents(docs: list[tuple[str, str]]) -> list[dict]:
    """Merge products found across (filename, text) pairs, with the documents they appear in."""
    merged: dict[str, dict] = {}
    for name, text in docs:
        for pid, item in extract(text).items():
            m = merged.setdefault(
                pid, {"product_id": pid, "name": item["name"], "versions": set(), "mentions": 0, "evidence": []}
            )
            m["versions"].update(item["versions"])
            m["mentions"] += item["mentions"]
            for e in item["evidence"]:
                if len(m["evidence"]) < 3:
                    m["evidence"].append({"document": name, "text": e})
    out = sorted(merged.values(), key=lambda x: (-x["mentions"], x["product_id"]))
    for item in out:
        item["versions"] = sorted(item["versions"])
    return out


# ---------------------------------------------------------------- feeds


def _intel_path(name: str) -> Path:
    return vulns.intel_dir() / name


def _read_json(name: str, default):
    path = _intel_path(name)
    return json.loads(path.read_text()) if path.exists() else default


def _write_json(name: str, data) -> None:
    path = _intel_path(name)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    tmp.replace(path)


def _get(url: str, timeout: int = 120) -> bytes:
    if not url.startswith("https://"):
        raise ValueError(f"only https feeds are fetched: {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "cyberai-threat-intel"})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310  # nosec B310 - https checked above
        data = r.read(MAX_FEED_BYTES + 1)
    if len(data) > MAX_FEED_BYTES:
        raise ValueError(f"feed larger than {MAX_FEED_BYTES} bytes: {url}")
    return data


def nvd_record(cve: dict) -> dict:
    """Compact NVD CVE record: id, dates, CVSS, description and vulnerable CPE criteria."""
    metrics = cve.get("metrics", {})
    score = None
    for key in ("cvssMetricV31", "cvssMetricV30", "cvssMetricV40"):
        if metrics.get(key):
            primary = [x for x in metrics[key] if x.get("type") == "Primary"] or metrics[key]
            score = primary[0]["cvssData"]["baseScore"]
            break
    cpes = []
    for conf in cve.get("configurations", []):
        for node in conf.get("nodes", []):
            for m in node.get("cpeMatch", []):
                if not m.get("vulnerable"):
                    continue
                part = m["criteria"].split(":")
                if len(part) < 6:
                    continue
                cpes.append(
                    {"vendor": part[3], "product": part[4], "version": part[5]}
                    | {
                        k: m[k]
                        for k in (
                            "versionStartIncluding",
                            "versionStartExcluding",
                            "versionEndIncluding",
                            "versionEndExcluding",
                        )
                        if m.get(k)
                    }
                )
    description = next((d["value"] for d in cve.get("descriptions", []) if d.get("lang") == "en"), "")
    return {
        "cve": cve["id"],
        "published": cve.get("published", ""),
        "status": cve.get("vulnStatus"),
        "cvss": score,
        "description": description[:600],
        "cpes": cpes,
    }


def refresh_nvd(days: int = 30, keep_days: int = 120, pause: float = 6.5, api_key: str | None = None) -> int:
    """Fetch CVEs modified in the last ``days`` (NVD allows 120-day windows) and keep ``keep_days`` of them."""
    end = datetime.now(UTC)
    start = end - timedelta(days=min(days, 120))
    records = {r["cve"]: r for r in _read_json(NVD_FILE, [])}
    index = 0
    while True:
        query = urllib.parse.urlencode(
            {
                "lastModStartDate": start.strftime("%Y-%m-%dT%H:%M:%S.000+00:00"),
                "lastModEndDate": end.strftime("%Y-%m-%dT%H:%M:%S.000+00:00"),
                "startIndex": index,
                "resultsPerPage": 2000,
            }
        )
        req = urllib.request.Request(f"{NVD_API}?{query}", headers={"User-Agent": "cyberai-threat-intel"})
        if api_key:
            req.add_header("apiKey", api_key)
        with urllib.request.urlopen(req, timeout=180) as r:  # noqa: S310  # nosec B310 - NVD_API is a fixed https URL
            data = json.load(r)
        for v in data["vulnerabilities"]:
            rec = nvd_record(v["cve"])
            records[rec["cve"]] = rec
        index += data["resultsPerPage"]
        if index >= data["totalResults"] or not data["resultsPerPage"]:
            break
        time.sleep(pause)  # public rate limit: 5 requests per 30 s without a key
    cutoff = (end - timedelta(days=keep_days)).isoformat()[:10]
    kev_ids = set(kev_entries())
    kept = [r for r in records.values() if r["published"][:10] >= cutoff or r["cve"] in kev_ids]
    _write_json(NVD_FILE, kept)
    _cache.clear()
    return len(kept)


def backfill_kev(since: str = "", limit: int = 100, pause: float = 6.5, api_key: str | None = None) -> int:
    """Fetch the NVD record (with CPEs) of KEV entries added on or after ``since`` that are not cached yet.

    KEV gives vendor and product names only; with NVD's CPE data the match is exact.
    """
    records = {r["cve"]: r for r in _read_json(NVD_FILE, [])}
    todo = sorted(
        (c for c, e in kev_entries().items() if e.get("dateAdded", "") >= since and c not in records),
        reverse=True,
    )[:limit]
    for i, cve in enumerate(todo):
        req = urllib.request.Request(f"{NVD_API}?cveId={cve}", headers={"User-Agent": "cyberai-threat-intel"})
        if api_key:
            req.add_header("apiKey", api_key)
        with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310  # nosec B310 - NVD_API is a fixed https URL
            data = json.load(r)
        for v in data.get("vulnerabilities", []):
            rec = nvd_record(v["cve"])
            records[rec["cve"]] = rec
        if i + 1 < len(todo):
            time.sleep(pause)
    _write_json(NVD_FILE, list(records.values()))
    _cache.clear()
    return len(todo)


def parse_advisories(raw: bytes, source: str) -> list[dict]:
    """RSS 2.0 or Atom items: id, title, link, published, summary."""
    if b"<!DOCTYPE" in raw[:2000].upper() or b"<!ENTITY" in raw.upper():
        raise ValueError("feeds with DTDs or entities are refused")
    root = ElementTree.fromstring(raw)  # defusedxml; DTDs and entities are also refused above
    ns = {"a": "http://www.w3.org/2005/Atom"}
    items = []
    for it in root.iter("item"):
        link = (it.findtext("link") or "").strip()
        items.append(
            {
                "id": (it.findtext("guid") or link).strip(),
                "title": (it.findtext("title") or "").strip(),
                "link": link,
                "published": (it.findtext("pubDate") or "").strip(),
                "summary": re.sub(r"<[^>]+>", " ", it.findtext("description") or "")[:1000],
                "source": source,
            }
        )
    for it in root.iter("{http://www.w3.org/2005/Atom}entry"):
        link_el = it.find("a:link", ns)
        link = link_el.get("href", "") if link_el is not None else ""
        items.append(
            {
                "id": (it.findtext("a:id", default=link, namespaces=ns)).strip(),
                "title": (it.findtext("a:title", default="", namespaces=ns)).strip(),
                "link": link,
                "published": (it.findtext("a:updated", default="", namespaces=ns)).strip(),
                "summary": re.sub(r"<[^>]+>", " ", it.findtext("a:summary", default="", namespaces=ns))[:1000],
                "source": source,
            }
        )
    for item in items:
        item["published"] = _iso(item["published"])
    return items


def _iso(value: str) -> str:
    from email.utils import parsedate_to_datetime

    if not value:
        return ""
    try:
        return parsedate_to_datetime(value).astimezone(UTC).isoformat(timespec="seconds")
    except (TypeError, ValueError):
        pass
    try:  # ISO 8601, or "2026-12-04 21:28:40.0" (Cisco)
        parsed = datetime.fromisoformat(value.strip().replace(" ", "T").replace("Z", "+00:00"))
        return (parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)).astimezone(UTC).isoformat(timespec="seconds")
    except ValueError:
        return value[:25]


def refresh_advisories(feeds: list[str], keep_per_feed: int = 1000) -> int:
    known = {a["id"]: a for a in _read_json(ADVISORY_FILE, [])}
    for url in feeds:
        host = urllib.parse.urlparse(url).hostname or url
        if not url.startswith("https://"):
            raise ValueError(f"advisory feeds must be https: {url}")
        for item in parse_advisories(_get(url), host):
            known.setdefault(item["id"], item)
    by_feed: dict[str, list[dict]] = {}
    for a in sorted(known.values(), key=lambda a: a["published"], reverse=True):
        by_feed.setdefault(a["source"], []).append(a)
    kept = [a for items in by_feed.values() for a in items[:keep_per_feed]]
    _write_json(ADVISORY_FILE, kept)
    _cache.clear()
    return len(kept)


def kev_entries() -> dict[str, dict]:
    with _lock:
        if "kev" not in _cache:
            path = vulns.intel_dir() / "kev.json"
            data = json.loads(path.read_bytes()) if path.exists() else {"vulnerabilities": []}
            _cache["kev"] = {v["cveID"]: v for v in data.get("vulnerabilities", [])}
        return _cache["kev"]  # type: ignore[return-value]


def nvd_entries() -> dict[str, dict]:
    with _lock:
        if "nvd" not in _cache:
            _cache["nvd"] = {r["cve"]: r for r in _read_json(NVD_FILE, [])}
        return _cache["nvd"]  # type: ignore[return-value]


def advisories() -> list[dict]:
    with _lock:
        if "adv" not in _cache:
            _cache["adv"] = _read_json(ADVISORY_FILE, [])
        return _cache["adv"]  # type: ignore[return-value]


def feed_status() -> dict:
    nvd = nvd_entries()
    return {
        "kev_entries": len(kev_entries()),
        "nvd_cves": len(nvd),
        "nvd_latest": max((r["published"] for r in nvd.values()), default=None),
        "advisories": len(advisories()),
    }


# ---------------------------------------------------------------- matching


def _vt(v: str) -> tuple:
    return tuple(int(x) if x.isdigit() else x for x in re.split(r"[.\-_]", v.lower()) if x)


def version_affected(cpe: dict, version: str | None) -> bool:
    """True unless the organisation's version is known and outside the CPE's affected range."""
    if not version:
        return True
    try:
        v = _vt(version)
        if cpe.get("version") not in (None, "*", "-"):
            return _vt(cpe["version"])[: len(v)] == v or v[: len(_vt(cpe["version"]))] == _vt(cpe["version"])
        if cpe.get("versionStartIncluding") and v < _vt(cpe["versionStartIncluding"]):
            return False
        if cpe.get("versionStartExcluding") and v <= _vt(cpe["versionStartExcluding"]):
            return False
        if cpe.get("versionEndIncluding") and v > _vt(cpe["versionEndIncluding"]):
            return False
        if cpe.get("versionEndExcluding") and v >= _vt(cpe["versionEndExcluding"]):
            return False
    except TypeError:  # mixed numeric / text parts: cannot compare, keep the alert
        return True
    return True


def _cpe_in(pair: str, product: Product) -> bool:
    """Exact ``vendor:product`` or a glob such as ``zyxel:*`` (vendors with one CPE product per device model)."""
    return pair in product.cpe or any("*" in c and fnmatchcase(pair, c) for c in product.cpe)


def cpe_match(record: dict, product: Product, version: str | None = None) -> bool:
    return any(
        _cpe_in(f"{c['vendor']}:{c['product']}", product) and version_affected(c, version)
        for c in record.get("cpes", [])
    )


def kev_name_match(entry: dict, product: Product) -> bool:
    return bool(
        product.kev_vendor
        and product.kev_vendor.fullmatch(entry.get("vendorProject", ""))
        and product.kev_product.search(entry.get("product", ""))
    )


@dataclass
class Alert:
    key: str
    source: str  # kev | nvd | advisory
    item_id: str
    product_id: str
    title: str
    published: str
    link: str
    cvss: float | None = None
    kev: bool = False
    kev_date_added: str | None = None
    kev_due_date: str | None = None
    ransomware: bool = False
    matched_by: str = ""
    extra: dict = field(default_factory=dict)


def match(
    stack: list[dict],
    since: date,
    min_cvss: float = 7.0,
    kev: dict | None = None,
    nvd: dict | None = None,
    advisory_items: list | None = None,
) -> list[Alert]:
    """Alerts for the stack (``[{product_id, version}]``) published or KEV-listed on or after ``since``."""
    kev = kev_entries() if kev is None else kev
    nvd = nvd_entries() if nvd is None else nvd
    advisory_items = advisories() if advisory_items is None else advisory_items
    products = [(catalog()[s["product_id"]], s.get("version") or None) for s in stack if s["product_id"] in catalog()]
    cutoff = since.isoformat()
    alerts: list[Alert] = []
    for cve, entry in kev.items():
        if entry.get("dateAdded", "") < cutoff:
            continue
        record = nvd.get(cve)
        for p, version in products:
            if record and record.get("cpes"):
                hit, how = cpe_match(record, p, version), "nvd-cpe"
            else:
                hit, how = kev_name_match(entry, p), "kev-name"
            if hit:
                alerts.append(
                    Alert(
                        key=f"kev:{cve}:{p.id}",
                        source="kev",
                        item_id=cve,
                        product_id=p.id,
                        title=f"{cve}: {entry.get('vulnerabilityName', '')}".strip(),
                        published=entry.get("dateAdded", ""),
                        link=f"https://nvd.nist.gov/vuln/detail/{cve}",
                        cvss=record.get("cvss") if record else None,
                        kev=True,
                        kev_date_added=entry.get("dateAdded"),
                        kev_due_date=entry.get("dueDate"),
                        ransomware=entry.get("knownRansomwareCampaignUse") == "Known",
                        matched_by=how,
                        extra={"action": entry.get("requiredAction", "")},
                    )
                )
    for cve, record in nvd.items():
        if cve in kev or record["published"][:10] < cutoff or (record.get("cvss") or 0) < min_cvss:
            continue
        for p, version in products:
            if cpe_match(record, p, version):
                alerts.append(
                    Alert(
                        key=f"nvd:{cve}:{p.id}",
                        source="nvd",
                        item_id=cve,
                        product_id=p.id,
                        title=f"{cve}: {record['description'][:160]}",
                        published=record["published"][:10],
                        link=f"https://nvd.nist.gov/vuln/detail/{cve}",
                        cvss=record.get("cvss"),
                        matched_by="nvd-cpe",
                    )
                )
    for a in advisory_items:
        if a.get("published", "")[:10] < cutoff:
            continue
        text = f"{a['title']} {a.get('summary', '')}"
        for p, _ in products:
            if p.pattern.search(text):
                alerts.append(
                    Alert(
                        key=f"adv:{a['id']}:{p.id}"[:255],
                        source="advisory",
                        item_id=a["id"][:200],
                        product_id=p.id,
                        title=a["title"][:300],
                        published=a.get("published", "")[:10],
                        link=a.get("link", ""),
                        matched_by="alias",
                        extra={"feed": a.get("source", "")},
                    )
                )
    # KEV first, then advisories, then other CVEs; newest first within each.
    order = {"kev": 0, "advisory": 1, "nvd": 2}
    alerts.sort(key=lambda x: x.published, reverse=True)
    alerts.sort(key=lambda x: order[x.source])
    return alerts


# ---------------------------------------------------------------- per-organisation stack and alerts


def tenant_documents(tenant_id: str) -> list[tuple[str, str]]:
    """(filename, full text) of the organisation's indexed documents, rebuilt from their chunks."""
    from app.services import knowledge

    texts: dict[str, list[str]] = {}
    names: dict[str, str] = {}
    for c in knowledge.get_index(tenant_id).chunks:
        texts.setdefault(c.doc_id, []).append(c.text)
        names[c.doc_id] = c.meta.get("filename", c.doc_id)
    return [(names[d], "\n".join(parts)) for d, parts in texts.items()]


def detect(tenant_id: str) -> list[dict]:
    """Products found in the organisation's documents (not saved until confirmed)."""
    saved = {s["product_id"] for s in get_stack(tenant_id)}
    found = extract_documents(tenant_documents(tenant_id))
    for item in found:
        item["in_stack"] = item["product_id"] in saved
    return found


def get_stack(tenant_id: str) -> list[dict]:
    from sqlalchemy import select

    from app.db import session_scope
    from app.models import StackItem

    with session_scope() as session:
        rows = session.scalars(select(StackItem).where(StackItem.tenant_id == tenant_id)).all()
        cat = catalog()
        return [
            {
                "product_id": r.product_id,
                "name": cat[r.product_id].name if r.product_id in cat else r.product_id,
                "version": r.version,
                "source": r.source,
                "added_at": _aware(r.created_at).isoformat(timespec="seconds"),
            }
            for r in sorted(rows, key=lambda r: r.product_id)
        ]


def set_stack(tenant_id: str, items: list[dict]) -> list[dict]:
    """Replace the stack. Products already present keep their original added date."""
    from sqlalchemy import select

    from app.db import session_scope
    from app.models import StackItem

    unknown = [i["product_id"] for i in items if i["product_id"] not in catalog()]
    if unknown:
        raise KeyError(", ".join(unknown))
    wanted = {i["product_id"]: i for i in items}
    with session_scope() as session:
        rows = {
            r.product_id: r for r in session.scalars(select(StackItem).where(StackItem.tenant_id == tenant_id)).all()
        }
        for pid, row in rows.items():
            if pid not in wanted:
                session.delete(row)
        for pid, item in wanted.items():
            row = rows.get(pid)
            if row is None:
                session.add(
                    StackItem(
                        tenant_id=tenant_id,
                        product_id=pid,
                        version=item.get("version") or None,
                        source=item.get("source", "manual"),
                    )
                )
            else:
                row.version = item.get("version") or None
    return get_stack(tenant_id)


def _alert_dict(a: Alert, row) -> dict:
    return {
        "id": row.id,
        "source": a.source,
        "item_id": a.item_id,
        "product_id": a.product_id,
        "product": catalog()[a.product_id].name,
        "title": a.title,
        "published": a.published,
        "link": a.link,
        "cvss": a.cvss,
        "kev": a.kev,
        "kev_due_date": a.kev_due_date,
        "ransomware": a.ransomware,
        "matched_by": a.matched_by,
        "action": a.extra.get("action"),
        "feed": a.extra.get("feed"),
        "first_shown_at": _aware(row.first_shown_at).isoformat(timespec="seconds"),
        "relevant": row.relevant,
    }


def feed(tenant_id: str, days: int = 30, min_cvss: float | None = None, limit: int = 200) -> dict:
    """Alerts for the organisation's stack from the last ``days``, recording when each was first shown."""
    from sqlalchemy import select

    from app.config import get_settings
    from app.db import session_scope
    from app.models import ThreatAlert

    started = time.perf_counter()
    stack = get_stack(tenant_id)
    min_cvss = get_settings().intel_min_cvss if min_cvss is None else min_cvss
    alerts = match(stack, datetime.now(UTC).date() - timedelta(days=days), min_cvss=min_cvss)[:limit]
    out = []
    with session_scope() as session:
        existing = {
            r.key: r
            for r in session.scalars(
                select(ThreatAlert).where(
                    ThreatAlert.tenant_id == tenant_id, ThreatAlert.key.in_([a.key for a in alerts])
                )
            ).all()
        }
        for a in alerts:
            row = existing.get(a.key)
            if row is None:
                row = ThreatAlert(
                    tenant_id=tenant_id,
                    key=a.key,
                    source=a.source,
                    item_id=a.item_id,
                    product_id=a.product_id,
                    published=a.published,
                    kev_date_added=a.kev_date_added,
                )
                session.add(row)
                session.flush()
            out.append(_alert_dict(a, row))
    return {
        "stack": stack,
        "days": days,
        "min_cvss": min_cvss,
        "alerts": out,
        "feeds": feed_status(),
        "seconds": round(time.perf_counter() - started, 3),
    }


def mark(tenant_id: str, alert_id: int, relevant: bool) -> None:
    from app.db import session_scope
    from app.models import ThreatAlert

    with session_scope() as session:
        row = session.get(ThreatAlert, alert_id)
        if row is None or row.tenant_id != tenant_id:
            raise KeyError(alert_id)
        row.relevant, row.marked_at = relevant, datetime.now(UTC)


def metrics(tenant_id: str, weeks: int = 4) -> dict:
    """Relevant alerts per week, user-marked relevance precision, and KEV listing -> alert latency."""
    from statistics import median

    from sqlalchemy import select

    from app.db import session_scope
    from app.models import StackItem, ThreatAlert

    now = datetime.now(UTC)
    with session_scope() as session:
        rows = session.scalars(select(ThreatAlert).where(ThreatAlert.tenant_id == tenant_id)).all()
        stack_rows = session.scalars(select(StackItem).where(StackItem.tenant_id == tenant_id)).all()
        stack_since = {r.product_id: _aware(r.created_at) for r in stack_rows}
        recent = [r for r in rows if _aware(r.first_shown_at) >= now - timedelta(weeks=weeks)]
        marked = [r for r in rows if r.relevant is not None]
        # Latency only for KEV listings made after the product was in the stack (older ones were never "new").
        latencies = [
            (_aware(r.first_shown_at) - datetime.fromisoformat(r.kev_date_added).replace(tzinfo=UTC)).total_seconds()
            / 3600
            for r in rows
            if r.source == "kev"
            and r.kev_date_added
            and r.product_id in stack_since
            and datetime.fromisoformat(r.kev_date_added).replace(tzinfo=UTC) >= stack_since[r.product_id]
        ]
        return {
            "alerts_total": len(rows),
            "alerts_per_week": round(len(recent) / weeks, 2),
            "kev_alerts_per_week": round(sum(r.source == "kev" for r in recent) / weeks, 2),
            "marked": len(marked),
            "relevance_precision": round(sum(bool(r.relevant) for r in marked) / len(marked), 4) if marked else None,
            "relevant_alerts_per_week": round(sum(bool(r.relevant) for r in recent) / weeks, 2),
            "kev_to_alert_hours_median": round(median(latencies), 1) if latencies else None,
            "kev_to_alert_samples": len(latencies),
        }


def _aware(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def reset() -> None:
    _cache.clear()
    catalog.cache_clear()
