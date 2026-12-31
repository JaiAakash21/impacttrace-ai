"""Single-instance deployment supervisor for API and durable worker.

The two processes share a persistent evidence directory and PostgreSQL. Larger
deployments use the separate Compose services and the existing object store.
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path


def deployment_environment(source: dict[str, str]) -> dict[str, str]:
    env = dict(source)
    url = env.get("PUBLIC_BASE_URL") or env.get("RENDER_EXTERNAL_URL", "")
    if not url.startswith("https://"):
        raise ValueError("A public HTTPS origin is required for the connected deployment")
    required = ["DATABASE_URL", "SESSION_SECRET", "GITHUB_APP_ID", "GITHUB_PRIVATE_KEY",
                "GITHUB_WEBHOOK_SECRET", "GITHUB_CLIENT_ID", "GITHUB_CLIENT_SECRET", "GEMINI_API_KEY"]
    missing = [key for key in required if not env.get(key)]
    if missing:
        raise ValueError("Missing deployment settings: " + ", ".join(missing))
    if len(env["SESSION_SECRET"]) < 32:
        raise ValueError("SESSION_SECRET must have at least 32 characters")
    if env["DATABASE_URL"].startswith("postgres://"):
        env["DATABASE_URL"] = env["DATABASE_URL"].replace("postgres://", "postgresql+psycopg2://", 1)
    if not env["DATABASE_URL"].startswith("postgresql"):
        raise ValueError("The connected submission deployment requires PostgreSQL")
    url = url.rstrip("/")
    env.update({
        "EXECUTION_MODE": "connected_github", "ENABLE_DEMO_MODE": "false", "AUTH_ALLOW_LOCAL_DEV_LOGIN": "false",
        "FRONTEND_URL": url, "CORS_ORIGINS": url,
        "GITHUB_OAUTH_REDIRECT_URL": url + "/v1/auth/github/callback",
        "MODEL_PROVIDER": "gemini",
    })
    return env


def main() -> int:
    env = deployment_environment(dict(os.environ))
    evidence = Path(env.get("LOCAL_ARTIFACT_DIR", "/var/data/evidence"))
    evidence.mkdir(parents=True, exist_ok=True)
    # Render disks may initially be owned by root. Drop privileges before any
    # migration, application, model, or repository-related work.
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        import pwd
        account = pwd.getpwnam("impacttrace")
        os.chown(evidence, account.pw_uid, account.pw_gid)
        os.setgroups([])
        os.setgid(account.pw_gid)
        os.setuid(account.pw_uid)
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], env=env, check=True)
    stopping = False

    def stop(_signal, _frame):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    children = []
    try:
        children.append(subprocess.Popen([sys.executable, "-m", "uvicorn", "apps.api.main:app",
            "--host", "0.0.0.0", "--port", env.get("PORT", "10000")], env=env))
        children.append(subprocess.Popen([sys.executable, "-m", "apps.worker.main"], env=env))
        while not stopping and all(child.poll() is None for child in children):
            time.sleep(0.5)
        return 0 if stopping else 1
    finally:
        for child in children:
            if child.poll() is None:
                child.terminate()
        for child in children:
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


if __name__ == "__main__":
    raise SystemExit(main())
