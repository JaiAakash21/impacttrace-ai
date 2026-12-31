"""Stage orchestration with explicit adapter dispatch, chained 5-agent loop, and fenced commits."""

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
    AgentHandoffEnvelope,
    AgentOrchestrator,
    AgentRole,
    ModelAdapter,
)
from packages.contracts.models import (
    EvidenceBundle,
    Policy,
    ReleaseDecision,
    RuleSpec,
    RunReport,
    Scenario,
    decision_display_label,
)
from packages.contracts.models import (
    Waiver as WaiverContract,
)
from packages.evidence import ArtifactStore
from packages.github.app_client import GitHubAppClient, build_check_run_payload
from packages.github.manifest import parse_repo_config_yaml
from packages.observability import get_logger, metrics, run_id_var
from packages.policy.evaluator import evaluate_evidence_bundle

logger = get_logger("impacttrace.worker")

CONTROLLED_ADAPTERS = frozenset({"commerce_controlled", "inventory_controlled"})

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
) -> AgentHandoffEnvelope:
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
    if env.execution_status in ("completed", "rejected", "budget_exhausted"):
        run.budget_calls_used = int(run.budget_calls_used or 0) + (
            1 if env.measured_usage.elapsed_ms > 0 or env.execution_status == "completed" else 0
        )
    if role == AgentRole.PROBE_DESIGNER and env.execution_status == "completed":
        run.budget_probe_rounds_used = int(run.budget_probe_rounds_used or 0) + 1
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
    return env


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


def _effective_adapter_kind(run: InvestigationRun, project: Project | None) -> str:
    if run.provenance == "connected_pull_request":
        return "connected"
    if project is not None and project.adapter_kind:
        return project.adapter_kind
    return run.adapter_kind or "unknown"


def _build_extra_commerce_scenarios(
    proposed_items: list[dict[str, Any]],
    *,
    max_pairs: int,
) -> list[Scenario]:
    """Convert strictly validated Probe Designer proposals into executable commerce scenarios."""
    fixture = load_fixture_snapshot()
    policy = load_policy()
    valid_rule_ids = {r.id for r in policy.rules}
    basket_default = int(fixture.data["basket_minor"])
    built: list[Scenario] = []
    for raw in proposed_items[:max_pairs]:
        action_seq = list(raw.get("action_sequence") or [])
        if action_seq != ["checkout.submit"]:
            continue
        inputs_raw = dict(raw.get("inputs") or {})
        sel = str(inputs_raw.get("selected_delivery", "standard"))
        if sel not in ("standard", "express"):
            continue
        basket = int(inputs_raw.get("basket_minor", basket_default))
        retry_count = int(inputs_raw.get("simulate_retry_count", 0))
        if basket < 0 or retry_count < 0 or retry_count > 5:
            continue
        consumer_id = str(raw.get("consumer_id", "checkout-a"))
        if consumer_id not in ("checkout-a", "checkout-b"):
            continue
        wf_id = "wf-checkout-a" if consumer_id == "checkout-a" else "wf-checkout-b"
        rule_ids = [r for r in (raw.get("rule_ids") or ["R1", "R2", "R3"]) if r in valid_rule_ids] or ["R1", "R2", "R3"]
        inputs = {
            "basket_minor": basket,
            "currency": fixture.currency,
            "selected_delivery": sel,
            "simulate_retry_count": retry_count,
        }
        sid = str(raw.get("scenario_id") or f"probe-{len(built) + 1}")
        built.append(
            Scenario(
                id=sid,
                project_id=fixture.project_id,
                workflow_id=wf_id,
                consumer_id=consumer_id,
                name=f"Agent probe: {sid}",
                action_sequence=["checkout.submit"],
                inputs=inputs,
                expected_facts={
                    "selected_delivery": sel,
                    "basket_minor": basket,
                    "currency": fixture.currency,
                },
                applicable_rule_ids=rule_ids,
                mandatory=False,
                is_control=(consumer_id == "checkout-b"),
                is_alternate_selection=(sel == "express"),
                normalized_input_digest=Scenario.compute_input_digest(["checkout.submit"], inputs),
                source="agent_proposed",
                revision="1.0.0",
            )
        )
    return built


def _registered_actions_for(adapter_kind: str, run: InvestigationRun) -> set[str]:
    if adapter_kind == "commerce_controlled":
        return {"checkout.submit"}
    if adapter_kind == "inventory_controlled":
        return {"inventory.exec"}
    # Connected repositories provide registered actions via diff_context / manifest.
    manifest_actions = run.diff_context_json.get("registered_actions") if isinstance(run.diff_context_json, dict) else None
    if isinstance(manifest_actions, list) and manifest_actions:
        return {str(a) for a in manifest_actions}
    return set()


def _execute_stage_logic(
    session: Session,
    run: InvestigationRun,
    stage: str,
    payload: dict[str, Any],
    *,
    artifact_store: ArtifactStore,
    model_adapter: ModelAdapter,
    budget: AgentBudget,
    github_client: GitHubAppClient | None = None,
) -> tuple[dict[str, Any], bool]:
    """Execute one stage. Returns (next_payload, should_enqueue_next_stage)."""
    project = session.get(Project, run.project_id)
    adapter_kind = _effective_adapter_kind(run, project)
    orchestrator = AgentOrchestrator(model_adapter, budget)
    reg_actions = _registered_actions_for(adapter_kind, run)

    if stage == "discovery":
        run.phase = "discovery"
        if run.started_at is None:
            run.started_at = _utcnow()
        if adapter_kind == "connected" and github_client and github_client.is_configured and run.github_installation_id:
            context_data = dict(run.diff_context_json or {})
            if run.pull_request_number is not None and "changed_files" not in context_data:
                files = github_client.list_pull_request_files(
                    installation_id=run.github_installation_id, repository_full_name=run.repository_name,
                    pull_number=run.pull_request_number,
                )
                context_data["changed_files"] = [{
                    "filename": f.get("filename"), "status": f.get("status"),
                    "additions": f.get("additions"), "deletions": f.get("deletions"),
                    "patch": str(f.get("patch") or "")[:4000],
                } for f in files[:30]]
            manifest_file = github_client.get_repository_file(
                installation_id=run.github_installation_id, repository_full_name=run.repository_name,
                path=".impacttrace/config.yaml", ref=run.base_revision,
            )
            if manifest_file:
                manifest = parse_repo_config_yaml(manifest_file[0])
                context_data["registered_actions"] = sorted({s.action_id for s in manifest.required_scenarios})
            run.diff_context_json = context_data
            reg_actions = _registered_actions_for(adapter_kind, run)
        context = {
            "repository": run.repository_name,
            "base_revision": run.base_revision,
            "candidate_revision": run.candidate_revision,
            "consumer_revisions": run.consumer_revisions_json,
            "provenance": run.provenance,
            "diff_summary": run.diff_context_json,
        }
        env = _record_agent_stage(
            session, run, AgentRole.CHANGE_ANALYST, "discovery", orchestrator,
            context, allowed_evidence_ids={run.id}, registered_actions=reg_actions,
        )
        next_p = {**payload, "analyst_output": env.validated_payload, "analyst_status": env.execution_status}
        return next_p, True

    if stage == "impact_mapping":
        run.phase = "impact_mapping"
        context = {
            "repository": run.repository_name,
            "consumer_revisions": run.consumer_revisions_json,
            "analyst_hypotheses": payload.get("analyst_output", {}),
            "registered_actions": sorted(reg_actions),
        }
        env = _record_agent_stage(
            session, run, AgentRole.IMPACT_MAPPER, "impact_mapping", orchestrator,
            context, allowed_evidence_ids={run.id}, registered_actions=reg_actions,
        )
        next_p = {**payload, "mapper_output": env.validated_payload, "mapper_status": env.execution_status}
        return next_p, True

    if stage == "probe_design":
        run.phase = "probe_design"
        context = {
            "repository": run.repository_name,
            "analyst_hypotheses": payload.get("analyst_output", {}),
            "consumer_impacts": payload.get("mapper_output", {}),
            "registered_actions": sorted(reg_actions),
            "remaining_extra_pairs": max(0, budget.max_extra_scenario_pairs - int(run.budget_extra_pairs_used or 0)),
        }
        env = _record_agent_stage(
            session, run, AgentRole.PROBE_DESIGNER, "probe_design", orchestrator,
            context, allowed_evidence_ids={run.id}, registered_actions=reg_actions,
        )
        accepted_probes: list[dict[str, Any]] = []
        if env.execution_status == "completed":
            raw_list = env.validated_payload.get("scenarios") or []
            remaining = max(0, budget.max_extra_scenario_pairs - int(run.budget_extra_pairs_used or 0))
            if isinstance(raw_list, list) and remaining > 0:
                accepted_probes = list(raw_list[:remaining])
                run.extra_probe_scenarios_json = accepted_probes
                run.budget_extra_pairs_used = int(run.budget_extra_pairs_used or 0) + len(accepted_probes)
        next_p = {
            **payload,
            "probe_output": env.validated_payload,
            "probe_status": env.execution_status,
            "accepted_probes": accepted_probes,
        }
        return next_p, True

    if stage == "replay":
        # CRITICAL SAFETY BOUNDARY: never route connected or unknown adapters to controlled demos!
        if adapter_kind == "connected":
            run.phase = "awaiting_evidence"
            run.summary = (
                "Awaiting independently validated GitHub Actions evidence for "
                f"{run.candidate_revision[:12]}. Local controlled adapters are never used for connected PRs."
            )
            append_run_event(
                session,
                run,
                event_type="run.awaiting_actions_evidence",
                stage="replay",
                summary=run.summary,
                payload={"head_sha": run.candidate_revision, "repository": run.repository_name},
            )
            return payload, False

        if adapter_kind not in CONTROLLED_ADAPTERS:
            run.phase = "complete"
            run.decision = ReleaseDecision.HOLD.value
            run.decision_label = decision_display_label(ReleaseDecision.HOLD)
            run.summary = (
                f"Inconclusive: unsupported execution adapter '{adapter_kind}'. "
                "Register a supported adapter or connect a repository workflow before running."
            )
            run.finished_at = _utcnow()
            append_run_event(
                session,
                run,
                event_type="run.hold_unsupported_adapter",
                stage="replay",
                summary=run.summary,
                payload={"adapter_kind": adapter_kind},
            )
            return payload, False

        run.phase = "replay"
        accepted_probes = list(payload.get("accepted_probes") or [])
        extra_commerce: list[Scenario] = []
        if adapter_kind == "commerce_controlled" and accepted_probes:
            extra_commerce = _build_extra_commerce_scenarios(
                accepted_probes, max_pairs=budget.max_extra_scenario_pairs
            )

        append_run_event(
            session,
            run,
            event_type="stage.started",
            stage="replay",
            summary=(
                f"Starting isolated {adapter_kind} replay "
                f"({run.required_repeats} clean pairs; {len(extra_commerce)} agent-proposed probe(s))."
            ),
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

            if adapter_kind == "inventory_controlled":
                from examples.inventory.adapter import execute_inventory_run  # noqa: PLC0415

                report, bundle = execute_inventory_run(
                    output_dir=tmp_root / "out",
                    run_id=run.id,
                    candidate_mode=run.checkout_a_variant or "buggy",
                    required_repeats=run.required_repeats,
                    isolation_root=tmp_root / "iso",
                )
            elif adapter_kind == "commerce_controlled":
                report, bundle = execute_commerce_run(
                    output_dir=tmp_root / "out",
                    run_id=run.id,
                    checkout_a_variant=run.checkout_a_variant or "checkout_a",
                    required_repeats=run.required_repeats,
                    consumer_fault_mode=run.consumer_fault_mode or "",
                    parent_report=parent_report,
                    isolation_root=tmp_root / "iso",
                    extra_scenarios=extra_commerce or None,
                )
            else:
                raise RuntimeError(f"Unreachable unsupported adapter: {adapter_kind}")

            elapsed_ms = int((time.monotonic() - t0) * 1000)
            metrics.observe_ms("replay_duration_ms", float(elapsed_ms))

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
                summary=f"Executed {len(bundle.attempts)} isolated attempts ({len(extra_commerce)} agent probe(s)) in {elapsed_ms} ms.",
                payload={
                    "attempts": len(bundle.attempts),
                    "agent_probes_executed": len(extra_commerce),
                    "elapsed_ms": elapsed_ms,
                    "bundle_key": stored_bundle.key,
                    "report_key": stored_report.key,
                },
            )
            return {
                **payload,
                "bundle_key": stored_bundle.key,
                "bundle_sha256": stored_bundle.sha256,
                "report_key": stored_report.key,
                "report_sha256": stored_report.sha256,
            }, True
        finally:
            shutil.rmtree(tmp_root, ignore_errors=True)

    if stage == "evaluation":
        run.phase = "evaluation"
        raw_bundle = artifact_store.get_bytes(payload["bundle_key"], expected_sha256=payload["bundle_sha256"])
        bundle = EvidenceBundle.model_validate_json(raw_bundle)

        active_waivers = _load_active_waivers(session, run)
        bundle_with_waivers = bundle.model_copy(update={"waivers": active_waivers})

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
        return payload, True

    if stage == "confirmation":
        run.phase = "confirmation"
        finding_rows = session.scalars(select(Finding).where(Finding.run_id == run.id)).all()
        finding_ids = [f.id for f in finding_rows]
        skep_env = _record_agent_stage(
            session,
            run,
            AgentRole.SKEPTIC,
            "confirmation",
            orchestrator,
            {
                "run_id": run.id,
                "decision": run.decision,
                "findings": [
                    {
                        "id": f.id,
                        "rule_id": f.rule_id,
                        "classification": f.classification,
                        "expected": f.expected_json,
                        "baseline": f.baseline_observed_json,
                        "candidate": f.candidate_observed_json,
                    }
                    for f in finding_rows
                ],
            },
            allowed_evidence_ids={run.id, *finding_ids},
            registered_actions=reg_actions,
        )

        # Invoke Repair Agent on verified regression findings; fixture reference patch ONLY for controlled commerce demo without LLM!
        regressions = [f for f in finding_rows if f.classification == "regression"]
        for reg in regressions[:1]:
            if model_adapter.available:
                rep_env = _record_agent_stage(
                    session,
                    run,
                    AgentRole.REPAIR_AGENT,
                    "repair_proposal",
                    orchestrator,
                    {
                        "finding_id": reg.id,
                        "rule_id": reg.rule_id,
                        "consumer_id": reg.consumer_slug,
                        "first_divergence": reg.first_divergence_json,
                        "skeptic_summary": skep_env.validated_payload,
                        "explanation": reg.explanation,
                    },
                    allowed_evidence_ids={run.id, *finding_ids},
                    registered_actions=reg_actions,
                )
                if rep_env.execution_status == "completed":
                    rp = rep_env.validated_payload
                    session.add(
                        RepairProposal(
                            workspace_id=run.workspace_id,
                            finding_id=reg.id,
                            target_path=str(rp["target_path"]),
                            unified_diff=str(rp["unified_diff"]),
                            before_snippet=str(rp["before_snippet"]),
                            after_snippet=str(rp["after_snippet"]),
                            explanation=str(rp["explanation"]),
                            verification_cases=list(rp["verification_cases"]),
                            model_identifier=rep_env.model_identifier,
                        )
                    )
            elif (
                run.provenance == "controlled_execution"
                and adapter_kind == "commerce_controlled"
                and reg.consumer_slug == "checkout-a"
                and reg.rule_id == "R1"
            ):
                # Record honest unavailable status for Repair Agent, plus clearly labelled fixture reference diff.
                _record_agent_stage(
                    session,
                    run,
                    AgentRole.REPAIR_AGENT,
                    "repair_proposal",
                    orchestrator,
                    {"finding_id": reg.id},
                    allowed_evidence_ids={run.id, *finding_ids},
                    registered_actions=reg_actions,
                )
                session.add(
                    RepairProposal(
                        workspace_id=run.workspace_id,
                        finding_id=reg.id,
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
                            "Labelled controlled fixture reference diff (no LLM configured): "
                            "explicitly forward selected_delivery so the provider default is not used."
                        ),
                        verification_cases=[
                            "checkout-a-standard",
                            "checkout-a-express",
                            "checkout-b-standard",
                            "checkout-a-standard-retry",
                        ],
                        model_identifier="controlled-fixture-reference-no-llm",
                    )
                )
        return payload, True

    if stage == "reporting":
        run.phase = "complete"
        run.finished_at = _utcnow()
        if run.decision:
            metrics.inc("runs_by_decision", decision=run.decision)
        metrics.inc("runs_total", provenance=run.provenance)

        if run.report_json and not run.superseded_by_run_id:
            rep = RunReport.model_validate(run.report_json)
            check_payload = build_check_run_payload(
                rep,
                head_sha=run.candidate_revision,
                enforcement_mode=bool(run.enforcement_mode and not run.is_fork),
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
        return payload, False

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
    github_client: GitHubAppClient | None = None,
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

            if run.phase in {"complete", "system_error"}:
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

            next_payload, enqueue_next = _execute_stage_logic(
                session,
                run,
                job.stage,
                dict(job.payload_json or {}),
                artifact_store=artifact_store,
                model_adapter=model_adapter,
                budget=eff_budget,
                github_client=github_client,
            )

            assert_lease_held(session, job_id=job.id, fencing_token=token)
            mark_job_completed(session, job_id=job.id, fencing_token=token)

            if enqueue_next:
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
    budget: AgentBudget | None = None,
    max_steps: int = 100,
) -> int:
    processed = 0
    while processed < max_steps:
        did_work = process_one_job(
            session_factory,
            worker_id=worker_id,
            artifact_store=artifact_store,
            model_adapter=model_adapter,
            budget=budget,
        )
        if not did_work:
            break
        processed += 1
    return processed
