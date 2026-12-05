"""Validated, size-limited, encrypted storage of uploaded documents."""

from __future__ import annotations

import re
import shutil
import tempfile
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from fastapi import HTTPException, UploadFile, status

from app.auth import Principal
from app.config import get_settings
from app.services import crypto

CHUNK_SIZE = 1024 * 1024


class UploadTooLarge(Exception):
    pass


def _is_text(data: bytes) -> bool:
    if b"\x00" in data[:4096]:
        return False
    try:
        data[:4096].decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


# extension -> predicate on the first bytes of the file
_SIGNATURES = {
    ".pdf": lambda b: b.startswith(b"%PDF-"),
    ".docx": lambda b: b.startswith(b"PK\x03\x04"),
    ".xlsx": lambda b: b.startswith(b"PK\x03\x04"),
    ".png": lambda b: b.startswith(b"\x89PNG\r\n\x1a\n"),
    ".jpg": lambda b: b.startswith(b"\xff\xd8\xff"),
    ".jpeg": lambda b: b.startswith(b"\xff\xd8\xff"),
    ".txt": _is_text,
    ".md": _is_text,
    ".csv": _is_text,
}
DOCUMENT_TYPES = frozenset(_SIGNATURES)
PDF_ONLY = frozenset({".pdf"})
CSV_ONLY = frozenset({".csv"})


@dataclass(frozen=True)
class StoredUpload:
    id: str
    original_name: str
    extension: str
    size: int
    path: Path  # encrypted file


def read_limited(stream: BinaryIO, max_bytes: int) -> bytes:
    """Read at most ``max_bytes`` from ``stream`` in chunks; raise if larger."""
    buffer = bytearray()
    while chunk := stream.read(CHUNK_SIZE):
        buffer.extend(chunk)
        if len(buffer) > max_bytes:
            raise UploadTooLarge
    return bytes(buffer)


def safe_display_name(filename: str | None) -> str:
    """Basename with unsafe characters removed (for display and logs only)."""
    name = Path((filename or "").replace("\\", "/")).name
    name = re.sub(r"[^A-Za-z0-9._ -]", "_", name).strip(" .")
    return name[:120] or "document"


async def read_validated(file: UploadFile, allowed: frozenset[str] = DOCUMENT_TYPES) -> tuple[str, str, bytes]:
    """Return ``(display_name, extension, content)`` after type and size checks."""
    name = safe_display_name(file.filename)
    extension = Path(name).suffix.lower()
    if extension not in allowed:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            f"Unsupported file type. Allowed: {', '.join(sorted(allowed))}",
        )
    try:
        content = read_limited(file.file, get_settings().max_upload_bytes)
    except UploadTooLarge as exc:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            f"File exceeds {get_settings().max_upload_mb} MB",
        ) from exc
    if not _SIGNATURES[extension](content):
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "File content does not match its type")
    return name, extension, content


def tenant_dir(principal: Principal, *parts: str) -> Path:
    path = get_settings().data_dir / "tenants" / principal.tenant_key
    for part in parts:
        path = path / part
    path.mkdir(parents=True, exist_ok=True)
    return path


def store(principal: Principal, name: str, extension: str, content: bytes) -> StoredUpload:
    """Encrypt and store a validated upload under a server-generated name."""
    upload_id = uuid.uuid4().hex
    path = tenant_dir(principal, "uploads") / f"{upload_id}{extension}.enc"
    path.write_bytes(crypto.encrypt(content))
    return StoredUpload(id=upload_id, original_name=name, extension=extension, size=len(content), path=path)


@contextmanager
def plaintext_copy(upload: StoredUpload) -> Iterator[tuple[Path, str]]:
    """Decrypt to a private temporary directory for parsers; delete afterwards."""
    folder = Path(tempfile.mkdtemp(prefix="cyberai-"))
    try:
        filename = f"{upload.id}{upload.extension}"
        (folder / filename).write_bytes(crypto.decrypt(upload.path.read_bytes()))
        yield folder, filename
    finally:
        shutil.rmtree(folder, ignore_errors=True)
