"""ImpactTrace AI FastAPI /v1 service."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse, StreamingResponse
from sqlalchemy import case, desc, or_, select, text
from sqlalchemy.orm import Session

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
    RepoPreflightRequest,
    VerifyRunRequest,
)
from apps.worker.orchestrator import drain_all_jobs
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
    Policy as PolicyContract,
)
from packages.contracts.models import (
    RuleSpec,
    RunReport,
)
from packages.evidence import ArtifactStore, build_artifact_store
from packages.github import (
    GitHubAppClient,
    OidcVerificationError,
    WebhookVerificationError,
    parse_repo_config_yaml,
    parse_webhook_event,
    run_preflight_checks,
    verify_github_oidc_token,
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
        )
        .order_by(desc(PolicyRevision.created_at))
    )
    if pol_rev is None:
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
    auto_create_schema: bool = True,
    auto_seed_demo: bool = True,
) -> FastAPI:
    cfg = settings or ApiSettings()
    configure_logging(json_logs=False)
    engine = create_db_engine(cfg.database_url)
    session_factory = create_session_factory(engine)
    store = artifact_store or build_artifact_store(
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
    gh_client = GitHubAppClient(app_id=cfg.github_app_id, private_key_pem=cfg.github_private_key)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
        if auto_create_schema:
            Base.metadata.create_all(bind=engine)
        if auto_seed_demo and cfg.enable_demo_mode:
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
        return resolve_auth_context(session, authorization, enable_demo_mode=cfg.enable_demo_mode)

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
            "model_adapter": adapter.model_identifier,
            "model_available": adapter.available,
            "github_app_configured": gh_client.is_configured,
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
        if not cfg.allow_local_dev_login:
            raise HTTPException(status_code=403, detail="Local developer login is disabled.")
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

    @app.post("/v1/demo/start", status_code=202)
    def demo_start(body: DemoStartRequest) -> Any:
        if not cfg.enable_demo_mode:
            raise HTTPException(status_code=403, detail="Demo mode is disabled.")
        with session_factory() as s:
            seed_demo_workspace(s)
            ctx = AuthContext(
                user_id="usr_demo_reviewer",
                email="demo@impacttrace.local",
                name="Demo Reviewer",
                workspace_id=DEMO_WORKSPACE_ID,
                role="owner",
                is_demo_guest=True,
            )
            project_slug = "commerce"
            if body.domain == "inventory":
                inv_proj = s.scalar(
                    select(Project).where(Project.workspace_id == DEMO_WORKSPACE_ID, Project.slug == "inventory")
                )
                if inv_proj is None:
                    inv_proj = Project(
                        workspace_id=DEMO_WORKSPACE_ID,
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
    def demo_reset() -> dict[str, Any]:
        if not cfg.enable_demo_mode:
            raise HTTPException(status_code=403, detail="Demo mode is disabled.")
        with session_factory() as s:
            ws = s.get(Workspace, DEMO_WORKSPACE_ID)
            if ws is not None and not ws.is_demo:
                raise HTTPException(status_code=403, detail="Refusing to reset non-demo workspace.")
            demo_runs = s.scalars(
                select(InvestigationRun).where(InvestigationRun.workspace_id == DEMO_WORKSPACE_ID)
            ).all()
            deleted_count = len(demo_runs)
            for dr in demo_runs:
                s.delete(dr)
            s.flush()
            for w in s.scalars(select(Waiver).where(Waiver.workspace_id == DEMO_WORKSPACE_ID)).all():
                s.delete(w)
            s.add(
                AuditLog(
                    workspace_id=DEMO_WORKSPACE_ID,
                    project_id=DEMO_PROJECT_ID,
                    actor="demo-reset",
                    action="demo_workspace_reset",
                    target_type="workspace",
                    target_id=DEMO_WORKSPACE_ID,
                    metadata_json={"deleted_runs": deleted_count},
                )
            )
            s.commit()
            seed_demo_workspace(s)
        return {"status": "reset", "workspace_id": DEMO_WORKSPACE_ID, "deleted_runs": deleted_count}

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
                )
            ).all()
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
                    "result": v.result_json,
                }
                for v in vlinks
            ]
            data["report"] = run.report_json
            return data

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
            req = CreateRunRequest(
                project_id=project.slug,
                base_revision=parent.base_revision,
                candidate_revision=parent.candidate_revision,
                consumer_revisions={**parent.consumer_revisions_json, "checkout-a": body.fix_digest},
                pull_request_number=parent.pull_request_number,
                required_repeats=parent.required_repeats,
                checkout_a_variant=body.checkout_a_variant,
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
            rev.status = "approved"
            rev.approved_by = body.approved_by.strip()
            rev.approved_at = _utcnow()
            pol = s.get(Policy, rev.policy_id)
            if pol is not None:
                pol.current_version = rev.version
            s.add(
                AuditLog(
                    workspace_id=ctx.workspace_id,
                    project_id=pol.project_id if pol else None,
                    actor=body.approved_by.strip(),
                    action="policy_approved",
                    target_type="policy_revision",
                    target_id=rev.id,
                    after_ref=rev.content_digest,
                )
            )
            s.commit()
            return {"policy_id": rev.policy_id, "revision_id": rev.id, "version": rev.version, "status": "approved", "content_digest": rev.content_digest}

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
                "webhook_secret_configured": bool(cfg.github_webhook_secret),
                "app_slug": cfg.github_app_slug,
                "installations": [
                    {
                        "installation_id": i.installation_id,
                        "account_login": i.account_login,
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

    @app.get("/v1/integrations/github/repositories")
    def github_repositories(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        with session_factory() as s:
            ctx = _auth(s, authorization)
            repos = s.scalars(select(Repository).where(Repository.workspace_id == ctx.workspace_id)).all()
            return {
                "items": [
                    {
                        "id": r.id,
                        "full_name": r.full_name,
                        "default_branch": r.default_branch,
                        "mode": r.mode,
                        "preflight_status": r.preflight_status,
                        "trusted_workflow_path": r.trusted_workflow_path,
                        "active": r.active,
                    }
                    for r in repos
                ]
            }

    @app.post("/v1/integrations/github/preflight")
    def github_preflight(body: RepoPreflightRequest, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        with session_factory() as s:
            ctx = _auth(s, authorization)
            has_install = s.scalar(
                select(GitHubInstallation).where(
                    GitHubInstallation.workspace_id == ctx.workspace_id,
                    GitHubInstallation.active.is_(True),
                )
            ) is not None
            has_approved_pol = s.scalar(
                select(PolicyRevision).where(
                    PolicyRevision.workspace_id == ctx.workspace_id,
                    PolicyRevision.status == "approved",
                )
            ) is not None
        parsed_cfg = None
        if body.config_yaml:
            try:
                parsed_cfg = parse_repo_config_yaml(body.config_yaml)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
        report = run_preflight_checks(
            parsed_cfg,
            has_installation=has_install,
            has_oidc_workflow_pin=body.has_oidc_workflow_pin,
            has_approved_policy=has_approved_pol,
        )
        return report.model_dump(mode="json")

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

            if ev.event_name == "installation" and ev.action == "deleted" and ev.installation_id:
                inst = s.scalar(select(GitHubInstallation).where(GitHubInstallation.installation_id == ev.installation_id))
                if inst is not None:
                    inst.active = False
                    inst.removed_at = _utcnow()
                s.commit()
                return {"status": "installation_deactivated", "delivery_id": ev.delivery_id}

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

    @app.post("/v1/runner/artifacts", status_code=202)
    async def ingest_runner_artifact(
        request: Request,
        authorization: str | None = Header(default=None),
    ) -> Any:
        """Trusted OIDC-authenticated runner evidence ingestion endpoint."""
        if not authorization or not authorization.lower().startswith("bearer "):
            return _err_response(401, "MISSING_OIDC_TOKEN", "Bearer GitHub Actions OIDC token required.")
        token = authorization.split(" ", 1)[1].strip()
        payload = await request.json()
        expected_repo = str(payload.get("repository", ""))
        expected_sha = str(payload.get("head_sha", ""))
        run_id = str(payload.get("run_id", ""))
        if not expected_repo or not expected_sha or not run_id:
            return _err_response(422, "INVALID_HANDOFF", "repository, head_sha, and run_id are required.")

        try:
            claims = verify_github_oidc_token(
                token,
                expected_issuer=cfg.github_oidc_issuer,
                expected_audience=cfg.github_oidc_audience,
                expected_repository=expected_repo,
                expected_sha=expected_sha,
            )
        except OidcVerificationError as exc:
            return _err_response(403, "OIDC_VERIFICATION_FAILED", str(exc))

        with session_factory() as s:
            run = s.get(InvestigationRun, run_id)
            if run is None or run.superseded_by_run_id:
                return _err_response(409, "STALE_OR_MISSING_RUN", "Target run missing or already superseded.")
            if run.candidate_revision != claims.sha:
                return _err_response(409, "SHA_MISMATCH", "OIDC commit SHA does not match run candidate revision.")
            report_data = payload.get("report")
            if isinstance(report_data, dict):
                validated = RunReport.model_validate(report_data)
                stored = store.put_json(f"{run.workspace_id}/{run.id}/runner_report.v1.json", validated.model_dump(mode="json"))
                run.report_json = validated.model_dump(mode="json")
                run.report_digest = validated.report_digest
                run.decision = validated.decision.value
                run.decision_label = validated.decision_label
                run.phase = "complete"
                s.add(
                    EvidenceArtifact(
                        workspace_id=run.workspace_id,
                        run_id=run.id,
                        storage_backend=stored.backend,
                        storage_key=stored.key,
                        media_type=stored.media_type,
                        sha256=stored.sha256,
                        size_bytes=stored.size_bytes,
                        redacted=True,
                        retention_until=stored.retention_until,
                    )
                )
                s.commit()
            return {"status": "accepted", "run_id": run.id, "verified_sha": claims.sha, "actions_run_id": claims.run_id}

    return app


app = create_app()
