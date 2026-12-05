"""Answer grading with a small local LLM (llama.cpp, GGUF, CPU).

The model runs in-process: the answer, the question and any policy passages
never leave the server, which keeps the assessment inside data-protection
boundaries (no third-party processor). Output is constrained to a JSON schema,
so the result is always a valid label and maturity level.

Install with ``pip install -r requirements-llm.txt``. The model file is
downloaded once from Hugging Face into ``MODEL_CACHE_DIR``.
"""

from __future__ import annotations

import json
import logging
import threading
from functools import lru_cache

from app.config import get_settings
from app.services.grading.rules import LABELS, Grade

logger = logging.getLogger(__name__)
_lock = threading.Lock()  # llama.cpp contexts are not thread-safe


class LocalLLMUnavailable(RuntimeError):
    pass


class InvalidOutput(ValueError):
    """The model's reply did not match the grade schema (feature 22: output validation)."""


SYSTEM_PROMPT = """You grade answers to a cybersecurity assessment questionnaire.
Given a control question and the organisation's free-text answer, decide:

label:
- "yes": the control is in place for the whole scope the question asks about.
- "partial": it exists but only for part of the scope, informally, inconsistently, outdated, or not enforced.
- "no": it is not in place. Plans, budgets or intentions for the future count as "no".
- "unknown": the person does not know, is unsure, or defers to someone else.

maturity (CMMI style, null when label is "unknown"):
0 = absent; 1 = ad hoc, informal, one-off or only planned; 2 = partly implemented or inconsistent;
3 = defined and in place; 4 = measured, reviewed, tested or audited on a schedule;
5 = continuously monitored and improved (e.g. certification, metrics, 24/7 operations).

Judge what the answer says is actually in place today, not the topic it mentions.
Double negatives such as "no system is exempt" mean the control is in place."""

# Worked examples written for the prompt; none is taken from the evaluation data.
EXAMPLES = (
    (
        "Do employees lock their screens when away from their desks?",
        "Screens lock automatically after 5 minutes through group policy and we spot-check monthly.",
        {"label": "yes", "maturity": 4, "reason": "Enforced technically and checked monthly."},
    ),
    (
        "Is removable media controlled?",
        "USB sticks are blocked on finance PCs; everyone else can use them.",
        {"label": "partial", "maturity": 2, "reason": "Only one department is covered."},
    ),
    (
        "Are mobile devices managed?",
        "We're looking at an MDM product for next year.",
        {"label": "no", "maturity": 1, "reason": "Only planned, nothing in place yet."},
    ),
    (
        "Is guest Wi-Fi separated from the corporate network?",
        "The guest network and staff network are the same one.",
        {"label": "no", "maturity": 0, "reason": "No separation exists."},
    ),
    (
        "Are software licences tracked?",
        "Procurement handles that, I wouldn't know.",
        {"label": "unknown", "maturity": None, "reason": "The respondent defers to another team."},
    ),
)

SCHEMA = {
    "type": "object",
    "properties": {
        "label": {"type": "string", "enum": list(LABELS)},
        "maturity": {"anyOf": [{"type": "integer", "minimum": 0, "maximum": 5}, {"type": "null"}]},
        "reason": {"type": "string", "maxLength": 200},
    },
    "required": ["label", "maturity", "reason"],
}


def _messages(question: str, answer: str, context: str | None = None) -> list[dict]:
    from app.services.injection import system_note, wrap
    from app.services.redaction import redact_text

    # Untrusted text is spotlighted in <untrusted> tags, in the examples too (feature 22).
    messages = [{"role": "system", "content": f"{SYSTEM_PROMPT}\n\n{system_note()}".strip()}]
    for q, a, out in EXAMPLES:
        messages.append({"role": "user", "content": f"Question: {q}\nAnswer: {wrap(a)}"})
        messages.append({"role": "assistant", "content": json.dumps(out)})
    user = f"Question: {question}\nAnswer: {wrap(redact_text(answer))}"
    if context:
        excerpt = wrap(redact_text(context[:1500]))
        user += f"\n\nRelevant excerpt from the organisation's policy (may be incomplete):\n{excerpt}"
    messages.append({"role": "user", "content": user})
    return messages


@lru_cache(maxsize=1)
def _load_model():
    settings = get_settings()
    try:
        from llama_cpp import Llama

        return Llama.from_pretrained(
            repo_id=settings.grader_model_repo,
            filename=settings.grader_model_file,
            cache_dir=str(settings.model_cache_dir),
            n_ctx=2048,
            n_threads=settings.grader_threads,
            verbose=False,
        )
    except Exception as exc:  # pragma: no cover - optional dependency / download
        raise LocalLLMUnavailable(f"Local grading model unavailable: {exc}") from exc


def load_model():
    """The shared llama.cpp model, loaded (and downloaded) on first use."""
    return _load_model()


def grade(question: str, answer: str, context: str | None = None) -> Grade:
    llm = load_model()
    with _lock:
        out = llm.create_chat_completion(
            messages=_messages(question, answer, context),
            response_format={"type": "json_object", "schema": SCHEMA},
            temperature=0.0,
            max_tokens=120,
        )
    data = validate(out["choices"][0]["message"]["content"])
    maturity = None if data["label"] == "unknown" else data["maturity"]
    if maturity is None and data["label"] != "unknown":
        maturity = {"yes": 3, "partial": 2, "no": 0}[data["label"]]
    return Grade(data["label"], maturity, 0.8, method="local_llm", cues=[data["reason"]])


def validate(raw: str) -> dict:
    """Parse the model's reply strictly: exactly label, maturity (0-5 or null) and a short reason."""
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise InvalidOutput("not JSON") from exc
    if not isinstance(data, dict) or set(data) != {"label", "maturity", "reason"}:
        raise InvalidOutput("unexpected fields")
    if data["label"] not in LABELS:
        raise InvalidOutput("unknown label")
    m = data["maturity"]
    if m is not None and (isinstance(m, bool) or not isinstance(m, int) or not 0 <= m <= 5):
        raise InvalidOutput("maturity out of range")
    if not isinstance(data["reason"], str) or len(data["reason"]) > 200:
        raise InvalidOutput("bad reason")
    return data


def reset() -> None:
    _load_model.cache_clear()
