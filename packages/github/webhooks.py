"""GitHub webhook signature verification and safe event parsing."""

from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass
from typing import Any

from packages.contracts.digest import sha256_bytes


class WebhookVerificationError(ValueError):
    """Raised on missing/invalid signature or malformed webhook payload."""


@dataclass(frozen=True)
class WebhookEvent:
    event_name: str
    delivery_id: str
    action: str | None
    installation_id: int | None
    repository_id: int | None
    repository_full_name: str | None
    pull_request_number: int | None
    base_sha: str | None
    head_sha: str | None
    is_fork: bool
    payload_digest: str
    raw_payload: dict[str, Any]


def verify_webhook_signature(body: bytes, signature_header: str | None, secret: str) -> None:
    """Validate X-Hub-Signature-256 using constant-time HMAC-SHA256 comparison."""
    if not secret:
        raise WebhookVerificationError("Webhook secret is not configured.")
    if not signature_header or not signature_header.startswith("sha256="):
        raise WebhookVerificationError("Missing or malformed X-Hub-Signature-256 header.")
    expected = "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature_header):
        raise WebhookVerificationError("Webhook signature verification failed.")


def parse_webhook_event(event_name: str, delivery_id: str, body: bytes) -> WebhookEvent:
    if not delivery_id.strip():
        raise WebhookVerificationError("Missing X-GitHub-Delivery header.")
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise WebhookVerificationError(f"Malformed JSON webhook payload: {exc}") from exc
    if not isinstance(payload, dict):
        raise WebhookVerificationError("Webhook payload must be a JSON object.")

    installation = payload.get("installation") or {}
    repo = payload.get("repository") or {}
    pr = payload.get("pull_request") or {}
    base = pr.get("base") or {}
    head = pr.get("head") or {}
    head_repo = head.get("repo") or {}
    base_repo = base.get("repo") or {}
    is_fork = bool(
        head_repo.get("fork")
        or (head_repo.get("id") and base_repo.get("id") and head_repo.get("id") != base_repo.get("id"))
    )

    return WebhookEvent(
        event_name=event_name,
        delivery_id=delivery_id,
        action=payload.get("action"),
        installation_id=int(installation["id"]) if "id" in installation and installation["id"] is not None else None,
        repository_id=int(repo["id"]) if "id" in repo and repo["id"] is not None else None,
        repository_full_name=repo.get("full_name"),
        pull_request_number=int(pr["number"]) if "number" in pr and pr["number"] is not None else None,
        base_sha=base.get("sha"),
        head_sha=head.get("sha"),
        is_fork=is_fork,
        payload_digest=sha256_bytes(body),
        raw_payload=payload,
    )
