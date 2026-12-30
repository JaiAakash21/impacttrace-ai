"""GitHub App integration, webhook verification, OIDC verification, and repository manifests."""

from packages.github.app_client import (
    CHECK_RUN_NAME,
    GitHubAppClient,
    GitHubNotConfiguredError,
    build_check_run_payload,
)
from packages.github.manifest import (
    ImpactTraceRepoConfig,
    PreflightReport,
    parse_repo_config_yaml,
    run_preflight_checks,
)
from packages.github.oidc import (
    OidcClaims,
    OidcVerificationError,
    verify_github_oidc_token,
)
from packages.github.webhooks import (
    WebhookEvent,
    WebhookVerificationError,
    parse_webhook_event,
    verify_webhook_signature,
)

__all__ = [
    "CHECK_RUN_NAME",
    "GitHubAppClient",
    "GitHubNotConfiguredError",
    "ImpactTraceRepoConfig",
    "OidcClaims",
    "OidcVerificationError",
    "PreflightReport",
    "WebhookEvent",
    "WebhookVerificationError",
    "build_check_run_payload",
    "parse_repo_config_yaml",
    "parse_webhook_event",
    "run_preflight_checks",
    "verify_github_oidc_token",
    "verify_webhook_signature",
]
