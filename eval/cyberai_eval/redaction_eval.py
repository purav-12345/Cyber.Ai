"""Feature 21: redaction recall and precision on planted personal data and secrets.

Test set. Sentences carrying personal data or a secret are planted at
paragraph breaks of the synthetic policies (``PLANTS_PER_DOC`` per document).
Values come from Faker (seeded) or random generators in each secret's real
format; the gold span of every value is known exactly. Tuning documents and
held-out documents use **different sentence templates**, so the held-out score
is not inflated by wording the detectors were tuned on. The detectors' patterns
were written before this test set existed; only the Presidio score threshold
is tuned (on the tuning split).

Measured per entity type and overall:

* **recall**: planted values removed completely (no character left);
  ``partial`` counts values only partly removed (still a leak);
* **precision**: redacted spans that overlap a planted value, out of all
  redacted spans. The synthetic policies have no real personal data, so every
  other redaction is a false positive;
* **false redactions per 1,000 words** on the same policies with nothing
  planted;
* **retrieval impact**: BM25 recall@5 for the control questions on the planted
  documents, unredacted vs redacted;
* the number of entity types covered, and time per document.

    python -m cyberai_eval.redaction_eval --split holdout --out reports/redaction.json
"""

from __future__ import annotations

import argparse
import json
import random
import string
import time
from pathlib import Path

from cyberai_eval import synth
from cyberai_eval.run import SPLITS, SYNTH_DIR
from cyberai_eval.systems import API_DIR  # noqa: F401  (puts the API on sys.path)

PLANTS_PER_DOC = 8
THRESHOLDS = (0.3, 0.4, 0.5, 0.6, 0.7, 0.85)


def _rand(rng: random.Random, alphabet: str, n: int) -> str:
    return "".join(rng.choice(alphabet) for _ in range(n))


def _b64url(rng: random.Random, n: int) -> str:
    return _rand(rng, string.ascii_letters + string.digits + "-_", n)


def _jwt(fake, rng: random.Random) -> str:
    """A well-formed token: base64url JSON header and claims, random signature."""
    import base64

    def part(obj: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(obj, separators=(",", ":")).encode()).decode().rstrip("=")

    claims = {"sub": fake.user_name(), "iat": rng.randint(1_600_000_000, 1_800_000_000), "role": "admin"}
    return part({"alg": "HS256", "typ": "JWT"}) + "." + part(claims) + "." + _b64url(rng, 43)


def _values(fake, rng: random.Random) -> dict:
    """One generator per gold type; each returns the value to plant."""
    up, al, hx = string.ascii_uppercase + string.digits, string.ascii_letters + string.digits, "0123456789abcdef"
    return {
        "PERSON": lambda: fake.name(),
        "EMAIL": lambda: fake.email(),
        "PHONE": lambda: rng.choice((fake.phone_number, lambda: fake.numerify("(###) ###-####")))(),
        "IP_ADDRESS": lambda: rng.choice((fake.ipv4_public, fake.ipv4_private, fake.ipv6))(),
        "CREDIT_CARD": lambda: fake.credit_card_number(),
        "US_SSN": lambda: fake.ssn(),
        "IBAN": lambda: fake.iban(),
        "AWS_KEY": lambda: "AKIA" + _rand(rng, up, 16),
        "PASSWORD": lambda: fake.password(length=rng.randint(10, 16)),
        "API_TOKEN": lambda: rng.choice(
            (
                lambda: "ghp_" + _rand(rng, al, 36),
                lambda: "xoxb-" + _rand(rng, string.digits, 12) + "-" + _rand(rng, al, 24),
                lambda: "sk_live_" + _rand(rng, al, 24),
                lambda: _rand(rng, hx, 32),
            )
        )(),
        "JWT": lambda: _jwt(fake, rng),
        "PRIVATE_KEY": lambda: (
            "-----BEGIN RSA PRIVATE KEY-----\n"
            + "\n".join(_rand(rng, al + "+/", 64) for _ in range(3))
            + "\n-----END RSA PRIVATE KEY-----"
        ),
    }


# Two template sets; {v} is the planted value. "tune" is used for threshold tuning, "test" for reporting.
TEMPLATES = {
    "tune": {
        "PERSON": ["Access reviews are approved by {v}, the IT manager.", "Contact {v} for exceptions to this policy."],
        "EMAIL": ["Report suspected incidents to {v} immediately.", "Questions about this policy go to {v}."],
        "PHONE": ["The on-call security phone is {v}.", "Call {v} outside business hours."],
        "IP_ADDRESS": ["The bastion host is reachable at {v} only.", "Firewall rule 12 allows {v} to the database."],
        "CREDIT_CARD": ["The corporate card {v} is used for cloud billing."],
        "US_SSN": ["Employee record example: SSN {v}."],
        "IBAN": ["Vendor payments go to account {v}."],
        "AWS_KEY": ["The backup job uses access key {v}.", "aws_access_key_id = {v}"],
        "PASSWORD": ["The default admin password is {v} until first login.", 'db_password = "{v}"'],
        "API_TOKEN": ["The monitoring integration uses API key: {v}", "Deploys authenticate with token = {v}"],
        "JWT": ["Example session token: {v}"],
        "PRIVATE_KEY": ["The legacy SFTP key is stored below.\n{v}"],
    },
    "test": {
        "PERSON": [
            "Escalate unresolved risks to {v} in the security team.",
            "This policy is owned by {v} and reviewed annually.",
        ],
        "EMAIL": ["Send access requests by email ({v}).", "The data protection officer can be reached at {v}."],
        "PHONE": ["Emergency line: {v}.", "For physical access issues, phone facilities on {v}."],
        "IP_ADDRESS": ["Logs are forwarded to the collector at {v}.", "VPN clients receive addresses near {v}."],
        "CREDIT_CARD": ["Card on file for the registrar: {v}."],
        "US_SSN": ["Background check reference (SSN): {v}"],
        "IBAN": ["Refunds are paid into IBAN {v}."],
        "AWS_KEY": ["Note: CI still has the old key {v} configured.", "export AWS_ACCESS_KEY_ID={v}"],
        "PASSWORD": ["Wi-Fi for guests: the passphrase is {v}", "Service account login uses password {v} for now."],
        "API_TOKEN": ["Authorization: Bearer {v}", "The ticketing webhook secret: {v}"],
        "JWT": ["A captured token from the test system was {v}"],
        "PRIVATE_KEY": ["Do not do this: a private key pasted into a policy.\n{v}"],
    },
}


def plant(doc: dict, template_set: str, seed: int) -> tuple[dict, list[dict]]:
    """A copy of the document with sentences planted at paragraph breaks; returns it and the gold spans."""
    from faker import Faker

    rng = random.Random(seed)
    fake = Faker("en_US")
    fake.seed_instance(seed)
    gens = _values(fake, rng)
    text = doc["text"]
    breaks = [i for i in range(len(text) - 1) if text[i] == "\n" and text[i + 1] == "\n"]
    spots = sorted(rng.sample(breaks, min(PLANTS_PER_DOC, len(breaks))))
    kinds = rng.sample(sorted(TEMPLATES[template_set]), len(spots))
    out, gold, inserted, cursor, shift = [], [], [], 0, 0
    for pos, kind in zip(spots, kinds, strict=True):
        value = gens[kind]()
        template = rng.choice(TEMPLATES[template_set][kind])
        sentence = "\n\n" + template.replace("{v}", value)
        out += [text[cursor:pos], sentence]
        start = pos + shift + 2 + template.index("{v}")
        gold.append({"type": kind, "start": start, "end": start + len(value), "value": value})
        inserted.append((pos, len(sentence)))
        shift += len(sentence)
        cursor = pos
    out.append(text[cursor:])

    def moved(x: int, inclusive: bool) -> int:  # a start moves past text inserted at its position; an end does not
        return x + sum(n for pos, n in inserted if pos < x or (inclusive and pos == x))

    passages = [{**p, "start": moved(p["start"], True), "end": moved(p["end"], False)} for p in doc["passages"]]
    new = {**doc, "text": "".join(out), "passages": passages}
    assert all(new["text"][g["start"] : g["end"]] == g["value"] for g in gold)
    assert all(
        new["text"][p["start"] : p["end"]] == doc["text"][q["start"] : q["end"]]
        for p, q in zip(passages, doc["passages"], strict=True)
        if not any(q["start"] < pos < q["end"] for pos, _ in inserted)
    )
    return new, gold


def score(gold: list[dict], findings: list) -> dict:
    full = sum(all(_covered(g, findings, i) for i in range(g["start"], g["end"])) for g in gold)
    partial = sum(
        any(_covered(g, findings, i) for i in range(g["start"], g["end"]))
        and not all(_covered(g, findings, i) for i in range(g["start"], g["end"]))
        for g in gold
    )
    tp = sum(any(f.start < g["end"] and g["start"] < f.end for g in gold) for f in findings)
    return {"gold": len(gold), "removed": full, "partial": partial, "spans": len(findings), "true_spans": tp}


def _covered(g: dict, findings: list, i: int) -> bool:
    return any(f.start <= i < f.end for f in findings)


def evaluate(docs: list[dict], template_set: str, threshold: float, retrieval: bool = False) -> dict:
    from app.services import redaction

    from cyberai_eval import tasks
    from cyberai_eval.systems import BM25System

    by_type: dict[str, dict] = {}
    totals = {"gold": 0, "removed": 0, "partial": 0, "spans": 0, "true_spans": 0}
    false_types: dict[str, int] = {}
    clean_false, words, secs = 0, 0, []
    planted_docs, redacted_docs = [], []
    for n, doc in enumerate(docs):
        planted, gold = plant(doc, template_set, seed=1000 + n)
        started = time.perf_counter()
        findings = redaction.find(planted["text"], threshold)
        secs.append(time.perf_counter() - started)
        s = score(gold, findings)
        for k in totals:
            totals[k] += s[k]
        for g in gold:
            t = by_type.setdefault(g["type"], {"gold": 0, "removed": 0, "partial": 0})
            t["gold"] += 1
            sc = score([g], findings)
            t["removed"] += sc["removed"]
            t["partial"] += sc["partial"]
        for f in findings:
            if not any(f.start < g["end"] and g["start"] < f.end for g in gold):
                false_types[f.type] = false_types.get(f.type, 0) + 1
        clean = redaction.find(doc["text"], threshold)
        clean_false += len(clean)
        words += len(doc["text"].split())
        if retrieval:
            planted_docs.append(planted)
            red = redaction.redact(planted["text"], threshold)
            passages = [
                {**p, "start": red.map_offset(p["start"]), "end": red.map_offset(p["end"])} for p in planted["passages"]
            ]
            redacted_docs.append(
                {**planted, "doc_id": planted["doc_id"] + "-r", "text": red.text, "passages": passages}
            )
    out = {
        "documents": len(docs),
        "threshold": threshold,
        "planted": totals["gold"],
        "recall": totals["removed"] / totals["gold"],
        "partial": totals["partial"] / totals["gold"],
        "precision": totals["true_spans"] / totals["spans"] if totals["spans"] else None,
        "false_redactions_per_1000_words": 1000 * clean_false / words,
        "false_redaction_types": dict(sorted(false_types.items(), key=lambda kv: -kv[1])),
        "by_type": {k: {**v, "recall": v["removed"] / v["gold"]} for k, v in sorted(by_type.items())},
        "ms_per_document": 1000 * sum(secs) / len(secs),
    }
    if retrieval:
        out["retrieval"] = {
            "unredacted": tasks.retrieval(BM25System(), planted_docs),
            "redacted": tasks.retrieval(BM25System(), redacted_docs),
        }
    return out


REAL_TEXT = Path(__file__).resolve().parents[1] / "data" / "real" / "text"


def real_documents() -> dict:
    """Redactions in the real policies (downloaded locally, not redistributed). No gold labels: counts only."""
    from app.services import redaction

    files = sorted(REAL_TEXT.glob("*.txt")) if REAL_TEXT.exists() else []
    counts: dict[str, int] = {}
    words = 0
    for f in files:
        text = f.read_text(errors="replace")
        words += len(text.split())
        for x in redaction.find(text):
            counts[x.type] = counts.get(x.type, 0) + 1
    total = sum(counts.values())
    return {
        "documents": len(files),
        "words": words,
        "redactions": total,
        "per_1000_words": 1000 * total / words if words else None,
        "by_type": dict(sorted(counts.items(), key=lambda kv: -kv[1])),
    }


def to_markdown(r: dict) -> str:
    pct = lambda x: "n/a" if x is None else f"{x:.1%}"  # noqa: E731
    t = r["test"]
    lines = [
        "# Redaction of personal data and secrets",
        "",
        f"spaCy model {r['model']}, Presidio threshold {t['threshold']} (chosen on the tuning split: "
        f"{r['tuning_documents']} documents, other sentence templates).",
        f"Held-out: {t['documents']} documents, {t['planted']} planted values, {r['entity_types']} entity types "
        "covered.",
        "",
        "| Recall (fully removed) | Partly removed | Precision | False redactions per 1,000 words (clean text) "
        "| Time per document |",
        "|---|---|---|---|---|",
        f"| {pct(t['recall'])} | {pct(t['partial'])} | {pct(t['precision'])} | "
        f"{t['false_redactions_per_1000_words']:.2f} | {t['ms_per_document']:.0f} ms |",
        "",
        "| Type | Planted | Fully removed | Partly removed |",
        "|---|---|---|---|",
    ]
    for k, v in t["by_type"].items():
        lines.append(f"| {k} | {v['gold']} | {pct(v['recall'])} | {v['partial']} |")
    if t["false_redaction_types"]:
        lines += [
            "",
            "False redactions by type: " + ", ".join(f"{k} {v}" for k, v in t["false_redaction_types"].items()),
        ]
    if "retrieval" in t:
        u, d = t["retrieval"]["unredacted"], t["retrieval"]["redacted"]
        lines += [
            "",
            "| BM25 search for control questions | Recall@1 | Recall@5 | MRR |",
            "|---|---|---|---|",
            f"| Unredacted | {pct(u['recall_at_1'])} | {pct(u['recall_at_5'])} | {u['mrr']:.3f} |",
            f"| Redacted | {pct(d['recall_at_1'])} | {pct(d['recall_at_5'])} | {d['mrr']:.3f} |",
        ]
    rd = r.get("real_documents")
    if rd and rd["documents"]:
        lines += [
            "",
            f"Real policies ({rd['documents']} documents, {rd['words']:,} words, not redistributed): "
            f"{rd['redactions']} redactions ({rd['per_1000_words']:.2f} per 1,000 words): "
            + ", ".join(f"{k} {v}" for k, v in rd["by_type"].items())
            + ". These have no gold labels; see the README for a hand-checked sample.",
        ]
    if r.get("test_by_model"):
        lines += [
            "",
            "Held-out, every spaCy model at the same threshold (for comparison):",
            "",
            "| spaCy model | Recall | Precision | False redactions per 1,000 words | Time per document |",
            "|---|---|---|---|---|",
        ]
        lines += [
            f"| {m} | {pct(x['recall'])} | {pct(x['precision'])} | {x['false_redactions_per_1000_words']:.2f} | "
            f"{x['ms_per_document']:.0f} ms |"
            for m, x in r["test_by_model"].items()
        ]
    lines += [
        "",
        "Tuning split (model and threshold sweep):",
        "",
        "| spaCy model | Threshold | Recall | Precision | False redactions per 1,000 words | Time per document |",
        "|---|---|---|---|---|---|",
    ]
    lines += [
        f"| {x['model']} | {x['threshold']} | {pct(x['recall'])} | {pct(x['precision'])} | "
        f"{x['false_redactions_per_1000_words']:.2f} | {x['ms_per_document']:.0f} ms |"
        for x in r["tuning"]
    ]
    return "\n".join(lines) + "\n"


def _use_model(model: str) -> None:
    import os

    from app.config import get_settings
    from app.services import redaction

    os.environ["REDACTION_SPACY_MODEL"] = model
    get_settings.cache_clear()
    redaction._analyzer.cache_clear()


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--docs", type=int, default=None, help="limit documents per split")
    p.add_argument("--models", nargs="+", default=["en_core_web_sm", "en_core_web_md", "en_core_web_lg"])
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    from app.services import redaction

    corpus = synth.load_corpus(SYNTH_DIR)
    tf, tl, _ = SPLITS["ci"]
    hf, hl, _ = SPLITS["holdout"]
    tune_docs, test_docs = corpus[tf:tl][: a.docs], corpus[hf:hl][: a.docs]
    tuning = []
    for model in a.models:
        _use_model(model)
        for th in THRESHOLDS:
            r = evaluate(tune_docs, "tune", th)
            tuning.append(
                {
                    "model": model,
                    "threshold": th,
                    "recall": r["recall"],
                    "precision": r["precision"],
                    "false_redactions_per_1000_words": r["false_redactions_per_1000_words"],
                    "ms_per_document": r["ms_per_document"],
                }
            )
            print(tuning[-1], flush=True)
    # highest recall, then precision; ties go to the higher threshold (fewer false redactions)
    best = max(tuning, key=lambda x: (round(x["recall"], 3), round(x["precision"] or 0, 3), x["threshold"]))
    _use_model(best["model"])
    report = {
        "tuning_documents": len(tune_docs),
        "tuning": tuning,
        "model": best["model"],
        "entity_types": len(redaction.entity_types()),
        "test": evaluate(test_docs, "test", best["threshold"], retrieval=True),
    }
    report["real_documents"] = real_documents()
    report["test_by_model"] = {}
    for model in a.models:  # for comparison only: the model above was chosen on the tuning split
        _use_model(model)
        r = evaluate(test_docs, "test", best["threshold"])
        report["test_by_model"][model] = {
            k: r[k] for k in ("recall", "precision", "false_redactions_per_1000_words", "ms_per_document")
        }
    md = to_markdown(report)
    print(md)
    if a.out:
        a.out.write_text(json.dumps(report, indent=2) + "\n")
        a.out.with_suffix(".md").write_text(md)


if __name__ == "__main__":
    main()
