"""Stage orchestration executing agents, real controlled replay, deterministic evaluation, and outbox."""

from __future__ import annotations

import shutil
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from apps.worker.queue import (
    StaleLeaseError,
    append_run_event,
    assert_lease_held,
    claim_next_job,
    enqueue_stage_job,
    mark_job_completed,
    reschedule_or_fail_job,
)
from db.models import (
    AgentExecution,
    AgentHandoff,
    EvidenceArtifact,
    ExecutionAttempt,
    Finding,
    InvestigationRun,
    Observation,
    PolicyRevision,
    Project,
    PublicationOutbox,
    RepairProposal,
    RuleEvaluation,
    TraceStepRecord,
    UsageRecord,
    VerificationRun,
)
from db.models import (
    Waiver as WaiverRow,
)
from examples.commerce.adapter import (
    execute_commerce_run,
    load_fixture_snapshot,
    load_policy,
)
from packages.agents import (
    AgentBudget,
    AgentOrchestrator,
    AgentRole,
    ModelAdapter,
)
from packages.contracts.digest import sha256_digest
from packages.contracts.models import (
    EvidenceBundle,
    Policy,
    ReleaseDecision,
    RuleSpec,
    RunReport,
    decision_display_label,
)
from packages.contracts.models import (
    Waiver as WaiverContract,
)
from packages.evidence import ArtifactStore
from packages.github.app_client import build_check_run_payload
from packages.observability import get_logger, metrics, run_id_var
from packages.policy.evaluator import evaluate_evidence_bundle

logger = get_logger("impacttrace.worker")

STAGE_SEQUENCE = [
    "discovery",
    "impact_mapping",
    "probe_design",
    "replay",
    "evaluation",
    "confirmation",
    "reporting",
]

_STAGE_TO_AGENT: dict[str, AgentRole] = {
    "discovery": AgentRole.CHANGE_ANALYST,
    "impact_mapping": AgentRole.IMPACT_MAPPER,
    "probe_design": AgentRole.PROBE_DESIGNER,
    "confirmation": AgentRole.SKEPTIC,
}


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _record_agent_stage(
    session: Session,
    run: InvestigationRun,
    role: AgentRole,
    step_id: str,
    orchestrator: AgentOrchestrator,
    context: dict[str, Any],
    allowed_evidence_ids: set[str],
    registered_actions: set[str],
) -> None:
    env = orchestrator.run_role(
        run_id=run.id,
        step_id=step_id,
        role=role,
        context=context,
        parent_evidence_ids=sorted(allowed_evidence_ids)[:20],
        allowed_evidence_ids=allowed_evidence_ids,
        registered_action_ids=registered_actions,
    )
    summary = str(env.validated_payload.get("summary") or env.validated_payload.get("reason") or env.execution_status)
    agx = AgentExecution(
        workspace_id=run.workspace_id,
        run_id=run.id,
        role=role.value,
        step_id=step_id,
        model_identifier=env.model_identifier,
        prompt_revision=env.prompt_revision,
        status=env.execution_status,
        summary=summary,
        input_tokens=env.measured_usage.input_tokens,
        output_tokens=env.measured_usage.output_tokens,
        elapsed_ms=env.measured_usage.elapsed_ms,
        cost_usd=env.measured_usage.cost_usd,
        evidence_refs=env.parent_evidence_ids,
    )
    session.add(agx)
    session.flush()
    session.add(
        AgentHandoff(
            workspace_id=run.workspace_id,
            run_id=run.id,
            agent_execution_id=agx.id,
            role=role.value,
            step_id=step_id,
            schema_version=env.schema_version,
            parent_evidence_ids=env.parent_evidence_ids,
            validated_payload=env.validated_payload,
        )
    )
    if env.measured_usage.input_tokens or env.measured_usage.output_tokens:
        run.model_input_tokens += env.measured_usage.input_tokens
        run.model_output_tokens += env.measured_usage.output_tokens
        run.model_cost_usd += env.measured_usage.cost_usd
        session.add(
            UsageRecord(
                workspace_id=run.workspace_id,
                run_id=run.id,
                kind="model_call",
                provider=env.model_identifier.split(":", 1)[0],
                model_or_runner=env.model_identifier,
                input_tokens=env.measured_usage.input_tokens,
                output_tokens=env.measured_usage.output_tokens,
                duration_ms=env.measured_usage.elapsed_ms,
                cost_usd=env.measured_usage.cost_usd,
            )
        )
        metrics.inc("model_tokens_total", env.measured_usage.input_tokens, kind="input")
        metrics.inc("model_tokens_total", env.measured_usage.output_tokens, kind="output")
    metrics.inc("model_calls_total", role=role.value, status=env.execution_status)
    append_run_event(
        session,
        run,
        event_type=f"agent.{env.execution_status}",
        stage=step_id,
        summary=f"{role.value}: {summary}",
        payload={"role": role.value, "model": env.model_identifier, "status": env.execution_status},
    )


def _load_active_waivers(session: Session, run: InvestigationRun) -> list[WaiverContract]:
    rows = session.scalars(
        select(WaiverRow).where(
            WaiverRow.workspace_id == run.workspace_id,
            WaiverRow.project_id == run.project_id,
        )
    ).all()
    out: list[WaiverContract] = []
    for w in rows:
        created = w.created_at if w.created_at.tzinfo else w.created_at.replace(tzinfo=UTC)
        expires = w.expires_at if w.expires_at.tzinfo else w.expires_at.replace(tzinfo=UTC)
        revoked = (w.revoked_at if w.revoked_at.tzinfo else w.revoked_at.replace(tzinfo=UTC)) if w.revoked_at else None
        out.append(
            WaiverContract(
                id=w.id,
                project_id=w.project_id,
                finding_id=w.finding_id,
                rule_id=w.rule_id,
                rule_revision=w.rule_revision,
                workflow_id=w.workflow_id,
                consumer_id=w.consumer_id,
                candidate_digest=w.candidate_digest,
                owner=w.owner,
                reason=w.reason,
                created_at=created,
                expires_at=expires,
                revoked_at=revoked,
            )
        )
    return out


def _execute_stage_logic(
    session: Session,
    run: InvestigationRun,
    stage: str,
    payload: dict[str, Any],
    *,
    artifact_store: ArtifactStore,
    model_adapter: ModelAdapter,
    budget: AgentBudget,
) -> dict[str, Any]:
    project = session.get(Project, run.project_id)
    orchestrator = AgentOrchestrator(model_adapter, budget)

    if stage in ("discovery", "impact_mapping", "probe_design"):
        run.phase = stage
        if run.started_at is None:
            run.started_at = _utcnow()
        role = _STAGE_TO_AGENT[stage]
        context = {
            "repository": run.repository_name,
            "base_revision": run.base_revision,
            "candidate_revision": run.candidate_revision,
            "consumer_revisions": run.consumer_revisions_json,
            "provenance": run.provenance,
            "note": "No raw secret values provided. Diff inspection only.",
        }
        _record_agent_stage(
            session,
            run,
            role,
            stage,
            orchestrator,
            context,
            allowed_evidence_ids={run.id},
            registered_actions={"checkout.submit"},
        )
        return payload

    if stage == "replay":
        run.phase = "replay"
        append_run_event(
            session,
            run,
            event_type="stage.started",
            stage="replay",
            summary=f"Starting isolated differential replay ({run.required_repeats} clean pairs per scenario).",
        )
        session.flush()

        tmp_root = Path(tempfile.mkdtemp(prefix=f"it-run-{run.id[:8]}-"))
        t0 = time.monotonic()
        try:
            parent_report: RunReport | None = None
            if run.parent_run_id:
                parent_row = session.get(InvestigationRun, run.parent_run_id)
                if parent_row and parent_row.report_json:
                    parent_report = RunReport.model_validate(parent_row.report_json)

            adapter_kind = project.adapter_kind if project else "commerce_controlled"
            if adapter_kind == "inventory_controlled":
                from examples.inventory.adapter import execute_inventory_run  # noqa: PLC0415

                report, bundle = execute_inventory_run(
                    output_dir=tmp_root / "out",
                    run_id=run.id,
                    candidate_mode=run.checkout_a_variant or "buggy",
                    required_repeats=run.required_repeats,
                    isolation_root=tmp_root / "iso",
                )
            else:
                report, bundle = execute_commerce_run(
                    output_dir=tmp_root / "out",
                    run_id=run.id,
                    checkout_a_variant=run.checkout_a_variant or "checkout_a",
                    required_repeats=run.required_repeats,
                    consumer_fault_mode=run.consumer_fault_mode or "",
                    parent_report=parent_report,
                    isolation_root=tmp_root / "iso",
                )
            elapsed_ms = int((time.monotonic() - t0) * 1000)
            metrics.observe_ms("replay_duration_ms", float(elapsed_ms))

            # Persist bundle in private artifact storage.
            stored_bundle = artifact_store.put_json(
                f"{run.workspace_id}/{run.id}/evidence_bundle.v1.json",
                bundle.model_dump(mode="json"),
                redact=True,
            )
            session.add(
                EvidenceArtifact(
                    workspace_id=run.workspace_id,
                    run_id=run.id,
                    storage_backend=stored_bundle.backend,
                    storage_key=stored_bundle.key,
                    media_type=stored_bundle.media_type,
                    sha256=stored_bundle.sha256,
                    size_bytes=stored_bundle.size_bytes,
                    redacted=True,
                    retention_until=stored_bundle.retention_until,
                )
            )
            stored_report = artifact_store.put_json(
                f"{run.workspace_id}/{run.id}/report.v1.json",
                report.model_dump(mode="json"),
                redact=True,
            )
            session.add(
                EvidenceArtifact(
                    workspace_id=run.workspace_id,
                    run_id=run.id,
                    storage_backend=stored_report.backend,
                    storage_key=stored_report.key,
                    media_type=stored_report.media_type,
                    sha256=stored_report.sha256,
                    size_bytes=stored_report.size_bytes,
                    redacted=True,
                    retention_until=stored_report.retention_until,
                )
            )

            # Persist attempts, trace steps, and independent observations.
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
                for st in steps:
                    session.add(
                        TraceStepRecord(
                            workspace_id=run.workspace_id,
                            run_id=run.id,
                            attempt_id=exec_id,
                            step_index=st.index,
                            title=st.title,
                            operation=st.operation,
                            request_json=st.request,
                            response_json=st.response,
                            source_location=st.source_location,
                            code_line=st.code_line,
                            status_code=st.status_code,
                        )
                    )

            run.evidence_bundle_digest = stored_bundle.sha256
            run.elapsed_ms = elapsed_ms
            append_run_event(
                session,
                run,
                event_type="replay.completed",
                stage="replay",
                summary=f"Executed {len(bundle.attempts)} isolated attempts in {elapsed_ms} ms.",
                payload={
                    "attempts": len(bundle.attempts),
                    "elapsed_ms": elapsed_ms,
                    "bundle_key": stored_bundle.key,
                    "report_key": stored_report.key,
                },
            )
            return {
                "bundle_key": stored_bundle.key,
                "bundle_sha256": stored_bundle.sha256,
                "report_key": stored_report.key,
                "report_sha256": stored_report.sha256,
            }
        finally:
            shutil.rmtree(tmp_root, ignore_errors=True)

    if stage == "evaluation":
        run.phase = "evaluation"
        raw_bundle = artifact_store.get_bytes(payload["bundle_key"], expected_sha256=payload["bundle_sha256"])
        bundle = EvidenceBundle.model_validate_json(raw_bundle)

        # Incorporate any currently stored workspace waivers scoped to this project.
        active_waivers = _load_active_waivers(session, run)
        bundle_with_waivers = bundle.model_copy(update={"waivers": active_waivers})

        # Override policy rules if a specific approved PolicyRevision is attached to the run.
        if run.policy_revision_id:
            pol_rev = session.get(PolicyRevision, run.policy_revision_id)
            if pol_rev is not None and pol_rev.rules_json:
                try:
                    rules = [RuleSpec.model_validate(r) for r in pol_rev.rules_json]
                    pol = Policy(
                        id=pol_rev.policy_id,
                        project_id=bundle.policy.project_id,
                        version=pol_rev.version,
                        rules=rules,
                        approved_by=pol_rev.approved_by,
                        approved_at=pol_rev.approved_at,
                        content_digest=Policy.compute_digest(pol_rev.version, rules),
                    )
                    bundle_with_waivers = bundle_with_waivers.model_copy(update={"policy": pol})
                except Exception:  # noqa: BLE001
                    pass

        raw_report = artifact_store.get_bytes(payload["report_key"], expected_sha256=payload["report_sha256"])
        base_report = RunReport.model_validate_json(raw_report)
        decision, summary, evals, findings, coverage, applied_waivers = evaluate_evidence_bundle(
            bundle_with_waivers,
            project_id=base_report.project.id,
            candidate_digest=base_report.candidate_revision.value,
            evaluation_time=_utcnow(),
            required_repeats=run.required_repeats,
        )

        # Recompute report digest cleanly after waiver/policy re-evaluation.
        updated_dict = base_report.model_dump(mode="json")
        updated_dict["decision"] = decision.value
        updated_dict["decision_label"] = decision_display_label(decision)
        updated_dict["summary"] = summary
        updated_dict["evaluations"] = [e.model_dump(mode="json") for e in evals]
        updated_dict["findings"] = [f.model_dump(mode="json") for f in findings]
        updated_dict["coverage"] = coverage.model_dump(mode="json")
        updated_dict["applied_waivers"] = [w.model_dump(mode="json") for w in applied_waivers]
        updated_dict["report_digest"] = RunReport.compute_report_digest(updated_dict)
        final_report = RunReport.model_validate(updated_dict)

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
                        first_divergence_json=(
                            f.first_divergence.model_dump(mode="json") if f.first_divergence else None
                        ),
                        evidence_observation_ids=f.evidence_observation_ids,
                        explanation=f.explanation,
                    )
                )
                # Store a clearly labeled fixture reference diff when commerce controlled regression occurs.
                if (
                    f.classification.value == "regression"
                    and f.consumer_id == "checkout-a"
                    and f.rule_id == "R1"
                ):
                    session.add(
                        RepairProposal(
                            workspace_id=run.workspace_id,
                            finding_id=f.id,
                            target_path="examples/commerce/consumer/variants/checkout_a.py",
                            unified_diff=(
                                "--- a/examples/commerce/consumer/variants/checkout_a.py\n"
                                "+++ b/examples/commerce/consumer/variants/checkout_a.py\n"
                                "@@ -11,3 +11,2 @@\n"
                                "-    _ = selected_delivery\n"
                                '-    return {"basket_minor": basket_minor, "currency": currency}\n'
                                '+    return {"basket_minor": basket_minor, "currency": currency, "method": selected_delivery}\n'
                            ),
                            before_snippet='return {"basket_minor": basket_minor, "currency": currency}',
                            after_snippet='return {"basket_minor": basket_minor, "currency": currency, "method": selected_delivery}',
                            explanation=(
                                "Controlled fixture reference patch: explicitly send selected_delivery "
                                "so the provider does not fall back to its changed default. "
                                "Human review and linked rerun required."
                            ),
                            verification_cases=[
                                "checkout-a-standard",
                                "checkout-a-express",
                                "checkout-b-standard",
                                "checkout-a-standard-retry",
                            ],
                            model_identifier=(
                                model_adapter.model_identifier
                                if model_adapter.available
                                else "controlled-fixture-reference-no-llm"
                            ),
                        )
                    )

        # Update linked VerificationRun row if present.
        if run.parent_run_id and final_report.repair_check is not None:
            vrow = session.scalar(
                select(VerificationRun).where(VerificationRun.verification_run_id == run.id)
            )
            if vrow is not None:
                vrow.cleared = final_report.repair_check.cleared
                vrow.result_json = final_report.repair_check.model_dump(mode="json")

        run.decision = final_report.decision.value
        run.decision_label = final_report.decision_label
        run.summary = final_report.summary
        run.coverage_json = final_report.coverage.model_dump(mode="json")
        run.report_json = final_report.model_dump(mode="json")
        run.report_digest = final_report.report_digest

        append_run_event(
            session,
            run,
            event_type="evaluation.completed",
            stage="evaluation",
            summary=f"Deterministic evaluator verdict: {final_report.decision_label} ({len(findings)} finding(s)).",
            payload={"decision": final_report.decision.value, "findings": len(findings)},
        )
        return payload

    if stage == "confirmation":
        run.phase = "confirmation"
        finding_ids = [
            f.id for f in session.scalars(select(Finding).where(Finding.run_id == run.id)).all()
        ]
        _record_agent_stage(
            session,
            run,
            AgentRole.SKEPTIC,
            "confirmation",
            orchestrator,
            {"run_id": run.id, "decision": run.decision, "findings_count": len(finding_ids)},
            allowed_evidence_ids={run.id, *finding_ids},
            registered_actions={"checkout.submit"},
        )
        return payload

    if stage == "reporting":
        run.phase = "complete"
        run.finished_at = _utcnow()
        if run.decision:
            metrics.inc("runs_by_decision", decision=run.decision)
        metrics.inc("runs_total", provenance=run.provenance)

        # Only enqueue GitHub check publication if NOT superseded and NOT cancelled.
        if run.report_json and not run.superseded_by_run_id:
            rep = RunReport.model_validate(run.report_json)
            check_payload = build_check_run_payload(
                rep,
                head_sha=run.candidate_revision,
                enforcement_mode=False,
            )
            dest = "github_check" if run.provenance == "connected_pull_request" else "local_report"
            existing_out = session.scalar(
                select(PublicationOutbox).where(
                    PublicationOutbox.run_id == run.id,
                    PublicationOutbox.tested_revision == run.candidate_revision,
                    PublicationOutbox.destination == dest,
                    PublicationOutbox.report_version == 1,
                )
            )
            if existing_out is None:
                session.add(
                    PublicationOutbox(
                        workspace_id=run.workspace_id,
                        run_id=run.id,
                        tested_revision=run.candidate_revision,
                        destination=dest,
                        report_version=1,
                        payload_json=check_payload,
                        status="pending" if dest == "github_check" else "published",
                    )
                )

        append_run_event(
            session,
            run,
            event_type="run.completed",
            stage="reporting",
            summary=run.summary or "Investigation completed.",
            payload={"decision": run.decision, "report_digest": run.report_digest},
        )
        return payload

    raise ValueError(f"Unknown worker stage: {stage!r}")


def process_one_job(
    session_factory: sessionmaker[Session],
    *,
    worker_id: str,
    artifact_store: ArtifactStore,
    model_adapter: ModelAdapter,
    budget: AgentBudget | None = None,
    lease_seconds: int = 60,
    max_concurrency_per_repo: int = 1,
) -> bool:
    """Claim and execute a single durable job stage. Returns True if work was processed."""
    with session_factory() as session:
        claimed = claim_next_job(
            session,
            worker_id=worker_id,
            lease_seconds=lease_seconds,
            max_concurrency_per_repo=max_concurrency_per_repo,
        )
    if claimed is None:
        return False

    job, token = claimed
    eff_budget = budget or AgentBudget()
    tok_ctx = run_id_var.set(job.run_id)
    try:
        with session_factory() as session:
            assert_lease_held(session, job_id=job.id, fencing_token=token)
            run = session.get(InvestigationRun, job.run_id)
            if run is None:
                mark_job_completed(session, job_id=job.id, fencing_token=token)
                session.commit()
                return True

            if run.cancel_requested or run.phase == "cancelled":
                run.phase = "cancelled"
                run.finished_at = _utcnow()
                mark_job_completed(session, job_id=job.id, fencing_token=token)
                append_run_event(
                    session,
                    run,
                    event_type="run.cancelled",
                    stage=job.stage,
                    summary=f"Run cancelled: {run.cancel_reason or 'operator request'}",
                )
                session.commit()
                return True

            if run.superseded_by_run_id:
                run.phase = "superseded"
                run.finished_at = _utcnow()
                mark_job_completed(session, job_id=job.id, fencing_token=token)
                append_run_event(
                    session,
                    run,
                    event_type="run.superseded",
                    stage=job.stage,
                    summary=f"Superseded by run {run.superseded_by_run_id}.",
                )
                session.commit()
                return True

            next_payload = _execute_stage_logic(
                session,
                run,
                job.stage,
                dict(job.payload_json or {}),
                artifact_store=artifact_store,
                model_adapter=model_adapter,
                budget=eff_budget,
            )

            # Re-verify fencing token right before committing stage output + next job together!
            assert_lease_held(session, job_id=job.id, fencing_token=token)
            mark_job_completed(session, job_id=job.id, fencing_token=token)

            idx = STAGE_SEQUENCE.index(job.stage)
            if idx + 1 < len(STAGE_SEQUENCE):
                next_stage = STAGE_SEQUENCE[idx + 1]
                enqueue_stage_job(session, run, next_stage, payload=next_payload)
            session.commit()
            return True
    except StaleLeaseError as exc:
        logger.warning(str(exc))
        return True
    except Exception as exc:  # noqa: BLE001
        logger.exception(f"Worker stage {job.stage} failed for run {job.run_id}: {exc}")
        metrics.inc("infra_errors_total", stage=job.stage)
        with session_factory() as session:
            try:
                outcome = reschedule_or_fail_job(
                    session,
                    job_id=job.id,
                    fencing_token=token,
                    error_message=str(exc),
                )
                if outcome == "failed":
                    run = session.get(InvestigationRun, job.run_id)
                    if run is not None:
                        run.phase = "system_error"
                        run.decision = ReleaseDecision.SYSTEM_ERROR.value
                        run.decision_label = decision_display_label(ReleaseDecision.SYSTEM_ERROR)
                        run.error_message = str(exc)[:1000]
                        run.finished_at = _utcnow()
                        append_run_event(
                            session,
                            run,
                            event_type="run.system_error",
                            stage=job.stage,
                            summary=f"System error in stage {job.stage}: {str(exc)[:200]}",
                        )
                session.commit()
            except StaleLeaseError:
                session.rollback()
        return True
    finally:
        run_id_var.reset(tok_ctx)


def drain_all_jobs(
    session_factory: sessionmaker[Session],
    *,
    worker_id: str,
    artifact_store: ArtifactStore,
    model_adapter: ModelAdapter,
    max_steps: int = 100,
) -> int:
    """Process jobs synchronously until queue is empty (used by tests and CLI)."""
    processed = 0
    while processed < max_steps:
        did_work = process_one_job(
            session_factory,
            worker_id=worker_id,
            artifact_store=artifact_store,
            model_adapter=model_adapter,
        )
        if not did_work:
            break
        processed += 1
    return processed


# Reference unused imports for explicit contract visibility
_ = (load_fixture_snapshot, load_policy, sha256_digest)
