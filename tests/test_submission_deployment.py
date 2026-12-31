"""Verify same-origin routing and fail-closed connected deployment settings."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from apps.api.config import ApiSettings
from apps.api.main import create_app
from ops.start_submission import deployment_environment


def test_spa_deep_links_preserve_api_and_asset_404s(tmp_path: Path):
    frontend = tmp_path / "console"
    frontend.mkdir()
    (frontend / "index.html").write_text("<html>Built console</html>")
    settings = ApiSettings(database_url=f"sqlite:///{tmp_path / 'routing.db'}", console_dist=frontend,
                           enable_demo_mode=False, allow_local_dev_login=False)
    with TestClient(create_app(settings=settings, auto_seed_demo=False)) as client:
        assert client.get("/").text == "<html>Built console</html>"
        assert client.get("/runs/example/verify").text == "<html>Built console</html>"
        assert client.get("/health").headers["content-type"].startswith("application/json")
        assert client.get("/v1/not-a-real-endpoint").status_code == 404
        assert client.get("/assets/missing.js").status_code == 404


def test_submission_settings_require_secrets_and_disable_local_privileges():
    required = ["GITHUB_APP_ID", "GITHUB_PRIVATE_KEY", "GITHUB_WEBHOOK_SECRET",
                "GITHUB_CLIENT_ID", "GITHUB_CLIENT_SECRET", "GEMINI_API_KEY"]
    source = {key: "test-only-value" for key in required}
    source.update({"SESSION_SECRET": "test-only-secret-" * 3, "DATABASE_URL": "postgres://test:example@db/impacttrace",
                   "RENDER_EXTERNAL_URL": "https://impacttrace.example", "ENABLE_DEMO_MODE": "true",
                   "AUTH_ALLOW_LOCAL_DEV_LOGIN": "true"})
    env = deployment_environment(source)
    assert env["DATABASE_URL"].startswith("postgresql+psycopg2://")
    assert env["EXECUTION_MODE"] == "connected_github"
    assert env["ENABLE_DEMO_MODE"] == env["AUTH_ALLOW_LOCAL_DEV_LOGIN"] == "false"
    assert env["MODEL_PROVIDER"] == "gemini"
    assert env["FRONTEND_URL"] == env["CORS_ORIGINS"] == "https://impacttrace.example"
    assert env["GITHUB_OAUTH_REDIRECT_URL"] == "https://impacttrace.example/v1/auth/github/callback"
    source.pop("GEMINI_API_KEY")
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        deployment_environment(source)
