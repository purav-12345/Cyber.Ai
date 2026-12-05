"""Feature 13: how much a stack-tailored feed cuts alert volume, and how accurate the matching is.

Inputs (public data, not committed):

* ``--nvd``: NVD CVE records with CPE data (``app.services.intel.nvd_record`` format)
  for the backtest window, plus the NVD records of KEV entries added in it
* ``--kev``: the CISA KEV catalogue
* ``--advisories`` (optional): a snapshot of the configured vendor advisory feeds

Measured:

1. **Product recognition on vendor text.** For NVD CVEs whose CPE data names a
   catalogue product, does the recogniser find that product in the CVE
   description (recall), and are the products it finds among the CVE's CPEs
   (precision)? Descriptions are vendor wording, not policy wording.
2. **Stacks from real documents.** Products recognised in the real policy
   corpus; each document with at least one product is one organisation's stack.
3. **Alert volume.** Over the window, alerts per week for each stack (KEV, and
   NVD CVEs with CVSS >= 7) against the unfiltered feeds.
4. **KEV name fallback.** For KEV entries with NVD CPE data, how well KEV's
   vendor/product names alone pick the same products (used before NVD analyses
   a new KEV entry).
5. **Matching time** per stack.

    python -m cyberai_eval.intel_eval --nvd nvd.json --kev kev.json --start 2025-12-01 --end 2026-11-30 \
        --out reports/intel.json
"""

from __future__ import annotations

import argparse
import json
import time
from collections import Counter
from datetime import date
from pathlib import Path
from statistics import median

from cyberai_eval import metrics as m
from cyberai_eval.real import load_real
from cyberai_eval.systems import API_DIR  # noqa: F401  (puts the API on sys.path)

ILLUSTRATIVE = [  # the example stack in the feature request
    {"product_id": "fortigate"},
    {"product_id": "jira"},
    {"product_id": "windows-server", "version": "2019"},
]


def recognition(nvd: list[dict]) -> dict:
    from app.services import intel

    cat = intel.catalog()
    by_pair: dict[str, set[str]] = {}
    for p in cat.values():
        for pair in p.cpe:
            by_pair.setdefault(pair, set()).add(p.id)
    tp = fp = fn = n = 0
    per_product: Counter = Counter()
    for r in nvd:
        gold = {pid for c in r["cpes"] for pid in by_pair.get(f"{c['vendor']}:{c['product']}", ())}
        if not gold:
            continue
        n += 1
        found = set(intel.extract(r["description"]))
        tp += len(found & gold)
        fn += len(gold - found)
        fp += len(found - gold)
        for pid in gold - found:
            per_product[pid] += 1
    return {
        "cves_with_catalogue_cpe": n,
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / (tp + fn) if tp + fn else None,
        "most_missed": dict(per_product.most_common(8)),
    }


def stacks_from_real() -> tuple[list[dict], dict]:
    from app.services import intel

    docs = load_real()
    stacks, counts = [], Counter()
    for d in docs:
        found = intel.extract(d["text"])
        counts.update(found.keys())
        if found:
            stacks.append(
                {
                    "doc_id": d["doc_id"],
                    "stack": [
                        {"product_id": pid, "version": v["versions"][0] if len(v["versions"]) == 1 else None}
                        for pid, v in found.items()
                    ],
                }
            )
    return stacks, {
        "documents": len(docs),
        "documents_with_products": len(stacks),
        "products_per_stack_mean": m.mean([len(s["stack"]) for s in stacks]) if stacks else 0.0,
        "most_common": dict(counts.most_common(12)),
    }


def volume(stacks: list[dict], kev: dict, nvd: dict, start: date, end: date, min_cvss: float) -> dict:
    from app.services import intel

    weeks = ((end - start).days + 1) / 7
    lo, hi = start.isoformat(), end.isoformat()
    kev_window = {c: e for c, e in kev.items() if lo <= e.get("dateAdded", "") <= hi}
    nvd_window = {c: r for c, r in nvd.items() if lo <= r["published"][:10] <= hi}
    unfiltered = {
        "kev_per_week": len(kev_window) / weeks,
        "nvd_cvss7_per_week": sum((r.get("cvss") or 0) >= min_cvss for r in nvd_window.values()) / weeks,
        "nvd_all_per_week": len(nvd_window) / weeks,
    }
    rows, seconds = [], []
    for s in stacks:
        t0 = time.perf_counter()
        alerts = intel.match(s["stack"], start, min_cvss=min_cvss, kev=kev_window, nvd=nvd_window, advisory_items=[])
        seconds.append(time.perf_counter() - t0)
        alerts = [a for a in alerts if a.published[:10] <= hi]
        kev_items = {a.item_id for a in alerts if a.source == "kev"}
        nvd_items = {a.item_id for a in alerts if a.source == "nvd"}
        rows.append(
            {
                "stack": s.get("doc_id", s.get("name")),
                "products": len(s["stack"]),
                "kev_per_week": len(kev_items) / weeks,
                "nvd_per_week": len(nvd_items) / weeks,
                "weeks_with_kev_alert": len(
                    {date.fromisoformat(kev_window[c]["dateAdded"]).isocalendar()[:2] for c in kev_items}
                ),
            }
        )
    return {
        "weeks": round(weeks, 1),
        "unfiltered": unfiltered,
        "stacks": rows,
        "median_kev_per_week": median([r["kev_per_week"] for r in rows]) if rows else None,
        "median_nvd_per_week": median([r["nvd_per_week"] for r in rows]) if rows else None,
        "ms_per_stack": 1000 * m.mean(seconds) if seconds else None,
    }


def kev_fallback(kev: dict, nvd: dict, start: date, end: date) -> dict:
    from app.services import intel

    cat = list(intel.catalog().values())
    tp = fp = fn = 0
    n = 0
    for cve, e in kev.items():
        r = nvd.get(cve)
        if not (start.isoformat() <= e.get("dateAdded", "") <= end.isoformat()) or not r or not r.get("cpes"):
            continue
        n += 1
        for p in cat:
            truth, pred = intel.cpe_match(r, p), intel.kev_name_match(e, p)
            tp += truth and pred
            fp += pred and not truth
            fn += truth and not pred
    return {
        "kev_entries_with_cpe": n,
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / (tp + fn) if tp + fn else None,
    }


def advisory_snapshot(items: list[dict], stacks: list[dict]) -> dict:
    from app.services import intel

    per_feed = Counter(a["source"] for a in items)
    matched = [len(intel.match(s["stack"], date(1970, 1, 1), kev={}, nvd={}, advisory_items=items)) for s in stacks]
    return {
        "items": len(items),
        "per_feed": dict(per_feed),
        "median_matches_per_stack": median(matched) if matched else None,
    }


def run(nvd_list: list[dict], kev_list: list[dict], start: date, end: date, advisories: list[dict] | None) -> dict:
    nvd = {r["cve"]: r for r in nvd_list}
    kev = {v["cveID"]: v for v in kev_list}
    real_stacks, real_info = stacks_from_real()
    stacks = [
        {
            "name": "illustrative",
            "doc_id": "illustrative (FortiGate, Jira, Windows Server 2019)",
            "stack": ILLUSTRATIVE,
        },
        *real_stacks,
    ]
    window = [r for r in nvd_list if start.isoformat() <= r["published"][:10] <= end.isoformat()]
    report = {
        "window": [start.isoformat(), end.isoformat()],
        "recognition_on_nvd_descriptions": recognition(window),
        "real_document_stacks": real_info,
        "volume": volume(stacks, kev, nvd, start, end, min_cvss=7.0),
        "kev_name_fallback": kev_fallback(kev, nvd, start, end),
    }
    if advisories is not None:
        report["advisories"] = advisory_snapshot(advisories, stacks)
    return report


def to_markdown(r: dict) -> str:
    rec, real, vol, fb = (
        r["recognition_on_nvd_descriptions"],
        r["real_document_stacks"],
        r["volume"],
        r["kev_name_fallback"],
    )
    pct = lambda x: "n/a" if x is None else f"{x:.1%}"  # noqa: E731
    u = vol["unfiltered"]
    lines = [
        "# Threat feed tailored to the technology stack",
        "",
        f"Window {r['window'][0]} to {r['window'][1]} ({vol['weeks']} weeks).",
        "",
        "## Alert volume",
        "",
        f"Unfiltered: {u['kev_per_week']:.1f} KEV additions, {u['nvd_cvss7_per_week']:.0f} NVD CVEs with CVSS >= 7 "
        f"and {u['nvd_all_per_week']:.0f} NVD CVEs in total per week.",
        "",
        "| Stack | Products | KEV alerts / week | Weeks with a KEV alert | CVSS >= 7 CVE alerts / week |",
        "|---|---|---|---|---|",
    ]
    for s in vol["stacks"]:
        lines.append(
            f"| {s['stack']} | {s['products']} | {s['kev_per_week']:.2f} | {s['weeks_with_kev_alert']} | "
            f"{s['nvd_per_week']:.1f} |"
        )
    lines += [
        "",
        f"Median over stacks: {vol['median_kev_per_week']:.2f} KEV and {vol['median_nvd_per_week']:.1f} CVE alerts per "
        f"week. Matching one stack against a year of feeds takes {vol['ms_per_stack']:.0f} ms.",
        "",
        "## Matching accuracy",
        "",
        f"* Product recognition on {rec['cves_with_catalogue_cpe']} NVD descriptions whose CPE data names a catalogue "
        f"product: precision {pct(rec['precision'])}, recall {pct(rec['recall'])}. Most missed: "
        + ", ".join(f"{k} ({v})" for k, v in rec["most_missed"].items())
        + ".",
        f"* KEV vendor/product names vs NVD CPE data, on {fb['kev_entries_with_cpe']} KEV entries: precision "
        f"{pct(fb['precision'])}, recall {pct(fb['recall'])}. Used only until NVD analyses a new KEV entry.",
        "",
        "## Stacks from real documents",
        "",
        f"{real['documents_with_products']} of {real['documents']} real policy documents name at least one catalogue "
        f"product ({real['products_per_stack_mean']:.1f} on average). Most common: "
        + ", ".join(f"{k} ({v})" for k, v in real["most_common"].items())
        + ".",
        "",
    ]
    if "advisories" in r:
        a = r["advisories"]
        lines += [
            "## Vendor advisories (current snapshot)",
            "",
            f"{a['items']} advisories ("
            + ", ".join(f"{k}: {v}" for k, v in a["per_feed"].items())
            + f"); median {a['median_matches_per_stack']} matched per stack.",
            "",
        ]
    return "\n".join(lines)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--nvd", type=Path, required=True)
    p.add_argument("--kev", type=Path, required=True)
    p.add_argument("--advisories", type=Path)
    p.add_argument("--start", type=date.fromisoformat, required=True)
    p.add_argument("--end", type=date.fromisoformat, required=True)
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    advisories = json.loads(a.advisories.read_text()) if a.advisories else None
    report = run(
        json.loads(a.nvd.read_text()), json.loads(a.kev.read_text())["vulnerabilities"], a.start, a.end, advisories
    )
    md = to_markdown(report)
    print(md)
    if a.out:
        a.out.write_text(json.dumps(report, indent=2) + "\n")
        a.out.with_suffix(".md").write_text(md)


if __name__ == "__main__":
    main()
