"""Optional SecureBERT masked-language-model inference.

Loaded lazily and only when ``ENABLE_SECUREBERT`` is set, because torch and the
model weights are too heavy for small deployments.
"""

from __future__ import annotations

import logging
import os
from functools import lru_cache
from typing import Any

from app.config import get_settings
from app.services import text_analysis as ta

# Prevent Windows OpenMP runtime conflicts when torch/transformers load native libs.
os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")

logger = logging.getLogger(__name__)
MODEL_NAME = "ehsanaghaei/SecureBERT"
# Pinned Hugging Face commit so a changed upstream model cannot be pulled silently.
MODEL_REVISION = "3a47918dd874e5c769efd152b51c5756a953fb67"


@lru_cache(maxsize=1)
def load_model() -> tuple[Any, Any] | None:
    """Return ``(tokenizer, model)`` or ``None`` when disabled/unavailable."""
    if not get_settings().enable_securebert:
        return None
    try:
        import transformers
        from transformers import RobertaTokenizerFast

        tokenizer = RobertaTokenizerFast.from_pretrained(MODEL_NAME, revision=MODEL_REVISION)
        model = transformers.RobertaForMaskedLM.from_pretrained(
            MODEL_NAME, revision=MODEL_REVISION, use_safetensors=False
        )
        model.eval()
        return tokenizer, model
    except Exception:  # pragma: no cover - depends on optional deps / network
        logger.exception("SecureBERT could not be loaded; using fallback ranking")
        return None


def _token_chunks(tokenizer: Any, text: str, max_length: int = 510) -> list[str]:
    tokens = tokenizer.encode(text, add_special_tokens=True)
    chunks = [tokens[i : i + max_length] for i in range(0, len(tokens), max_length)]
    return [tokenizer.decode(chunk, skip_special_tokens=False) for chunk in chunks]


def predict_mask(sentence: str, tokenizer: Any, model: Any, topk: int = 10) -> list[list[dict]]:
    """Predict candidate terms (with probabilities) for each ``<mask>`` token."""
    import torch

    token_ids = tokenizer.encode(sentence, return_tensors="pt", add_special_tokens=True)
    masked_pos = (token_ids.squeeze() == tokenizer.mask_token_id).nonzero().flatten().tolist()
    with torch.no_grad():
        logits = model(token_ids)[0].squeeze()

    results = []
    for mask_index in masked_pos:
        probs = torch.softmax(logits[mask_index], dim=0)
        values, idx = torch.topk(probs, k=topk, dim=0)
        candidates = []
        for token_id, probability in zip(idx.tolist(), values.tolist(), strict=True):
            term = tokenizer.decode([token_id]).strip().replace(" ", "")
            if term:
                candidates.append({"term": term.lower(), "score": float(probability)})
        results.append(candidates)
    return results


def analyse(doc_text: str, terms: list[str]) -> tuple[list[str], list[dict]]:
    """Return ``(vulnerabilities, top_candidates)`` for a document's text.

    Uses SecureBERT when available and falls back to corpus/frequency ranking.
    """
    loaded = load_model()
    if loaded is not None:
        tokenizer, model = loaded
        try:
            predictions: list[list[dict]] = []
            for chunk in ta.create_mask(ta.create_text_chunks(doc_text, 512), terms):
                for token_chunk in _token_chunks(tokenizer, chunk):
                    predictions.extend(predict_mask(token_chunk, tokenizer, model, topk=10))
            vulnerabilities, top_candidates = ta.generate_vulnerabilities(predictions, terms)
            # If the model inferred nothing useful, promote corpus terms found in the doc.
            if not vulnerabilities:
                vulnerabilities = ta.extract_corpus_hits(doc_text, terms, top_n=10)
            if not top_candidates:
                top_candidates = ta.extract_fallback_candidates(doc_text, terms, top_n=10)
            return vulnerabilities, top_candidates
        except Exception:  # pragma: no cover - model runtime errors
            logger.exception("SecureBERT inference failed; using fallback ranking")

    return (
        ta.extract_corpus_hits(doc_text, terms, top_n=10),
        ta.extract_fallback_candidates(doc_text, terms, top_n=10),
    )
