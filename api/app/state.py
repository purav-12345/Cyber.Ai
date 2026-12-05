"""In-process per-tenant state (to be replaced by database-backed storage)."""

from __future__ import annotations

import threading

_lock = threading.Lock()
_parser_output: dict[str, list[dict]] = {}


def set_parser_output(tenant_id: str, chunks: list[dict]) -> None:
    with _lock:
        _parser_output[tenant_id] = chunks


def get_parser_output(tenant_id: str) -> list[dict]:
    with _lock:
        return list(_parser_output.get(tenant_id, []))


def reset() -> None:
    with _lock:
        _parser_output.clear()
