"""Policy-practice contradictions (feature 10).

An answer given in the assessment is checked against what the organisation's
own documents say about the same control:

1. retrieve the passages most relevant to the control (feature 3), with the
   same relevance gates as pre-fill (feature 2): no relevant passage, no check;
2. score every (policy sentence, answer sentence) pair with a local natural
   language inference model (DeBERTa-v3 cross-encoder trained on SNLI and
   MultiNLI, ONNX on CPU). The policy sentence is the premise and the answer the
   hypothesis; the pair's contradiction probability is the evidence;
3. grade the best policy passage as if it were an answer (feature 5 rules) and
   compare its label with the answer's: "policy: yes, answer: partial" is the
   classic audit finding.

``method`` combines the two: ``nli``, ``labels``, ``either`` or ``both``.
Thresholds were chosen on the evaluation tuning split (eval/README.md).
"""

from __future__ import annotations

import re
import threading
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

from app.config import get_settings
from app.services import controls, grading, knowledge, prefill
from app.services.retrieval import HybridIndex, SearchHit
from app.services.retrieval.models import ModelUnavailable

METHODS = ("nli", "labels", "either", "both")
RANK = {"no": 0, "partial": 1, "yes": 2}
MAX_POLICY_SENTENCES = 12
MAX_ANSWER_SENTENCES = 6
_SPLIT = re.compile(r"(?<=[.!?;])\s+|\n+\s*(?:[-*•]\s*)?")


def sentences(text: str) -> list[str]:
    return [s.strip(" -*•\t") for s in _SPLIT.split(text) if len(s.strip()) > 3]


class NLIModel:
    """A sequence-pair NLI classifier exported to ONNX (Hugging Face cross-encoder layout)."""

    def __init__(self, directory: Path) -> None:
        import json

        import onnxruntime as ort
        from tokenizers import Tokenizer

        options = ort.SessionOptions()
        options.enable_cpu_mem_arena = False  # variable shapes: keep memory flat
        self.session = ort.InferenceSession(str(directory / "onnx" / "model.onnx"), options, ["CPUExecutionProvider"])
        self.tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=256)
        self.tokenizer.enable_padding()
        id2label = json.loads((directory / "config.json").read_text())["id2label"]
        self.labels = [id2label[str(i)].lower() for i in range(len(id2label))]
        self.inputs = {i.name for i in self.session.get_inputs()}
        self._lock = threading.Lock()

    def predict(self, premises: list[str], hypotheses: list[str], batch: int = 32) -> np.ndarray:
        """Probabilities per pair, columns ordered as ``self.labels``."""
        out = []
        for i in range(0, len(premises), batch):
            enc = self.tokenizer.encode_batch(
                list(zip(premises[i : i + batch], hypotheses[i : i + batch], strict=True))
            )
            feed = {
                "input_ids": np.array([e.ids for e in enc], dtype=np.int64),
                "attention_mask": np.array([e.attention_mask for e in enc], dtype=np.int64),
                "token_type_ids": np.array([e.type_ids for e in enc], dtype=np.int64),
            }
            with self._lock:
                logits = self.session.run(None, {k: v for k, v in feed.items() if k in self.inputs})[0]
            e = np.exp(logits - logits.max(axis=1, keepdims=True))
            out.append(e / e.sum(axis=1, keepdims=True))
        return np.concatenate(out) if out else np.zeros((0, len(self.labels)))

    def contradiction(self, premises: list[str], hypotheses: list[str]) -> np.ndarray:
        return self.predict(premises, hypotheses)[:, self.labels.index("contradiction")]


# The commits that were evaluated: downloads get these files, not whatever "main" points to today.
NLI_REVISIONS = {
    "cross-encoder/nli-deberta-v3-small": "fa2804872c3b4bd748f38c0185cc85775361e735",
    "cross-encoder/nli-deberta-v3-xsmall": "a150876415327c80daeff35ca6f68f5ed8cf5c24",
}


def _revision(repo: str) -> str:
    settings = get_settings()
    if repo == settings.nli_model and settings.nli_model_revision:
        return settings.nli_model_revision
    if repo not in NLI_REVISIONS:
        raise ModelUnavailable(f"No pinned revision for {repo}: set NLI_MODEL_REVISION to a commit of it")
    return NLI_REVISIONS[repo]


@lru_cache(maxsize=2)
def nli(repo: str | None = None) -> NLIModel:
    settings = get_settings()
    repo = repo or settings.nli_model
    try:
        from huggingface_hub import snapshot_download

        path = snapshot_download(
            repo,
            revision=_revision(repo),
            allow_patterns=["onnx/model.onnx", "tokenizer.json", "config.json"],
            cache_dir=str(settings.model_cache_dir / "nli"),
        )
        return NLIModel(Path(path))
    except Exception as exc:  # pragma: no cover - download / optional runtime
        raise ModelUnavailable(f"NLI model unavailable: {exc}") from exc


@dataclass
class Finding:
    control_id: str
    flagged: bool
    contradiction: float  # highest pair contradiction probability
    policy_label: str | None
    answer_label: str
    label_gap: bool  # the policy claims more than the answer, or the reverse
    policy_sentence: str | None = None
    answer_sentence: str | None = None
    citation: dict | None = None
    reason: str = ""
    method: str = ""

    def to_dict(self) -> dict:
        return {**asdict(self), "contradiction": round(self.contradiction, 4)}


def _relevant(question: str, hits: list[SearchHit]) -> list[SearchHit]:
    thresholds = prefill.relevance_thresholds()
    out = []
    for h in hits:
        value, source = prefill._relevance(question, h)
        if value >= thresholds[source]:
            out.append(h)
    return out


def check(
    question: str,
    answer: str,
    answer_label: str,
    policy_passages: list[str],
    control_id: str = "",
    method: str | None = None,
    threshold: float | None = None,
    model: NLIModel | None = None,
    citation: dict | None = None,
) -> Finding:
    """Compare one answer with the policy passages relevant to its control."""
    settings = get_settings()
    method = method or settings.contradiction_method
    threshold = settings.contradiction_threshold if threshold is None else threshold
    if method not in METHODS:
        raise ValueError(f"method must be one of {METHODS}")
    if not policy_passages:
        return Finding(
            control_id, False, 0.0, None, answer_label, False, reason="no relevant policy text", method="none"
        )
    if method != "labels" and model is None:
        try:
            model = nli() if settings.enable_nli else None
        except ModelUnavailable:
            model = None
        if model is None:
            method = "labels"  # without the NLI model, compare graded labels only
    policy_label = grading.grade(question, policy_passages[0], strategy="rules").label
    label_gap = answer_label in RANK and policy_label in RANK and RANK[policy_label] != RANK[answer_label]
    p_sents = [s for p in policy_passages for s in sentences(p)][:MAX_POLICY_SENTENCES]
    a_sents = sentences(answer)[:MAX_ANSWER_SENTENCES] or [answer]
    best, best_pair = 0.0, (None, None)
    if method != "labels" and p_sents:
        pairs = [(p, a) for p in p_sents for a in a_sents]
        scores = model.contradiction([p for p, _ in pairs], [a for _, a in pairs])
        i = int(np.argmax(scores))
        best, best_pair = float(scores[i]), pairs[i]
    nli_hit = best >= threshold
    flagged = {"nli": nli_hit, "labels": label_gap, "either": nli_hit or label_gap, "both": nli_hit and label_gap}[
        method
    ]
    reasons = []
    if nli_hit:
        reasons.append(f"the answer contradicts the policy (p={best:.2f})")
    if label_gap:
        reasons.append(f"the policy reads as '{policy_label}' but the answer as '{answer_label}'")
    return Finding(
        control_id,
        flagged,
        best,
        policy_label,
        answer_label,
        label_gap,
        best_pair[0],
        best_pair[1],
        citation,
        "; ".join(reasons),
        method,
    )


def check_hits(control: dict, answer: str, answer_label: str, hits: list[SearchHit], **kwargs) -> Finding:
    hits = _relevant(control["question"], hits)
    return check(
        control["question"],
        answer,
        answer_label,
        [h.chunk.text for h in hits],
        control_id=control["id"],
        citation=hits[0].chunk.citation() if hits else None,
        **kwargs,
    )


def check_control(index: HybridIndex, control: dict, answer: str, answer_label: str, k: int = 3, **kwargs) -> Finding:
    hits = index.search(control["question"], k=k, mode=knowledge.default_mode())
    return check_hits(control, answer, answer_label, hits, **kwargs)


def for_tenant(tenant_id: str) -> dict:
    """Check every answered control against the organisation's documents."""
    index = knowledge.get_index(tenant_id)
    answers = controls.latest_answers(tenant_id)
    findings = [
        check_control(index, controls.control(cid), a["answer"], a["label"])
        for cid, a in sorted(answers.items())
        if a["label"] != "unknown"
    ]
    flagged = [f.to_dict() for f in findings if f.flagged]
    return {
        "checked": len(findings),
        "with_policy_evidence": sum(f.policy_label is not None for f in findings),
        "contradictions": flagged,
        "methods_used": sorted({f.method for f in findings if f.method != "none"}),
    }


def reset() -> None:
    nli.cache_clear()
