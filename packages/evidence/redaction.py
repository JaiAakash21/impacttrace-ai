"""Sensitive data redaction before artifact persistence or authorized model calls."""

from __future__ import annotations

import re
from typing import Any

from packages.observability.logging import scrub_secrets

_SENSITIVE_KEY_RE = re.compile(
    r"(token|secret|password|authorization|api[_-]?key|cookie|credential|private[_-]?key|signature|set-cookie)",
    re.IGNORECASE,
)


def redact_text(text: str) -> str:
    return scrub_secrets(text)


def redact_payload(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: ("[REDACTED]" if _SENSITIVE_KEY_RE.search(str(k)) else redact_payload(v))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [redact_payload(item) for item in value]
    if isinstance(value, str):
        return scrub_secrets(value)
    return value
