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
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    for q, a, out in EXAMPLES:
        messages.append({"role": "user", "content": f"Question: {q}\nAnswer: {a}"})
        messages.append({"role": "assistant", "content": json.dumps(out)})
    from app.services.redaction import redact_text

    user = f"Question: {question}\nAnswer: {redact_text(answer)}"
    if context:
        excerpt = redact_text(context[:1500])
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
    data = json.loads(out["choices"][0]["message"]["content"])
    label = data["label"] if data.get("label") in LABELS else "unknown"
    maturity = data.get("maturity")
    if label == "unknown":
        maturity = None
    elif not isinstance(maturity, int) or not 0 <= maturity <= 5:
        maturity = {"yes": 3, "partial": 2, "no": 0}[label]
    return Grade(label, maturity, 0.8, method="local_llm", cues=[str(data.get("reason", ""))[:200]])


def reset() -> None:
    _load_model.cache_clear()
