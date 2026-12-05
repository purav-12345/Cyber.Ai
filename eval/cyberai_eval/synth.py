"""Deterministic generator of labelled synthetic security policy documents.

Every document is assembled from the control bank, so its labels are known by
construction:

* the state of each control: ``full``, ``partial``, ``absent`` (mentioned but
  explicitly not in place) or ``omitted`` (not mentioned at all)
* per-domain coverage and a binary gap label
* the exact character span of every policy statement (for retrieval/citation evaluation)
"""

from __future__ import annotations

import json
import random
from dataclasses import asdict, dataclass, field
from pathlib import Path

from cyberai_eval.controls import CONTROLS, DOMAIN_TITLES, DOMAINS, controls_for

STATE_SCORE = {"full": 1.0, "partial": 0.5, "absent": 0.0, "omitted": 0.0}
GAP_THRESHOLD = 0.5  # a domain is a gap when its mean control score is below this

INDUSTRIES = (
    "healthcare",
    "financial services",
    "retail",
    "manufacturing",
    "higher education",
    "software",
    "logistics",
    "public sector",
    "legal services",
    "energy",
)
SIZES = ("small", "medium", "large")
ORG_PREFIX = (
    "Northwind",
    "Bluefield",
    "Crestview",
    "Harborline",
    "Ironbridge",
    "Lakeshore",
    "Meridian",
    "Oakridge",
    "Pinecrest",
    "Redwood",
    "Silverline",
    "Stonegate",
    "Summit",
    "Westbrook",
    "Brightwater",
    "Cedarpoint",
    "Evergreen",
    "Granite",
    "Highland",
    "Kingsway",
)
ORG_SUFFIX = {
    "healthcare": ("Health", "Medical Group", "Clinics"),
    "financial services": ("Capital", "Financial", "Credit Union"),
    "retail": ("Retail", "Stores", "Outfitters"),
    "manufacturing": ("Industries", "Manufacturing", "Components"),
    "higher education": ("College", "University", "Institute"),
    "software": ("Software", "Labs", "Technologies"),
    "logistics": ("Logistics", "Freight", "Distribution"),
    "public sector": ("County Council", "Municipal Authority", "Public Services"),
    "legal services": ("Legal", "Law Partners", "Advocates"),
    "energy": ("Energy", "Power", "Utilities"),
}

# Probability of each control state, by organisational maturity tier.
TIERS = {
    "low": {"full": 0.15, "partial": 0.30, "absent": 0.20, "omitted": 0.35},
    "medium": {"full": 0.45, "partial": 0.30, "absent": 0.10, "omitted": 0.15},
    "high": {"full": 0.80, "partial": 0.12, "absent": 0.03, "omitted": 0.05},
}

_FILLER = {
    "intro": (
        "This section sets out the requirements that apply to {org} systems and information.",
        "The controls below apply to all employees, contractors and third parties who use {org} systems.",
        "The following requirements support the confidentiality, integrity and availability of {org} information.",
        "System owners are responsible for ensuring that the requirements in this section are met.",
    ),
    "exceptions": (
        "Exceptions to this section must be approved by the Information Security Officer and recorded.",
        "Any deviation from these requirements requires a documented risk acceptance.",
    ),
}
_MODAL_SWAPS = (("must", "shall"), ("must", "is required to"), ("are required", "must be"))


@dataclass
class Passage:
    id: str
    control_id: str | None
    domain: str | None
    state: str | None
    start: int
    end: int
    text: str


@dataclass
class SyntheticDoc:
    doc_id: str
    org: str
    industry: str
    size: str
    tier: str
    text: str
    control_states: dict[str, str]
    domains: dict[str, dict]
    passages: list[Passage] = field(default_factory=list)

    def labels(self) -> dict:
        data = asdict(self)
        data.pop("text")
        for passage in data["passages"]:  # recoverable from the document via offsets
            passage.pop("text")
        return data


class _Builder:
    """Accumulates markdown text while recording passage offsets."""

    def __init__(self) -> None:
        self.parts: list[str] = []
        self.length = 0
        self.passages: list[Passage] = []

    def add(self, text: str) -> None:
        self.parts.append(text)
        self.length += len(text)

    def passage(self, pid: str, text: str, control_id=None, domain=None, state=None) -> None:
        start = self.length
        self.add(text)
        self.passages.append(Passage(pid, control_id, domain, state, start, self.length, text))

    @property
    def text(self) -> str:
        return "".join(self.parts)


def _vary(sentence: str, rng: random.Random) -> str:
    if rng.random() < 0.3:
        old, new = rng.choice(_MODAL_SWAPS)
        if f" {old} " in sentence:
            sentence = sentence.replace(f" {old} ", f" {new} ", 1)
    return sentence


def _pick_state(rng: random.Random, tier: str) -> str:
    probs = TIERS[tier]
    return rng.choices(list(probs), weights=list(probs.values()))[0]


def generate_doc(index: int, seed: int = 2025) -> SyntheticDoc:
    rng = random.Random(seed * 100_003 + index)
    industry = rng.choice(INDUSTRIES)
    org = f"{rng.choice(ORG_PREFIX)} {rng.choice(ORG_SUFFIX[industry])}"
    tier = rng.choice(list(TIERS))
    size = rng.choice(SIZES)
    doc_id = f"syn-{index:04d}"

    # Control states; additionally drop 0-3 whole domains to create clear domain gaps.
    states = {c.id: _pick_state(rng, tier) for c in CONTROLS}
    missing_domains = rng.sample(DOMAINS, k=rng.choice([0, 1, 1, 2, 3]))
    for domain in missing_domains:
        for c in controls_for(domain):
            states[c.id] = "omitted"

    b = _Builder()
    numbered = rng.random() < 0.6
    bullets = rng.random() < 0.4
    title = rng.choice(("Information Security Policy", "Cybersecurity Policy", "IT Security Standard"))
    b.add(f"# {org} {title}\n\n")
    b.add(
        f"Version {rng.randint(1, 5)}.{rng.randint(0, 9)} | Owner: {rng.choice(('CISO', 'Head of IT', 'Information Security Officer', 'IT Director'))} | Classification: Internal\n\n"
    )
    b.add("## Purpose\n\n")
    b.add(
        f"This policy defines how {org} protects its information assets, systems and people from security threats. "
        f"It applies to all {industry} operations of {org}.\n\n"
    )
    b.add("## Scope\n\n")
    b.add(
        "This policy applies to all employees, contractors, consultants and third parties with access to "
        f"{org} information or systems, regardless of location.\n\n"
    )

    domain_order = list(DOMAINS)
    if rng.random() < 0.5:
        rng.shuffle(domain_order)

    section = 2
    domains: dict[str, dict] = {}
    for domain in domain_order:
        ctrls = controls_for(domain)
        domain_states = {c.id: states[c.id] for c in ctrls}
        coverage = sum(STATE_SCORE[s] for s in domain_states.values()) / len(ctrls)
        domains[domain] = {
            "coverage": round(coverage, 3),
            "is_gap": coverage < GAP_THRESHOLD,
            "section_present": any(s != "omitted" for s in domain_states.values()),
            "controls": domain_states,
        }
        if not domains[domain]["section_present"]:
            continue

        section += 1
        heading = rng.choice(DOMAIN_TITLES[domain])
        b.add(f"## {section}. {heading}\n\n" if numbered else f"## {heading}\n\n")
        b.passage(f"{doc_id}:{domain}:intro", rng.choice(_FILLER["intro"]).format(org=org), domain=domain)
        b.add("\n\n")

        present = [c for c in ctrls if domain_states[c.id] != "omitted"]
        rng.shuffle(present)
        for c in present:
            state = domain_states[c.id]
            sentence = _vary(rng.choice(getattr(c, state)), rng)
            if bullets:
                b.add("- ")
                b.passage(f"{doc_id}:{c.id}", sentence, c.id, domain, state)
                b.add("\n")
            else:
                b.passage(f"{doc_id}:{c.id}", sentence, c.id, domain, state)
                b.add("\n\n")
        if bullets:
            b.add("\n")
        if rng.random() < 0.3:
            b.add(rng.choice(_FILLER["exceptions"]) + "\n\n")

    b.add("## Enforcement\n\n")
    b.add(
        "Violations of this policy may result in disciplinary action. "
        "This policy is reviewed annually by the policy owner.\n"
    )

    return SyntheticDoc(
        doc_id=doc_id,
        org=org,
        industry=industry,
        size=size,
        tier=tier,
        text=b.text,
        control_states=states,
        domains=domains,
        passages=b.passages,
    )


def generate_corpus(n: int, out_dir: Path, seed: int = 2025) -> list[SyntheticDoc]:
    docs_dir = out_dir / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)
    docs = [generate_doc(i, seed) for i in range(n)]
    with (out_dir / "labels.jsonl").open("w", encoding="utf-8") as f:
        for doc in docs:
            (docs_dir / f"{doc.doc_id}.md").write_text(doc.text, encoding="utf-8")
            f.write(json.dumps(doc.labels(), sort_keys=True) + "\n")
    return docs


def load_corpus(data_dir: Path) -> list[dict]:
    """Load labels and attach document text."""
    docs = []
    with (data_dir / "labels.jsonl").open(encoding="utf-8") as f:
        for line in f:
            item = json.loads(line)
            item["text"] = (data_dir / "docs" / f"{item['doc_id']}.md").read_text(encoding="utf-8")
            for passage in item["passages"]:
                passage["text"] = item["text"][passage["start"] : passage["end"]]
            docs.append(item)
    return docs
