"""Remove personal data and secrets before any model sees them (feature 21).

Three detectors run over the text and their spans are merged:

* **Microsoft Presidio** (analyzer only, with spaCy's ``en_core_web_lg`` by
  default) finds names, email addresses, phone numbers, IP and MAC addresses,
  payment cards, IBANs and US identity numbers.
* **detect-secrets** (Yelp) finds secrets line by line: AWS and Azure keys,
  private keys, JSON web tokens, GitHub/Slack/Stripe/... tokens, basic-auth
  URLs and ``password = ...`` style assignments.
* **Patterns of our own** for what those miss: secrets written in prose ("the
  password is ..."), connection strings with a password, ``Bearer`` tokens,
  multi-line private keys, Luhn-valid card numbers next to a payment word
  (Presidio's card pattern predates newer card ranges) and North American
  phone numbers with extensions.

Each span is replaced with a typed placeholder such as ``<PERSON_1>``. The
number is stable within one text, so "<PERSON_1> approves changes and
<PERSON_1> reviews access" keeps its meaning. Original values are never stored:
for each document, only the number of values of each type.

Redaction runs before a document is chunked, embedded and indexed (so search,
chat, contradiction checks and evidence quotes only ever see redacted text) and
on questionnaire answers and chat questions before they reach the local LLM.
The encrypted original upload is kept, unchanged, for the owner to download.
"""

from __future__ import annotations

import bisect
import logging
import re
import threading
from dataclasses import dataclass, field
from functools import cache, lru_cache

from app import telemetry
from app.config import get_settings

logger = logging.getLogger(__name__)

# Presidio entity -> our placeholder type.
PRESIDIO_ENTITIES = {
    "PERSON": "PERSON",
    "EMAIL_ADDRESS": "EMAIL",
    "PHONE_NUMBER": "PHONE",
    "IP_ADDRESS": "IP_ADDRESS",
    "CREDIT_CARD": "CREDIT_CARD",
    "US_SSN": "US_SSN",
    "IBAN_CODE": "IBAN",
    "US_BANK_NUMBER": "BANK_ACCOUNT",
    "US_PASSPORT": "PASSPORT",
    "UK_NHS": "UK_NHS",
    "CRYPTO": "CRYPTO_WALLET",
    "MAC_ADDRESS": "MAC_ADDRESS",
}

# detect-secrets plugins (class names) -> placeholder type.
SECRET_PLUGINS = {
    "AWSKeyDetector": "AWS_KEY",
    "AzureStorageKeyDetector": "AZURE_KEY",
    "BasicAuthDetector": "PASSWORD",
    "DiscordBotTokenDetector": "API_TOKEN",
    "GitHubTokenDetector": "API_TOKEN",
    "GitLabTokenDetector": "API_TOKEN",
    "JwtTokenDetector": "JWT",
    "KeywordDetector": "PASSWORD",
    "MailchimpDetector": "API_TOKEN",
    "NpmDetector": "API_TOKEN",
    "OpenAIDetector": "API_TOKEN",
    "PrivateKeyDetector": "PRIVATE_KEY",
    "PypiTokenDetector": "API_TOKEN",
    "SendGridDetector": "API_TOKEN",
    "SlackDetector": "API_TOKEN",
    "SquareOAuthDetector": "API_TOKEN",
    "StripeDetector": "API_TOKEN",
    "TelegramBotTokenDetector": "API_TOKEN",
    "TwilioKeyDetector": "API_TOKEN",
}

# Our own patterns: (type, regex, group holding the secret).
PATTERNS = [
    # "password: S3cret!", "the password is S3cret!", "passphrase = ..."
    (
        "PASSWORD",
        re.compile(
            r"(?i)(?:\b|(?<=_))(?:password|passwd|pwd|passphrase|pass ?code|pin)\b"
            r"(?:\s+(?:is|was|of|for \S+ is))?\s*[:=]?\s*"
            r"[\"'`]?(?P<s>(?=\S*[0-9!@#$%^&*_\-+=?])[^\s\"'`,;]{6,})"
        ),
        "s",
    ),
    # scheme://user:password@host
    ("PASSWORD", re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s:/@]+:(?P<s>[^\s@/]+)@"), "s"),
    # Authorization: Bearer <token>, api key/token/secret: <value>
    ("API_TOKEN", re.compile(r"(?i)\bbearer\s+(?P<s>[A-Za-z0-9._~+/=-]{16,})"), "s"),
    (
        "API_TOKEN",
        re.compile(
            r"(?i)(?:\b|(?<=_))(?:api[_ -]?key|access[_ -]?key|secret(?:[_ -]?key)?|client[_ -]?secret|token)\b"
            r"(?:\s+(?:is|was))?\s*[:=]\s*[\"'`]?(?P<s>[A-Za-z0-9._~+/=-]{12,})"
        ),
        "s",
    ),
    # PEM blocks span several lines; detect-secrets only flags the header line.
    ("PRIVATE_KEY", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"), None),
    ("AWS_KEY", re.compile(r"\b(?P<s>(?:AKIA|ASIA)[A-Z0-9]{16})\b"), "s"),
    # North American numbers, including ones phone libraries reject as unassigned, and extensions
    (
        "PHONE",
        re.compile(
            r"(?<![\w.-])(?P<s>(?:\+?1[ .-]?)?(?:\(\d{3}\)|[2-9]\d{2})[ .-]\d{3}[ .-]\d{4}"
            r"(?:\s*(?:x|ext\.?)\s*\d{1,5})?)\b"
        ),
        "s",
    ),
]

# Card numbers: 12-19 digits (optionally grouped), Luhn-valid, with a payment word shortly before.
CARD = re.compile(r"(?<![\d-])(?:\d[ -]?){11,18}\d(?![\d-])")
CARD_CONTEXT = re.compile(r"(?i)\b(?:card|credit|debit|visa|master ?card|amex|maestro|jcb|discover|pan|payment)\b")

# Where a policy legitimately says "password" with no secret after it.
NOT_SECRETS = re.compile(
    r"(?i)^(?:policy|policies|manager|managers|requirements?|complexity|length|rotation|resets?|changes?|"
    r"protected|must|shall|should|will|and|or|the|a|an|is|are|be|history|expiry|expiration|hashes|hashing)$"
)


# Names of standards and frameworks that NER models mistake for people or places.
NOT_PERSONAL = re.compile(
    r"(?i)^(?:ISO(?:/IEC)?\s*\d{4,5}(?:[-:]\d+)?|SOC\s*[123]|NIST(?:\s+(?:CSF|SP\s*800-\d+\w*))?|PCI(?:[\s-]DSS)?|"
    r"HIPAA|GDPR|CCPA|SOX|FedRAMP|CIS(?:\s+Controls?)?|COBIT|ITIL|MITRE(?:\s+ATT&CK)?|OWASP|DORA|NIS\s*2|"
    r"Cyber Essentials)$"
)


@dataclass
class Finding:
    type: str
    start: int
    end: int
    source: str
    score: float = 1.0


@dataclass
class Redacted:
    text: str
    findings: list[Finding] = field(default_factory=list)
    _old: list[int] = field(default_factory=list, repr=False)  # span starts in the original text
    _shift: list[int] = field(default_factory=list, repr=False)  # cumulative length change after each span
    _ends: list[int] = field(default_factory=list, repr=False)

    def map_offset(self, offset: int) -> int:
        """Position in the redacted text of a position in the original (inside a span: its start)."""
        i = bisect.bisect_right(self._old, offset) - 1
        if i < 0:
            return offset
        if offset < self._ends[i]:
            return self._old[i] + (self._shift[i - 1] if i else 0)
        return offset + self._shift[i]

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for f in self.findings:
            out[f.type] = out.get(f.type, 0) + 1
        return out


_lock = threading.Lock()


@lru_cache(maxsize=1)
def _analyzer():
    from presidio_analyzer import AnalyzerEngine
    from presidio_analyzer.nlp_engine import NlpEngineProvider

    model = get_settings().redaction_spacy_model
    provider = NlpEngineProvider(
        nlp_configuration={"nlp_engine_name": "spacy", "models": [{"lang_code": "en", "model_name": model}]}
    )
    return AnalyzerEngine(nlp_engine=provider.create_engine(), supported_languages=["en"])


_LIST_MARKER = re.compile(r"^(?:[a-zA-Z]|\d{1,2}|[ivx]{1,4})[.)]\s+")
_SECTION_WORD = re.compile(r"(?i)\b(?:sections?|paragraphs?|clauses?|chapters?|requirements?|controls?|§)\s*$")


_NAME_PARTICLES = {"de", "da", "del", "della", "der", "di", "du", "van", "von", "la", "le", "bin", "al", "st"}


def _name_like(doc, start: int, end: int) -> bool:
    """At least two words, all proper nouns (titles such as "Mr." and particles such as "van" allowed).

    Real policies are full of capitalised headings and list items ("a. Develop", "Data Breaches",
    "Dynamic Testing") that NER models tag as people; their parts of speech give them away. Single-word
    names ("ask Priya") are missed by this rule.
    """
    value = doc.text[start:end]
    start += len(value) - len(value.lstrip())
    end -= len(value) - len(value.rstrip())
    span = doc.char_span(start, end, alignment_mode="expand")
    if span is None:
        return False
    words = [t for t in span if any(ch.isalpha() for ch in t.text)]  # not bullets, punctuation or spaces
    return len(words) >= 2 and all(t.pos_ == "PROPN" or t.lower_ in _NAME_PARTICLES for t in words)


def _plausible(kind: str, text: str, start: int, end: int, doc=None) -> tuple[int, int] | None:
    """Drop or trim NER results that are policy structure rather than personal data (from real policies)."""
    value = text[start:end]
    if kind == "PERSON":
        marker = _LIST_MARKER.match(value)  # "b. IOT" -> "IOT"
        if marker:
            start += marker.end()
            value = text[start:end]
        if not re.search(r"[a-z]", value) or re.search(r"\d", value) or NOT_PERSONAL.match(value.strip()):
            return None  # acronyms (IOT, BISO), control ids (RS.CO-5), standards
        if doc is not None and not _name_like(doc, start, end):
            return None
    if kind == "PHONE" and not value.lstrip().startswith("+") and len(re.sub(r"\D", "", value)) < 10:
        return None  # statute and rule numbers such as "ORS 352.002"
    if kind == "UK_NHS" and "nhs" not in text[max(0, start - 40) : start].lower():
        return None  # other ten-digit identifiers pass the NHS checksum one time in eleven
    if kind == "IP_ADDRESS" and re.fullmatch(r"\d{1,2}(?:\.\d{1,2}){3}", value):
        line_start = text.rfind("\n", 0, start) + 1
        after = text[end : end + 1]
        if (
            not text[line_start:start].strip()
            or _SECTION_WORD.search(text[max(0, start - 20) : start])
            or after.isalpha()
        ):
            return None  # numbered sections such as 3.4.7.1
    return start, end


def _presidio(text: str, threshold: float) -> list[Finding]:
    out = []
    # spaCy's default limit is 1,000,000 characters; long documents are analysed in pieces.
    step = 200_000
    for base in range(0, len(text), step):
        piece = text[base : base + step]
        with _lock:
            analyzer = _analyzer()
            artifacts = analyzer.nlp_engine.process_text(piece, "en")
            results = analyzer.analyze(
                text=piece, language="en", entities=list(PRESIDIO_ENTITIES), nlp_artifacts=artifacts
            )
        for r in results:
            kind = PRESIDIO_ENTITIES[r.entity_type]
            span = _plausible(kind, piece, r.start, r.end, artifacts.tokens) if r.score >= threshold else None
            if span:
                out.append(Finding(kind, base + span[0], base + span[1], "presidio", r.score))
    return out


_TOKEN_CHAR = re.compile(r"[A-Za-z0-9._~+/=-]")


@lru_cache(maxsize=1)
def _secret_settings() -> dict:
    return {"plugins_used": [{"name": name} for name in SECRET_PLUGINS]}


def _detect_secrets(text: str) -> list[Finding]:
    from detect_secrets.core.scan import scan_line
    from detect_secrets.settings import transient_settings

    out = []
    with transient_settings(_secret_settings()):
        offset = 0
        for line in text.splitlines(keepends=True):
            if len(line) > 3 and any(c.isalnum() for c in line):
                for secret in scan_line(line):
                    value = secret.secret_value
                    kind = SECRET_PLUGINS.get(_plugin_name(secret.type), "SECRET")
                    if not value or (kind == "PASSWORD" and NOT_SECRETS.match(value.strip("\"'`"))):
                        continue
                    start = line.find(value)
                    if start < 0:
                        continue
                    end = start + len(value)
                    if kind not in ("PASSWORD", "PRIVATE_KEY"):
                        # some plugins report only a prefix (GitHub tokens: "ghp"): take the whole token
                        while start > 0 and _TOKEN_CHAR.match(line[start - 1]):
                            start -= 1
                        while end < len(line) and _TOKEN_CHAR.match(line[end]):
                            end += 1
                    out.append(Finding(kind, offset + start, offset + end, "detect-secrets"))
            offset += len(line)
    return out


@cache
def _plugin_name(secret_type: str) -> str:
    from detect_secrets.core.plugins.util import get_mapping_from_secret_type_to_class

    cls = get_mapping_from_secret_type_to_class().get(secret_type)
    return cls.__name__ if cls else ""


def _patterns(text: str) -> list[Finding]:
    out = []
    for kind, rx, group in PATTERNS:
        for m in rx.finditer(text):
            start, end = m.span(group) if group else m.span()
            value = text[start:end]
            if kind == "PASSWORD" and (NOT_SECRETS.match(value) or re.fullmatch(r"-?[a-z]+(?:-[a-z]+)*", value)):
                continue  # "password-protected", "transmit the password out-of-band"
            out.append(Finding(kind, start, end, "pattern"))
    return out


def _luhn(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


def _cards(text: str) -> list[Finding]:
    out = []
    for m in CARD.finditer(text):
        digits = re.sub(r"\D", "", m.group())
        if 12 <= len(digits) <= 19 and _luhn(digits) and CARD_CONTEXT.search(text[max(0, m.start() - 60) : m.start()]):
            out.append(Finding("CREDIT_CARD", m.start(), m.end(), "pattern"))
    return out


def _merge(findings: list[Finding]) -> list[Finding]:
    """Overlapping spans become one; secrets win over personal data, then the longer span."""
    secret_types = {"PASSWORD", "API_TOKEN", "AWS_KEY", "AZURE_KEY", "PRIVATE_KEY", "JWT", "SECRET"}
    findings = sorted(findings, key=lambda f: (f.start, -(f.end - f.start)))
    merged: list[Finding] = []
    for f in findings:
        if merged and f.start < merged[-1].end:
            last = merged[-1]
            keep = last
            if (f.type in secret_types) > (last.type in secret_types) or (
                (f.type in secret_types) == (last.type in secret_types) and f.end - f.start > last.end - last.start
            ):
                keep = f
            merged[-1] = Finding(keep.type, min(last.start, f.start), max(last.end, f.end), keep.source, keep.score)
        else:
            merged.append(f)
    return merged


def find(text: str, threshold: float | None = None) -> list[Finding]:
    settings = get_settings()
    threshold = settings.redaction_threshold if threshold is None else threshold
    found = _patterns(text) + _cards(text) + _detect_secrets(text)
    if settings.redaction_presidio:
        try:
            found += _presidio(text, threshold)
        except Exception:  # model missing: secrets are still removed, and the gap is logged
            logger.exception("Presidio is unavailable; only secrets were redacted")
    return _merge(found)


@telemetry.traced("redact", lambda text, *a, **k: {"text.chars": len(text)})
def redact(text: str, threshold: float | None = None) -> Redacted:
    """Replace personal data and secrets with typed, numbered placeholders."""
    if not text or not get_settings().enable_redaction:
        return Redacted(text)
    findings = find(text, threshold)
    numbers: dict[tuple[str, str], int] = {}
    per_type: dict[str, int] = {}
    parts, old, shift, ends = [], [], [], []
    cursor, delta = 0, 0
    for f in findings:
        value = text[f.start : f.end]
        key = (f.type, value.lower())
        if key not in numbers:
            per_type[f.type] = per_type.get(f.type, 0) + 1
            numbers[key] = per_type[f.type]
        placeholder = f"<{f.type}_{numbers[key]}>"
        parts += [text[cursor : f.start], placeholder]
        cursor = f.end
        delta += len(placeholder) - (f.end - f.start)
        old.append(f.start)
        ends.append(f.end)
        shift.append(delta)
    parts.append(text[cursor:])
    return Redacted("".join(parts), findings, old, shift, ends)


def redact_text(text: str) -> str:
    return redact(text).text


def entity_types() -> list[str]:
    """Every placeholder type this module can produce."""
    kinds = set(PRESIDIO_ENTITIES.values()) | set(SECRET_PLUGINS.values()) | {k for k, _, _ in PATTERNS}
    return sorted(kinds)
