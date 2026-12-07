"""Deterministic answer grader based on linguistic cues.

Reads a free-text questionnaire answer and decides whether the control is in
place (``yes``), partly in place (``partial``), not in place (``no``) or not
known (``unknown``), and estimates a CMMI-style maturity level 0-5.

It handles the cases a keyword check gets wrong: negation inside sentences,
double negatives ("we never make exceptions"), limited scope ("only for
admins"), plans that are not yet implemented, and hedged or delegated answers.
Each decision carries a confidence and the cues that produced it, so a caller
can send low-confidence answers to the local LLM grader.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

LABELS = ("yes", "partial", "no", "unknown")


@dataclass
class Grade:
    label: str
    maturity: int | None
    confidence: float
    method: str = "rules"
    cues: list[str] = field(default_factory=list)
    follow_up: str = ""  # a follow-up question written by the fine-tuned grader (feature 24)
    model: str = ""  # the model file that produced the grade, for per-model monitoring (feature 29)

    @property
    def needs_follow_up(self) -> bool:
        return self.label != "yes"

    def to_dict(self) -> dict:
        out = {
            "label": self.label,
            "maturity": self.maturity,
            "needs_follow_up": self.needs_follow_up,
            "confidence": round(self.confidence, 3),
            "method": self.method,
            "cues": self.cues,
        }
        if self.follow_up:
            out["follow_up"] = self.follow_up
        return out


def _rx(*patterns: str) -> re.Pattern:
    return re.compile("|".join(f"(?:{p})" for p in patterns), re.IGNORECASE)


BARE_YES = {
    "yes",
    "y",
    "yep",
    "yeah",
    "yup",
    "correct",
    "affirmative",
    "sure",
    "of course",
    "absolutely",
    "we do",
    "true",
}
BARE_NO = {"no", "n", "nope", "nah", "none", "never", "not really", "negative", "not at all", "no we don't", "false"}

UNKNOWN = _rx(
    r"\bnot (?:sure|certain)\b",
    r"\bunsure\b",
    r"\b(?:don'?t|do not|didn'?t) know\b",
    r"\bno (?:idea|clue)\b",
    r"\b(?:couldn'?t|can'?t|cannot) (?:tell|say)\b",
    r"\b(?:need|have|had) to (?:check|ask|confirm|find out)\b",
    r"\bget back to you\b",
    r"\bwould know\b",
    r"\bdon'?t have (?:the )?(?:details|visibility|that information)\b",
    r"\bno visibility\b",
    r"\bnot my area\b",
    r"\bunknown\b",
    r"^\s*(?:possibly|maybe|perhaps)\b.*\?",
    r"\bi'?m not the right person\b",
)

PLANNED = _rx(
    r"\bplann(?:ing|ed) to\b",
    r"\bplan to\b",
    r"\bon (?:our|the) roadmap\b",
    r"\b(?:next|this coming) (?:week|month|quarter|year|financial year)\b",
    r"\bbudget (?:has been |was )?approved\b",
    r"\brolling (?:it |this )?out\b",
    r"\b(?:want|intend|aim|hope|going) to (?:introduce|implement|deploy|roll|start|split|set up|adopt|buy|get)\b",
    r"\bbeing (?:considered|evaluated|planned|scoped)\b",
    r"\bnot yet\b",
    r"\bin the pipeline\b",
)

# Phrases where a negation word means "yes" (double negatives).
DOUBLE_NEGATIVE = _rx(
    r"\bno exceptions?\b",
    r"\bwithout exceptions?\b",
    r"\bnever (?:make|allow|grant) (?:any )?exceptions?\b",
    r"\bno (?:system|server|team|user|account|one|device)s? (?:that )?(?:is|are) (?:exempt|excluded|left out)\b",
    r"\bnot a single \w+(?: \w+)? (?:operates|runs|works|is) without\b",
    r"\bnothing (?:is )?(?:exempt|excluded)\b",
    r"\bnever (?:used|shared)\b",
    r"\bno one (?:is )?(?:exempt|excluded)\b",
)

NEGATIVE = _rx(
    r"\b(?:don'?t|do not|doesn'?t|does not|didn'?t|did not) (?:have|use|run|do|keep|review|collect|enforce|test|perform|scan|patch|encrypt|require|follow|track)\b",
    r"\b(?:isn'?t|is not|aren'?t|are not|wasn'?t|was not|weren'?t) (?:in place|done|used|enabled|turned on|implemented|mandatory|documented|enforced|tested|reviewed|collected|anything|locked|something|required)\b",
    r"\b(?:haven'?t|have not|hasn'?t|has not|never) (?:been )?(?:had|done|implemented|tested|tried|thought|introduced|set up|reviewed|performed|tested)\b",
    # Passive statements in policy documents: "systems are not scanned", "laptops are not encrypted".
    r"\b(?:is|are|was|were) not (?:\w+ )?(?:scanned|patched|encrypted|monitored|logged|backed up|segmented|escorted|defined|applied|updated|installed|configured|protected|restricted|maintained|recorded|trained|classified|assessed|audited|exercised|retained|deployed|followed|tracked|managed|controlled|reported|identified|centrali[sz]ed|reviewed)\b",
    r"\b(?:has|have) never been\b",
    r"\bthere(?:'s| is| are) (?:no|nothing)\b",
    r"\bthere isn'?t\b",
    r"\bno (?:formal|written|documented)?\s?(?:framework|tool|plan|policy|process|procedure|program(?:me)?)\b",
    r"\bnothing (?:stops|prevents|like|in place|formal)\b",
    r"\bnobody\b",
    r"\bnot (?:in place|implemented|documented|mandatory|enforced|turned on|something we do|done)\b",
    r"\bnot that i know of\b",
    r"\b(?:we )?lack\b",
    r"^(?:no|nope|nah|none|never)\b[,.!;: ]",
)

PARTIAL = _rx(
    r"\bonly\b",
    r"\bpartial(?:ly)?\b",
    r"\bsome(?: of)? (?:teams|systems|buckets|apps|servers|people|users|of)\b",
    r"\bhalf\b",
    r"\bmost(?:ly)?\b",
    r"\bnot (?:everywhere|consistent(?:ly)?|all|always|across)\b",
    r"\bexcept\b",
    r"\b(?:informal(?:ly)?|ad[- ]hoc|loosely)\b",
    r"\bnot (?:enforced|technically enforced|written down|formally)\b",
    r"\bnothing (?:technically )?enforces\b",
    r"\b(?:once|one) (?:\w+ )?(?:when|last|two|three|in|ago)\b",
    r"\bonce\b",
    r"\boptional\b",
    r"\bout of date\b",
    r"\bnot up to date\b",
    r"\bprobably not\b",
    r"\bgenerally\b",
    r"\bin some (?:areas|places|cases)\b",
    r"\bisn'?t enforced\b",
)

CONTRAST = _rx(r"\bbut\b", r"\bthough\b", r"\bhowever\b", r"\bstill\b", r"\bwhereas\b")

AFFIRMATIVE = _rx(
    r"^(?:yes|yep|yeah|correct|absolutely|definitely|we do)\b",
    r"\b(?:is|are|has been|have been) (?:in place|implemented|enforced|required|mandatory|deployed|documented|encrypted)\b",
    r"\b(?:we|they) (?:have|use|run|keep|perform|enforce|follow|review|test|maintain|scan|patch|prioriti[sz]e)\b",
    r"\b(?:enforced|required|mandatory|in place|deployed|standard practice)\b",
)

# Evidence that the control is measured, audited or continuously improved.
MANAGED = _rx(
    r"\b(?:audit(?:ed|s|ors)?|assess(?:ed|ment))\b",
    r"\breview(?:ed|s)?\b",
    r"\btest(?:ed|s)?\b",
    r"\bmonitor(?:ed|ing)?\b",
    r"\btrack(?:ed|s|ing)?\b",
    r"\b(?:daily|weekly|monthly|quarterly|annually|yearly|every (?:year|month|quarter|week)|twice[- ]a[- ]year|twice-yearly|each month)\b",
    r"\b(?:change control|sign(?:ed)? off|approv(?:al|als|ed))\b",
    r"\bautomatic(?:ally)?\b",
    r"\b(?:enforced|validated|reconciled|ticketed|recorded|logged)\b",
    r"\b(?:sla|kpi|metrics?)\b",
)
OPTIMISED = _rx(
    r"\bcertified\b",
    r"\bcontinuous(?:ly)?\b",
    r"\b24/7\b|\baround the clock\b",
    r"\b\d{2,3}\s?%",
    r"\bcontinual improvement\b",
)
LOW_MATURITY = _rx(
    r"\b(?:informal(?:ly)?|ad[- ]hoc|loosely)\b",
    r"\bonce\b",
    r"\boptional\b",
    r"\bout of date\b|\bnot up to date\b",
    r"\bnot (?:enforced|technically enforced|written down|formally)\b|\bnothing (?:technically )?enforces\b",
    r"\b(?:\d+|two|three|several|a few) (?:years?|weeks?) (?:ago|later)\b",
)


def _normalise(text: str) -> str:
    # List markers ("- ", "* ", "1. ") at the start of a line: passages from policy documents carry them.
    text = re.sub(r"(?m)^\s*(?:[-*\u2022]|\d{1,2}[.)])\s+", "", text)
    text = text.strip().lower().replace("’", "'")
    return re.sub(r"\s+", " ", text)


def _maturity_for_yes(text: str, cues: list[str]) -> int:
    managed = len({m.group(0) for m in MANAGED.finditer(text)})
    if OPTIMISED.search(text) and managed >= 1:
        cues.append("evidence of continuous improvement")
        return 5
    if managed >= 1 or OPTIMISED.search(text):
        cues.append("evidence of measurement or review")
        return 4
    return 3


def grade(question: str, answer: str) -> Grade:  # noqa: C901 - a flat decision list reads best
    text = _normalise(answer)
    bare = text.strip(" .!?")
    cues: list[str] = []

    if not bare:
        return Grade("unknown", None, 0.9, cues=["empty answer"])
    if bare in BARE_YES:
        return Grade("yes", 3, 0.9, cues=["bare yes"])
    if bare in BARE_NO:
        return Grade("no", 0, 0.95, cues=["bare no"])
    if UNKNOWN.search(text):
        return Grade("unknown", None, 0.85, cues=["uncertain or delegated answer"])

    stripped = DOUBLE_NEGATIVE.sub(" ALWAYS ", text)
    if stripped != text:
        cues.append("double negative read as affirmative")
    planned = bool(PLANNED.search(stripped))
    negative = bool(NEGATIVE.search(stripped))
    partial = bool(PARTIAL.search(stripped))
    contrast = bool(CONTRAST.search(stripped))
    affirmative = bool(AFFIRMATIVE.search(stripped)) or "ALWAYS" in stripped
    low = bool(LOW_MATURITY.search(stripped))

    if planned and not (affirmative and contrast):
        cues.append("planned, not implemented")
        return Grade("no", 1, 0.85, cues=cues)
    clauses = [c for c in CONTRAST.split(stripped) if c and c.strip(" ,.;")]
    mixed = len(clauses) > 1 and any(not NEGATIVE.search(c) for c in clauses)
    if negative and contrast and (affirmative or partial or mixed):
        # "X is in place, but Y is not" / "laptops are encrypted. servers I'm not sure."
        cues.append("mixed: some in place, some not")
        return Grade("partial", 1 if low else 2, 0.7, cues=cues)
    if negative and not partial:
        cues.append("negated statement")
        return Grade("no", 0, 0.85, cues=cues)
    if partial or (negative and partial):
        cues.append("limited scope or informal")
        return Grade("partial", 1 if low else 2, 0.75 if not negative else 0.6, cues=cues)
    if contrast and re.search(r"\b(?:i'?m )?not sure\b|\bunclear\b", stripped):
        cues.append("partly confirmed")
        return Grade("partial", 2, 0.6, cues=cues)

    maturity = _maturity_for_yes(stripped, cues)
    if affirmative:
        cues.append("affirmative statement")
        return Grade("yes", maturity, 0.8, cues=cues)
    # A plain description of a control ("CrowdStrike on every endpoint") with no
    # negation, hedge or scope limit: most likely in place, but less certain.
    cues.append("descriptive statement, no negation or limits found")
    return Grade("yes", maturity, 0.55, cues=cues)
