"""ImpactTrace AI FastAPI /v1 service."""

from __future__ import annotations

import asyncio
import hashlib
import json
import secrets
import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import (
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)
from pydantic import ValidationError
from sqlalchemy import case, desc, func, or_, select, text
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from apps.api.auth import (
    AuthContext,
    create_session_token,
    require_role,
    resolve_auth_context,
)
from apps.api.config import ApiSettings
from apps.api.schemas import (
    ApprovePolicyRequest,
    CancelRunRequest,
    CreatePolicyDraftRequest,
    CreateProjectRequest,
    CreateRunRequest,
    CreateRunResponse,
    CreateWaiverRequest,
    DemoStartRequest,
    DevLoginRequest,
    LinkInstallationRequest,
    RegisterFixtureRequest,
    RegisterRepositoryRequest,
    RepoPreflightRequest,
    UpdatePolicyDraftRequest,
    VerifyRunRequest,
)
from apps.api.services.ingestion import (
    IngestionError,
    ObservationBundleSubmission,
    ingest_runner_observation_bundle,
)
from apps.api.services.runner_context import RunnerContextRequest, resolve_runner_context
from apps.api.static_console import mount_console
from apps.worker.orchestrator import drain_all_jobs
from apps.worker.publisher import publish_pending_outbox
from apps.worker.queue import append_run_event, enqueue_stage_job
from db import create_db_engine, create_session_factory
from db.models import (
    AgentExecution,
    AuditLog,
    BusinessRule,
    Consumer,
    EvidenceArtifact,
    ExecutionAttempt,
    Finding,
    Fixture,
    GitHubInstallation,
    IdempotencyRecord,
    InvestigationRun,
    OAuthState,
    Policy,
    PolicyRevision,
    Project,
    PublicationOutbox,
    RepairProposal,
    Repository,
    RuleEvaluation,
    RunEvent,
    TraceStepRecord,
    User,
    UserSession,
    VerificationRun,
    Waiver,
    WebhookDelivery,
    Workflow,
    Workspace,
    WorkspaceMembership,
)
from db.repositories.seed import DEMO_PROJECT_ID, DEMO_WORKSPACE_ID, seed_demo_workspace
from db.session import Base
from packages.agents import ModelAdapter, build_model_adapter
from packages.contracts.digest import sha256_digest
from packages.contracts.models import (
    FixtureSnapshot,
    RuleSpec,
)
from packages.contracts.models import (
    Policy as PolicyContract,
)
from packages.evidence import ArtifactStore, ArtifactStoreError, build_artifact_store
from packages.github import (
    GitHubAppClient,
    WebhookVerificationError,
    parse_repo_config_yaml,
    parse_webhook_event,
    run_preflight_checks,
    verify_webhook_signature,
)
from packages.observability import configure_logging, get_logger, metrics, request_id_var

logger = get_logger("impacttrace.api")


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _err_response(
    status: int,
    code: str,
    message: str,
    *,
    retryable: bool = False,
    field_details: dict[str, Any] | None = None,
) -> JSONResponse:
    req_id = request_id_var.get() or uuid.uuid4().hex[:12]
    return JSONResponse(
        status_code=status,
        content={
            "code": code,
            "message": message,
            "request_id": req_id,
            "retryable": retryable,
            "field_details": field_details or {},
        },
    )


def _serialize_run_summary(run: InvestigationRun) -> dict[str, Any]:
    return {
        "id": run.id,
        "workspace_id": run.workspace_id,
        "project_id": run.project_id,
        "parent_run_id": run.parent_run_id,
        "parent_finding_ids": run.parent_finding_ids,
        "repository": run.repository_name,
        "pull_request": run.pull_request_number,
        "provenance": run.provenance,
        "run_kind": run.run_kind,
        "phase": run.phase,
        "decision": run.decision,
        "decision_label": run.decision_label,
        "summary": run.summary,
        "base_revision": run.base_revision,
        "candidate_revision": run.candidate_revision,
        "consumer_revisions": run.consumer_revisions_json,
        "policy_digest": run.policy_digest,
        "fixture_digest": run.fixture_digest,
        "coverage": run.coverage_json,
        "last_event": run.last_event_seq,
        "elapsed_ms": run.elapsed_ms,
        "model_input_tokens": run.model_input_tokens,
        "model_output_tokens": run.model_output_tokens,
        "model_cost_usd": run.model_cost_usd,
        "report_digest": run.report_digest,
        "evidence_bundle_digest": run.evidence_bundle_digest,
        "error_message": run.error_message,
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "created_at": run.created_at.isoformat() if run.created_at else None,
    }


def _create_run_record(
    session: Session,
    *,
    ctx: AuthContext,
    project: Project,
    req: CreateRunRequest,
    provenance: str,
    run_kind: str = "investigation",
    parent_run_id: str | None = None,
    parent_finding_ids: list[str] | None = None,
) -> InvestigationRun:
    pol_rev = session.scalar(
        select(PolicyRevision)
        .join(Policy, Policy.id == PolicyRevision.policy_id)
        .where(
            Policy.project_id == project.id,
            Policy.workspace_id == ctx.workspace_id,
            PolicyRevision.version == req.policy_revision,
            PolicyRevision.status == "approved",
        )
        .order_by(desc(PolicyRevision.created_at))
    )
    if pol_rev is None:
        pol_rev = session.scalar(
            select(PolicyRevision)
            .join(Policy, Policy.id == PolicyRevision.policy_id)
            .where(
                Policy.project_id == project.id,
                Policy.workspace_id == ctx.workspace_id,
                PolicyRevision.status == "approved",
            )
            .order_by(desc(PolicyRevision.created_at))
        )
    if pol_rev is None and provenance != "connected_pull_request":
        pol_rev = session.scalar(
            select(PolicyRevision)
            .join(Policy, Policy.id == PolicyRevision.policy_id)
            .where(Policy.project_id == project.id, Policy.workspace_id == ctx.workspace_id)
            .order_by(desc(PolicyRevision.created_at))
        )
    fx = session.scalar(
        select(Fixture)
        .where(Fixture.project_id == project.id, Fixture.workspace_id == ctx.workspace_id)
        .order_by(desc(Fixture.created_at))
    )
    run = InvestigationRun(
        workspace_id=ctx.workspace_id,
        project_id=project.id,
        parent_run_id=parent_run_id,
        parent_finding_ids=parent_finding_ids or [],
        repository_name=project.repository_name,
        pull_request_number=req.pull_request_number or (42 if project.is_demo else None),
        provenance=provenance,
        phase="queued",
        base_revision=req.base_revision,
        candidate_revision=req.candidate_revision,
        consumer_revisions_json=req.consumer_revisions,
        policy_revision_id=pol_rev.id if pol_rev else None,
        policy_digest=pol_rev.content_digest if pol_rev else sha256_digest({"policy": "unpinned"}),
        fixture_id=fx.id if fx else None,
        fixture_digest=fx.content_digest if fx else sha256_digest({"fixture": req.fixture_revision}),
        required_repeats=req.required_repeats,
        run_kind=run_kind,
        adapter_kind=project.adapter_kind or "unknown",
        checkout_a_variant=req.checkout_a_variant,
        consumer_fault_mode=req.consumer_fault_mode,
    )
    session.add(run)
    session.flush()
    append_run_event(
        session,
        run,
        event_type="run.queued",
        stage="queued",
        summary=f"Run queued ({provenance}, {run.base_revision} → {run.candidate_revision}).",
    )
    enqueue_stage_job(session, run, "discovery")
    session.add(
        AuditLog(
            workspace_id=ctx.workspace_id,
            project_id=project.id,
            actor=ctx.email,
            action=f"run_created:{run_kind}",
            target_type="investigation_run",
            target_id=run.id,
            after_ref=req.candidate_revision,
        )
    )
    return run


def create_app(
    *,
    settings: ApiSettings | None = None,
    artifact_store: ArtifactStore | None = None,
    model_adapter: ModelAdapter | None = None,
    github_client: GitHubAppClient | None = None,
    oidc_public_key_pem: str | bytes | None = None,
    auto_create_schema: bool = True,
    auto_seed_demo: bool = True,
) -> FastAPI:
    cfg = settings or ApiSettings()
    configure_logging(json_logs=False)
    engine = create_db_engine(cfg.database_url)
    session_factory = create_session_factory(engine)
    store = artifact_store or build_artifact_store(
        engine=engine,
        backend=cfg.artifact_backend,
        local_dir=cfg.local_artifact_dir,
        max_bytes=cfg.artifact_max_bytes,
        bucket=cfg.s3_bucket,
        endpoint_url=cfg.s3_endpoint,
        region=cfg.s3_region,
        access_key_id=cfg.s3_access_key,
        secret_access_key=cfg.s3_secret_key,
    )
    adapter = model_adapter or build_model_adapter(
        provider=cfg.model_provider,
        model_name=cfg.model_name,
        gemini_api_key=cfg.gemini_api_key,
        openai_base_url=cfg.openai_base_url,
        openai_api_key=cfg.openai_api_key,
    )
    gh_client = github_client or GitHubAppClient(
        app_id=cfg.github_app_id,
        private_key_pem=cfg.github_private_key,
        api_base_url=cfg.github_api_base_url,
        oauth_base_url=cfg.github_oauth_base_url,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
        if auto_create_schema:
            Base.metadata.create_all(bind=engine)
        if auto_seed_demo and cfg.effective_enable_demo_mode:
            with session_factory() as s:
                seed_demo_workspace(s)
        yield

    app = FastAPI(
        title="ImpactTrace AI API",
        version="1.0.0",
        description="Semantic API regression detection, deterministic rule evaluation, and verified repair API.",
        lifespan=lifespan,
    )
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.artifact_store = store
    app.state.model_adapter = adapter
    app.state.settings = cfg

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(cfg.cors_origins),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def add_request_id(request: Request, call_next: Any) -> Any:
        req_id = request.headers.get("X-Request-ID") or f"req_{uuid.uuid4().hex[:12]}"
        tok = request_id_var.set(req_id)
        try:
            resp = await call_next(request)
            resp.headers["X-Request-ID"] = req_id
            return resp
        finally:
            request_id_var.reset(tok)

    @app.exception_handler(HTTPException)
    async def http_exc_handler(_request: Request, exc: HTTPException) -> JSONResponse:
        code_map = {
            401: "UNAUTHORIZED",
            403: "FORBIDDEN",
            404: "NOT_FOUND",
            409: "CONFLICT",
            422: "VALIDATION_ERROR",
            429: "RATE_LIMITED",
            503: "UNAVAILABLE",
        }
        return _err_response(
            exc.status_code,
            code_map.get(exc.status_code, "HTTP_ERROR"),
            str(exc.detail),
            retryable=exc.status_code in (429, 503),
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exc_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
        return _err_response(
            422,
            "VALIDATION_ERROR",
            "Request validation failed.",
            field_details={"errors": exc.errors()},
        )

    def _auth(session: Session, authorization: str | None) -> AuthContext:
        return resolve_auth_context(session, authorization, enable_demo_mode=cfg.effective_enable_demo_mode)

    def _resolve_project(session: Session, ctx: AuthContext, project_id_or_slug: str) -> Project:
        proj = session.scalar(
            select(Project).where(
                Project.workspace_id == ctx.workspace_id,
                or_(Project.id == project_id_or_slug, Project.slug == project_id_or_slug),
            )
        )
        if proj is None:
            raise HTTPException(status_code=404, detail=f"Project '{project_id_or_slug}' not found.")
        return proj

    # ------------------------------------------------------------------
    # Health, readiness, metrics
    # ------------------------------------------------------------------

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "service": "impacttrace-api",
            "version": "1.0.0",
            "execution_mode": cfg.execution_mode,
            "connected_mode": cfg.connected_mode,
            "demo_mode_enabled": cfg.effective_enable_demo_mode,
            "dev_login_enabled": cfg.effective_allow_dev_login,
            "model_adapter": adapter.model_identifier,
            "model_available": adapter.available,
            "github_app_configured": gh_client.is_configured,
            "github_oauth_configured": bool(cfg.github_client_id and cfg.github_client_secret),
        }

    @app.get("/ready")
    def ready() -> Any:
        try:
            with session_factory() as s:
                s.execute(text("SELECT 1"))
            return {"status": "ready", "database": "ok", "artifact_backend": cfg.artifact_backend}
        except Exception as exc:  # noqa: BLE001
            return _err_response(503, "DB_UNAVAILABLE", f"Database not ready: {exc}", retryable=True)

    @app.get("/metrics")
    def get_metrics(format: str = Query(default="json")) -> Any:
        if format == "prometheus":
            return PlainTextResponse(metrics.render_prometheus(), media_type="text/plain")
        return metrics.snapshot()

    # ------------------------------------------------------------------
    # Auth / sessions
    # ------------------------------------------------------------------

    @app.post("/v1/auth/dev-session")
    def create_dev_session(body: DevLoginRequest) -> dict[str, Any]:
        if not cfg.effective_allow_dev_login:
            raise HTTPException(
                status_code=403,
                detail="Local developer login is disabled in connected mode or by server configuration.",
            )
        with session_factory() as s:
            ws = s.scalar(select(Workspace).where(Workspace.slug == body.workspace_slug))
            if ws is None:
                ws = Workspace(slug=body.workspace_slug, name=body.workspace_slug.replace("-", " ").title(), is_demo=False)
                s.add(ws)
                s.flush()
            user = s.scalar(select(User).where(User.email == body.email))
            if user is None:
                user = User(email=body.email, name=body.name, is_active=True)
                s.add(user)
                s.flush()
            mem = s.scalar(
                select(WorkspaceMembership).where(
                    WorkspaceMembership.workspace_id == ws.id,
                    WorkspaceMembership.user_id == user.id,
                )
            )
            if mem is None:
                mem = WorkspaceMembership(workspace_id=ws.id, user_id=user.id, role=body.role, active=True)
                s.add(mem)
                s.flush()
            token, ses = create_session_token(
                s, user_id=user.id, workspace_id=ws.id, ttl_hours=cfg.session_ttl_hours
            )
            s.commit()
            return {
                "token": token,
                "user": {"id": user.id, "email": user.email, "name": user.name},
                "workspace": {"id": ws.id, "slug": ws.slug, "name": ws.name, "is_demo": ws.is_demo},
                "role": mem.role,
                "expires_at": ses.expires_at.isoformat(),
            }

    @app.post("/v1/auth/logout")
    def logout(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        if not authorization or not authorization.lower().startswith("bearer "):
            return {"status": "ok"}
        raw = authorization.split(" ", 1)[1].strip()
        from apps.api.auth import hash_token  # noqa: PLC0415

        with session_factory() as s:
            ses = s.scalar(select(UserSession).where(UserSession.token_hash == hash_token(raw)))
            if ses is not None:
                ses.revoked_at = _utcnow()
                s.commit()
        return {"status": "logged_out"}

    @app.get("/v1/auth/github/login")
    def github_oauth_login(
        redirect_path: str = Query(default="/"),
        workspace_slug: str | None = Query(default=None),
        format: str = Query(default="redirect"),
    ) -> Any:
        if not cfg.github_client_id or not cfg.github_client_secret:
            raise HTTPException(
                status_code=503,
                detail="GitHub OAuth is not configured (GITHUB_CLIENT_ID and GITHUB_CLIENT_SECRET required).",
            )
        safe_redirect = redirect_path if redirect_path.startswith("/") and not redirect_path.startswith("//") else "/"
        state_val = secrets.token_urlsafe(32)
        with session_factory() as s:
            s.add(
                OAuthState(
                    state=state_val,
                    redirect_path=safe_redirect,
                    workspace_slug=workspace_slug,
                    expires_at=_utcnow() + timedelta(minutes=10),
                )
            )
            s.commit()
        qs = urlencode(
            {
                "client_id": cfg.github_client_id,
                "redirect_uri": cfg.github_oauth_redirect_url,
                "scope": "read:user user:email",
                "state": state_val,
            }
        )
        auth_url = f"{cfg.github_oauth_base_url.rstrip('/')}/login/oauth/authorize?{qs}"
        if format == "json":
            return {"authorization_url": auth_url, "state": state_val}
        return RedirectResponse(url=auth_url, status_code=302)

    @app.get("/v1/auth/github/callback")
    def github_oauth_callback(
        code: str = Query(default=""),
        state: str = Query(default=""),
        format: str = Query(default="redirect"),
    ) -> Any:
        if not cfg.github_client_id or not cfg.github_client_secret:
            raise HTTPException(status_code=503, detail="GitHub OAuth is not configured.")
        if not code.strip() or not state.strip():
            raise HTTPException(status_code=400, detail="Missing OAuth code or state parameter.")
        now = _utcnow()
        with session_factory() as s:
            st_row = s.get(OAuthState, state)
            if st_row is None or st_row.consumed_at is not None:
                raise HTTPException(status_code=403, detail="Invalid or already-consumed OAuth state.")
            exp = st_row.expires_at if st_row.expires_at.tzinfo else st_row.expires_at.replace(tzinfo=UTC)
            if exp <= now:
                raise HTTPException(status_code=403, detail="OAuth state expired; restart sign-in.")
            st_row.consumed_at = now
            redirect_path = st_row.redirect_path
            requested_ws_slug = st_row.workspace_slug
            s.commit()

        try:
            gh_token = gh_client.exchange_oauth_code(
                client_id=cfg.github_client_id,
                client_secret=cfg.github_client_secret,
                code=code,
                redirect_uri=cfg.github_oauth_redirect_url,
            )
            gh_user = gh_client.get_authenticated_user(gh_token)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=502, detail=f"GitHub OAuth exchange failed: {exc}") from exc

        gh_login = str(gh_user.get("login") or "").strip()
        if not gh_login:
            raise HTTPException(status_code=502, detail="GitHub user profile lacked a login identifier.")
        email = str(gh_user.get("email") or f"{gh_login}@users.noreply.github.com").strip()
        name = str(gh_user.get("name") or gh_login).strip()

        with session_factory() as s:
            user = s.scalar(select(User).where(or_(User.github_login == gh_login, User.email == email)))
            if user is None:
                user = User(email=email, name=name, github_login=gh_login, is_active=True)
                s.add(user)
                s.flush()
            else:
                user.github_login = gh_login
                user.name = name

            # Separate user identity from installation access: default user to their own personal workspace.
            ws_slug = requested_ws_slug or f"gh-{gh_login.lower()}"
            ws = s.scalar(select(Workspace).where(Workspace.slug == ws_slug))
            if ws is None:
                ws = Workspace(slug=ws_slug, name=f"{gh_login} Workspace", is_demo=False)
                s.add(ws)
                s.flush()
                s.add(WorkspaceMembership(workspace_id=ws.id, user_id=user.id, role="owner", active=True))
                s.flush()
            else:
                mem = s.scalar(
                    select(WorkspaceMembership).where(
                        WorkspaceMembership.workspace_id == ws.id,
                        WorkspaceMembership.user_id == user.id,
                    )
                )
                if mem is None:
                    raise HTTPException(
                        status_code=403,
                        detail=f"User '{gh_login}' is not a member of workspace '{ws_slug}'.",
                    )
            mem = s.scalar(
                select(WorkspaceMembership).where(
                    WorkspaceMembership.workspace_id == ws.id,
                    WorkspaceMembership.user_id == user.id,
                    WorkspaceMembership.active.is_(True),
                )
            )
            if mem is None:
                raise HTTPException(status_code=403, detail="Workspace membership is inactive.")
            token, ses = create_session_token(s, user_id=user.id, workspace_id=ws.id, ttl_hours=cfg.session_ttl_hours)
            s.add(
                AuditLog(
                    workspace_id=ws.id,
                    actor=gh_login,
                    action="github_oauth_login",
                    target_type="user_session",
                    target_id=ses.id,
                )
            )
            s.commit()
            payload = {
                "token": token,
                "user": {"id": user.id, "email": user.email, "name": user.name, "github_login": gh_login},
                "workspace": {"id": ws.id, "slug": ws.slug, "name": ws.name, "is_demo": ws.is_demo},
                "role": mem.role,
                "expires_at": ses.expires_at.isoformat(),
                "redirect_path": redirect_path,
            }
        if format == "redirect":
            dest = f"{cfg.frontend_url.rstrip('/')}{redirect_path}#token={token}"
            return RedirectResponse(url=dest, status_code=302)
        return payload

    @app.get("/v1/auth/me")
    def auth_me(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        with session_factory() as s:
            ctx = _auth(s, authorization)
            ws = s.get(Workspace, ctx.workspace_id)
            return {
                "user_id": ctx.user_id,
                "email": ctx.email,
                "name": ctx.name,
                "role": ctx.role,
                "is_demo_guest": ctx.is_demo_guest,
                "workspace": {"id": ws.id, "slug": ws.slug, "name": ws.name, "is_demo": ws.is_demo} if ws else None,
            }

    # ------------------------------------------------------------------
    # Demo start & reset (isolated ONLY to demo workspace)
    # ------------------------------------------------------------------

    def _resolve_demo_workspace(session: Session, demo_session_id: str | None) -> tuple[str, bool]:
        if demo_session_id and demo_session_id.strip():
            digest = hashlib.sha256(demo_session_id.strip().encode("utf-8")).hexdigest()[:16]
            ws_id = f"ws_demo_{digest}"
            ws = session.get(Workspace, ws_id)
            if ws is None:
                ws = Workspace(id=ws_id, slug=f"demo-{digest}", name=f"Demo Session {digest[:6]}", is_demo=True)
                session.add(ws)
                session.flush()
            proj = session.scalar(select(Project).where(Project.workspace_id == ws_id, Project.slug == "commerce"))
            if proj is None:
                session.add(
                    Project(
                        workspace_id=ws_id,
                        slug="commerce",
                        name="Controlled Commerce Proof",
                        repository_name="acme / checkout-service",
                        domain="commerce",
                        adapter_kind="commerce_controlled",
                        is_demo=True,
                    )
                )
                session.flush()
            return ws_id, True
        seed_demo_workspace(session)
        return DEMO_WORKSPACE_ID, False

    @app.post("/v1/demo/start", status_code=202)
    def demo_start(
        body: DemoStartRequest,
        x_demo_session: str | None = Header(default=None, alias="X-Demo-Session"),
    ) -> Any:
        if not cfg.effective_enable_demo_mode:
            raise HTTPException(status_code=403, detail="Demo mode is disabled in connected mode.")
        with session_factory() as s:
            ws_id, _isolated = _resolve_demo_workspace(s, x_demo_session)
            ctx = AuthContext(
                user_id="usr_demo_reviewer",
                email="demo@impacttrace.local",
                name="Demo Reviewer",
                workspace_id=ws_id,
                role="owner",
                is_demo_guest=True,
            )
            project_slug = "commerce"
            if body.domain == "inventory":
                inv_proj = s.scalar(
                    select(Project).where(Project.workspace_id == ws_id, Project.slug == "inventory")
                )
                if inv_proj is None:
                    inv_proj = Project(
                        workspace_id=ws_id,
                        slug="inventory",
                        name="Inventory Reservation Proof",
                        repository_name="warehouse / inventory-api",
                        domain="inventory",
                        adapter_kind="inventory_controlled",
                        is_demo=True,
                    )
                    s.add(inv_proj)
                    s.flush()
                project = inv_proj
                variant = "fixed" if body.variant == "checkout_a_fixed" else "buggy"
            else:
                project = _resolve_project(s, ctx, project_slug)
                variant = body.variant

            req = CreateRunRequest(
                project_id=project.slug,
                base_revision="v1",
                candidate_revision="v2",
                consumer_revisions={"checkout-a": variant, "checkout-b": "checkout_b"}
                if body.domain == "commerce"
                else {"warehouse-client": variant},
                fixture_revision="1.0.0",
                policy_revision="1.0.0",
                checkout_a_variant=variant,  # type: ignore[arg-type]
                pull_request_number=42 if body.domain == "commerce" else 17,
            )
            run = _create_run_record(s, ctx=ctx, project=project, req=req, provenance="controlled_execution")
            run_id = run.id
            s.commit()

        if body.execute_synchronously:
            drain_all_jobs(
                session_factory,
                worker_id="api-demo-inline",
                artifact_store=store,
                model_adapter=adapter,
            )
            with session_factory() as s:
                refreshed = s.get(InvestigationRun, run_id)
                return {
                    "run_id": run_id,
                    "state": refreshed.phase if refreshed else "unknown",
                    "status_url": f"/v1/runs/{run_id}",
                    "decision": refreshed.decision if refreshed else None,
                    "decision_label": refreshed.decision_label if refreshed else None,
                }
        return {"run_id": run_id, "state": "queued", "status_url": f"/v1/runs/{run_id}"}

    @app.post("/v1/demo/reset")
    def demo_reset(
        x_demo_session: str | None = Header(default=None, alias="X-Demo-Session"),
    ) -> dict[str, Any]:
        if not cfg.effective_enable_demo_mode:
            raise HTTPException(status_code=403, detail="Demo mode is disabled in connected mode.")
        with session_factory() as s:
            ws_id, isolated = _resolve_demo_workspace(s, x_demo_session)
            ws = s.get(Workspace, ws_id)
            if ws is not None and not ws.is_demo:
                raise HTTPException(status_code=403, detail="Refusing to reset non-demo workspace.")
            demo_runs = s.scalars(
                select(InvestigationRun).where(InvestigationRun.workspace_id == ws_id)
            ).all()
            deleted_count = len(demo_runs)
            for dr in demo_runs:
                s.delete(dr)
            s.flush()
            for w in s.scalars(select(Waiver).where(Waiver.workspace_id == ws_id)).all():
                s.delete(w)
            s.add(
                AuditLog(
                    workspace_id=ws_id,
                    project_id=DEMO_PROJECT_ID if not isolated else None,
                    actor="demo-reset",
                    action="demo_workspace_reset",
                    target_type="workspace",
                    target_id=ws_id,
                    metadata_json={"deleted_runs": deleted_count, "isolated_session": isolated},
                )
            )
            s.commit()
            if not isolated:
                seed_demo_workspace(s)
        return {"status": "reset", "workspace_id": ws_id, "deleted_runs": deleted_count}

    # ------------------------------------------------------------------
    # Runs & SSE
    # ------------------------------------------------------------------

    @app.post("/v1/runs", status_code=202, response_model=CreateRunResponse)
    def create_run(
        body: CreateRunRequest,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        authorization: str | None = Header(default=None),
    ) -> Any:
        if not idempotency_key or not idempotency_key.strip():
            return _err_response(422, "MISSING_IDEMPOTENCY_KEY", "Idempotency-Key header is required.")
        idem_key = idempotency_key.strip()
        req_digest = sha256_digest(body.model_dump(mode="json"))

        with session_factory() as s:
            ctx = _auth(s, authorization)
            require_role(ctx, "operator")
            project = _resolve_project(s, ctx, body.project_id)

            existing_idem = s.scalar(
                select(IdempotencyRecord).where(
                    IdempotencyRecord.project_id == project.id,
                    IdempotencyRecord.idempotency_key == idem_key,
                )
            )
            if existing_idem is not None:
                if existing_idem.request_digest != req_digest:
                    return _err_response(
                        409,
                        "KEY_REUSED",
                        "Request body differs from the original run for this Idempotency-Key.",
                        retryable=False,
                    )
                existing_run = s.get(InvestigationRun, existing_idem.run_id)
                if existing_run is not None:
                    return JSONResponse(
                        status_code=202,
                        content={
                            "run_id": existing_run.id,
                            "state": existing_run.phase,
                            "status_url": f"/v1/runs/{existing_run.id}",
                        },
                    )

            provenance = "controlled_execution" if project.adapter_kind in ("commerce_controlled", "inventory_controlled") else "connected_pull_request"
            run = _create_run_record(s, ctx=ctx, project=project, req=body, provenance=provenance)
            s.add(
                IdempotencyRecord(
                    workspace_id=ctx.workspace_id,
                    project_id=project.id,
                    idempotency_key=idem_key,
                    request_digest=req_digest,
                    run_id=run.id,
                )
            )
            s.commit()
            return CreateRunResponse(run_id=run.id, state=run.phase, status_url=f"/v1/runs/{run.id}")

    @app.get("/v1/runs")
    def list_runs(
        project_id: str | None = Query(default=None),
        state: str | None = Query(default=None),
        verdict: str | None = Query(default=None),
        repository: str | None = Query(default=None),
        consumer: str | None = Query(default=None),
        pull_request: int | None = Query(default=None),
        started_after: str | None = Query(default=None),
        started_before: str | None = Query(default=None),
        limit: int = Query(default=25, ge=1, le=100),
        cursor: str | None = Query(default=None),
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        with session_factory() as s:
            ctx = _auth(s, authorization)
            stmt = select(InvestigationRun).where(InvestigationRun.workspace_id == ctx.workspace_id)
            if project_id:
                proj = _resolve_project(s, ctx, project_id)
                stmt = stmt.where(InvestigationRun.project_id == proj.id)
            if state:
                stmt = stmt.where(InvestigationRun.phase == state)
            if verdict:
                stmt = stmt.where(InvestigationRun.decision == verdict)
            if repository:
                stmt = stmt.where(InvestigationRun.repository_name.ilike(f"%{repository}%"))
            if pull_request is not None:
                stmt = stmt.where(InvestigationRun.pull_request_number == pull_request)
            if started_after:
                try:
                    after_dt = datetime.fromisoformat(started_after.replace("Z", "+00:00"))
                    if after_dt.tzinfo is None:
                        after_dt = after_dt.replace(tzinfo=UTC)
                    stmt = stmt.where(InvestigationRun.created_at >= after_dt)
                except ValueError as exc:
                    raise HTTPException(status_code=422, detail="Invalid started_after ISO timestamp.") from exc
            if started_before:
                try:
                    before_dt = datetime.fromisoformat(started_before.replace("Z", "+00:00"))
                    if before_dt.tzinfo is None:
                        before_dt = before_dt.replace(tzinfo=UTC)
                    stmt = stmt.where(InvestigationRun.created_at <= before_dt)
                except ValueError as exc:
                    raise HTTPException(status_code=422, detail="Invalid started_before ISO timestamp.") from exc
            if consumer:
                cons_match = select(Finding.run_id).where(
                    Finding.workspace_id == ctx.workspace_id,
                    Finding.consumer_slug.ilike(f"%{consumer}%"),
                )
                stmt = stmt.where(InvestigationRun.id.in_(cons_match))

            total_count = s.scalar(select(func.count()).select_from(stmt.subquery())) or 0
            priority = case(
                (InvestigationRun.decision == "block", 0),
                (InvestigationRun.decision == "hold", 1),
                (InvestigationRun.phase.notin_(["complete", "cancelled", "superseded"]), 2),
                else_=3,
            )
            offset = 0
            if cursor:
                try:
                    offset = max(0, int(cursor))
                except ValueError as exc:
                    raise HTTPException(status_code=422, detail="Invalid cursor.") from exc
            rows = s.scalars(
                stmt.order_by(priority.asc(), InvestigationRun.created_at.desc(), InvestigationRun.id.desc())
                .offset(offset)
                .limit(limit + 1)
            ).all()
            has_more = len(rows) > limit
            items = [_serialize_run_summary(r) for r in rows[:limit]]
            return {
                "items": items,
                "total_count": int(total_count),
                "next_cursor": str(offset + limit) if has_more else None,
            }

    @app.get("/v1/runs/{run_id}")
    def get_run(run_id: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        with session_factory() as s:
            ctx = _auth(s, authorization)
            run = s.scalar(
                select(InvestigationRun).where(
                    InvestigationRun.id == run_id,
                    InvestigationRun.workspace_id == ctx.workspace_id,
                )
            )
            if run is None:
                raise HTTPException(status_code=404, detail="Run not found.")
            findings = s.scalars(select(Finding).where(Finding.run_id == run.id)).all()
            agents = s.scalars(
                select(AgentExecution).where(AgentExecution.run_id == run.id).order_by(AgentExecution.created_at.asc())
            ).all()
            evals = s.scalars(select(RuleEvaluation).where(RuleEvaluation.run_id == run.id)).all()
            artifacts = s.scalars(select(EvidenceArtifact).where(EvidenceArtifact.run_id == run.id)).all()
            vlinks = s.scalars(
                select(VerificationRun).where(
                    or_(VerificationRun.parent_run_id == run.id, VerificationRun.verification_run_id == run.id)
                ).order_by(VerificationRun.created_at.desc(), VerificationRun.id.desc())
            ).all()
            verification_phases = dict(s.execute(select(InvestigationRun.id, InvestigationRun.phase).where(
                InvestigationRun.id.in_([v.verification_run_id for v in vlinks]),
            )).all()) if vlinks else {}
            data = _serialize_run_summary(run)
            data["findings"] = [
                {
                    "id": f.id,
                    "scenario_id": f.scenario_key,
                    "consumer_id": f.consumer_slug,
                    "workflow_id": f.workflow_id,
                    "rule_id": f.rule_id,
                    "rule_revision": f.rule_revision,
                    "classification": f.classification,
                    "disposition": f.disposition,
                    "raw_violation": f.raw_violation,
                    "expected_value": f.expected_json,
                    "baseline_observed_value": f.baseline_observed_json,
                    "candidate_observed_value": f.candidate_observed_json,
                    "first_divergence": f.first_divergence_json,
                    "explanation": f.explanation,
                    "applied_waiver_id": f.applied_waiver_id,
                }
                for f in findings
            ]
            data["evaluations"] = [e.detail_json for e in evals]
            data["agents"] = [
                {
                    "id": a.id,
                    "role": a.role,
                    "step_id": a.step_id,
                    "model_identifier": a.model_identifier,
                    "prompt_revision": a.prompt_revision,
                    "status": a.status,
                    "summary": a.summary,
                    "input_tokens": a.input_tokens,
                    "output_tokens": a.output_tokens,
                    "elapsed_ms": a.elapsed_ms,
                    "cost_usd": a.cost_usd,
                    "evidence_refs": a.evidence_refs,
                    "created_at": a.created_at.isoformat(),
                }
                for a in agents
            ]
            data["artifacts"] = [
                {
                    "id": a.id,
                    "storage_key": a.storage_key,
                    "sha256": a.sha256,
                    "size_bytes": a.size_bytes,
                    "redacted": a.redacted,
                }
                for a in artifacts
            ]
            data["verification_links"] = [
                {
                    "parent_run_id": v.parent_run_id,
                    "verification_run_id": v.verification_run_id,
                    "fix_digest": v.fix_digest,
                    "cleared": v.cleared,
                    "phase": verification_phases.get(v.verification_run_id),
                    "result": v.result_json,
                }
                for v in vlinks
            ]
            data["report"] = run.report_json
            return data

    @app.get("/v1/runs/{run_id}/artifacts/{artifact_id}")
    def get_run_artifact(
        run_id: str,
        artifact_id: str,
        authorization: str | None = Header(default=None),
    ) -> Any:
        """Retrieve a workspace-scoped evidence artifact with SHA-256 integrity validation."""
        with session_factory() as s:
            ctx = _auth(s, authorization)
            art = s.scalar(
                select(EvidenceArtifact).where(
                    EvidenceArtifact.id == artifact_id,
                    EvidenceArtifact.run_id == run_id,
                    EvidenceArtifact.workspace_id == ctx.workspace_id,
                )
            )
            if art is None:
                raise HTTPException(status_code=404, detail="Artifact not found.")
            try:
                raw = store.get_bytes(art.storage_key, expected_sha256=art.sha256)
            except FileNotFoundError as exc:
                raise HTTPException(status_code=404, detail="Artifact payload missing from storage backend.") from exc
            except ArtifactStoreError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            return Response(
                content=raw,
                media_type=art.media_type,
                headers={
                    "X-Artifact-SHA256": art.sha256,
                    "X-Artifact-Backend": art.storage_backend,
                    "X-Artifact-Redacted": str(art.redacted).lower(),
                    "Cache-Control": "private, no-store",
                },
            )

    @app.get("/v1/runs/{run_id}/events")
    async def stream_run_events(
        run_id: str,
        last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
        since: int = Query(default=0, ge=0),
        once: bool = Query(default=False),
        authorization: str | None = Header(default=None),
    ) -> StreamingResponse:
        with session_factory() as s:
            ctx = _auth(s, authorization)
            run = s.scalar(
                select(InvestigationRun).where(
                    InvestigationRun.id == run_id,
                    InvestigationRun.workspace_id == ctx.workspace_id,
                )
            )
            if run is None:
                raise HTTPException(status_code=404, detail="Run not found.")
            ws_id = ctx.workspace_id

        cursor = since
        if last_event_id:
            with suppress(ValueError):
                cursor = max(cursor, int(last_event_id))

        async def event_gen() -> AsyncGenerator[str, None]:
            nonlocal cursor
            polls = 0
            while polls < (1 if once else 120):
                with session_factory() as s:
                    evts = s.scalars(
                        select(RunEvent)
                        .where(
                            RunEvent.run_id == run_id,
                            RunEvent.workspace_id == ws_id,
                            RunEvent.sequence > cursor,
                        )
                        .order_by(RunEvent.sequence.asc())
                    ).all()
                    cur_run = s.get(InvestigationRun, run_id)
                    phase = cur_run.phase if cur_run else "complete"
                for ev in evts:
                    cursor = ev.sequence
                    data = json.dumps(
                        {
                            "sequence": ev.sequence,
                            "time": ev.created_at.isoformat(),
                            "type": ev.event_type,
                            "stage": ev.stage,
                            "summary": ev.summary,
                            "payload": ev.payload_json,
                        }
                    )
                    yield f"id: {ev.sequence}\nevent: {ev.event_type}\ndata: {data}\n\n"
                if phase in ("complete", "cancelled", "superseded", "system_error") or once:
                    break
                polls += 1
                await asyncio.sleep(0.5)

        return StreamingResponse(event_gen(), media_type="text/event-stream")

    @app.post("/v1/runs/{run_id}/verify", status_code=202)
    def verify_run(
        run_id: str,
        body: VerifyRunRequest,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        with session_factory() as s:
            ctx = _auth(s, authorization)
            require_role(ctx, "operator")
            parent = s.scalar(
                select(InvestigationRun).where(
                    InvestigationRun.id == run_id,
                    InvestigationRun.workspace_id == ctx.workspace_id,
                )
            )
            if parent is None:
                raise HTTPException(status_code=404, detail="Parent run not found.")
            project = s.get(Project, parent.project_id)
            if project is None:
                raise HTTPException(status_code=404, detail="Project not found.")

            p_findings = [body.finding_id] if body.finding_id else [
                f.id for f in s.scalars(select(Finding).where(Finding.run_id == parent.id, Finding.classification == "regression")).all()
            ]
            if parent.provenance == "connected_pull_request":
                if not parent.report_json or not p_findings:
                    raise HTTPException(status_code=409, detail="Verify a confirmed finding with an immutable parent report.")
                if len(body.fix_digest) != 40 or any(c not in "0123456789abcdef" for c in body.fix_digest):
                    raise HTTPException(status_code=422, detail="Connected repairs require a full lowercase Git commit SHA.")
                valid_findings = set(s.scalars(select(Finding.id).where(
                    Finding.run_id == parent.id, Finding.classification == "regression",
                )).all())
                if not set(p_findings).issubset(valid_findings):
                    raise HTTPException(status_code=404, detail="Finding does not belong to this parent regression.")
                updated_consumers = dict(parent.consumer_revisions_json or {})
                if body.fix_target == "consumer":
                    if not updated_consumers:
                        raise HTTPException(status_code=409, detail="Parent consumer revisions are not pinned.")
                    updated_consumers = {consumer: body.fix_digest for consumer in updated_consumers}
                    cand_rev = parent.candidate_revision
                else:
                    cand_rev = body.fix_digest
            else:
                updated_consumers = (
                    {**parent.consumer_revisions_json, "checkout-a": body.fix_digest}
                    if project.adapter_kind == "commerce_controlled"
                    else dict(parent.consumer_revisions_json or {})
                )
                cand_rev = parent.candidate_revision
            req = CreateRunRequest(
                project_id=project.slug,
                base_revision=parent.base_revision,
                candidate_revision=cand_rev,
                consumer_revisions=updated_consumers,
                pull_request_number=parent.pull_request_number,
                required_repeats=parent.required_repeats,
                checkout_a_variant=body.checkout_a_variant if parent.provenance != "connected_pull_request" else "checkout_a",
            )
            v_run = _create_run_record(
                s,
                ctx=ctx,
                project=project,
                req=req,
                provenance=parent.provenance,
                run_kind="verification",
                parent_run_id=parent.id,
                parent_finding_ids=p_findings,
            )
            v_run.github_repository_id = parent.github_repository_id
            # A repair cannot silently change its oracle or test data.
            v_run.policy_revision_id = parent.policy_revision_id
            v_run.policy_digest = parent.policy_digest
            v_run.fixture_id = parent.fixture_id
            v_run.fixture_digest = parent.fixture_digest
            v_run.github_installation_id = parent.github_installation_id
            v_run.approved_workflow_ref = parent.approved_workflow_ref
            v_run.approved_harness_sha = parent.approved_harness_sha
            v_run.is_fork = parent.is_fork
            v_run.enforcement_mode = parent.enforcement_mode
            s.add(
                VerificationRun(
                    workspace_id=ctx.workspace_id,
                    parent_run_id=parent.id,
                    verification_run_id=v_run.id,
                    fix_digest=body.fix_digest,
                )
            )
            s.commit()
            return {"id": v_run.id, "parent": parent.id, "state": v_run.phase, "status_url": f"/v1/runs/{v_run.id}"}

    @app.post("/v1/runs/{run_id}/cancel", status_code=202)
    def cancel_run(
        run_id: str,
        body: CancelRunRequest,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        with session_factory() as s:
            ctx = _auth(s, authorization)
            require_role(ctx, "operator")
            run = s.scalar(
                select(InvestigationRun).where(
                    InvestigationRun.id == run_id,
                    InvestigationRun.workspace_id == ctx.workspace_id,
                )
            )
            if run is None:
                raise HTTPException(status_code=404, detail="Run not found.")
            if run.phase in ("complete", "cancelled", "superseded", "system_error"):
                return {"run_id": run.id, "state": run.phase, "reason": run.cancel_reason}
            run.cancel_requested = True
            run.cancel_reason = body.reason
            if run.phase == "queued":
                run.phase = "cancelled"
                run.finished_at = _utcnow()
            append_run_event(
                s,
                run,
                event_type="run.cancel_requested",
                stage=run.phase,
                summary=f"Cancellation requested by {ctx.email}: {body.reason}",
            )
            s.add(
                AuditLog(
                    workspace_id=ctx.workspace_id,
                    project_id=run.project_id,
                    actor=ctx.email,
                    action="run_cancelled",
                    target_type="investigation_run",
                    target_id=run.id,
                    metadata_json={"reason": body.reason},
                )
            )
            s.commit()
            return {"run_id": run.id, "state": run.phase, "reason": run.cancel_reason}

    # ------------------------------------------------------------------
    # Findings, replays, evidence, waivers
    # ------------------------------------------------------------------

    @app.get("/v1/findings/{finding_id}")
    def get_finding(finding_id: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        with session_factory() as s:
            ctx = _auth(s, authorization)
            f = s.scalar(
                select(Finding).where(Finding.id == finding_id, Finding.workspace_id == ctx.workspace_id)
            )
            if f is None:
                raise HTTPException(status_code=404, detail="Finding not found.")
            run = s.get(InvestigationRun, f.run_id)
            props = s.scalars(select(RepairProposal).where(RepairProposal.finding_id == f.id)).all()
            waivers = s.scalars(select(Waiver).where(Waiver.finding_id == f.id)).all()
            steps_out: dict[str, list[dict[str, Any]]] = {}
            for exec_id in f.paired_execution_ids:
                st_rows = s.scalars(
                    select(TraceStepRecord)
                    .where(TraceStepRecord.attempt_id == exec_id)
                    .order_by(TraceStepRecord.step_index.asc())
                ).all()
                steps_out[exec_id] = [
                    {
                        "index": st.step_index,
                        "title": st.title,
                        "operation": st.operation,
                        "request": st.request_json,
                        "response": st.response_json,
                        "source_location": st.source_location,
                        "code_line": st.code_line,
                        "status_code": st.status_code,
                    }
                    for st in st_rows
                ]
            vruns = s.scalars(select(VerificationRun).where(VerificationRun.parent_run_id == f.run_id)).all()
            return {
                "id": f.id,
                "run_id": f.run_id,
                "repository": run.repository_name if run else "",
                "pull_request": run.pull_request_number if run else None,
                "provenance": run.provenance if run else "controlled_execution",
                "scenario_id": f.scenario_key,
                "workflow_id": f.workflow_id,
                "consumer_id": f.consumer_slug,
                "rule_id": f.rule_id,
                "rule_revision": f.rule_revision,
                "expected_value": f.expected_json,
                "baseline_observed_value": f.baseline_observed_json,
                "candidate_observed_value": f.candidate_observed_json,
                "paired_attempt_keys": f.paired_attempt_keys,
                "paired_execution_ids": f.paired_execution_ids,
                "raw_violation": f.raw_violation,
                "classification": f.classification,
                "disposition": f.disposition,
                "applied_waiver_id": f.applied_waiver_id,
                "first_divergence": f.first_divergence_json,
                "evidence_observation_ids": f.evidence_observation_ids,
                "explanation": f.explanation,
                "trace_steps_by_execution": steps_out,
                "repair_proposals": [
                    {
                        "id": p.id,
                        "target_path": p.target_path,
                        "unified_diff": p.unified_diff,
                        "before_snippet": p.before_snippet,
                        "after_snippet": p.after_snippet,
                        "explanation": p.explanation,
                        "verification_cases": p.verification_cases,
                        "model_identifier": p.model_identifier,
                    }
                    for p in props
                ],
                "waivers": [
                    {
                        "id": w.id,
                        "owner": w.owner,
                        "reason": w.reason,
                        "candidate_digest": w.candidate_digest,
                        "expires_at": w.expires_at.isoformat(),
                        "revoked_at": w.revoked_at.isoformat() if w.revoked_at else None,
                    }
                    for w in waivers
                ],
                "verification_runs": [
                    {"verification_run_id": v.verification_run_id, "fix_digest": v.fix_digest, "cleared": v.cleared}
                    for v in vruns
                ],
            }

    @app.get("/v1/findings/{finding_id}/evidence")
    def get_finding_evidence(finding_id: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        with session_factory() as s:
            ctx = _auth(s, authorization)
            f = s.scalar(
                select(Finding).where(Finding.id == finding_id, Finding.workspace_id == ctx.workspace_id)
            )
            if f is None:
                raise HTTPException(status_code=404, detail="Finding not found.")
            attempts = s.scalars(
                select(ExecutionAttempt).where(ExecutionAttempt.id.in_(f.paired_execution_ids))
            ).all() if f.paired_execution_ids else []
            return {
                "finding_id": f.id,
                "observation_ids": f.evidence_observation_ids,
                "attempts": [
                    {
                        "execution_id": a.id,
                        "side": a.side,
                        "repeat": a.repeat,
                        "isolation_id": a.isolation_id,
                        "status": a.status,
                        "provider_revision": a.provider_revision,
                        "consumer_revision": a.consumer_revision,
                        "fixture_digest": a.fixture_digest,
                    }
                    for a in attempts
                ],
            }

    @app.post("/v1/findings/{finding_id}/replay", status_code=202)
    def replay_finding(finding_id: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        with session_factory() as s:
            ctx = _auth(s, authorization)
            require_role(ctx, "operator")
            f = s.scalar(
                select(Finding).where(Finding.id == finding_id, Finding.workspace_id == ctx.workspace_id)
            )
            if f is None:
                raise HTTPException(status_code=404, detail="Finding not found.")
            parent = s.get(InvestigationRun, f.run_id)
            project = s.get(Project, f.project_id)
            if parent is None or project is None:
                raise HTTPException(status_code=404, detail="Parent run not found.")
            req = CreateRunRequest(
                project_id=project.slug,
                base_revision=parent.base_revision,
                candidate_revision=parent.candidate_revision,
                consumer_revisions=parent.consumer_revisions_json,
                pull_request_number=parent.pull_request_number,
                required_repeats=parent.required_repeats,
                checkout_a_variant=parent.checkout_a_variant,  # type: ignore[arg-type]
            )
            new_run = _create_run_record(
                s,
                ctx=ctx,
                project=project,
                req=req,
                provenance=parent.provenance,
                run_kind="replay",
                parent_run_id=parent.id,
                parent_finding_ids=[f.id],
            )
            s.commit()
            return {"run_id": new_run.id, "state": new_run.phase, "status_url": f"/v1/runs/{new_run.id}"}

    @app.post("/v1/findings/{finding_id}/waivers", status_code=201)
    def create_waiver(
        finding_id: str,
        body: CreateWaiverRequest,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        exp = body.expires_at
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=UTC)
        if exp <= _utcnow():
            raise HTTPException(status_code=422, detail="Waiver expires_at must be in the future.")
        with session_factory() as s:
            ctx = _auth(s, authorization)
            require_role(ctx, "owner")
            f = s.scalar(
                select(Finding).where(Finding.id == finding_id, Finding.workspace_id == ctx.workspace_id)
            )
            if f is None:
                raise HTTPException(status_code=404, detail="Finding not found.")
            run = s.get(InvestigationRun, f.run_id)
            cand_digest = body.candidate_digest or (run.candidate_revision if run else "")
            if not cand_digest:
                raise HTTPException(status_code=422, detail="candidate_digest is required.")
            w = Waiver(
                workspace_id=ctx.workspace_id,
                project_id=f.project_id,
                finding_id=f.id,
                rule_id=f.rule_id,
                rule_revision=f.rule_revision,
                workflow_id=f.workflow_id,
                consumer_id=f.consumer_slug,
                candidate_digest=cand_digest,
                owner=body.owner.strip(),
                reason=body.reason.strip(),
                expires_at=exp,
            )
            s.add(w)
            s.flush()
            # Keep raw_violation untouched; mark disposition as waived!
            f.applied_waiver_id = w.id
            f.disposition = "waived"
            f.classification = "intended_change"
            s.add(
                AuditLog(
                    workspace_id=ctx.workspace_id,
                    project_id=f.project_id,
                    actor=body.owner.strip(),
                    action="waiver_created",
                    target_type="finding",
                    target_id=f.id,
                    after_ref=w.id,
                    metadata_json={"expires_at": exp.isoformat(), "candidate_digest": cand_digest},
                )
            )
            s.commit()
            return {
                "waiver_id": w.id,
                "finding_id": f.id,
                "owner": w.owner,
                "reason": w.reason,
                "candidate_digest": w.candidate_digest,
                "expires_at": w.expires_at.isoformat(),
                "raw_violation_preserved": f.raw_violation,
            }

    @app.post("/v1/waivers/{waiver_id}/revoke")
    def revoke_waiver(waiver_id: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        with session_factory() as s:
            ctx = _auth(s, authorization)
            require_role(ctx, "owner")
            w = s.scalar(
                select(Waiver).where(Waiver.id == waiver_id, Waiver.workspace_id == ctx.workspace_id)
            )
            if w is None:
                raise HTTPException(status_code=404, detail="Waiver not found.")
            w.revoked_at = _utcnow()
            w.revoked_by = ctx.email
            f = s.get(Finding, w.finding_id)
            if f is not None and f.applied_waiver_id == w.id:
                f.applied_waiver_id = None
                f.classification = "regression"
                f.disposition = "open"
            s.add(
                AuditLog(
                    workspace_id=ctx.workspace_id,
                    project_id=w.project_id,
                    actor=ctx.email,
                    action="waiver_revoked",
                    target_type="waiver",
                    target_id=w.id,
                )
            )
            s.commit()
            return {"waiver_id": w.id, "revoked_at": w.revoked_at.isoformat()}

    # ------------------------------------------------------------------
    # Projects, consumers, workflows
    # ------------------------------------------------------------------

    @app.get("/v1/projects")
    def list_projects(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        with session_factory() as s:
            ctx = _auth(s, authorization)
            rows = s.scalars(select(Project).where(Project.workspace_id == ctx.workspace_id)).all()
            return {
                "items": [
                    {
                        "id": p.id,
                        "slug": p.slug,
                        "name": p.name,
                        "repository": p.repository_name,
                        "domain": p.domain,
                        "adapter_kind": p.adapter_kind,
                        "is_demo": p.is_demo,
                    }
                    for p in rows
                ]
            }

    @app.post("/v1/projects", status_code=201)
    def create_project(body: CreateProjectRequest, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        with session_factory() as s:
            ctx = _auth(s, authorization)
            require_role(ctx, "maintainer")
            existing = s.scalar(
                select(Project).where(Project.workspace_id == ctx.workspace_id, Project.slug == body.slug)
            )
            if existing is not None:
                raise HTTPException(status_code=409, detail=f"Project slug '{body.slug}' already exists.")
            p = Project(
                workspace_id=ctx.workspace_id,
                slug=body.slug,
                name=body.name,
                repository_name=body.repository_name,
                domain=body.domain,
                adapter_kind=body.adapter_kind,
                is_demo=False,
            )
            s.add(p)
            s.commit()
            return {"id": p.id, "slug": p.slug, "name": p.name, "repository": p.repository_name}

    @app.get("/v1/projects/{project_id}")
    def get_project(project_id: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        with session_factory() as s:
            ctx = _auth(s, authorization)
            p = _resolve_project(s, ctx, project_id)
            return {
                "id": p.id,
                "slug": p.slug,
                "name": p.name,
                "repository": p.repository_name,
                "domain": p.domain,
                "adapter_kind": p.adapter_kind,
                "is_demo": p.is_demo,
            }

    @app.get("/v1/projects/{project_id}/consumers")
    def list_project_consumers(project_id: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        with session_factory() as s:
            ctx = _auth(s, authorization)
            p = _resolve_project(s, ctx, project_id)
            rows = s.scalars(select(Consumer).where(Consumer.project_id == p.id)).all()
            return {
                "items": [
                    {
                        "id": c.id,
                        "slug": c.slug,
                        "name": c.name,
                        "owner": c.owner,
                        "repository": c.repository_name,
                        "manifest_revision": c.manifest_revision,
                    }
                    for c in rows
                ]
            }

    @app.get("/v1/projects/{project_id}/workflows")
    def list_project_workflows(project_id: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        with session_factory() as s:
            ctx = _auth(s, authorization)
            p = _resolve_project(s, ctx, project_id)
            rows = s.scalars(select(Workflow).where(Workflow.project_id == p.id)).all()
            return {
                "items": [
                    {
                        "id": w.id,
                        "slug": w.slug,
                        "name": w.name,
                        "consumer_id": w.consumer_id,
                        "registered_actions": w.registered_actions,
                        "critical": w.critical,
                    }
                    for w in rows
                ]
            }

    # ------------------------------------------------------------------
    # Frozen reference fixtures
    # ------------------------------------------------------------------

    @app.get("/v1/fixtures")
    def list_fixtures(
        project_id: str | None = Query(default=None),
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        with session_factory() as s:
            ctx = _auth(s, authorization)
            stmt = select(Fixture).where(Fixture.workspace_id == ctx.workspace_id)
            if project_id:
                proj = _resolve_project(s, ctx, project_id)
                stmt = stmt.where(Fixture.project_id == proj.id)
            rows = s.scalars(stmt.order_by(Fixture.created_at.desc())).all()
            return {
                "items": [
                    {
                        "id": fx.id,
                        "project_id": fx.project_id,
                        "slug": fx.slug,
                        "version": fx.version,
                        "frozen_clock": fx.frozen_clock.isoformat(),
                        "random_seed": fx.random_seed,
                        "currency": fx.currency,
                        "data": fx.data_json,
                        "content_digest": fx.content_digest,
                        "created_at": fx.created_at.isoformat(),
                    }
                    for fx in rows
                ]
            }

    @app.post("/v1/fixtures", status_code=201)
    def register_fixture(
        body: RegisterFixtureRequest,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        frozen_clock = body.frozen_clock if body.frozen_clock.tzinfo else body.frozen_clock.replace(tzinfo=UTC)
        currency = body.currency.upper()
        digest = FixtureSnapshot.compute_digest(
            body.version, frozen_clock, body.random_seed, currency, body.data
        )
        if body.expected_digest and body.expected_digest.strip() != digest:
            raise HTTPException(
                status_code=422,
                detail=f"Fixture digest mismatch: computed {digest}, expected {body.expected_digest.strip()}.",
            )
        with session_factory() as s:
            ctx = _auth(s, authorization)
            require_role(ctx, "maintainer")
            project = _resolve_project(s, ctx, body.project_id)
            existing = s.scalar(
                select(Fixture).where(
                    Fixture.project_id == project.id,
                    Fixture.workspace_id == ctx.workspace_id,
                    Fixture.slug == body.slug,
                    Fixture.version == body.version,
                )
            )
            if existing is not None:
                if existing.content_digest != digest:
                    raise HTTPException(
                        status_code=409,
                        detail=f"Fixture '{body.slug}' v{body.version} already exists with a different digest.",
                    )
                return {
                    "id": existing.id,
                    "project_id": existing.project_id,
                    "slug": existing.slug,
                    "version": existing.version,
                    "content_digest": existing.content_digest,
                    "status": "already_registered",
                }
            fx = Fixture(
                workspace_id=ctx.workspace_id,
                project_id=project.id,
                slug=body.slug,
                version=body.version,
                frozen_clock=frozen_clock,
                random_seed=body.random_seed,
                currency=currency,
                data_json=body.data,
                content_digest=digest,
            )
            s.add(fx)
            s.flush()
            s.add(
                AuditLog(
                    workspace_id=ctx.workspace_id,
                    project_id=project.id,
                    actor=ctx.email,
                    action="fixture_registered",
                    target_type="fixture",
                    target_id=fx.id,
                    after_ref=digest,
                )
            )
            s.commit()
            return {
                "id": fx.id,
                "project_id": fx.project_id,
                "slug": fx.slug,
                "version": fx.version,
                "content_digest": fx.content_digest,
                "status": "registered",
            }

    # ------------------------------------------------------------------
    # Policies & immutable approvals
    # ------------------------------------------------------------------

    @app.get("/v1/policies")
    def list_policies(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        with session_factory() as s:
            ctx = _auth(s, authorization)
            pols = s.scalars(select(Policy).where(Policy.workspace_id == ctx.workspace_id)).all()
            items = []
            for pol in pols:
                revs = s.scalars(
                    select(PolicyRevision)
                    .where(PolicyRevision.policy_id == pol.id)
                    .order_by(PolicyRevision.created_at.desc())
                ).all()
                items.append(
                    {
                        "id": pol.id,
                        "project_id": pol.project_id,
                        "slug": pol.slug,
                        "name": pol.name,
                        "description": pol.description,
                        "current_version": pol.current_version,
                        "revisions": [
                            {
                                "id": r.id,
                                "version": r.version,
                                "status": r.status,
                                "content_digest": r.content_digest,
                                "approved_by": r.approved_by,
                                "approved_at": r.approved_at.isoformat() if r.approved_at else None,
                                "rules": r.rules_json,
                            }
                            for r in revs
                        ],
                    }
                )
            audits = s.scalars(
                select(AuditLog)
                .where(AuditLog.workspace_id == ctx.workspace_id)
                .order_by(AuditLog.created_at.desc())
                .limit(30)
            ).all()
            waivers = s.scalars(
                select(Waiver)
                .where(Waiver.workspace_id == ctx.workspace_id)
                .order_by(Waiver.created_at.desc())
            ).all()
            return {
                "items": items,
                "waivers": [
                    {
                        "id": w.id,
                        "finding_id": w.finding_id,
                        "rule_id": w.rule_id,
                        "rule_revision": w.rule_revision,
                        "owner": w.owner,
                        "reason": w.reason,
                        "candidate_digest": w.candidate_digest,
                        "expires_at": w.expires_at.isoformat(),
                        "revoked_at": w.revoked_at.isoformat() if w.revoked_at else None,
                    }
                    for w in waivers
                ],
                "audit_log": [
                    {
                        "id": a.id,
                        "actor": a.actor,
                        "action": a.action,
                        "target_type": a.target_type,
                        "target_id": a.target_id,
                        "created_at": a.created_at.isoformat(),
                    }
                    for a in audits
                ],
            }

    @app.post("/v1/policies", status_code=201)
    def create_policy_draft(body: CreatePolicyDraftRequest, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        with session_factory() as s:
            ctx = _auth(s, authorization)
            require_role(ctx, "maintainer")
            project = _resolve_project(s, ctx, body.project_id)
            validated_rules = [RuleSpec.model_validate(r) for r in body.rules]
            digest = PolicyContract.compute_digest(body.version, validated_rules)

            pol = s.scalar(
                select(Policy).where(Policy.project_id == project.id, Policy.slug == body.slug)
            )
            if pol is None:
                pol = Policy(
                    workspace_id=ctx.workspace_id,
                    project_id=project.id,
                    slug=body.slug,
                    name=body.name,
                    description=body.description,
                    current_version=body.version,
                )
                s.add(pol)
                s.flush()
            existing_rev = s.scalar(
                select(PolicyRevision).where(
                    PolicyRevision.policy_id == pol.id, PolicyRevision.version == body.version
                )
            )
            if existing_rev is not None:
                raise HTTPException(status_code=409, detail=f"Policy revision '{body.version}' already exists.")
            rev = PolicyRevision(
                workspace_id=ctx.workspace_id,
                policy_id=pol.id,
                version=body.version,
                status="draft",
                rules_json=[r.model_dump(mode="json") for r in validated_rules],
                content_digest=digest,
            )
            s.add(rev)
            s.flush()
            for r in validated_rules:
                s.add(
                    BusinessRule(
                        workspace_id=ctx.workspace_id,
                        policy_revision_id=rev.id,
                        rule_id=r.id,
                        revision=r.revision,
                        title=r.title,
                        description=r.description,
                        evaluator_kind=r.evaluator_kind,
                        approval_status=r.approval_status.value,
                        approved_by=r.approved_by,
                        mandatory=r.mandatory,
                        config_json=r.config,
                        applies_to_workflows=r.applies_to_workflows,
                    )
                )
            s.add(
                AuditLog(
                    workspace_id=ctx.workspace_id,
                    project_id=project.id,
                    actor=ctx.email,
                    action="policy_draft_created",
                    target_type="policy_revision",
                    target_id=rev.id,
                    after_ref=digest,
                )
            )
            s.commit()
            return {"policy_id": pol.id, "revision_id": rev.id, "version": rev.version, "content_digest": digest, "status": "draft"}

    @app.get("/v1/policies/{policy_id}")
    def get_policy(policy_id: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        with session_factory() as s:
            ctx = _auth(s, authorization)
            pol = s.scalar(select(Policy).where(Policy.id == policy_id, Policy.workspace_id == ctx.workspace_id))
            if pol is None:
                raise HTTPException(status_code=404, detail="Policy not found.")
            revs = s.scalars(
                select(PolicyRevision).where(PolicyRevision.policy_id == pol.id).order_by(PolicyRevision.created_at.desc())
            ).all()
            return {
                "id": pol.id,
                "slug": pol.slug,
                "name": pol.name,
                "current_version": pol.current_version,
                "revisions": [
                    {
                        "id": r.id,
                        "version": r.version,
                        "status": r.status,
                        "content_digest": r.content_digest,
                        "approved_by": r.approved_by,
                        "rules": r.rules_json,
                    }
                    for r in revs
                ],
            }

    @app.put("/v1/policies/revisions/{revision_id}")
    def update_policy_draft(
        revision_id: str,
        body: UpdatePolicyDraftRequest,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        with session_factory() as s:
            ctx = _auth(s, authorization)
            require_role(ctx, "maintainer")
            rev = s.scalar(
                select(PolicyRevision).where(
                    PolicyRevision.id == revision_id,
                    PolicyRevision.workspace_id == ctx.workspace_id,
                )
            )
            if rev is None:
                raise HTTPException(status_code=404, detail="Policy revision not found.")
            if rev.status == "approved":
                raise HTTPException(
                    status_code=409,
                    detail="Approved policy revisions are immutable; create a new draft revision instead.",
                )
            validated_rules = [RuleSpec.model_validate(r) for r in body.rules]
            digest = PolicyContract.compute_digest(rev.version, validated_rules)
            rev.rules_json = [r.model_dump(mode="json") for r in validated_rules]
            rev.content_digest = digest
            if body.description is not None:
                pol = s.get(Policy, rev.policy_id)
                if pol is not None:
                    pol.description = body.description
            for existing_br in s.scalars(select(BusinessRule).where(BusinessRule.policy_revision_id == rev.id)).all():
                s.delete(existing_br)
            s.flush()
            for r in validated_rules:
                s.add(
                    BusinessRule(
                        workspace_id=ctx.workspace_id,
                        policy_revision_id=rev.id,
                        rule_id=r.id,
                        revision=r.revision,
                        title=r.title,
                        description=r.description,
                        evaluator_kind=r.evaluator_kind,
                        approval_status=r.approval_status.value,
                        approved_by=r.approved_by,
                        mandatory=r.mandatory,
                        config_json=r.config,
                        applies_to_workflows=r.applies_to_workflows,
                    )
                )
            s.add(
                AuditLog(
                    workspace_id=ctx.workspace_id,
                    actor=ctx.email,
                    action="policy_draft_updated",
                    target_type="policy_revision",
                    target_id=rev.id,
                    after_ref=digest,
                )
            )
            s.commit()
            return {"revision_id": rev.id, "version": rev.version, "status": rev.status, "content_digest": digest}

    @app.get("/v1/policies/{policy_id}/diff")
    def diff_policy_revisions(
        policy_id: str,
        from_rev: str = Query(...),
        to_rev: str = Query(...),
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        with session_factory() as s:
            ctx = _auth(s, authorization)
            pol = s.scalar(select(Policy).where(Policy.id == policy_id, Policy.workspace_id == ctx.workspace_id))
            if pol is None:
                raise HTTPException(status_code=404, detail="Policy not found.")
            r_from = s.scalar(
                select(PolicyRevision).where(PolicyRevision.policy_id == pol.id, PolicyRevision.version == from_rev)
            )
            r_to = s.scalar(
                select(PolicyRevision).where(PolicyRevision.policy_id == pol.id, PolicyRevision.version == to_rev)
            )
            if r_from is None or r_to is None:
                raise HTTPException(status_code=404, detail="One or both policy revisions were not found.")
            map_a = {str(r.get("id")): r for r in r_from.rules_json}
            map_b = {str(r.get("id")): r for r in r_to.rules_json}
            all_ids = sorted(set(map_a.keys()) | set(map_b.keys()))
            changes = []
            for rid in all_ids:
                a = map_a.get(rid)
                b = map_b.get(rid)
                if a is None:
                    changes.append({"rule_id": rid, "change": "added", "before": None, "after": b})
                elif b is None:
                    changes.append({"rule_id": rid, "change": "removed", "before": a, "after": None})
                elif a != b:
                    changes.append({"rule_id": rid, "change": "modified", "before": a, "after": b})
            return {"policy_id": pol.id, "from_rev": from_rev, "to_rev": to_rev, "changes": changes}

    @app.post("/v1/policies/{policy_id}/approve")
    def approve_policy(
        policy_id: str,
        body: ApprovePolicyRequest,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        with session_factory() as s:
            ctx = _auth(s, authorization)
            require_role(ctx, "maintainer")
            rev = s.scalar(
                select(PolicyRevision).where(
                    or_(PolicyRevision.id == policy_id, PolicyRevision.policy_id == policy_id),
                    PolicyRevision.workspace_id == ctx.workspace_id,
                ).order_by(PolicyRevision.created_at.desc())
            )
            if rev is None:
                raise HTTPException(status_code=404, detail="Policy revision not found.")
            if rev.status == "approved":
                return {"policy_id": rev.policy_id, "revision_id": rev.id, "status": "approved", "content_digest": rev.content_digest}
            # Bind approver identity strictly to authenticated principal outside demo guest mode.
            approver = ctx.email if not ctx.is_demo_guest else (body.approved_by or ctx.email).strip()
            if not ctx.is_demo_guest and body.approved_by and body.approved_by.strip().lower() != ctx.email.lower():
                raise HTTPException(
                    status_code=403,
                    detail="Approver identity must match the authenticated user.",
                )
            rev.status = "approved"
            rev.approved_by = approver
            rev.approved_at = _utcnow()
            pol = s.get(Policy, rev.policy_id)
            if pol is not None:
                pol.current_version = rev.version
            s.add(
                AuditLog(
                    workspace_id=ctx.workspace_id,
                    project_id=pol.project_id if pol else None,
                    actor=approver,
                    action="policy_approved",
                    target_type="policy_revision",
                    target_id=rev.id,
                    after_ref=rev.content_digest,
                )
            )
            s.commit()
            return {
                "policy_id": rev.policy_id,
                "revision_id": rev.id,
                "version": rev.version,
                "status": "approved",
                "approved_by": approver,
                "content_digest": rev.content_digest,
            }

    # ------------------------------------------------------------------
    # GitHub integration, preflight, webhooks & OIDC artifact ingestion
    # ------------------------------------------------------------------

    @app.get("/v1/integrations/github")
    def github_status(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        with session_factory() as s:
            ctx = _auth(s, authorization)
            installs = s.scalars(
                select(GitHubInstallation).where(GitHubInstallation.workspace_id == ctx.workspace_id)
            ).all()
            return {
                "configured": gh_client.is_configured,
                "oauth_configured": bool(cfg.github_client_id and cfg.github_client_secret),
                "webhook_secret_configured": bool(cfg.github_webhook_secret),
                "app_slug": cfg.github_app_slug,
                "install_url": f"https://github.com/apps/{cfg.github_app_slug}/installations/new",
                "installations": [
                    {
                        "id": i.id,
                        "installation_id": i.installation_id,
                        "account_login": i.account_login,
                        "account_type": i.account_type,
                        "active": i.active,
                        "permissions": i.permissions,
                    }
                    for i in installs
                ],
                "setup_status": (
                    "configured"
                    if gh_client.is_configured and cfg.github_webhook_secret
                    else "pending_external_credentials"
                ),
            }

    @app.post("/v1/integrations/github/installations", status_code=201)
    def link_github_installation(
        body: LinkInstallationRequest,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        with session_factory() as s:
            ctx = _auth(s, authorization)
            require_role(ctx, "owner")
            existing = s.scalar(
                select(GitHubInstallation).where(GitHubInstallation.installation_id == body.installation_id)
            )
            if existing is not None:
                if existing.workspace_id != ctx.workspace_id:
                    raise HTTPException(
                        status_code=409,
                        detail="GitHub App installation is already linked to another workspace.",
                    )
                existing.active = True
                existing.removed_at = None
                existing.account_login = body.account_login
                existing.permissions = body.permissions
                inst = existing
            else:
                inst = GitHubInstallation(
                    workspace_id=ctx.workspace_id,
                    installation_id=body.installation_id,
                    account_login=body.account_login,
                    account_type=body.account_type,
                    permissions=body.permissions,
                    active=True,
                )
                s.add(inst)
            s.flush()
            s.add(
                AuditLog(
                    workspace_id=ctx.workspace_id,
                    actor=ctx.email,
                    action="github_installation_linked",
                    target_type="github_installation",
                    target_id=str(inst.installation_id),
                )
            )
            s.commit()
            return {
                "id": inst.id,
                "installation_id": inst.installation_id,
                "account_login": inst.account_login,
                "active": inst.active,
            }

    @app.get("/v1/integrations/github/installations/{installation_id}/available-repositories")
    def list_available_github_repos(
        installation_id: int,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        with session_factory() as s:
            ctx = _auth(s, authorization)
            require_role(ctx, "maintainer")
            inst = s.scalar(
                select(GitHubInstallation).where(
                    GitHubInstallation.workspace_id == ctx.workspace_id,
                    GitHubInstallation.installation_id == installation_id,
                    GitHubInstallation.active.is_(True),
                )
            )
            if inst is None:
                raise HTTPException(status_code=404, detail="Active GitHub installation not found in this workspace.")
        if not gh_client.is_configured:
            raise HTTPException(status_code=503, detail="GitHub App credentials are not configured.")
        try:
            repos = gh_client.list_installation_repositories(installation_id)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=502, detail=f"Failed to query GitHub repositories: {exc}") from exc
        return {
            "items": [
                {
                    "github_repo_id": r.get("id"),
                    "full_name": r.get("full_name"),
                    "default_branch": r.get("default_branch", "main"),
                    "private": bool(r.get("private")),
                }
                for r in repos
            ]
        }

    @app.post("/v1/integrations/github/repositories", status_code=201)
    def register_github_repository(
        body: RegisterRepositoryRequest,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        with session_factory() as s:
            ctx = _auth(s, authorization)
            require_role(ctx, "maintainer")
            inst = s.scalar(
                select(GitHubInstallation).where(
                    GitHubInstallation.workspace_id == ctx.workspace_id,
                    GitHubInstallation.installation_id == body.installation_id,
                    GitHubInstallation.active.is_(True),
                )
            )
            if inst is None:
                raise HTTPException(status_code=404, detail="Active GitHub installation not found.")

            gh_repo_id: int | None = None
            default_branch = "main"
            if gh_client.is_configured:
                try:
                    meta = gh_client.get_repository_metadata(
                        installation_id=body.installation_id, repository_full_name=body.full_name
                    )
                    gh_repo_id = int(meta["id"]) if meta.get("id") is not None else None
                    default_branch = str(meta.get("default_branch") or "main")
                except Exception as exc:  # noqa: BLE001
                    raise HTTPException(
                        status_code=502,
                        detail=f"Could not verify repository '{body.full_name}' on GitHub: {exc}",
                    ) from exc

            repo = s.scalar(
                select(Repository).where(
                    Repository.workspace_id == ctx.workspace_id,
                    Repository.full_name == body.full_name,
                )
            )
            if repo is None:
                repo = Repository(
                    workspace_id=ctx.workspace_id,
                    installation_id=inst.id,
                    github_repo_id=gh_repo_id,
                    full_name=body.full_name,
                    default_branch=default_branch,
                    mode=body.mode,
                    trusted_workflow_path=body.trusted_workflow_path,
                    trusted_workflow_sha=body.trusted_workflow_sha,
                    active=True,
                )
                s.add(repo)
            else:
                repo.installation_id = inst.id
                repo.github_repo_id = gh_repo_id or repo.github_repo_id
                repo.default_branch = default_branch
                repo.mode = body.mode
                repo.trusted_workflow_path = body.trusted_workflow_path
                repo.trusted_workflow_sha = body.trusted_workflow_sha
                repo.active = True
            s.flush()

            slug = body.project_slug or body.full_name.split("/")[-1].lower().replace("_", "-")
            proj = s.scalar(select(Project).where(Project.workspace_id == ctx.workspace_id, Project.slug == slug))
            if proj is None:
                proj = Project(
                    workspace_id=ctx.workspace_id,
                    repository_id=repo.id,
                    slug=slug,
                    name=body.project_name or body.full_name,
                    repository_name=body.full_name,
                    domain=body.domain,
                    adapter_kind="connected_github",
                    is_demo=False,
                )
                s.add(proj)
                s.flush()
            else:
                proj.repository_id = repo.id
                proj.repository_name = body.full_name
                proj.adapter_kind = "connected_github"
            s.commit()
            return {
                "repository_id": repo.id,
                "github_repo_id": repo.github_repo_id,
                "full_name": repo.full_name,
                "default_branch": repo.default_branch,
                "mode": repo.mode,
                "project_id": proj.id,
                "project_slug": proj.slug,
            }

    @app.get("/v1/integrations/github/repositories")
    def github_repositories(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        with session_factory() as s:
            ctx = _auth(s, authorization)
            repos = s.scalars(select(Repository).where(Repository.workspace_id == ctx.workspace_id)).all()
            return {
                "items": [
                    {
                        "id": r.id,
                        "github_repo_id": r.github_repo_id,
                        "full_name": r.full_name,
                        "default_branch": r.default_branch,
                        "mode": r.mode,
                        "preflight_status": r.preflight_status,
                        "trusted_workflow_path": r.trusted_workflow_path,
                        "trusted_workflow_sha": r.trusted_workflow_sha,
                        "active": r.active,
                    }
                    for r in repos
                ]
            }

    @app.post("/v1/integrations/github/preflight")
    def github_preflight(body: RepoPreflightRequest, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        with session_factory() as s:
            ctx = _auth(s, authorization)
            inst = s.scalar(
                select(GitHubInstallation).where(
                    GitHubInstallation.workspace_id == ctx.workspace_id,
                    GitHubInstallation.active.is_(True),
                )
            )
            has_install = inst is not None
            repo_row = s.scalar(
                select(Repository).where(
                    Repository.workspace_id == ctx.workspace_id,
                    Repository.full_name == body.repository_full_name,
                )
            )
            has_approved_pol = s.scalar(
                select(PolicyRevision).where(
                    PolicyRevision.workspace_id == ctx.workspace_id,
                    PolicyRevision.status == "approved",
                )
            ) is not None
            inst_num = inst.installation_id if inst is not None else None
            wf_path = (
                repo_row.trusted_workflow_path
                if repo_row and repo_row.trusted_workflow_path
                else ".github/workflows/impacttrace-verify.yml"
            )
            ref = body.ref or (repo_row.default_branch if repo_row else "main")

        source = "pasted_dry_run" if body.config_yaml else "github_api"
        yaml_text = body.config_yaml
        wf_sha_found: str | None = repo_row.trusted_workflow_sha if repo_row else None
        if not yaml_text and inst_num is not None and gh_client.is_configured:
            found_cfg = gh_client.get_repository_file(
                installation_id=inst_num,
                repository_full_name=body.repository_full_name,
                path=".impacttrace/config.yaml",
                ref=ref,
            )
            if found_cfg is not None:
                yaml_text = found_cfg[0]
            found_wf = gh_client.get_repository_file(
                installation_id=inst_num,
                repository_full_name=body.repository_full_name,
                path=wf_path,
                ref=ref,
            )
            if found_wf is not None and not wf_sha_found:
                wf_sha_found = found_wf[1]

        parsed_cfg = None
        if yaml_text:
            try:
                parsed_cfg = parse_repo_config_yaml(yaml_text)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
        report = run_preflight_checks(
            parsed_cfg,
            has_installation=has_install,
            has_oidc_workflow_pin=bool(body.has_oidc_workflow_pin or (repo_row and repo_row.trusted_workflow_sha)),
            has_approved_policy=has_approved_pol,
        )
        res = report.model_dump(mode="json")
        res["source"] = source
        res["repository_full_name"] = body.repository_full_name
        res["ref"] = ref
        res["workflow_blob_sha"] = wf_sha_found
        return res

    @app.post("/v1/integrations/github/publish")
    def trigger_github_publisher(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        with session_factory() as s:
            ctx = _auth(s, authorization)
            require_role(ctx, "maintainer")
            results = publish_pending_outbox(s, gh_client, workspace_id=ctx.workspace_id)
            return {"processed": len(results), "results": results}

    @app.get("/v1/integrations/github/outbox")
    def list_github_outbox(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        with session_factory() as s:
            ctx = _auth(s, authorization)
            require_role(ctx, "reviewer")
            rows = s.scalars(
                select(PublicationOutbox)
                .where(PublicationOutbox.workspace_id == ctx.workspace_id)
                .order_by(PublicationOutbox.created_at.desc())
                .limit(50)
            ).all()
            return {
                "items": [
                    {
                        "id": r.id,
                        "run_id": r.run_id,
                        "tested_revision": r.tested_revision,
                        "destination": r.destination,
                        "status": r.status,
                        "provider_check_id": r.provider_check_id,
                        "github_check_url": r.github_check_url,
                        "attempt_count": r.attempt_count,
                        "last_error": r.last_error,
                    }
                    for r in rows
                ]
            }

    @app.post("/v1/webhooks/github", status_code=202)
    async def github_webhook(
        request: Request,
        x_github_event: str = Header(default="", alias="X-GitHub-Event"),
        x_github_delivery: str = Header(default="", alias="X-GitHub-Delivery"),
        x_hub_signature_256: str | None = Header(default=None, alias="X-Hub-Signature-256"),
    ) -> Any:
        raw_body = await request.body()
        try:
            verify_webhook_signature(raw_body, x_hub_signature_256, cfg.github_webhook_secret)
            ev = parse_webhook_event(x_github_event, x_github_delivery, raw_body)
        except WebhookVerificationError as exc:
            return _err_response(401, "INVALID_WEBHOOK", str(exc))

        return await run_in_threadpool(_handle_github_event, ev)

    def _handle_github_event(ev: Any) -> Any:
        install_id = ev.installation_id or 0
        metrics.inc("webhook_deliveries_total", event=ev.event_name)
        with session_factory() as s:
            existing = s.scalar(
                select(WebhookDelivery).where(
                    WebhookDelivery.installation_id == install_id,
                    WebhookDelivery.delivery_id == ev.delivery_id,
                )
            )
            if existing is not None:
                return {"status": "duplicate", "delivery_id": ev.delivery_id, "run_id": existing.run_id}

            delivery = WebhookDelivery(
                installation_id=install_id,
                delivery_id=ev.delivery_id,
                event_name=ev.event_name,
                action=ev.action,
                payload_digest=ev.payload_digest,
                status="accepted",
            )
            s.add(delivery)
            s.flush()

            if ev.event_name == "installation" and ev.action in ("deleted", "suspend") and ev.installation_id:
                inst = s.scalar(select(GitHubInstallation).where(GitHubInstallation.installation_id == ev.installation_id))
                if inst is not None:
                    inst.active = False
                    inst.removed_at = _utcnow()
                    for r in s.scalars(select(Repository).where(Repository.installation_id == inst.id)).all():
                        for out in s.scalars(
                            select(PublicationOutbox)
                            .join(InvestigationRun, InvestigationRun.id == PublicationOutbox.run_id)
                            .where(
                                InvestigationRun.repository_name == r.full_name,
                                InvestigationRun.workspace_id == r.workspace_id,
                                PublicationOutbox.status == "pending",
                            )
                        ).all():
                            out.status = "superseded"
                            out.last_error = "Installation removed or suspended."
                s.commit()
                return {"status": "installation_deactivated", "delivery_id": ev.delivery_id}

            if ev.event_name == "installation_repositories" and ev.installation_id:
                removed = ev.raw_payload.get("repositories_removed") or []
                for rem in removed:
                    full_name = str(rem.get("full_name") or "")
                    if not full_name:
                        continue
                    for r in s.scalars(select(Repository).where(Repository.full_name == full_name)).all():
                        r.active = False
                        for out in s.scalars(
                            select(PublicationOutbox)
                            .join(InvestigationRun, InvestigationRun.id == PublicationOutbox.run_id)
                            .where(
                                InvestigationRun.repository_name == r.full_name,
                                InvestigationRun.workspace_id == r.workspace_id,
                                PublicationOutbox.status == "pending",
                            )
                        ).all():
                            out.status = "superseded"
                            out.last_error = "Repository removed from installation."
                s.commit()
                return {"status": "installation_repositories_updated", "delivery_id": ev.delivery_id}

            if (
                ev.event_name == "pull_request"
                and ev.action == "closed"
                and ev.repository_full_name
                and ev.pull_request_number is not None
            ):
                repo = s.scalar(select(Repository).where(Repository.full_name == ev.repository_full_name))
                if repo is not None:
                    active_runs = s.scalars(
                        select(InvestigationRun).where(
                            InvestigationRun.workspace_id == repo.workspace_id,
                            InvestigationRun.repository_name == repo.full_name,
                            InvestigationRun.pull_request_number == ev.pull_request_number,
                            InvestigationRun.phase.notin_(["complete", "cancelled", "superseded", "system_error"]),
                        )
                    ).all()
                    for ar in active_runs:
                        ar.cancel_requested = True
                        ar.cancel_reason = "Pull request closed."
                        ar.phase = "cancelled"
                        ar.finished_at = _utcnow()
                        for out in s.scalars(
                            select(PublicationOutbox).where(
                                PublicationOutbox.run_id == ar.id,
                                PublicationOutbox.status == "pending",
                            )
                        ).all():
                            out.status = "superseded"
                            out.last_error = "Pull request closed."
                s.commit()
                return {"status": "pull_request_closed_handled", "delivery_id": ev.delivery_id}

            if ev.event_name == "workflow_run" and ev.action == "completed" and ev.repository_full_name:
                wf_run = ev.raw_payload.get("workflow_run") or {}
                wf_head = str(wf_run.get("head_sha") or "")
                wf_id = str(wf_run.get("id") or "")
                wf_att = str(wf_run.get("run_attempt") or "1")
                conclusion = str(wf_run.get("conclusion") or "")
                repo = s.scalar(select(Repository).where(Repository.full_name == ev.repository_full_name))
                if repo is None or not wf_head:
                    delivery.status = "ignored_workflow_run"
                    s.commit()
                    return {"status": "ignored", "delivery_id": ev.delivery_id}
                # A repository has many workflows. Only the registered workflow
                # (or a caller referencing its exact reusable pin) may bind this run.
                if not repo.trusted_workflow_path or not repo.trusted_workflow_sha:
                    delivery.status = "workflow_not_approved"
                    s.commit()
                    return {"status": "ignored_unapproved_workflow", "delivery_id": ev.delivery_id}
                expected_ref = f"{repo.full_name}/{repo.trusted_workflow_path}@{repo.trusted_workflow_sha}"
                incoming_references = wf_run.get("referenced_workflows") or []
                if wf_run.get("path") != repo.trusted_workflow_path and not any(
                    item.get("path") == expected_ref and item.get("sha") == repo.trusted_workflow_sha
                    for item in incoming_references
                ):
                    delivery.status = "unrelated_workflow"
                    s.commit()
                    return {"status": "ignored_unrelated_workflow", "delivery_id": ev.delivery_id}
                try:
                    verified_workflow = gh_client.get_workflow_run(
                        installation_id=ev.installation_id,
                        repository_full_name=repo.full_name,
                        run_id=wf_id,
                    )
                except Exception:  # noqa: BLE001
                    s.rollback()
                    return _err_response(503, "WORKFLOW_LOOKUP_UNAVAILABLE", "Unable to verify the workflow run.")
                expected_ref = f"{repo.full_name}/{repo.trusted_workflow_path}@{repo.trusted_workflow_sha}"
                references = verified_workflow.get("referenced_workflows") or []
                matches = verified_workflow.get("path") == repo.trusted_workflow_path or any(
                    item.get("path") == expected_ref and item.get("sha") == repo.trusted_workflow_sha
                    for item in references
                )
                if (not matches or str(verified_workflow.get("id")) != wf_id
                        or verified_workflow.get("head_sha") != wf_head):
                    delivery.status = "unrelated_workflow"
                    s.commit()
                    return {"status": "ignored_unrelated_workflow", "delivery_id": ev.delivery_id}
                wf_att = str(verified_workflow.get("run_attempt") or "1")
                conclusion = str(verified_workflow.get("conclusion") or "")
                project = s.scalar(select(Project).where(Project.repository_id == repo.id))
                if project is None:
                    delivery.status = "no_project_mapping"
                    s.commit()
                    return {"status": "ignored_no_project", "delivery_id": ev.delivery_id}
                existing_run = s.scalar(
                    select(InvestigationRun).where(
                        InvestigationRun.project_id == project.id,
                        InvestigationRun.candidate_revision == wf_head,
                        InvestigationRun.phase.notin_(["cancelled", "superseded"]),
                    ).order_by(InvestigationRun.created_at.desc())
                )
                if existing_run is None:
                    # Actions completed/arrived before pull_request webhook — bind awaiting record!
                    ctx = AuthContext(
                        user_id="github-app",
                        email="github-app@impacttrace.local",
                        name="GitHub App",
                        workspace_id=repo.workspace_id,
                        role="operator",
                    )
                    req = CreateRunRequest(
                        project_id=project.slug,
                        base_revision=str(wf_run.get("base_sha") or wf_head),
                        candidate_revision=wf_head,
                    )
                    existing_run = _create_run_record(
                        s, ctx=ctx, project=project, req=req, provenance="connected_pull_request"
                    )
                    existing_run.github_repository_id = ev.repository_id or repo.github_repo_id
                    existing_run.github_installation_id = ev.installation_id
                    existing_run.phase = "awaiting_evidence"
                if existing_run.actions_run_id and (
                    existing_run.actions_run_id != wf_id or existing_run.actions_run_attempt != wf_att
                ):
                    delivery.status = "different_actions_attempt"
                    s.commit()
                    return {"status": "ignored_different_actions_attempt", "delivery_id": ev.delivery_id}
                existing_run.actions_run_id = existing_run.actions_run_id or wf_id
                existing_run.actions_run_attempt = existing_run.actions_run_attempt or wf_att
                if (conclusion in ("failure", "timed_out", "cancelled")
                        and not existing_run.evidence_bundle_digest
                        and existing_run.phase not in ("complete", "system_error")):
                    existing_run.phase = "cancelled" if conclusion == "cancelled" else "complete"
                    existing_run.decision = None if conclusion == "cancelled" else "hold"
                    existing_run.decision_label = None if conclusion == "cancelled" else "Inconclusive"
                    existing_run.summary = f"GitHub Actions workflow concluded with '{conclusion}' before submitting verified evidence."
                    existing_run.finished_at = _utcnow()
                    append_run_event(
                        s,
                        existing_run,
                        event_type="workflow.failed",
                        stage="replay",
                        summary=existing_run.summary,
                        payload={"actions_run_id": wf_id, "conclusion": conclusion},
                    )
                    if conclusion != "cancelled":
                        s.add(
                            PublicationOutbox(
                                workspace_id=existing_run.workspace_id,
                                run_id=existing_run.id,
                                tested_revision=existing_run.candidate_revision,
                                destination="github_check",
                                report_version=1,
                                payload_json={
                                    "name": "ImpactTrace AI — Semantic Compatibility",
                                    "head_sha": existing_run.candidate_revision,
                                    "external_id": f"{existing_run.id}:wf_fail",
                                    "status": "completed",
                                    "conclusion": "failure" if existing_run.enforcement_mode and not existing_run.is_fork else "action_required",
                                    "output": {
                                        "title": f"Inconclusive — workflow {conclusion}",
                                        "summary": existing_run.summary,
                                    },
                                },
                                status="pending",
                            )
                        )
                delivery.run_id = existing_run.id
                s.commit()
                return {"status": "workflow_run_linked", "delivery_id": ev.delivery_id, "run_id": existing_run.id}

            if (
                ev.event_name == "pull_request"
                and ev.action in ("opened", "synchronize", "reopened")
                and ev.repository_full_name
                and ev.head_sha
                and ev.base_sha
            ):
                repo = s.scalar(select(Repository).where(Repository.full_name == ev.repository_full_name))
                if repo is None:
                    delivery.status = "unregistered_repo"
                    s.commit()
                    return {"status": "ignored_unregistered_repo", "delivery_id": ev.delivery_id}
                project = s.scalar(select(Project).where(Project.repository_id == repo.id))
                if project is None:
                    delivery.status = "no_project_mapping"
                    s.commit()
                    return {"status": "ignored_no_project", "delivery_id": ev.delivery_id}

                # Check if Actions workflow_run already arrived first for this head_sha!
                pre_bound = s.scalar(
                    select(InvestigationRun).where(
                        InvestigationRun.project_id == project.id,
                        InvestigationRun.candidate_revision == ev.head_sha,
                        InvestigationRun.pull_request_number.is_(None),
                        InvestigationRun.phase.notin_(["cancelled", "superseded"]),
                    )
                )
                wf_ref = (
                    f"{repo.full_name}/{repo.trusted_workflow_path}@{repo.trusted_workflow_sha}"
                    if repo.trusted_workflow_path and repo.trusted_workflow_sha
                    else (f"{repo.full_name}/{repo.trusted_workflow_path}@" if repo.trusted_workflow_path else None)
                )
                if pre_bound is not None:
                    pre_bound.pull_request_number = ev.pull_request_number
                    pre_bound.base_revision = ev.base_sha
                    pre_bound.github_repository_id = ev.repository_id or repo.github_repo_id
                    pre_bound.github_installation_id = ev.installation_id
                    pre_bound.approved_workflow_ref = wf_ref
                    pre_bound.is_fork = ev.is_fork
                    pre_bound.enforcement_mode = bool(repo.mode == "enforcement" and not ev.is_fork)
                    new_run = pre_bound
                else:
                    ctx = AuthContext(
                        user_id="github-app",
                        email="github-app@impacttrace.local",
                        name="GitHub App",
                        workspace_id=repo.workspace_id,
                        role="operator",
                    )
                    req = CreateRunRequest(
                        project_id=project.slug,
                        base_revision=ev.base_sha,
                        candidate_revision=ev.head_sha,
                        pull_request_number=ev.pull_request_number,
                    )
                    new_run = _create_run_record(
                        s, ctx=ctx, project=project, req=req, provenance="connected_pull_request"
                    )
                    new_run.github_repository_id = ev.repository_id or repo.github_repo_id
                    new_run.github_installation_id = ev.installation_id
                    new_run.approved_workflow_ref = wf_ref
                    new_run.is_fork = ev.is_fork
                    new_run.enforcement_mode = bool(repo.mode == "enforcement" and not ev.is_fork)
                # Supersede any prior active runs for the same PR on older heads!
                if ev.pull_request_number is not None:
                    older_runs = s.scalars(
                        select(InvestigationRun).where(
                            InvestigationRun.project_id == project.id,
                            InvestigationRun.pull_request_number == ev.pull_request_number,
                            InvestigationRun.id != new_run.id,
                            InvestigationRun.candidate_revision != ev.head_sha,
                            InvestigationRun.phase.notin_(["cancelled", "superseded"]),
                        )
                    ).all()
                    for old in older_runs:
                        old.superseded_by_run_id = new_run.id
                        if old.phase not in ("complete", "system_error"):
                            old.phase = "superseded"
                        for out in s.scalars(
                            select(PublicationOutbox).where(
                                PublicationOutbox.run_id == old.id,
                                PublicationOutbox.status == "pending",
                            )
                        ).all():
                            out.status = "superseded"
                delivery.run_id = new_run.id
                s.commit()
                return {"status": "queued", "delivery_id": ev.delivery_id, "run_id": new_run.id}

            s.commit()
            return {"status": "recorded", "delivery_id": ev.delivery_id}

    @app.post("/v1/runner/context")
    def runner_context(body: RunnerContextRequest, authorization: str | None = Header(default=None)) -> Any:
        if not authorization or not authorization.lower().startswith("bearer "):
            return _err_response(401, "MISSING_OIDC_TOKEN", "Bearer GitHub Actions OIDC token required.")
        with session_factory() as session:
            try:
                return resolve_runner_context(session, body, authorization.split(" ", 1)[1],
                    cfg, gh_client, oidc_public_key_pem)
            except IngestionError as error:
                session.rollback()
                return _err_response(error.status_code, error.code, error.message)

    @app.post("/v1/runner/artifacts", status_code=202)
    async def ingest_runner_artifact(
        request: Request,
        authorization: str | None = Header(default=None),
    ) -> Any:
        """Trusted OIDC-authenticated runner evidence ingestion endpoint.

        Strictly validates identity and pinned revisions against server-owned records
        and always recomputes the release decision from the submitted observations.
        """
        if not authorization or not authorization.lower().startswith("bearer "):
            return _err_response(401, "MISSING_OIDC_TOKEN", "Bearer GitHub Actions OIDC token required.")
        token = authorization.split(" ", 1)[1].strip()
        raw_payload = await request.json()
        try:
            submission = ObservationBundleSubmission.model_validate(raw_payload)
        except ValidationError as exc:
            return _err_response(
                422,
                "INVALID_OBSERVATION_BUNDLE",
                "Runner observation bundle failed strict schema validation.",
                field_details={"errors": exc.errors()},
            )
        with session_factory() as s:
            try:
                return ingest_runner_observation_bundle(
                    s,
                    token=token,
                    submission=submission,
                    settings=cfg,
                    artifact_store=store,
                    oidc_public_key_pem=oidc_public_key_pem,
                )
            except IngestionError as exc:
                s.rollback()
                return _err_response(exc.status_code, exc.code, exc.message)

    if cfg.console_dist:
        mount_console(app, cfg.console_dist)
    return app


app = create_app()
