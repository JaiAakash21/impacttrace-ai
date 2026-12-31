"""Standalone worker daemon loop."""

from __future__ import annotations

import os
import socket
import time
from pathlib import Path

from apps.worker.orchestrator import process_one_job
from apps.worker.publisher import publish_pending_outbox
from db import create_db_engine, create_session_factory
from packages.agents import AgentBudget, build_model_adapter
from packages.evidence import build_artifact_store
from packages.github.app_client import GitHubAppClient
from packages.observability import configure_logging, get_logger

logger = get_logger("impacttrace.worker.main")


def main() -> None:
    configure_logging(
        level=os.environ.get("LOG_LEVEL", "INFO"),
        json_logs=os.environ.get("LOG_JSON", "true").lower() == "true",
    )
    engine = create_db_engine()
    session_factory = create_session_factory(engine)
    store = build_artifact_store(
        engine=engine,
        backend=os.environ.get("ARTIFACT_STORAGE_BACKEND", "local"),
        local_dir=Path(os.environ.get("LOCAL_ARTIFACT_DIR", "./artifacts/local-storage")),
        max_bytes=int(os.environ.get("ARTIFACT_MAX_BYTES", str(25 * 1024 * 1024))),
        bucket=os.environ.get("OBJECT_STORAGE_BUCKET", ""),
        endpoint_url=os.environ.get("OBJECT_STORAGE_ENDPOINT", ""),
        region=os.environ.get("OBJECT_STORAGE_REGION", "auto"),
        access_key_id=os.environ.get("OBJECT_STORAGE_ACCESS_KEY_ID", ""),
        secret_access_key=os.environ.get("OBJECT_STORAGE_SECRET_ACCESS_KEY", ""),
    )
    adapter = build_model_adapter(
        provider=os.environ.get("MODEL_PROVIDER", "none"),
        model_name=os.environ.get("MODEL_NAME", "gemini-2.5-flash-lite"),
        gemini_api_key=os.environ.get("GEMINI_API_KEY", ""),
        openai_base_url=os.environ.get("OPENAI_COMPAT_BASE_URL", ""),
        openai_api_key=os.environ.get("OPENAI_COMPAT_API_KEY", ""),
    )
    budget = AgentBudget(
        max_model_calls=int(os.environ.get("MODEL_BUDGET_MAX_CALLS", "8")),
        max_probe_rounds=int(os.environ.get("MODEL_BUDGET_MAX_ROUNDS", "3")),
        max_input_tokens=int(os.environ.get("MODEL_BUDGET_MAX_INPUT_TOKENS", "30000")),
        max_output_tokens=int(os.environ.get("MODEL_BUDGET_MAX_OUTPUT_TOKENS", "4000")),
        max_extra_scenario_pairs=int(os.environ.get("MODEL_BUDGET_MAX_EXTRA_SCENARIO_PAIRS", "6")),
        model_call_timeout_seconds=float(os.environ.get("MODEL_CALL_TIMEOUT_SECONDS", "20")),
    )
    github = GitHubAppClient(
        app_id=os.environ.get("GITHUB_APP_ID", ""),
        private_key_pem=os.environ.get("GITHUB_PRIVATE_KEY", ""),
        api_base_url=os.environ.get("GITHUB_API_BASE_URL", "https://api.github.com"),
    )
    worker_id = f"{socket.gethostname()}-{os.getpid()}"
    poll_s = float(os.environ.get("WORKER_POLL_INTERVAL_SECONDS", "1.0"))
    lease_s = int(os.environ.get("WORKER_LEASE_SECONDS", "60"))
    max_conc = int(os.environ.get("WORKER_MAX_CONCURRENCY_PER_REPO", "1"))
    logger.info(f"ImpactTrace worker started: {worker_id}, model={adapter.model_identifier}")
    while True:
        try:
            did_work = process_one_job(
                session_factory,
                worker_id=worker_id,
                artifact_store=store,
                model_adapter=adapter,
                budget=budget,
                lease_seconds=lease_s,
                max_concurrency_per_repo=max_conc,
                github_client=github,
            )
            if github.is_configured:
                with session_factory() as publication_session:
                    publish_pending_outbox(publication_session, github)
            if not did_work:
                time.sleep(poll_s)
        except KeyboardInterrupt:
            logger.info("Worker shutting down cleanly.")
            break
        except Exception as exc:  # noqa: BLE001
            logger.exception(f"Unexpected worker loop error: {exc}")
            time.sleep(poll_s)


if __name__ == "__main__":
    main()
