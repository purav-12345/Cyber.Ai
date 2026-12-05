"""In-process state shared between requests (to be replaced by a database)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class _Store:
    # Text chunks of the most recently uploaded document.
    parser_output: list[dict] | None = None


store = _Store()
