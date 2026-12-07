"""Encryption at rest for stored documents (Fernet: AES-128-CBC + HMAC-SHA256)."""

from __future__ import annotations

import logging
import os
from functools import lru_cache

from cryptography.fernet import Fernet

from app.config import get_settings

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _fernet() -> Fernet:
    settings = get_settings()
    key = settings.data_encryption_key
    if not key:
        # Development fallback: a random key persisted next to the data with 0600 permissions.
        key_file = settings.data_dir / ".data_encryption_key"
        if not key_file.exists():
            logger.warning("DATA_ENCRYPTION_KEY not set; generating a local development key at %s", key_file)
            fd = os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(Fernet.generate_key())
        key = key_file.read_text().strip()
    return Fernet(key.encode() if isinstance(key, str) else key)


def key_available() -> bool:
    """Whether this process can decrypt what another process encrypted (a configured key or the shared dev key)."""
    settings = get_settings()
    return bool(settings.data_encryption_key) or (settings.data_dir / ".data_encryption_key").exists()


def reset() -> None:
    _fernet.cache_clear()


def encrypt(data: bytes) -> bytes:
    return _fernet().encrypt(data)


def decrypt(token: bytes) -> bytes:
    return _fernet().decrypt(token)
