"""Map Prowler checks to Cyber.AI controls (feature 12).

Prowler (Apache-2.0) is not a dependency; point this at an unpacked Prowler
package to rebuild ``app/data/prowler_mapping.json``:

    python scripts/build_prowler_mapping.py /path/to/site-packages/prowler

1. Candidates: where Prowler maps a check to ISO/IEC 27001:2022 Annex A for
   that provider, the candidate controls are those the library maps to the same
   Annex A controls. Checks without an ISO mapping (and all GitHub and Okta
   checks) consider every control.
2. ``RULES``: ordered keyword rules over the check id and title decide first
   (auditable; specific rules before generic ones).
3. Otherwise the check (title, description, categories) and each candidate
   control (title, question) are embedded locally (bge-small) and the most
   similar candidate is kept if the cosine similarity is at least MIN_SIMILARITY.
4. ``OVERRIDES`` records reviewed corrections; ``prowler_mapping_review.csv``
   lists every mapping for human review.

Deprecated checks are skipped.
"""

from __future__ import annotations

import csv
import json
import re
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services import controls  # noqa: E402
from app.services.retrieval import models  # noqa: E402

PROVIDERS = ("aws", "azure", "gcp", "m365", "github", "okta")
MIN_SIMILARITY = 0.72
OVERRIDES: dict[str, str | None] = {}

# Ordered rules over "check_id title" (lowercase); the first match decides. Specific before generic.
RULES: tuple[tuple[str, str], ...] = (
    (r"node.to.node|inter.container|channel encryption|traffic encryption|encrypt(ion|ed)? in transit", "NET-04"),
    (r"defender for endpoint|endpoint (detection|protection)|\bedr\b|crowdstrike|sentinelone", "LOG-04"),
    (r"key vault.*(rbac|access polic)|uses azure rbac", "IAM-01"),
    (r"(waf|firewall|load balancer|api gateway|cloudfront|distribution).*(logging|logs)", "LOG-01"),
    (r"root.*(mfa|hardware)|(mfa|hardware).*root|root_account|root credentials|root user|root access key", "CLOUD-04"),
    (
        r"password.?policy|password (length|complexity|reuse|expir|history|age)|common passwords|lockout|"
        r"(uppercase|lowercase|symbol|number|numeric) (letter|character)",
        "AUTH-02",
    ),
    (r"\bmfa\b|multi.?factor|2fa|two.?factor|phishing.resistant|authenticator", "AUTH-01"),
    (r"secret(s)? (in|scanning)|hardcoded|contains? no secrets|secrets? manager|secret_rotat", "AUTH-03"),
    (r"\bsso\b|single sign|session (timeout|lifetime|duration)|sign.in frequency|idle session", "AUTH-04"),
    (
        r"(policy|role|user|group).*(allow|grant|ha(s|ve)).*privileges|privilege escalation|"
        r"does not allow .*:\*?'? privileges",
        "IAM-01",
    ),
    (
        r"branch protection|code owner|pull request|require.*review|dependabot|code scanning|signed commits|"
        r"secret scanning|vulnerability alerts",
        "APP-02",
    ),
    (r"\bwaf\b|web application firewall|input validation|sql injection", "APP-04"),
    (
        r"end of life|\beol\b|deprecated (runtime|version|engine)|supported (runtime|\w+ )?version|supported runtime|"
        r"latest .*version|minor version upgrade|auto(matic)?.?upgrade|\bpatch|outdated",
        "VULN-02",
    ),
    (r"inspector|vulnerability (scan|assessment)|image scan|scan on push|defender for (servers|containers)", "VULN-01"),
    (
        r"guardduty|threat detection|intrusion|security center|defender|security command center|detective|"
        r"safe (attachments|links)|anti.?(malware|phishing|spam)",
        "NET-03",
    ),
    (r"macie|data loss|\bdlp\b|sensitivity label|information protection", "DATA-03"),
    (r"metric filter|alarm|alert|event rule|activity log alert", "LOG-02"),
    (r"log.*retention|retention.*log|log file validation|log.*(immutable|integrity)", "LOG-03"),
    (
        r"cloudtrail|audit log|access log|flow log|logging|diagnostic setting|log_|_logs?\b|audit(ing)?|pgaudit",
        "LOG-01",
    ),
    (r"in transit|\btls\b|\bssl\b|https|encrypt.*transit|certificate|cipher", "NET-04"),
    (r"encrypt|\bkms\b|\bcmk\b|customer.managed key|at.rest|key rotation|key vault", "CLOUD-03"),
    (r"backup|snapshot|point.in.time|versioning|deletion protection|recovery|soft delete", "BCDR-01"),
    (
        r"multi.?az|availability zones|zone redundan|geo.?redundan|cross.region replication|failover|"
        r"high availability",
        "BCDR-03",
    ),
    (r"lifecycle|retention|purge", "DATA-04"),
    (r"security contact|alternate contact|contact information|incident", "IR-01"),
    (
        r"(unused|inactive|stale|dormant).*(credential|account|key|user)|credentials? unused|access key.*(rotat|90)|"
        r"guest users|external users",
        "IAM-02",
    ),
    (
        r"administrator|admin(istrative)? (access|privilege|role)|privileged|full ?access|\*:\*|owner role|"
        r"global admin",
        "IAM-04",
    ),
    (r"least privilege|wildcard|overly permissive|cross.account|role assignment|custom role|permission", "IAM-01"),
    (
        r"private (endpoint|link|subnet|network)|vpc endpoint|segment|isolation|peering|public and private subnets",
        "NET-02",
    ),
    (
        r"public|internet|0\.0\.0\.0|ingress|egress|security group|network security group|firewall|open port|"
        r"exposed|nacl|network acl",
        "NET-01",
    ),
    (
        r"config(uration)? recorder|aws config|security hub|benchmark|posture|organization policy|org policy|baseline",
        "CLOUD-01",
    ),
    (r"inventory|resource explorer|tagging|asset", "VULN-04"),
)
OUT = Path(__file__).resolve().parents[1] / "app" / "data"


def _plain(text: str) -> str:
    return re.sub(r"[`*_]+", "", text or "")


def main(prowler_dir: Path) -> None:
    version = next(prowler_dir.parent.glob("prowler-*.dist-info"), None)
    library = controls.controls()
    iso_to_controls: dict[str, set[str]] = {}
    for c in library:
        for ref in c["mappings"].get("iso_27001_2022", []):
            iso_to_controls.setdefault(ref, set()).add(c["id"])
    checks = []
    for provider in PROVIDERS:
        check_iso: dict[str, set[str]] = {}
        iso_file = prowler_dir / "compliance" / provider / f"iso27001_2022_{provider}.json"
        if iso_file.exists():
            for req in json.loads(iso_file.read_text())["Requirements"]:
                for chk in req["Checks"]:
                    check_iso.setdefault(chk, set()).add(req["Id"])
        for meta in sorted((prowler_dir / "providers" / provider).rglob("*.metadata.json")):
            m = json.loads(meta.read_text())
            if "DEPRECATED" in m.get("CheckTitle", "").upper():
                continue
            iso = check_iso.get(m["CheckID"], set())
            candidates = sorted({cid for ref in iso for cid in iso_to_controls.get(ref, ())}) or [
                c["id"] for c in library
            ]
            if not candidates:
                continue
            checks.append(
                {
                    "id": m["CheckID"],
                    "provider": provider,
                    "service": m.get("ServiceName", ""),
                    "title": _plain(m.get("CheckTitle", "")),
                    "severity": m.get("Severity", ""),
                    "text": " ".join(
                        [
                            _plain(m.get("CheckTitle", "")),
                            _plain(m.get("Description", ""))[:400],
                            *m.get("Categories", []),
                        ]
                    ),
                    "candidates": candidates,
                    "iso": sorted(iso),
                }
            )
    control_text = {c["id"]: f"{c['title']}. {c['question']}" for c in library}
    ids = list(control_text)
    cvec = dict(zip(ids, models.embed_passages([control_text[i] for i in ids]), strict=True))
    qvec = models.embed_passages([c["text"] for c in checks])
    mapping, review = {}, []
    for c, v in zip(checks, qvec, strict=True):
        sims = {cid: float(np.dot(v, cvec[cid])) for cid in c["candidates"]}
        best = max(sims, key=sims.get)
        key = f"{c['id'].replace('_', ' ')} {c['title']}".lower()
        rule = next((cid for pattern, cid in RULES if re.search(pattern, key)), None)
        if c["id"] in OVERRIDES:
            control_id, via = OVERRIDES[c["id"]], "override"
        elif rule:
            control_id, via = rule, "rule"
        else:
            control_id, via = (best, "similarity") if sims[best] >= MIN_SIMILARITY else (None, "")
        review.append(
            [c["id"], c["provider"], c["title"], via, control_id or "", f"{sims[best]:.3f}", best, ";".join(c["iso"])]
        )
        if control_id:
            mapping[c["id"]] = {
                "provider": c["provider"],
                "service": c["service"],
                "title": c["title"],
                "severity": c["severity"],
                "control_id": control_id,
                "via": via,
            }
    out = {
        "prowler_version": version.name.removeprefix("prowler-").removesuffix(".dist-info") if version else None,
        "note": (
            "Generated by scripts/build_prowler_mapping.py; review prowler_mapping_review.csv before relying on it."
        ),
        "min_similarity": MIN_SIMILARITY,
        "checks": mapping,
    }
    (OUT / "prowler_mapping.json").write_text(json.dumps(out, indent=0, sort_keys=True) + "\n")
    with (OUT / "prowler_mapping_review.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["check_id", "provider", "title", "via", "mapped_to", "similarity", "most_similar", "iso27001_2022"])
        w.writerows(sorted(review))
    per_control: dict[str, int] = {}
    for v in mapping.values():
        per_control[v["control_id"]] = per_control.get(v["control_id"], 0) + 1
    print(f"{len(checks)} checks considered, {len(mapping)} mapped, {len(per_control)} controls with checks")
    print(sorted(per_control.items(), key=lambda kv: -kv[1]))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
