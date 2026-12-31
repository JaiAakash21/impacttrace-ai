"""Environment-backed API configuration."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class ApiSettings:
    console_dist: Path | None = field(default_factory=lambda: Path(os.environ["CONSOLE_DIST"]) if os.environ.get("CONSOLE_DIST") else None)
    database_url: str = field(default_factory=lambda: os.environ.get("DATABASE_URL", "sqlite:///./artifacts/impacttrace.db"))
    execution_mode: str = field(default_factory=lambda: os.environ.get("EXECUTION_MODE", "controlled_local"))
    cors_origins: tuple[str, ...] = field(
        default_factory=lambda: tuple(
            o.strip()
            for o in os.environ.get("CORS_ORIGINS", "http://127.0.0.1:5174,http://localhost:5174,http://127.0.0.1:5173").split(",")
            if o.strip()
        )
    )
    session_secret: str = field(default_factory=lambda: os.environ.get("SESSION_SECRET", "local-dev-ephemeral-secret"))
    session_ttl_hours: int = field(default_factory=lambda: int(os.environ.get("SESSION_TTL_HOURS", "24")))
    allow_local_dev_login: bool = field(
        default_factory=lambda: os.environ.get("AUTH_ALLOW_LOCAL_DEV_LOGIN", "true").lower() == "true"
    )
    enable_demo_mode: bool = field(
        default_factory=lambda: os.environ.get("ENABLE_DEMO_MODE", "true").lower() == "true"
    )
    github_app_id: str = field(default_factory=lambda: os.environ.get("GITHUB_APP_ID", ""))
    github_app_slug: str = field(default_factory=lambda: os.environ.get("GITHUB_APP_SLUG", "impacttrace-ai"))
    github_private_key: str = field(default_factory=lambda: os.environ.get("GITHUB_PRIVATE_KEY", ""))
    github_webhook_secret: str = field(default_factory=lambda: os.environ.get("GITHUB_WEBHOOK_SECRET", ""))
    github_client_id: str = field(default_factory=lambda: os.environ.get("GITHUB_CLIENT_ID", ""))
    github_client_secret: str = field(default_factory=lambda: os.environ.get("GITHUB_CLIENT_SECRET", ""))
    github_oauth_redirect_url: str = field(
        default_factory=lambda: os.environ.get("GITHUB_OAUTH_REDIRECT_URL", "http://127.0.0.1:8000/v1/auth/github/callback")
    )
    github_api_base_url: str = field(default_factory=lambda: os.environ.get("GITHUB_API_BASE_URL", "https://api.github.com"))
    github_oauth_base_url: str = field(default_factory=lambda: os.environ.get("GITHUB_OAUTH_BASE_URL", "https://github.com"))
    frontend_url: str = field(default_factory=lambda: os.environ.get("FRONTEND_URL", "http://127.0.0.1:5174"))
    github_oidc_issuer: str = field(
        default_factory=lambda: os.environ.get("GITHUB_OIDC_ISSUER", "https://token.actions.githubusercontent.com")
    )
    github_oidc_audience: str = field(
        default_factory=lambda: os.environ.get("GITHUB_OIDC_AUDIENCE", "impacttrace-ai")
    )

    @property
    def connected_mode(self) -> bool:
        return self.execution_mode == "connected_github"

    @property
    def effective_allow_dev_login(self) -> bool:
        return self.allow_local_dev_login and not self.connected_mode

    @property
    def effective_enable_demo_mode(self) -> bool:
        return self.enable_demo_mode and not self.connected_mode
    model_provider: str = field(default_factory=lambda: os.environ.get("MODEL_PROVIDER", "none"))
    model_name: str = field(default_factory=lambda: os.environ.get("MODEL_NAME", "gemini-2.5-flash-lite"))
    gemini_api_key: str = field(default_factory=lambda: os.environ.get("GEMINI_API_KEY", ""))
    openai_base_url: str = field(default_factory=lambda: os.environ.get("OPENAI_COMPAT_BASE_URL", ""))
    openai_api_key: str = field(default_factory=lambda: os.environ.get("OPENAI_COMPAT_API_KEY", ""))
    artifact_backend: str = field(default_factory=lambda: os.environ.get("ARTIFACT_STORAGE_BACKEND", "local"))
    local_artifact_dir: Path = field(default_factory=lambda: Path(os.environ.get("LOCAL_ARTIFACT_DIR", "./artifacts/local-storage")))
    artifact_max_bytes: int = field(default_factory=lambda: int(os.environ.get("ARTIFACT_MAX_BYTES", str(25 * 1024 * 1024))))
    s3_bucket: str = field(default_factory=lambda: os.environ.get("OBJECT_STORAGE_BUCKET", ""))
    s3_endpoint: str = field(default_factory=lambda: os.environ.get("OBJECT_STORAGE_ENDPOINT", ""))
    s3_region: str = field(default_factory=lambda: os.environ.get("OBJECT_STORAGE_REGION", "auto"))
    s3_access_key: str = field(default_factory=lambda: os.environ.get("OBJECT_STORAGE_ACCESS_KEY_ID", ""))
    s3_secret_key: str = field(default_factory=lambda: os.environ.get("OBJECT_STORAGE_SECRET_ACCESS_KEY", ""))
