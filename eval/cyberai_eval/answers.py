"""Labelled questionnaire answers for evaluating answer grading.

Answers are generated for every control from templates that cover the cases a
keyword check gets wrong: negation inside sentences, partial scope, plans that
are not yet implemented, double negatives that mean "yes", and "don't know".

Labels:
  ``label``      yes | partial | no | unknown
  ``maturity``   0-5 (CMMI-style; ``None`` for unknown)
  ``needs_follow_up``  True unless the control is fully in place
"""

from __future__ import annotations

import json
import random
from pathlib import Path

from cyberai_eval.controls import CONTROLS

# (category, label, maturity, templates)
TEMPLATES: tuple[tuple[str, str, int | None, tuple[str, ...]], ...] = (
    (
        "affirmative",
        "yes",
        4,
        (
            "Yes, we have {practice} in place across the whole organisation.",
            "Yes. {Practice} is implemented for all systems and reviewed every year.",
            "We do: {practice} is documented, enforced and audited annually.",
            "Absolutely, {practice} has been standard practice for several years and is monitored continuously.",
        ),
    ),
    ("bare_yes", "yes", 3, ("Yes", "yes.", "Yep", "Correct")),
    (
        "double_negative",
        "yes",
        4,
        (
            "There is no system that is exempt from {practice}.",
            "We never make exceptions to {practice}.",
            "Not a single team operates without {practice}.",
        ),
    ),
    (
        "partial_scope",
        "partial",
        2,
        (
            "Only for {subset} at the moment; {practice} is not applied everywhere yet.",
            "Partially. {Practice} covers {subset}, but not the rest of the estate.",
            "We have it for {subset} only.",
            "Some teams follow it, mainly for {subset}, but it is not consistent.",
        ),
    ),
    (
        "informal",
        "partial",
        1,
        (
            "It's done informally; there's nothing written down about {practice}.",
            "People generally do it, but {practice} isn't enforced or documented.",
        ),
    ),
    (
        "planned",
        "no",
        1,
        (
            "We're planning to introduce {practice} next quarter.",
            "It is on our roadmap, but {practice} hasn't been implemented yet.",
            "Not yet, we have budget approved for {practice} next year.",
        ),
    ),
    (
        "negation_sentence",
        "no",
        0,
        (
            "We don't have {practice}.",
            "No, we do not currently have {practice}.",
            "There isn't anything like {practice} in place today.",
            "Unfortunately {practice} is something we lack.",
        ),
    ),
    ("bare_no", "no", 0, ("No", "no.", "Nope", "None", "Never", "Not really")),
    (
        "unknown",
        "unknown",
        None,
        (
            "I'm not sure, I would need to check with the IT team.",
            "I don't know whether we have {practice}.",
            "That's handled by our outsourced provider; I don't have the details.",
        ),
    ),
)


def _fill(template: str, control) -> str:
    practice = control.practice
    return template.format(practice=practice, Practice=practice[0].upper() + practice[1:], subset=control.subset)


def generate_answers(seed: int = 2025) -> list[dict]:
    rng = random.Random(seed)
    items = []
    for control in CONTROLS:
        for category, label, maturity, templates in TEMPLATES:
            # Two answers per category per control (one for single-template-ish categories).
            for template in rng.sample(templates, k=min(2, len(templates))):
                items.append(
                    {
                        "id": f"ans-{len(items):04d}",
                        "control_id": control.id,
                        "domain": control.domain,
                        "question": control.question,
                        "answer": _fill(template, control),
                        "category": category,
                        "label": label,
                        "maturity": maturity,
                        "needs_follow_up": label != "yes",
                    }
                )
    return items


def write_answers(path: Path, seed: int = 2025) -> list[dict]:
    items = generate_answers(seed)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for item in items:
            f.write(json.dumps(item, sort_keys=True) + "\n")
    return items


def load_answers(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f]
