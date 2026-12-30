"""GitHub Actions OIDC JWT verification for trusted runner handoffs."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

import httpx
import jwt
from jwt import PyJWKClient


class OidcVerificationError(PermissionError):
    """Raised when a GitHub Actions OIDC token fails cryptographic or claim validation."""


@dataclass(frozen=True)
class OidcClaims:
    issuer: str
    audience: str
    repository: str
    repository_id: str | None
    workflow_ref: str
    sha: str
    run_id: str
    run_attempt: str
    jti: str | None
    expires_at: int
    raw_claims: dict[str, Any]


def verify_github_oidc_token(
    token: str,
    *,
    expected_issuer: str,
    expected_audience: str,
    expected_repository: str,
    expected_repository_id: str | None = None,
    expected_workflow_ref_prefix: str | None = None,
    expected_sha: str | None = None,
    expected_run_id: str | None = None,
    expected_run_attempt: str | None = None,
    require_jti: bool = False,
    public_key_pem: str | bytes | None = None,
    jwks_url: str | None = None,
) -> OidcClaims:
    """Verify GitHub Actions OIDC JWT signature and security-critical claims."""
    if not token:
        raise OidcVerificationError("Missing bearer OIDC token.")

    try:
        if public_key_pem is not None:
            key: Any = public_key_pem
        else:
            url = jwks_url or f"{expected_issuer.rstrip('/')}/.well-known/jwks"
            jwk_client = PyJWKClient(url)
            key = jwk_client.get_signing_key_from_jwt(token).key

        required = ["exp", "iat", "iss", "aud", "repository", "sha", "run_id"]
        if require_jti:
            required.append("jti")
        claims = jwt.decode(
            token,
            key=key,
            algorithms=["RS256"],
            audience=expected_audience,
            issuer=expected_issuer,
            options={"require": required},
        )
    except (jwt.PyJWTError, httpx.HTTPError, OSError, ValueError) as exc:
        raise OidcVerificationError(f"OIDC token verification failed: {exc}") from exc

    repo = str(claims.get("repository", ""))
    if repo.lower() != expected_repository.lower():
        raise OidcVerificationError(f"Repository mismatch: expected '{expected_repository}', got '{repo}'.")

    repo_id = str(claims["repository_id"]) if "repository_id" in claims else None
    if expected_repository_id and repo_id != expected_repository_id:
        raise OidcVerificationError(
            f"Repository ID mismatch: expected '{expected_repository_id}', got '{repo_id}'."
        )

    workflow_ref = str(claims.get("job_workflow_ref") or claims.get("workflow_ref") or "")
    if expected_workflow_ref_prefix:
        expected_path, _, expected_ref = expected_workflow_ref_prefix.partition("@")
        pinned_sha = bool(re.fullmatch(r"[0-9a-f]{40}", expected_ref))
        if pinned_sha:
            workflow_sha = str(claims.get("job_workflow_sha") or claims.get("workflow_sha") or "")
            trusted = workflow_ref == expected_workflow_ref_prefix or (
                workflow_ref.startswith(expected_path + "@") and workflow_sha == expected_ref
            )
        else:
            trusted = workflow_ref.startswith(expected_workflow_ref_prefix)
        if not trusted:
            raise OidcVerificationError("Workflow path or approved workflow revision does not match.")

    sha = str(claims.get("sha", ""))
    if expected_sha and sha != expected_sha:
        raise OidcVerificationError(f"Commit SHA mismatch: expected '{expected_sha}', got '{sha}'.")

    run_id = str(claims.get("run_id", ""))
    if expected_run_id and run_id != expected_run_id:
        raise OidcVerificationError(f"Actions run_id mismatch: expected '{expected_run_id}', got '{run_id}'.")

    run_attempt = str(claims.get("run_attempt", "1"))
    if expected_run_attempt and run_attempt != expected_run_attempt:
        raise OidcVerificationError(
            f"Actions run_attempt mismatch: expected '{expected_run_attempt}', got '{run_attempt}'."
        )

    jti = str(claims["jti"]) if claims.get("jti") else None
    if require_jti and not jti:
        raise OidcVerificationError("OIDC token missing required jti claim.")

    return OidcClaims(
        issuer=str(claims["iss"]),
        audience=str(claims["aud"]),
        repository=repo,
        repository_id=repo_id,
        workflow_ref=workflow_ref,
        sha=sha,
        run_id=run_id,
        run_attempt=run_attempt,
        jti=jti,
        expires_at=int(claims["exp"]),
        raw_claims=claims,
    )
