"""Structured JSON logging with context correlation and secret scrubbing."""

from __future__ import annotations

import json
import logging
import re
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)
run_id_var: ContextVar[str | None] = ContextVar("run_id", default=None)

_SECRET_PATTERNS = [
    re.compile(r"(Bearer\s+)[A-Za-z0-9._\-+/=]{8,}", re.IGNORECASE),
    re.compile(r"(gh[pousr]_[A-Za-z0-9]{16,})"),
    re.compile(r"(AIza[0-9A-Za-z\-_]{20,})"),
    re.compile(r"(sk-[A-Za-z0-9\-_]{16,})"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"((?:api[_-]?key|secret|password|token|authorization)\s*[:=]\s*['\"]?)([^\s'\",;}]+)", re.IGNORECASE),
]


def scrub_secrets(text: str) -> str:
    """Remove likely credentials and tokens from log or error text."""
    result = text
    for idx, pattern in enumerate(_SECRET_PATTERNS):
        if idx in (0, 5):
            result = pattern.sub(r"\1[REDACTED]", result)
        else:
            result = pattern.sub("[REDACTED]", result)
    return result


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            "level": record.levelname,
            "logger": record.name,
            "message": scrub_secrets(record.getMessage()),
        }
        req_id = request_id_var.get()
        r_id = run_id_var.get()
        if req_id:
            payload["request_id"] = req_id
        if r_id:
            payload["run_id"] = r_id
        extra_fields = getattr(record, "fields", None)
        if isinstance(extra_fields, dict):
            payload["fields"] = {k: scrub_secrets(str(v)) if isinstance(v, str) else v for k, v in extra_fields.items()}
        if record.exc_info:
            payload["exception"] = scrub_secrets(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(level: str = "INFO", json_logs: bool = True) -> None:
    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    if not root.handlers:
        handler = logging.StreamHandler()
        root.addHandler(handler)
    for handler in root.handlers:
        if json_logs:
            handler.setFormatter(JsonFormatter())
        else:
            handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
