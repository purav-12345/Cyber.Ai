"""Streaming chat with saved sessions (feature 19)."""

from __future__ import annotations

import json
from collections.abc import Iterator

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.auth import Principal
from app.ratelimit import rate_limit
from app.services import chat

router = APIRouter(prefix="/chat", tags=["chat"], dependencies=[Depends(rate_limit)])


class NewSession(BaseModel):
    title: str | None = Field(default=None, max_length=120)


class Message(BaseModel):
    content: str = Field(min_length=2, max_length=1000)
    k: int = Field(default=3, ge=1, le=10)


def _not_found(exc: Exception) -> HTTPException:
    return HTTPException(status_code=404, detail="Unknown chat session")


@router.post("/sessions")
async def create(body: NewSession, principal: Principal = Depends(rate_limit)) -> dict:
    return chat.create_session(principal.tenant_id, principal.user_id, body.title)


@router.get("/sessions")
async def sessions(principal: Principal = Depends(rate_limit)) -> list[dict]:
    return chat.list_sessions(principal.tenant_id, principal.user_id)


@router.get("/sessions/{session_id}")
async def get_session(session_id: str, principal: Principal = Depends(rate_limit)) -> dict:
    try:
        return chat.messages(principal.tenant_id, principal.user_id, session_id)
    except chat.NotFound as exc:
        raise _not_found(exc) from exc


@router.delete("/sessions/{session_id}")
async def delete_session(session_id: str, principal: Principal = Depends(rate_limit)) -> dict:
    try:
        chat.delete_session(principal.tenant_id, principal.user_id, session_id)
    except chat.NotFound as exc:
        raise _not_found(exc) from exc
    return {"deleted": session_id}


def _sse(events: Iterator[tuple[str, dict]]) -> Iterator[str]:
    for event, data in events:
        yield f"event: {event}\ndata: {json.dumps(data)}\n\n"


@router.post("/sessions/{session_id}/messages")
def send(session_id: str, body: Message, principal: Principal = Depends(rate_limit)) -> StreamingResponse:
    """Answer as server-sent events: ``citations``, ``token`` (repeated), then ``done`` with timings."""
    events = chat.answer_stream(principal.tenant_id, principal.user_id, session_id, body.content, body.k)
    try:
        first = next(events)  # checks the session before the response starts
    except chat.NotFound as exc:
        raise _not_found(exc) from exc

    def stream() -> Iterator[tuple[str, dict]]:
        yield first
        yield from events

    return StreamingResponse(
        _sse(stream()),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/metrics")
async def metrics(principal: Principal = Depends(rate_limit)) -> dict:
    return chat.metrics(principal.tenant_id)
