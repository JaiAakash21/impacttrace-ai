"""Trusted OIDC-authenticated runner evidence ingestion with server-side recomputation."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.config import ApiSettings
from apps.worker.orchestrator import _load_active_waivers
from apps.worker.queue import append_run_event, enqueue_stage_job
from db.models import (
    AuditLog,
    EvidenceArtifact,
    ExecutionAttempt,
    Finding,
    GitHubInstallation,
    InvestigationRun,
    Observation,
    PolicyRevision,
    Project,
    PublicationOutbox,
    Repository,
    RuleEvaluation,
    TraceStepRecord,
    UsedOidcJti,
    VerificationRun,
    Workspace,
)
from packages.contracts.digest import sha256_digest
from packages.contracts.models import (
    ArtifactRef,
    Consumer,
    EvidenceBundle,
    Policy,
    ReleaseDecision,
    RevisionRef,
    RuleSpec,
    RunReport,
    Side,
    VerificationLink,
    Workflow,
    decision_display_label,
)
from packages.contracts.models import (
    Project as ProjectContract,
)
from packages.contracts.models import (
    Workspace as WorkspaceContract,
)
from packages.evidence import ArtifactStore
from packages.github.app_client import build_check_run_payload
from packages.github.oidc import OidcVerificationError, verify_github_oidc_token
from packages.policy.evaluator import evaluate_evidence_bundle, evaluate_repair_verification


class IngestionError(Exception):
    """Structured rejection raised during runner artifact ingestion."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


class ObservationBundleSubmission(BaseModel):
    """Strict handoff schema for trusted GitHub Actions evidence ingestion.

    Any submitted_decision field is ignored; the API always recomputes the verdict
    server-side from the validated observations and frozen policy.
    """

    model_config = ConfigDict(extra="forbid")

    run_id: str = Field(min_length=1)
    workspace_id: str | None = None
    repository: str = Field(min_length=1)
    repository_id: int | str
    pull_request_number: int | None = None
    base_sha: str = Field(min_length=1)
    head_sha: str = Field(min_length=1)
    merge_sha: str | None = None
    actions_run_id: str = Field(min_length=1)
    actions_run_attempt: str = Field(default="1", min_length=1)
    workflow_ref: str = Field(min_length=1)
    harness_sha: str | None = None
    evidence_bundle: EvidenceBundle
    # Deprecated/untrusted field accepted solely so callers attempting to forge a decision
    # are explicitly overridden and audited rather than silently trusted.
    submitted_decision: str | None = None


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _ensure_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _load_frozen_server_policy(
    session: Session,
    run: InvestigationRun,
    bundle: EvidenceBundle,
) -> Policy:
    if run.policy_revision_id:
        pol_rev = session.get(PolicyRevision, run.policy_revision_id)
        if pol_rev is None:
            raise IngestionError(409, "POLICY_MISSING", "Pinned policy revision not found on server.")
        rules = [RuleSpec.model_validate(r) for r in pol_rev.rules_json]
        pol = Policy(
            id=pol_rev.policy_id,
            project_id=bundle.policy.project_id,
            version=pol_rev.version,
            rules=rules,
            approved_by=pol_rev.approved_by,
            approved_at=_ensure_utc(pol_rev.approved_at) if pol_rev.approved_at else None,
            content_digest=Policy.compute_digest(pol_rev.version, rules),
        )
        if pol.content_digest != run.policy_digest:
            raise IngestionError(409, "POLICY_DIGEST_MISMATCH", "Stored policy revision digest does not match run pin.")
        if bundle.policy.content_digest != pol.content_digest:
            raise IngestionError(409, "POLICY_DIGEST_MISMATCH", "Submitted bundle policy digest does not match frozen server policy.")
        return pol

    if bundle.policy.content_digest != run.policy_digest:
        raise IngestionError(409, "POLICY_DIGEST_MISMATCH", "Submitted bundle policy digest does not match pinned run policy digest.")
    return bundle.policy


def _validate_bundle_revisions(run: InvestigationRun, bundle: EvidenceBundle) -> None:
    if not bundle.scenarios or not bundle.attempts or not bundle.observations:
        raise IngestionError(422, "EMPTY_EVIDENCE", "Evidence bundle must contain scenarios, attempts, and observations.")
    if bundle.run_id != run.id:
        raise IngestionError(409, "RUN_ID_MISMATCH", "Evidence bundle run_id does not match target investigation run.")
    if bundle.fixture.content_digest != run.fixture_digest:
        raise IngestionError(409, "FIXTURE_DIGEST_MISMATCH", "Evidence bundle fixture digest does not match pinned fixture.")

    seen_consumer_rev: dict[str, str] = {}
    pinned_consumers = dict(run.consumer_revisions_json or {})
    for att in bundle.attempts:
        if att.side == Side.BASELINE and att.provider_revision.value != run.base_revision:
            raise IngestionError(
                409,
                "BASE_SHA_MISMATCH",
                f"Attempt {att.execution_id} baseline provider revision '{att.provider_revision.value}' != '{run.base_revision}'.",
            )
        if att.side == Side.CANDIDATE and att.provider_revision.value != run.candidate_revision:
            raise IngestionError(
                409,
                "HEAD_SHA_MISMATCH",
                f"Attempt {att.execution_id} candidate provider revision '{att.provider_revision.value}' != '{run.candidate_revision}'.",
            )
        prev = seen_consumer_rev.get(att.consumer_id)
        if prev is not None and prev != att.consumer_revision.value:
            raise IngestionError(
                409,
                "CONSUMER_REVISION_DRIFT",
                f"Consumer '{att.consumer_id}' changed revision between attempts ('{prev}' vs '{att.consumer_revision.value}').",
            )
        seen_consumer_rev[att.consumer_id] = att.consumer_revision.value
        expected_consumer = pinned_consumers.get(att.consumer_id)
        if expected_consumer and att.consumer_revision.value != expected_consumer:
            raise IngestionError(
                409,
                "CONSUMER_REVISION_MISMATCH",
                f"Consumer '{att.consumer_id}' revision '{att.consumer_revision.value}' != pinned '{expected_consumer}'.",
            )


def ingest_runner_observation_bundle(
    session: Session,
    *,
    token: str,
    submission: ObservationBundleSubmission,
    settings: ApiSettings,
    artifact_store: ArtifactStore,
    oidc_public_key_pem: str | bytes | None = None,
) -> dict[str, Any]:
    """Validate identity + revisions against server records and recompute verdict from observations."""
    run = session.get(InvestigationRun, submission.run_id)
    if run is None:
        raise IngestionError(404, "RUN_NOT_FOUND", "Target investigation run was not found.")

    if submission.workspace_id and submission.workspace_id != run.workspace_id:
        raise IngestionError(403, "CROSS_WORKSPACE", "Submission workspace does not match target run workspace.")
    if run.cancel_requested or run.phase == "cancelled":
        raise IngestionError(409, "RUN_CANCELLED", "Target investigation run has been cancelled.")
    if run.superseded_by_run_id or run.phase == "superseded":
        raise IngestionError(409, "STALE_SUPERSEDED_RUN", "Target investigation run has been superseded by a newer head.")

    project = session.get(Project, run.project_id)
    workspace = session.get(Workspace, run.workspace_id)
    if project is None or workspace is None:
        raise IngestionError(409, "MISSING_TENANT_RECORDS", "Run workspace or project record is missing.")

    repo: Repository | None = None
    if project.repository_id:
        repo = session.get(Repository, project.repository_id)
    if repo is None:
        repo = session.scalar(
            select(Repository).where(
                Repository.workspace_id == run.workspace_id,
                Repository.full_name == run.repository_name,
            )
        )
    if repo is None or not repo.active or repo.workspace_id != run.workspace_id:
        raise IngestionError(403, "REPOSITORY_INACTIVE", "Repository is not actively connected in this workspace.")

    if repo.installation_id is None:
        raise IngestionError(403, "INSTALLATION_INACTIVE", "Repository has no linked GitHub App installation.")
    inst = session.get(GitHubInstallation, repo.installation_id)
    if inst is None or not inst.active or inst.removed_at is not None or inst.workspace_id != run.workspace_id:
        raise IngestionError(403, "INSTALLATION_INACTIVE", "GitHub App installation is inactive or revoked.")
    if run.github_installation_id is not None and run.github_installation_id != inst.installation_id:
        raise IngestionError(403, "INSTALLATION_MISMATCH", "Run installation ID does not match active installation.")

    expected_repo_id = run.github_repository_id or repo.github_repo_id
    if expected_repo_id is None:
        raise IngestionError(409, "MISSING_REPO_ID", "Server repository record lacks an immutable GitHub repository ID.")
    if submission.repository.lower() != repo.full_name.lower():
        raise IngestionError(409, "REPO_MISMATCH", f"Repository '{submission.repository}' != '{repo.full_name}'.")
    if str(submission.repository_id) != str(expected_repo_id):
        raise IngestionError(409, "REPO_ID_MISMATCH", "Submitted repository_id does not match server record.")
    # Manual verification can omit PR metadata; its canonical run owns the PR
    # association. An explicitly supplied conflicting PR is still rejected.
    if submission.pull_request_number is not None and submission.pull_request_number != run.pull_request_number:
        raise IngestionError(409, "PR_MISMATCH", "Submitted pull request number does not match target run.")
    if submission.base_sha != run.base_revision:
        raise IngestionError(409, "BASE_SHA_MISMATCH", "Submitted base_sha does not match run base_revision.")
    if submission.head_sha != run.candidate_revision:
        raise IngestionError(409, "HEAD_SHA_MISMATCH", "Submitted head_sha does not match run candidate_revision.")

    expected_wf_prefix: str | None = run.approved_workflow_ref
    if not expected_wf_prefix:
        if not repo.trusted_workflow_path:
            raise IngestionError(409, "MISSING_WORKFLOW_PIN", "Trusted workflow path is not pinned for this repository.")
        if repo.trusted_workflow_sha:
            expected_wf_prefix = f"{repo.full_name}/{repo.trusted_workflow_path}@{repo.trusted_workflow_sha}"
        else:
            expected_wf_prefix = f"{repo.full_name}/{repo.trusted_workflow_path}@"
    pin = expected_wf_prefix.rsplit("@", 1)[-1]
    if len(pin) != 40 or any(c not in "0123456789abcdef" for c in pin):
        raise IngestionError(409, "MISSING_WORKFLOW_PIN", "Approve an immutable workflow SHA before ingesting evidence.")

    if run.approved_harness_sha and submission.harness_sha != run.approved_harness_sha:
        raise IngestionError(409, "HARNESS_SHA_MISMATCH", "Submitted harness_sha does not match approved harness revision.")

    if run.actions_run_id and submission.actions_run_id != run.actions_run_id:
        raise IngestionError(409, "ACTIONS_RUN_ID_MISMATCH", "Submitted actions_run_id does not match run binding.")
    if run.actions_run_attempt and submission.actions_run_attempt != run.actions_run_attempt:
        raise IngestionError(409, "ACTIONS_ATTEMPT_MISMATCH", "Submitted actions_run_attempt conflicts with bound attempt.")

    try:
        claims = verify_github_oidc_token(
            token,
            expected_issuer=settings.github_oidc_issuer,
            expected_audience=settings.github_oidc_audience,
            expected_repository=repo.full_name,
            expected_repository_id=str(expected_repo_id),
            expected_workflow_ref_prefix=expected_wf_prefix,
            expected_sha=None,
            expected_run_id=submission.actions_run_id,
            expected_run_attempt=submission.actions_run_attempt,
            require_jti=True,
            public_key_pem=oidc_public_key_pem,
        )
    except OidcVerificationError as exc:
        raise IngestionError(403, "OIDC_VERIFICATION_FAILED", str(exc)) from exc

    if claims.sha not in {run.candidate_revision, run.merge_sha}:
        raise IngestionError(403, "SHA_MISMATCH", "Token does not identify the pinned head or verified merge.")

    if claims.workflow_ref and submission.workflow_ref != claims.workflow_ref:
        raise IngestionError(403, "WORKFLOW_REF_MISMATCH", "Submitted workflow_ref does not match OIDC claim.")
    assert claims.jti is not None
    if session.get(UsedOidcJti, claims.jti) is not None:
        raise IngestionError(403, "OIDC_TOKEN_REPLAYED", "OIDC token jti has already been consumed.")

    bundle = submission.evidence_bundle
    _validate_bundle_revisions(run, bundle)
    frozen_policy = _load_frozen_server_policy(session, run, bundle)
    bundle_digest = sha256_digest(bundle.model_dump(mode="json"))

    # Handle idempotent retry vs conflicting duplicate submission.
    if run.evidence_bundle_digest is not None:
        if (
            run.evidence_bundle_digest == bundle_digest
            and run.actions_run_id == claims.run_id
            and run.actions_run_attempt == claims.run_attempt
        ):
            session.add(
                UsedOidcJti(
                    jti=claims.jti,
                    run_id=run.id,
                    expires_at=datetime.fromtimestamp(claims.expires_at, tz=UTC),
                )
            )
            session.commit()
            return {
                "status": "idempotent_replay",
                "run_id": run.id,
                "verified_sha": claims.sha,
                "actions_run_id": claims.run_id,
                "actions_run_attempt": claims.run_attempt,
                "decision": run.decision,
                "decision_label": run.decision_label,
                "report_digest": run.report_digest,
                "server_recomputed": True,
                "ignored_submitted_decision": submission.submitted_decision is not None,
            }
        raise IngestionError(
            409,
            "CONFLICTING_DUPLICATE",
            "Run already has different ingested evidence or a different Actions attempt.",
        )

    now = _utcnow()
    active_waivers = _load_active_waivers(session, run)
    eval_bundle = bundle.model_copy(update={"policy": frozen_policy, "waivers": active_waivers})

    decision, summary, evals, findings, coverage, applied_waivers = evaluate_evidence_bundle(
        eval_bundle,
        project_id=project.id,
        candidate_digest=run.candidate_revision,
        evaluation_time=now,
        required_repeats=run.required_repeats,
    )

    repair_check = None
    verification_link = None
    if run.parent_run_id:
        parent = session.get(InvestigationRun, run.parent_run_id)
        verification = session.scalar(select(VerificationRun).where(VerificationRun.verification_run_id == run.id))
        if parent is None or not parent.report_json or verification is None:
            raise IngestionError(409, "PARENT_EVIDENCE_MISSING", "Linked verification requires the original immutable report.")
        if parent.policy_digest != run.policy_digest or parent.fixture_digest != run.fixture_digest:
            raise IngestionError(409, "REPAIR_CONTEXT_DRIFT", "Repair policy and fixture must match the original investigation.")
        parent_report = RunReport.model_validate(parent.report_json)
        parent_artifact = next((a for a in parent_report.artifacts if a.key.endswith("/evidence_bundle.v1.json")), None)
        if parent_artifact is None:
            raise IngestionError(409, "PARENT_EVIDENCE_MISSING", "Original scenario evidence is unavailable.")
        parent_bundle = EvidenceBundle.model_validate_json(artifact_store.get_bytes(
            parent_artifact.key, expected_sha256=parent_artifact.sha256,
        ))
        submitted_scenarios = {scenario.id: scenario for scenario in eval_bundle.scenarios}
        for original in parent_bundle.scenarios:
            if not (original.mandatory or original.is_control or original.is_alternate_selection):
                continue
            current = submitted_scenarios.get(original.id)
            if current is None or any(getattr(current, key) != getattr(original, key) for key in (
                "consumer_id", "workflow_id", "action_sequence", "normalized_input_digest", "expected_facts",
                "applicable_rule_ids", "mandatory", "is_control", "is_alternate_selection",
            )):
                raise IngestionError(409, "REPAIR_SUITE_DRIFT", "Repair must retain the original mandatory, control and alternate-selection cases.")
        original_ids = sorted({f.scenario_id for f in parent_report.findings if f.id in run.parent_finding_ids})
        repair_check = evaluate_repair_verification(
            parent_run_id=parent.id, parent_finding_ids=run.parent_finding_ids,
            original_scenario_ids=original_ids, scenarios=eval_bundle.scenarios,
            evaluations=evals, policy_rules={r.id: r for r in frozen_policy.rules}, decision=decision,
        )
        if not repair_check.cleared and decision in {ReleaseDecision.PASS, ReleaseDecision.PASS_WITH_ADVISORIES}:
            decision = ReleaseDecision.HOLD
            summary = "Inconclusive: linked repair did not complete every required verification check."
        before = dict(parent.consumer_revisions_json or {})
        after = dict(run.consumer_revisions_json or {})
        verification_link = VerificationLink(
            parent_run_id=parent.id, parent_finding_ids=run.parent_finding_ids,
            fix_digest=verification.fix_digest,
            consumer_revisions_before=before, consumer_revisions_after=after,
            changed_consumers=sorted(k for k in after if after[k] != before.get(k)),
            verified_all_mandatory=repair_check.mandatory_suite_passed,
        )
        verification.cleared = repair_check.cleared
        verification.result_json = repair_check.model_dump(mode="json")

    stored_bundle = artifact_store.put_json(
        f"{run.workspace_id}/{run.id}/evidence_bundle.v1.json",
        bundle.model_dump(mode="json"),
        redact=True,
    )
    bundle_art_ref = ArtifactRef(
        key=stored_bundle.key,
        media_type=stored_bundle.media_type,
        sha256=stored_bundle.sha256,
        size_bytes=stored_bundle.size_bytes,
        redacted=True,
    )

    consumers_map: dict[str, Consumer] = {}
    for att in bundle.attempts:
        if att.consumer_id not in consumers_map:
            consumers_map[att.consumer_id] = Consumer(
                id=att.consumer_id,
                project_id=project.id,
                slug=att.consumer_id,
                name=att.consumer_id,
                owner=repo.full_name,
                repository=repo.full_name,
                manifest_revision=submission.workflow_ref,
                revision=att.consumer_revision,
            )
    workflows_map: dict[str, Workflow] = {}
    for sc in bundle.scenarios:
        if sc.workflow_id not in workflows_map:
            workflows_map[sc.workflow_id] = Workflow(
                id=sc.workflow_id,
                consumer_id=sc.consumer_id,
                slug=sc.workflow_id,
                name=sc.name,
                registered_actions=sc.action_sequence,
                critical=sc.mandatory,
            )

    started = _ensure_utc(run.started_at) if run.started_at else min(att.started_at for att in bundle.attempts)
    elapsed_ms = max(0, int((now - started).total_seconds() * 1000))
    report_dict: dict[str, Any] = {
        "schema_version": "1.0.0",
        "run_id": run.id,
        "workspace": WorkspaceContract(
            id=workspace.id,
            slug=workspace.slug,
            name=workspace.name,
            created_at=_ensure_utc(workspace.created_at),
        ).model_dump(mode="json"),
        "project": ProjectContract(
            id=project.id,
            workspace_id=workspace.id,
            slug=project.slug,
            repository=repo.full_name,
            created_at=_ensure_utc(project.created_at),
        ).model_dump(mode="json"),
        "provenance": "connected_pull_request",
        "phase": "complete",
        "decision": decision.value,
        "decision_label": decision_display_label(decision),
        "summary": summary,
        "base_revision": RevisionRef(kind="git_sha", value=run.base_revision).model_dump(mode="json"),
        "candidate_revision": RevisionRef(kind="git_sha", value=run.candidate_revision).model_dump(mode="json"),
        "consumers": [c.model_dump(mode="json") for c in consumers_map.values()],
        "workflows": [w.model_dump(mode="json") for w in workflows_map.values()],
        "policy_id": frozen_policy.id,
        "policy_version": frozen_policy.version,
        "policy_digest": frozen_policy.content_digest,
        "fixture_id": bundle.fixture.id,
        "fixture_digest": bundle.fixture.content_digest,
        "required_repeats": run.required_repeats,
        "started_at": started.isoformat().replace("+00:00", "Z"),
        "finished_at": now.isoformat().replace("+00:00", "Z"),
        "elapsed_ms": elapsed_ms,
        "evaluations": [e.model_dump(mode="json") for e in evals],
        "findings": [f.model_dump(mode="json") for f in findings],
        "coverage": coverage.model_dump(mode="json"),
        "applied_waivers": [w.model_dump(mode="json") for w in applied_waivers],
        "artifacts": [bundle_art_ref.model_dump(mode="json")],
        "verification_link": verification_link.model_dump(mode="json") if verification_link else None,
        "repair_check": repair_check.model_dump(mode="json") if repair_check else None,
        "evidence_bundle_digest": stored_bundle.sha256,
        "simulated_dependencies": [],
        "limitations": (
            ["Fork pull request restricted to advisory mode (check conclusion capped at action_required)."]
            if run.is_fork
            else []
        ),
    }
    report_dict["report_digest"] = RunReport.compute_report_digest(report_dict)
    report = RunReport.model_validate(report_dict)
    stored_report = artifact_store.put_json(
        f"{run.workspace_id}/{run.id}/report.v1.json",
        report.model_dump(mode="json"),
        redact=True,
    )

    session.add(
        UsedOidcJti(
            jti=claims.jti,
            run_id=run.id,
            expires_at=datetime.fromtimestamp(claims.expires_at, tz=UTC),
        )
    )
    for st in (stored_bundle, stored_report):
        session.add(
            EvidenceArtifact(
                workspace_id=run.workspace_id,
                run_id=run.id,
                storage_backend=st.backend,
                storage_key=st.key,
                media_type=st.media_type,
                sha256=st.sha256,
                size_bytes=st.size_bytes,
                redacted=True,
                retention_until=st.retention_until,
            )
        )
    for att in bundle.attempts:
        if session.get(ExecutionAttempt, att.execution_id) is None:
            session.add(
                ExecutionAttempt(
                    id=att.execution_id,
                    workspace_id=run.workspace_id,
                    run_id=run.id,
                    scenario_key=att.scenario_id,
                    consumer_slug=att.consumer_id,
                    side=att.side.value,
                    repeat=att.repeat,
                    infra_retry_index=att.infra_retry_index,
                    provider_revision=att.provider_revision.value,
                    consumer_revision=att.consumer_revision.value,
                    fixture_digest=att.fixture_digest,
                    isolation_id=att.isolation_id,
                    status=att.status,
                    error_message=att.error_message,
                    started_at=att.started_at,
                    finished_at=att.finished_at,
                )
            )
    session.flush()
    for obs in bundle.observations:
        if session.get(Observation, obs.id) is None:
            session.add(
                Observation(
                    id=obs.id,
                    workspace_id=run.workspace_id,
                    run_id=run.id,
                    attempt_id=obs.execution_id,
                    step_index=obs.step_index,
                    field_path=obs.field_path,
                    value_json=obs.value,
                    value_type=obs.value_type,
                    observer=obs.observer,
                    trace_id=obs.trace_id,
                    artifact_digest=obs.artifact_digest,
                )
            )
    for exec_id, steps in bundle.steps_by_execution.items():
        for stp in steps:
            session.add(
                TraceStepRecord(
                    workspace_id=run.workspace_id,
                    run_id=run.id,
                    attempt_id=exec_id,
                    step_index=stp.index,
                    title=stp.title,
                    operation=stp.operation,
                    request_json=stp.request,
                    response_json=stp.response,
                    source_location=stp.source_location,
                    code_line=stp.code_line,
                    status_code=stp.status_code,
                )
            )
    for ev in evals:
        session.add(
            RuleEvaluation(
                workspace_id=run.workspace_id,
                run_id=run.id,
                scenario_key=ev.scenario_id,
                consumer_slug=ev.consumer_id,
                workflow_id=ev.workflow_id,
                rule_id=ev.rule_id,
                rule_revision=ev.rule_revision,
                approval_status=ev.approval_status.value,
                mandatory=ev.mandatory,
                detail_json=ev.model_dump(mode="json"),
                raw_violation=ev.raw_violation.value,
                classification=ev.classification.value,
            )
        )
    for f in findings:
        if session.get(Finding, f.id) is None:
            session.add(
                Finding(
                    id=f.id,
                    workspace_id=run.workspace_id,
                    project_id=run.project_id,
                    run_id=run.id,
                    scenario_key=f.scenario_id,
                    workflow_id=f.workflow_id,
                    consumer_slug=f.consumer_id,
                    rule_id=f.rule_id,
                    rule_revision=f.rule_revision,
                    expected_json=f.expected_value,
                    baseline_observed_json=f.baseline_observed_value,
                    candidate_observed_json=f.candidate_observed_value,
                    paired_attempt_keys=f.paired_attempt_keys,
                    paired_execution_ids=f.paired_execution_ids,
                    raw_violation=f.raw_violation.value,
                    classification=f.classification.value,
                    disposition=f.disposition,
                    applied_waiver_id=f.applied_waiver_id,
                    first_divergence_json=f.first_divergence.model_dump(mode="json") if f.first_divergence else None,
                    evidence_observation_ids=f.evidence_observation_ids,
                    explanation=f.explanation,
                )
            )

    run.merge_sha = submission.merge_sha
    run.actions_run_id = claims.run_id
    run.actions_run_attempt = claims.run_attempt
    run.evidence_bundle_digest = bundle_digest
    run.decision = report.decision.value
    run.decision_label = report.decision_label
    run.summary = report.summary
    run.coverage_json = report.coverage.model_dump(mode="json")
    run.report_json = report.model_dump(mode="json")
    run.report_digest = report.report_digest
    run.phase = "confirmation"
    run.elapsed_ms = elapsed_ms
    run.finished_at = None

    enforce = bool(repo.mode == "enforcement" and not run.is_fork)
    check_payload = build_check_run_payload(
        report,
        head_sha=run.candidate_revision,
        enforcement_mode=enforce,
        external_id=f"{run.id}:1",
    )
    session.add(
        PublicationOutbox(
            workspace_id=run.workspace_id,
            run_id=run.id,
            tested_revision=run.candidate_revision,
            destination="github_check",
            report_version=1,
            payload_json=check_payload,
            status="pending",
        )
    )
    append_run_event(
        session,
        run,
        event_type="runner.ingested",
        stage="evaluation",
        summary=f"Server recomputed {report.decision_label} from OIDC-verified GitHub Actions evidence ({len(bundle.observations)} observation(s)).",
        payload={
            "actions_run_id": claims.run_id,
            "actions_run_attempt": claims.run_attempt,
            "head_sha": run.candidate_revision,
            "merge_sha": run.merge_sha,
            "ignored_submitted_decision": submission.submitted_decision is not None,
        },
    )
    session.add(
        AuditLog(
            workspace_id=run.workspace_id,
            project_id=run.project_id,
            actor=f"oidc:{claims.repository}:{claims.run_id}",
            action="runner_evidence_ingested",
            target_type="investigation_run",
            target_id=run.id,
            after_ref=report.report_digest,
            metadata_json={
                "submitted_decision_ignored": submission.submitted_decision,
                "server_decision": report.decision.value,
                "actions_run_attempt": claims.run_attempt,
            },
        )
    )
    enqueue_stage_job(session, run, "confirmation")
    session.commit()
    return {
        "status": "accepted",
        "run_id": run.id,
        "verified_sha": claims.sha,
        "merge_sha": run.merge_sha,
        "actions_run_id": claims.run_id,
        "actions_run_attempt": claims.run_attempt,
        "decision": report.decision.value,
        "decision_label": report.decision_label,
        "report_digest": report.report_digest,
        "server_recomputed": True,
        "ignored_submitted_decision": submission.submitted_decision is not None,
    }
