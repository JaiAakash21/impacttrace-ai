"""Canonical JSON serialization and SHA-256 content digest helpers."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def _default_serializer(value: Any) -> Any:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise ValueError("Naive datetime values are not permitted in canonical digests.")
        return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    raise TypeError(f"Object of type {type(value).__name__} is not canonically serializable.")


def canonical_json(payload: Any) -> str:
    """Serialize payload into deterministic sorted-key compact UTF-8 JSON."""
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=_default_serializer,
    )


def sha256_digest(payload: Any) -> str:
    """Return 'sha256:<hex>' digest for any canonically serializable payload."""
    encoded = canonical_json(payload).encode("utf-8")
    return "sha256:" + hashlib.sha256(encoded).hexdigest()


def sha256_bytes(data: bytes) -> str:
    """Return 'sha256:<hex>' digest for raw bytes."""
    return "sha256:" + hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    """Return 'sha256:<hex>' digest for a file on disk."""
    hasher = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            hasher.update(chunk)
    return "sha256:" + hasher.hexdigest()
