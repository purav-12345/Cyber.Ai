"""Feature 8: does exploitation evidence prioritise CVEs better than severity alone?

A point-in-time backtest with public data (none of it committed):

* population: CVEs published in 2023 (NVD API 2.0), not rejected, with a CVSS v3 base score
* known on the cut-off date (2024-01-01): CVSS, EPSS scores of that day, KEV entries added before it
* outcome: the CVE was added to CISA KEV *after* the cut-off (later confirmed exploited in the wild)

CVEs already in KEV at the cut-off are excluded (every ranking puts them first and
the outcome is already known). Each ranking is scored by the share of later-KEV
CVEs found in the top 1%, 5% and 10% of the list (the remediation budget), the
same budget's precision, and average precision over the whole list.

Rankings: ``cvss`` (severity only, as most scanners sort), ``cvss>=9 then epss``
(``critical-first``), ``epss`` (exploitation probability) and ``cyberai``
(``app.services.risk.vulns.Finding.priority_key``: KEV first, then EPSS, then CVSS).

    python -m cyberai_eval.vuln_priority --nvd nvd_2023.json --kev kev.json \
        --epss epss_2024-01-01.csv.gz --cutoff 2024-01-01 --out reports/vuln-priority.json
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

from cyberai_eval.systems import API_DIR  # noqa: F401  (puts the API on sys.path)

BUDGETS = (0.01, 0.05, 0.10)


def average_precision(ranked: list[bool]) -> float:
    hits, total = 0, 0.0
    for i, y in enumerate(ranked, 1):
        if y:
            hits += 1
            total += hits / i
    return total / hits if hits else 0.0


def score(ranked: list[bool]) -> dict:
    n, positives = len(ranked), sum(ranked)
    out = {"average_precision": average_precision(ranked)}
    for b in BUDGETS:
        k = max(1, round(n * b))
        found = sum(ranked[:k])
        out[f"recall_at_{b:.0%}"] = found / positives if positives else 0.0
        out[f"precision_at_{b:.0%}"] = found / k
    return out


def run(nvd: list[dict], kev_raw: bytes, epss_raw: bytes, cutoff: str, seed: int = 0) -> dict:
    from app.services.risk import vulns

    kev = vulns.parse_kev(kev_raw)
    catalog = kev.pop("__version__", {}).get("catalog")
    epss, epss_meta = vulns.parse_epss(epss_raw)
    known = {c for c, v in kev.items() if (v["date_added"] or "") < cutoff}
    later = {c for c, v in kev.items() if (v["date_added"] or "") >= cutoff}
    rows = [r for r in nvd if r.get("status") != "Rejected" and r.get("cvss") is not None and r["cve"] not in known]
    # KEV as known at the cut-off; its entries are excluded, so no finding carries a KEV flag (no outcome leak)
    kev_at_cutoff = {c: v for c, v in kev.items() if c in known}
    findings = vulns.enrich([{"cve": r["cve"], "cvss": r["cvss"]} for r in rows], kev=kev_at_cutoff, epss=epss)
    label = {f.cve: f.cve in later for f in findings}
    rng = random.Random(seed)
    tiebreak = {f.cve: rng.random() for f in findings}  # ties broken randomly, not by CVE id
    rankings = {
        "random": sorted(findings, key=lambda f: tiebreak[f.cve]),
        "cvss": sorted(findings, key=lambda f: (-(f.cvss or 0), tiebreak[f.cve])),
        "critical-first": sorted(
            findings, key=lambda f: ((f.cvss or 0) < 9.0, -(f.epss or 0), tiebreak[f.cve])
        ),
        "epss": sorted(findings, key=lambda f: (-(f.epss or 0), tiebreak[f.cve])),
        "cyberai": sorted(findings, key=lambda f: (*f.priority_key()[:-1], tiebreak[f.cve])),
    }
    return {
        "cutoff": cutoff,
        "kev_catalog": catalog,
        "epss": epss_meta,
        "population": len(findings),
        "later_kev": sum(label.values()),
        "kev_known_at_cutoff_excluded": sum(1 for r in nvd if r["cve"] in known),
        "missing_epss": sum(f.epss is None for f in findings),
        "critical_share": sum((f.cvss or 0) >= 9.0 for f in findings) / len(findings),
        "systems": {name: score([label[f.cve] for f in ranked]) for name, ranked in rankings.items()},
    }


def to_markdown(report: dict) -> str:
    lines = [
        "# CVE prioritisation backtest",
        "",
        f"{report['population']:,} CVEs published in 2023 with a CVSS v3 score, ranked with what was known on "
        f"{report['cutoff']} (EPSS {report['epss'] or 'unknown version'}). {report['later_kev']} of them were added "
        f"to CISA KEV after that date (catalog {report['kev_catalog']}); "
        f"{report['kev_known_at_cutoff_excluded']} already in KEV were excluded. "
        f"{report['missing_epss']} had no EPSS score on the cut-off date (scored 0).",
        "",
        "| Ranking | Later-KEV found in top 1% | top 5% | top 10% | Precision @10% | Average precision |",
        "|---|---|---|---|---|---|",
    ]
    for name, s in report["systems"].items():
        lines.append(
            f"| {name} | {s['recall_at_1%']:.1%} | {s['recall_at_5%']:.1%} | {s['recall_at_10%']:.1%} | "
            f"{s['precision_at_10%']:.2%} | {s['average_precision']:.3f} |"
        )
    lines += ["", f"{report['critical_share']:.1%} of the population is CVSS 9.0 or higher.", ""]
    return "\n".join(lines)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--nvd", type=Path, required=True)
    p.add_argument("--kev", type=Path, required=True)
    p.add_argument("--epss", type=Path, required=True)
    p.add_argument("--cutoff", default="2024-01-01")
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    report = run(json.loads(a.nvd.read_text()), a.kev.read_bytes(), a.epss.read_bytes(), a.cutoff)
    md = to_markdown(report)
    print(md)
    if a.out:
        a.out.write_text(json.dumps(report, indent=2) + "\n")
        a.out.with_suffix(".md").write_text(md)


if __name__ == "__main__":
    main()
