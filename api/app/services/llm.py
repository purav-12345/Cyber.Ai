"""Lazy wrappers around llmware (parsing, reranking, local LLM prompting).

llmware and its models are optional (``requirements-ml.txt``). Every function
raises :class:`LLMUnavailable` when they cannot be used so the API can return a
clear 503 instead of crashing at import time.
"""

from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.config import get_settings

logger = logging.getLogger(__name__)

RERANKER_MODEL = "jina-reranker-turbo"
PROMPT_MODEL = "bling-phi-3-gguf"


class LLMUnavailable(RuntimeError):
    """Raised when llmware or its models are not available."""


def _llmware():
    if not get_settings().enable_llm:
        raise LLMUnavailable("LLM features are disabled (ENABLE_LLM=0)")
    try:
        import llmware  # noqa: F401
    except Exception as exc:  # pragma: no cover - optional dependency
        raise LLMUnavailable("llmware is not installed; install requirements-ml.txt") from exc


def parse_file(folder: Path, filename: str) -> list[dict]:
    """Parse a document into text chunks with metadata."""
    _llmware()
    from llmware.parsers import Parser

    return Parser().parse_one(str(folder), filename, save_history=False)


@lru_cache(maxsize=1)
def load_reranker_model() -> Any:
    """Load the reranker model used in the RAG process."""
    _llmware()
    from llmware.models import ModelCatalog

    return ModelCatalog().load_model(RERANKER_MODEL)


@lru_cache(maxsize=1)
def load_prompt_model() -> Any:
    """Load the local model used for fact-based question answering."""
    _llmware()
    from llmware.prompts import Prompt

    return Prompt().load_model(PROMPT_MODEL, temperature=0.0, sample=False)


def get_rag_response(prompt: str, sources: list[dict]) -> str:
    """Answer ``prompt`` using the top reranked ``sources`` as context."""
    prompter = load_prompt_model()
    if len(sources) > 3:
        output = load_reranker_model().inference(prompt, sources, top_n=10, relevance_threshold=0.25)
    else:
        output = [{**entry, "rerank_score": 0.0} for entry in sources]
    output = output[:3]

    if output:
        prompter.add_source_query_results(output)
    try:
        responses = prompter.prompt_with_source(prompt, prompt_name="default_with_context")
    finally:
        prompter.clear_source_materials()
    return responses[0]["llm_response"] if responses else "No response found."


def generate_follow_up_question(reason: str, sources: list[dict] | None = None) -> str:
    """Generate a follow-up question for a negative answer."""
    prompt = f"Generate a follow-up question based on the fact that: {reason}"
    return get_rag_response(prompt, sources or [])


def summarize_document(folder: Path, filename: str) -> Any:
    """Summarise a document with llmware's function-calling summariser."""
    _llmware()
    from llmware.prompts import Prompt

    return Prompt().summarize_document_fc(str(folder), filename, text_only=True)
