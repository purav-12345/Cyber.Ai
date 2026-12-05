"""Real public policy documents: fetch, extract text, silver-label and seed gaps.

    python -m cyberai_eval.real fetch      # download every manifest URL (raw files are git-ignored)
    python -m cyberai_eval.real build      # extract text, silver labels, seeded-gap variants

Silver labels are produced automatically from a domain lexicon and are marked as
such: they must be reviewed by a person before being quoted as ground truth (see
``cyberai_eval.review``). Seeded-gap variants are exact relative to the original:
for a domain the original covers, every paragraph about that domain is removed,
so the variant's label for that domain is "gap" by construction.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import time
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

from cyberai_eval.controls import DOMAINS
from cyberai_eval.paths import REAL_DIR

USER_AGENT = "Mozilla/5.0 (compatible; CyberAI-eval-dataset-builder/1.0; research use)"
RAW_DIR = REAL_DIR / "raw"
TEXT_DIR = REAL_DIR / "text"

# Distinctive terms per domain (lower-case, matched on word boundaries).
LEXICON: dict[str, tuple[str, ...]] = {
    "authentication": (
        "password",
        "passphrase",
        "multi-factor",
        "multifactor",
        "two-factor",
        "2fa",
        "mfa",
        "authenticat",
        "credential",
        "single sign-on",
        "sso",
        "login",
        "log-in",
    ),
    "network_security": (
        "firewall",
        "network segment",
        "segmentation",
        "intrusion",
        "ids",
        "ips",
        "vpn",
        "router",
        "switch",
        "wireless",
        "wi-fi",
        "perimeter",
        "dmz",
        "network traffic",
        "tls",
        "encrypted in transit",
    ),
    "compliance": (
        "compliance",
        "regulation",
        "regulatory",
        "gdpr",
        "hipaa",
        "pci",
        "ferpa",
        "audit",
        "iso 27001",
        "nist",
        "framework",
        "awareness training",
        "security training",
        "fisma",
        "sox",
    ),
    "application_security": (
        "secure coding",
        "software development",
        "sdlc",
        "code review",
        "source code",
        "application security",
        "penetration test",
        "web application",
        "owasp",
        "input validation",
        "static analysis",
    ),
    "cloud_security": (
        "cloud",
        "saas",
        "iaas",
        "paas",
        "cloud service provider",
        "fedramp",
        "shared responsibility",
        "hosted",
        "third-party hosting",
    ),
    "identity_and_access_management": (
        "access control",
        "least privilege",
        "role-based",
        "privileged",
        "access review",
        "account management",
        "provisioning",
        "deprovision",
        "need to know",
        "separation of duties",
        "user account",
        "termination",
    ),
    "data_security": (
        "data classification",
        "classification",
        "confidential",
        "encryption",
        "encrypt",
        "data loss",
        "dlp",
        "sensitive data",
        "personal data",
        "pii",
        "retention",
        "disposal",
        "sanitiz",
        "media",
    ),
    "incident_response": (
        "incident",
        "breach",
        "containment",
        "eradication",
        "forensic",
        "csirt",
        "sirt",
        "notification",
        "escalat",
        "lessons learned",
    ),
    "security_monitoring_and_logging": (
        "log",
        "logging",
        "audit trail",
        "siem",
        "monitoring",
        "monitor",
        "alert",
        "event",
        "anti-malware",
        "antivirus",
        "endpoint detection",
        "edr",
    ),
    "disaster_recovery_and_business_continuity": (
        "backup",
        "disaster recovery",
        "business continuity",
        "contingency",
        "recovery time",
        "rto",
        "rpo",
        "restore",
        "continuity of operations",
        "coop",
        "alternate site",
    ),
    "physical_security": (
        "physical access",
        "physical security",
        "facility",
        "facilities",
        "badge",
        "visitor",
        "cctv",
        "surveillance",
        "data center",
        "server room",
        "environmental",
        "fire suppression",
    ),
    "vulnerability_management": (
        "vulnerabilit",
        "patch",
        "scan",
        "remediat",
        "configuration management",
        "baseline configuration",
        "inventory",
        "asset",
        "cve",
        "end of life",
        "unsupported",
    ),
}
_PATTERNS = {
    d: re.compile(r"\b(" + "|".join(re.escape(t) for t in terms) + r")", re.IGNORECASE) for d, terms in LEXICON.items()
}
MIN_PARAGRAPH_HITS = 2
MIN_DOC_HITS = 5


# ---------------------------------------------------------------------------- fetch


def load_manifest() -> list[dict]:
    return json.loads((REAL_DIR / "manifest.json").read_text())["documents"]


def fetch_all(delay: float = 1.0) -> list[dict]:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    results = []
    for entry in load_manifest():
        record = {"id": entry["id"], "url": entry["url"]}
        try:
            req = urllib.request.Request(entry["url"], headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=60) as resp:
                body = resp.read()
                ctype = resp.headers.get("Content-Type", "")
            ext = ".pdf" if body.startswith(b"%PDF-") else ".html" if "html" in ctype else ".bin"
            (RAW_DIR / f"{entry['id']}{ext}").write_bytes(body)
            record.update(status="ok", bytes=len(body), sha256=hashlib.sha256(body).hexdigest(), format=ext[1:])
        except Exception as exc:  # network errors are recorded, not fatal
            record.update(status="error", error=f"{type(exc).__name__}: {exc}"[:200])
        results.append(record)
        print(f"{record['status']:5} {entry['id']}")
        time.sleep(delay)
    (REAL_DIR / "fetch_report.json").write_text(json.dumps(results, indent=2) + "\n")
    return results


# ---------------------------------------------------------------------------- extract


class _HTMLText(HTMLParser):
    SKIP = {"script", "style", "nav", "header", "footer", "noscript", "svg", "form", "aside"}
    BLOCK = {"p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "br", "section", "article", "td"}

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.skip_depth = 0
        self.in_main = 0
        self.main_parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip_depth += 1
        if tag in ("main", "article"):
            self.in_main += 1
        if tag in self.BLOCK:
            self._emit("\n\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip_depth:
            self.skip_depth -= 1
        if tag in ("main", "article") and self.in_main:
            self.in_main -= 1
        if tag in self.BLOCK:
            self._emit("\n\n")

    def handle_data(self, data):
        if not self.skip_depth:
            self._emit(data)

    def _emit(self, text: str) -> None:
        self.parts.append(text)
        if self.in_main:
            self.main_parts.append(text)

    def text(self) -> str:
        chosen = self.main_parts if len("".join(self.main_parts)) > 500 else self.parts
        return "".join(chosen)


def _normalise(text: str) -> str:
    text = text.replace("\r", "")
    text = re.sub(r"[ \t ]+", " ", text)
    text = re.sub(r"\n\s*\n\s*(\n\s*)+", "\n\n", text)
    return text.strip()


def extract_text(path: Path) -> str:
    data = path.read_bytes()
    if path.suffix == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        pages = [(page.extract_text() or "") for page in reader.pages]
        # PDF text has single newlines inside paragraphs; keep blank lines between blocks.
        return _normalise("\n\n".join(pages))
    parser = _HTMLText()
    parser.feed(data.decode("utf-8", errors="replace"))
    return _normalise(parser.text())


# ---------------------------------------------------------------------------- silver labels


def paragraphs(text: str, target: int = 700) -> list[str]:
    """Split into blank-line paragraphs, merging tiny ones and splitting huge ones."""
    blocks = [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]
    out: list[str] = []
    buffer = ""
    for block in blocks:
        while len(block) > 2 * target:  # long PDF pages without blank lines
            cut = block.rfind(". ", 0, target) + 1 or target
            out.append(block[:cut].strip())
            block = block[cut:].strip()
        buffer = f"{buffer}\n{block}".strip() if buffer else block
        if len(buffer) >= target // 3:
            out.append(buffer)
            buffer = ""
    if buffer:
        out.append(buffer)
    return out


def domain_hits(text: str) -> dict[str, int]:
    return {d: len(p.findall(text)) for d, p in _PATTERNS.items()}


def dominant_domain(paragraph: str) -> str | None:
    hits = domain_hits(paragraph)
    best = max(hits, key=hits.get)
    return best if hits[best] >= MIN_PARAGRAPH_HITS else None


def silver_label(text: str) -> dict:
    paras = paragraphs(text)
    dominant = [dominant_domain(p) for p in paras]
    totals = domain_hits(text)
    domains = {}
    for d in DOMAINS:
        n_dom = sum(1 for x in dominant if x == d)
        domains[d] = {
            "hits": totals[d],
            "dominant_paragraphs": n_dom,
            "present": totals[d] >= MIN_DOC_HITS and n_dom >= 1,
        }
    return {"n_paragraphs": len(paras), "domains": domains}


def seeded_variant(text: str, domain: str) -> tuple[str, int]:
    """Remove every paragraph dominated by ``domain``; return (text, n_removed)."""
    paras = paragraphs(text)
    kept = [p for p in paras if dominant_domain(p) != domain]
    return "\n\n".join(kept), len(paras) - len(kept)


def build() -> dict:
    TEXT_DIR.mkdir(parents=True, exist_ok=True)
    manifest = {e["id"]: e for e in load_manifest()}
    docs = []
    for raw in sorted(RAW_DIR.glob("*")):
        doc_id = raw.stem
        if doc_id not in manifest:
            continue
        try:
            text = extract_text(raw)
        except Exception as exc:
            print(f"skip {doc_id}: {type(exc).__name__}")
            continue
        if len(text) < 1500:  # scanned PDFs or error pages
            print(f"skip {doc_id}: only {len(text)} characters extracted")
            continue
        (TEXT_DIR / f"{doc_id}.txt").write_text(text, encoding="utf-8")
        labels = silver_label(text)
        docs.append(
            {
                "doc_id": doc_id,
                "type": manifest[doc_id]["type"],
                "publisher": manifest[doc_id]["publisher"],
                "chars": len(text),
                "label_source": "silver (automatic lexicon; needs human review)",
                **labels,
            }
        )
    with (REAL_DIR / "silver_labels.jsonl").open("w", encoding="utf-8") as f:
        for d in docs:
            f.write(json.dumps(d, sort_keys=True) + "\n")
    summary = {
        "documents": len(docs),
        "by_type": {t: sum(d["type"] == t for d in docs) for t in sorted({d["type"] for d in docs})},
        "characters": sum(d["chars"] for d in docs),
        "present_domain_pairs": sum(v["present"] for d in docs for v in d["domains"].values()),
    }
    (REAL_DIR / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    return summary


def load_real() -> list[dict]:
    path = REAL_DIR / "silver_labels.jsonl"
    if not path.exists():
        return []
    docs = []
    for line in path.read_text().splitlines():
        item = json.loads(line)
        text_path = TEXT_DIR / f"{item['doc_id']}.txt"
        if text_path.exists():
            item["text"] = text_path.read_text(encoding="utf-8")
            docs.append(item)
    return docs


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["fetch", "build"])
    args = parser.parse_args()
    if args.command == "fetch":
        results = fetch_all()
        print(f"{sum(r['status'] == 'ok' for r in results)}/{len(results)} fetched")
    else:
        build()


if __name__ == "__main__":
    main()
