"""Streaming chat over the organisation's documents, with saved sessions (feature 19).

Each question is answered from the passages retrieved from the tenant's
documents. The local model (the same llama.cpp model as the grader) streams
the answer token by token, citing passages as [n]; without it, the cited
passages themselves are streamed (extractive mode), so every answer stays
traceable. Sessions and messages are saved (message text encrypted at rest),
and each answer records its time to first token and total time.
"""

from __future__ import annotations

import json
import re
import time
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from statistics import median, quantiles

from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.services import crypto, knowledge

SYSTEM = (
    "You answer questions about an organisation's security documents using only the numbered passages. "
    "Answer in one to three full sentences that state what the passages say, then cite them in brackets, "
    'for example: "Remote access requires multi-factor authentication [1]." Never reply with a citation alone. '
    "If the passages do not answer the question, say that the documents do not cover it."
)
HISTORY_TURNS = 4
MAX_TOKENS = 400


class NotFound(LookupError):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


# ---------------------------------------------------------------- sessions


def create_session(tenant_id: str, user_id: str, title: str | None = None) -> dict:
    from app.models import ChatSession

    with session_scope() as session:
        s = ChatSession(id=uuid.uuid4().hex, tenant_id=tenant_id, user_id=user_id, title=(title or "New chat")[:120])
        session.add(s)
        session.flush()
        return _session_dict(s)


def _session_dict(s) -> dict:
    return {
        "id": s.id,
        "title": s.title,
        "created_at": s.created_at.isoformat(),
        "updated_at": s.updated_at.isoformat(),
    }


def _own(session, tenant_id: str, user_id: str, session_id: str):
    from app.models import ChatSession

    s = session.get(ChatSession, session_id)
    if s is None or s.tenant_id != tenant_id or s.user_id != user_id:
        raise NotFound(session_id)
    return s


def list_sessions(tenant_id: str, user_id: str) -> list[dict]:
    from app.models import ChatSession

    with session_scope() as session:
        rows = session.scalars(
            select(ChatSession)
            .where(ChatSession.tenant_id == tenant_id, ChatSession.user_id == user_id)
            .order_by(ChatSession.updated_at.desc())
        )
        return [_session_dict(s) for s in rows]


def messages(tenant_id: str, user_id: str, session_id: str) -> dict:
    from app.models import ChatMessage

    with session_scope() as session:
        s = _own(session, tenant_id, user_id, session_id)
        rows = session.scalars(select(ChatMessage).where(ChatMessage.session_id == s.id).order_by(ChatMessage.id))
        return {
            **_session_dict(s),
            "messages": [
                {
                    "role": m.role,
                    "content": crypto.decrypt(m.content_encrypted).decode(),
                    "citations": json.loads(m.citations_json),
                    "mode": m.mode,
                    "first_token_ms": m.first_token_ms,
                    "total_ms": m.total_ms,
                }
                for m in rows
            ],
        }


def delete_session(tenant_id: str, user_id: str, session_id: str) -> None:
    from app.models import ChatMessage

    with session_scope() as session:
        s = _own(session, tenant_id, user_id, session_id)
        for m in session.scalars(select(ChatMessage).where(ChatMessage.session_id == s.id)):
            session.delete(m)
        session.delete(s)


# ---------------------------------------------------------------- answering


def _llm_tokens(question: str, passages: list[str], history: list[dict]) -> Iterator[str]:
    from app.services import injection
    from app.services.grading import local_llm
    from app.services.redaction import redact_text

    model = local_llm.load_model()  # raises LocalLLMUnavailable
    # Feature 22: passages that try to instruct the model are withheld; the rest are spotlighted as data.
    shown, _ = injection.guard_passages(passages)
    context = "\n\n".join(f"[{i}] {injection.wrap(p)}" for i, p in enumerate(shown, start=1))
    msgs = [{"role": "system", "content": f"{SYSTEM} {injection.system_note()}".strip()}]
    msgs += [{"role": m["role"], "content": redact_text(m["content"])} for m in history[-2 * HISTORY_TURNS :]]
    msgs.append({"role": "user", "content": f"Passages:\n{context}\n\nQuestion: {redact_text(question)}"})

    def raw() -> Iterator[str]:
        from app import telemetry

        with telemetry.stage("llm.chat", current=False) as span, local_llm._lock:
            started, n = time.perf_counter(), 0
            prompt_tokens = telemetry.count_tokens(model, [m["content"] for m in msgs])
            for chunk in model.create_chat_completion(
                messages=msgs, stream=True, temperature=0.2, max_tokens=MAX_TOKENS
            ):
                token = chunk["choices"][0]["delta"].get("content")
                if token:
                    n += 1
                    yield token
            telemetry.record_llm(span, local_llm.model_name(), prompt_tokens, n, time.perf_counter() - started)

    yield from injection.filter_stream(raw(), shown)


def _extractive_tokens(passages: list[str]) -> Iterator[str]:
    text = "\n\n".join(f"[{i}] {' '.join(p.split())}" for i, p in enumerate(passages, start=1))
    yield from re.findall(r"\S+\s*", text)


def answer_stream(
    tenant_id: str, user_id: str, session_id: str, question: str, k: int = 3
) -> Iterator[tuple[str, dict]]:
    """Yield (event, data): ``citations``, then ``token`` events, then ``done`` with timings."""
    from app.models import ChatMessage, ChatSession

    started = time.perf_counter()
    with session_scope() as session:
        s = _own(session, tenant_id, user_id, session_id)
        history = [
            {"role": m.role, "content": crypto.decrypt(m.content_encrypted).decode()}
            for m in session.scalars(select(ChatMessage).where(ChatMessage.session_id == s.id).order_by(ChatMessage.id))
        ]
        session.add(ChatMessage(session_id=s.id, role="user", content_encrypted=crypto.encrypt(question.encode())))
        if not history:
            s.title = question[:120]
    hits = knowledge.search(tenant_id, question, k=k)
    citations = [h.chunk.citation() for h in hits]
    yield "citations", {"citations": citations}

    parts: list[str] = []
    first_ms = None
    if not hits:
        mode, tokens = "none", iter(["No relevant passages were found in your documents."])
    else:
        passages = [h.chunk.text for h in hits]
        mode, tokens = "extractive", _extractive_tokens(passages)
        if get_settings().enable_chat_llm:
            from app.services.grading.local_llm import LocalLLMUnavailable

            try:
                llm_tokens = _llm_tokens(question, passages, history)
                first = next(llm_tokens)
                mode = "llm"
                tokens = _chain(first, llm_tokens)
            except (LocalLLMUnavailable, StopIteration):
                pass
    for token in tokens:
        if first_ms is None:
            first_ms = 1000 * (time.perf_counter() - started)
        parts.append(token)
        yield "token", {"text": token}
    total_ms = 1000 * (time.perf_counter() - started)
    content = "".join(parts).strip()
    with session_scope() as session:
        session.add(
            ChatMessage(
                session_id=session_id,
                role="assistant",
                content_encrypted=crypto.encrypt(content.encode()),
                citations_json=json.dumps(citations),
                mode=mode,
                first_token_ms=round(first_ms or total_ms, 1),
                total_ms=round(total_ms, 1),
            )
        )
        s = session.get(ChatSession, session_id)
        s.updated_at = _now()
    yield "done", {"mode": mode, "first_token_ms": round(first_ms or total_ms, 1), "total_ms": round(total_ms, 1)}


def _chain(first: str, rest: Iterator[str]) -> Iterator[str]:
    yield first
    yield from rest


def metrics(tenant_id: str) -> dict:
    """Time to first token and total time (median, p95) over this organisation's answers."""
    from app.models import ChatMessage, ChatSession

    with session_scope() as session:
        rows = session.execute(
            select(ChatMessage.first_token_ms, ChatMessage.total_ms, ChatMessage.mode)
            .join(ChatSession, ChatSession.id == ChatMessage.session_id)
            .where(ChatSession.tenant_id == tenant_id, ChatMessage.role == "assistant")
        ).all()

    def stats(xs: list[float]) -> dict:
        if not xs:
            return {"median": None, "p95": None}
        return {"median": round(median(xs), 1), "p95": round(quantiles(xs, n=20)[-1] if len(xs) > 1 else xs[0], 1)}

    return {
        "answers": len(rows),
        "by_mode": {m: sum(r[2] == m for r in rows) for m in ("llm", "extractive", "none")},
        "first_token_ms": stats([r[0] for r in rows if r[0] is not None]),
        "total_ms": stats([r[1] for r in rows if r[1] is not None]),
    }
