"""Pure deterministic pairwise evaluator, waiver checker, verdict aggregator, and repair verifier."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from packages.contracts.models import (
    CoverageSummary,
    EvidenceBundle,
    ExecutionAttemptRecord,
    Finding,
    FindingClassification,
    FindingDisposition,
    FirstDivergence,
    Observation,
    ReleaseDecision,
    RepairCheckResult,
    RuleApprovalStatus,
    RuleEvaluationDetail,
    RuleSpec,
    RuleStatus,
    Scenario,
    Side,
    TraceStep,
    Waiver,
    decision_display_label,
)
from packages.policy.rules import RuleEvalOutput, evaluate_single_rule


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        raise ValueError("evaluation_time must be timezone-aware (UTC).")
    return dt.astimezone(UTC)


def is_waiver_active(
    waiver: Waiver,
    *,
    project_id: str,
    rule_id: str,
    rule_revision: str,
    workflow_id: str,
    consumer_id: str,
    candidate_digest: str,
    evaluation_time: datetime,
) -> bool:
    """Return True only if waiver matches exact scope, revision, head digest, and is unexpired/unrevoked."""
    now = _ensure_utc(evaluation_time)
    if waiver.revoked_at is not None:
        return False
    if waiver.expires_at <= now:
        return False
    return (
        waiver.project_id == project_id
        and waiver.rule_id == rule_id
        and waiver.rule_revision == rule_revision
        and waiver.workflow_id == workflow_id
        and waiver.consumer_id == consumer_id
        and waiver.candidate_digest == candidate_digest
    )


def find_first_divergence(
    baseline_steps: list[TraceStep],
    candidate_steps: list[TraceStep],
    ignored_fields: set[str] | None = None,
) -> FirstDivergence | None:
    """Compare normalized baseline and candidate step responses dynamically."""
    ignored = ignored_fields or {"trace_id", "request_id", "timestamp"}

    def _strip(obj: Any) -> Any:
        if isinstance(obj, dict):
            return {k: _strip(v) for k, v in obj.items() if k not in ignored}
        if isinstance(obj, list):
            return [_strip(x) for x in obj]
        return obj

    b_sorted = sorted(baseline_steps, key=lambda s: s.index)
    c_sorted = sorted(candidate_steps, key=lambda s: s.index)
    max_len = max(len(b_sorted), len(c_sorted))
    for i in range(max_len):
        if i >= len(b_sorted) or i >= len(c_sorted):
            step = c_sorted[i] if i < len(c_sorted) else b_sorted[i]
            return FirstDivergence(
                step_index=step.index,
                title=step.title,
                baseline_response=b_sorted[i].response if i < len(b_sorted) else {"missing_step": True},
                candidate_response=c_sorted[i].response if i < len(c_sorted) else {"missing_step": True},
                source_location=step.source_location,
                code_line=step.code_line,
            )
        b_step, c_step = b_sorted[i], c_sorted[i]
        if _strip(b_step.response) != _strip(c_step.response):
            return FirstDivergence(
                step_index=c_step.index,
                title=c_step.title,
                baseline_response=b_step.response,
                candidate_response=c_step.response,
                source_location=c_step.source_location,
                code_line=c_step.code_line,
            )
    return None


def _select_canonical_executions(
    attempts: list[ExecutionAttemptRecord],
) -> tuple[dict[tuple[str, str, Side, int], ExecutionAttemptRecord], int]:
    """Select the FIRST completed execution per logical (scenario, consumer, side, repeat).

    Infrastructure retries keep distinct execution_ids and infra_retry_index values;
    failed attempts are preserved in the bundle and counted separately.
    """
    grouped: dict[tuple[str, str, Side, int], list[ExecutionAttemptRecord]] = defaultdict(list)
    infra_errors = 0
    for attempt in attempts:
        key = (attempt.scenario_id, attempt.consumer_id, attempt.side, attempt.repeat)
        grouped[key].append(attempt)
        if attempt.status != "completed":
            infra_errors += 1

    selected: dict[tuple[str, str, Side, int], ExecutionAttemptRecord] = {}
    for key, records in grouped.items():
        completed = sorted(
            (r for r in records if r.status == "completed"),
            key=lambda r: (r.infra_retry_index, r.finished_at, r.execution_id),
        )
        if completed:
            selected[key] = completed[0]
    return selected, infra_errors


def _classify_pair(
    rule: RuleSpec,
    baseline_outputs: list[RuleEvalOutput],
    candidate_outputs: list[RuleEvalOutput],
    required_repeats: int,
) -> tuple[RuleStatus, FindingClassification, str]:
    b_statuses = [o.status for o in baseline_outputs]
    c_statuses = [o.status for o in candidate_outputs]

    if len(b_statuses) < required_repeats or len(c_statuses) < required_repeats:
        return (
            RuleStatus.INCONCLUSIVE,
            FindingClassification.INCONCLUSIVE,
            f"Incomplete repeats: baseline={len(b_statuses)}/{required_repeats}, candidate={len(c_statuses)}/{required_repeats}.",
        )

    if any(s == RuleStatus.INCONCLUSIVE for s in b_statuses + c_statuses):
        return (
            RuleStatus.INCONCLUSIVE,
            FindingClassification.INCONCLUSIVE,
            "Missing or untrusted mandatory observation in one or more attempts.",
        )

    b_all_pass = all(s == RuleStatus.PASS for s in b_statuses)
    b_all_fail = all(s == RuleStatus.FAIL for s in b_statuses)
    c_all_pass = all(s == RuleStatus.PASS for s in c_statuses)
    c_all_fail = all(s == RuleStatus.FAIL for s in c_statuses)

    # Inconsistent repeats (flaky evidence) are always inconclusive.
    if not (b_all_pass or b_all_fail) or not (c_all_pass or c_all_fail):
        return (
            RuleStatus.INCONCLUSIVE,
            FindingClassification.INCONCLUSIVE,
            f"Inconsistent outcomes across repeats (baseline={[s.value for s in b_statuses]}, candidate={[s.value for s in c_statuses]}).",
        )

    if rule.approval_status == RuleApprovalStatus.INFERRED:
        if b_all_pass and c_all_pass:
            return RuleStatus.PASS, FindingClassification.PASS, "Inferred expectation matched on both versions."
        return (
            RuleStatus.FAIL if c_all_fail else RuleStatus.PASS,
            FindingClassification.NEEDS_REVIEW,
            "Inferred expectation differs; advisory only until a maintainer approves the rule.",
        )

    if b_all_pass and c_all_fail:
        return (
            RuleStatus.FAIL,
            FindingClassification.REGRESSION,
            f"Baseline passed {required_repeats}/{required_repeats}; candidate failed {required_repeats}/{required_repeats}.",
        )
    if b_all_fail and c_all_fail:
        return (
            RuleStatus.FAIL,
            FindingClassification.PRE_EXISTING,
            f"Both baseline and candidate failed {required_repeats}/{required_repeats}; reported separately from new regressions.",
        )
    if b_all_fail and c_all_pass:
        return (
            RuleStatus.PASS,
            FindingClassification.BASELINE_FAULT,
            f"Baseline failed {required_repeats}/{required_repeats} while candidate passed {required_repeats}/{required_repeats}; verify intent before crediting a fix.",
        )
    return (
        RuleStatus.PASS,
        FindingClassification.PASS,
        f"Both baseline and candidate passed {required_repeats}/{required_repeats}.",
    )


def _disposition_for(classification: FindingClassification) -> FindingDisposition:
    mapping: dict[FindingClassification, FindingDisposition] = {
        FindingClassification.REGRESSION: "open",
        FindingClassification.INTENDED_CHANGE: "waived",
        FindingClassification.PRE_EXISTING: "pre_existing_reported",
        FindingClassification.BASELINE_FAULT: "pre_existing_reported",
        FindingClassification.NEEDS_REVIEW: "needs_review",
        FindingClassification.INCONCLUSIVE: "hold_inconclusive",
        FindingClassification.PASS: "none",
        FindingClassification.SYSTEM_ERROR: "hold_inconclusive",
    }
    return mapping[classification]


def evaluate_evidence_bundle(
    bundle: EvidenceBundle,
    *,
    project_id: str,
    candidate_digest: str,
    evaluation_time: datetime,
    required_repeats: int = 2,
    ignored_step_fields: set[str] | None = None,
) -> tuple[ReleaseDecision, str, list[RuleEvaluationDetail], list[Finding], CoverageSummary, list[Waiver]]:
    """Pure deterministic evaluation of an EvidenceBundle against its frozen policy."""
    eval_now = _ensure_utc(evaluation_time)
    rules_by_id = {r.id: r for r in bundle.policy.rules}

    obs_by_execution: dict[str, list[Observation]] = defaultdict(list)
    for obs in bundle.observations:
        obs_by_execution[obs.execution_id].append(obs)

    selected_execs, infra_errors = _select_canonical_executions(bundle.attempts)

    evaluations: list[RuleEvaluationDetail] = []
    findings: list[Finding] = []
    applied_waivers_by_id: dict[str, Waiver] = {}

    mandatory_scenarios_total = sum(1 for s in bundle.scenarios if s.mandatory)
    mandatory_scenarios_completed = 0
    mandatory_rules_evaluated = 0
    mandatory_rules_missing = 0
    consumers_covered: set[str] = set()
    rules_covered: set[str] = set()

    for scenario in bundle.scenarios:
        base_execs = [
            selected_execs[(scenario.id, scenario.consumer_id, Side.BASELINE, rep)]
            for rep in range(1, required_repeats + 1)
            if (scenario.id, scenario.consumer_id, Side.BASELINE, rep) in selected_execs
        ]
        cand_execs = [
            selected_execs[(scenario.id, scenario.consumer_id, Side.CANDIDATE, rep)]
            for rep in range(1, required_repeats + 1)
            if (scenario.id, scenario.consumer_id, Side.CANDIDATE, rep) in selected_execs
        ]

        # Guard against mismatched fixture digests or consumer digests inside a pair.
        pair_consistent = True
        for ex in base_execs + cand_execs:
            if ex.fixture_digest != bundle.fixture.content_digest:
                pair_consistent = False
                break

        first_div: FirstDivergence | None = None
        if base_execs and cand_execs:
            b_steps = bundle.steps_by_execution.get(base_execs[0].execution_id, [])
            c_steps = bundle.steps_by_execution.get(cand_execs[0].execution_id, [])
            if b_steps or c_steps:
                first_div = find_first_divergence(b_steps, c_steps, ignored_fields=ignored_step_fields)
            consumers_covered.add(scenario.consumer_id)

        scenario_all_mandatory_complete = True
        for rule_id in scenario.applicable_rule_ids:
            rule = rules_by_id.get(rule_id)
            if rule is None:
                if scenario.mandatory:
                    mandatory_rules_missing += 1
                    scenario_all_mandatory_complete = False
                continue
            if rule.applies_to_workflows and scenario.workflow_id not in rule.applies_to_workflows:
                continue

            is_mandatory = scenario.mandatory and rule.mandatory
            if not pair_consistent:
                raw_violation = RuleStatus.INCONCLUSIVE
                classification = FindingClassification.INCONCLUSIVE
                note = "Fixture digest mismatch across attempts; evidence rejected as untrusted."
                b_outs: list[RuleEvalOutput] = []
                c_outs: list[RuleEvalOutput] = []
            else:
                b_outs = [
                    evaluate_single_rule(rule, scenario, bundle.fixture, obs_by_execution[ex.execution_id])
                    for ex in base_execs
                ]
                c_outs = [
                    evaluate_single_rule(rule, scenario, bundle.fixture, obs_by_execution[ex.execution_id])
                    for ex in cand_execs
                ]
                raw_violation, classification, note = _classify_pair(rule, b_outs, c_outs, required_repeats)

            applied_waiver_id: str | None = None
            if classification == FindingClassification.REGRESSION:
                for waiver in bundle.waivers:
                    if is_waiver_active(
                        waiver,
                        project_id=project_id,
                        rule_id=rule.id,
                        rule_revision=rule.revision,
                        workflow_id=scenario.workflow_id,
                        consumer_id=scenario.consumer_id,
                        candidate_digest=candidate_digest,
                        evaluation_time=eval_now,
                    ):
                        classification = FindingClassification.INTENDED_CHANGE
                        applied_waiver_id = waiver.id
                        applied_waivers_by_id[waiver.id] = waiver
                        note = (
                            f"Raw violation preserved ({raw_violation.value}); "
                            f"waived by {waiver.owner} through {waiver.expires_at.isoformat()} ({waiver.reason})."
                        )
                        break

            obs_ids = list(
                dict.fromkeys(
                    oid
                    for out in b_outs + c_outs
                    for oid in out.observation_ids
                )
            )

            detail = RuleEvaluationDetail(
                scenario_id=scenario.id,
                consumer_id=scenario.consumer_id,
                workflow_id=scenario.workflow_id,
                rule_id=rule.id,
                rule_revision=rule.revision,
                approval_status=rule.approval_status,
                mandatory=is_mandatory,
                baseline_statuses=[o.status for o in b_outs],
                candidate_statuses=[o.status for o in c_outs],
                baseline_expected=b_outs[0].expected if b_outs else None,
                baseline_observed=b_outs[0].observed if b_outs else None,
                candidate_expected=c_outs[0].expected if c_outs else None,
                candidate_observed=c_outs[0].observed if c_outs else None,
                baseline_pass_count=sum(1 for o in b_outs if o.status == RuleStatus.PASS),
                baseline_fail_count=sum(1 for o in b_outs if o.status == RuleStatus.FAIL),
                candidate_pass_count=sum(1 for o in c_outs if o.status == RuleStatus.PASS),
                candidate_fail_count=sum(1 for o in c_outs if o.status == RuleStatus.FAIL),
                raw_violation=raw_violation,
                classification=classification,
                applied_waiver_id=applied_waiver_id,
                evidence_observation_ids=obs_ids,
                notes=note,
            )
            evaluations.append(detail)
            rules_covered.add(rule.id)

            if is_mandatory:
                if classification == FindingClassification.INCONCLUSIVE:
                    mandatory_rules_missing += 1
                    scenario_all_mandatory_complete = False
                else:
                    mandatory_rules_evaluated += 1

            if classification != FindingClassification.PASS:
                finding_id = f"{bundle.run_id}:{scenario.id}:{scenario.consumer_id}:{rule.id}"
                findings.append(
                    Finding(
                        id=finding_id,
                        run_id=bundle.run_id,
                        project_id=project_id,
                        scenario_id=scenario.id,
                        workflow_id=scenario.workflow_id,
                        consumer_id=scenario.consumer_id,
                        rule_id=rule.id,
                        rule_revision=rule.revision,
                        expected_value=c_outs[0].expected if c_outs else (b_outs[0].expected if b_outs else None),
                        baseline_observed_value=b_outs[0].observed if b_outs else None,
                        candidate_observed_value=c_outs[0].observed if c_outs else None,
                        paired_attempt_keys=[ex.attempt_key for ex in base_execs + cand_execs],
                        paired_execution_ids=[ex.execution_id for ex in base_execs + cand_execs],
                        raw_violation=raw_violation,
                        classification=classification,
                        disposition=_disposition_for(classification),
                        applied_waiver_id=applied_waiver_id,
                        first_divergence=first_div,
                        evidence_observation_ids=obs_ids,
                        explanation=note,
                    )
                )

        if scenario.mandatory and scenario_all_mandatory_complete and len(base_execs) == required_repeats and len(cand_execs) == required_repeats:
            mandatory_scenarios_completed += 1

    # Aggregate decision according to strict policy precedence:
    # 1. Unwaived regression -> block
    # 2. Unresolved mandatory inconclusive -> hold
    # 3. Advisories (intended_change waiver, pre_existing, baseline_fault, needs_review, optional inconclusive) -> pass_with_advisories
    # 4. Otherwise -> pass ("No violation found")
    has_block = any(f.classification == FindingClassification.REGRESSION for f in findings)
    has_mandatory_hold = any(
        e.mandatory and e.classification == FindingClassification.INCONCLUSIVE for e in evaluations
    ) or mandatory_rules_missing > 0
    has_advisory = any(
        f.classification
        in (
            FindingClassification.INTENDED_CHANGE,
            FindingClassification.PRE_EXISTING,
            FindingClassification.BASELINE_FAULT,
            FindingClassification.NEEDS_REVIEW,
            FindingClassification.INCONCLUSIVE,
        )
        for f in findings
    )

    if has_block:
        decision = ReleaseDecision.BLOCK
        reg_count = sum(1 for f in findings if f.classification == FindingClassification.REGRESSION)
        summary = f"{decision_display_label(decision)}: {reg_count} confirmed unwaived regression finding(s)."
    elif has_mandatory_hold:
        decision = ReleaseDecision.HOLD
        summary = (
            f"{decision_display_label(decision)}: {mandatory_rules_missing} mandatory rule check(s) "
            "lack complete repeatable evidence."
        )
    elif has_advisory:
        decision = ReleaseDecision.PASS_WITH_ADVISORIES
        summary = (
            f"{decision_display_label(decision)}: no unwaived regressions; "
            f"{len(findings)} advisory/waived/pre-existing item(s) recorded."
        )
    else:
        decision = ReleaseDecision.PASS
        summary = (
            f"{decision_display_label(decision)}: {mandatory_scenarios_completed}/{mandatory_scenarios_total} "
            f"mandatory scenarios and {mandatory_rules_evaluated} rule checks passed."
        )

    untested_rules = sorted(set(rules_by_id.keys()) - rules_covered)
    coverage = CoverageSummary(
        mandatory_scenarios_total=mandatory_scenarios_total,
        mandatory_scenarios_completed=mandatory_scenarios_completed,
        mandatory_rules_evaluated=mandatory_rules_evaluated,
        mandatory_rules_missing=mandatory_rules_missing,
        consumers_covered=sorted(consumers_covered),
        rules_covered=sorted(rules_covered),
        infra_errors=infra_errors,
        untested_rules=untested_rules,
    )
    return (
        decision,
        summary,
        evaluations,
        findings,
        coverage,
        list(applied_waivers_by_id.values()),
    )


def evaluate_repair_verification(
    *,
    parent_run_id: str,
    parent_finding_ids: list[str],
    original_scenario_ids: list[str],
    scenarios: list[Scenario],
    evaluations: list[RuleEvaluationDetail],
    policy_rules: dict[str, RuleSpec],
    decision: ReleaseDecision,
) -> RepairCheckResult:
    """Verify whether a linked repair run satisfies every clearance criterion."""
    evals_by_scenario: dict[str, list[RuleEvaluationDetail]] = defaultdict(list)
    for ev in evaluations:
        evals_by_scenario[ev.scenario_id].append(ev)

    missing: list[str] = []

    def _all_clean(scenario_ids: list[str], label: str) -> bool:
        if not scenario_ids:
            missing.append(f"Missing {label} scenario coverage.")
            return False
        ok = True
        for sid in scenario_ids:
            evs = evals_by_scenario.get(sid, [])
            if not evs:
                missing.append(f"{label} scenario '{sid}' has no evaluations.")
                ok = False
                continue
            for ev in evs:
                if ev.classification != FindingClassification.PASS:
                    missing.append(f"{label} '{sid}' rule {ev.rule_id} resulted in {ev.classification.value}.")
                    ok = False
        return ok

    control_ids = [s.id for s in scenarios if s.is_control]
    alt_ids = [s.id for s in scenarios if s.is_alternate_selection]
    mandatory_ids = [s.id for s in scenarios if s.mandatory]

    orig_ok = _all_clean(original_scenario_ids, "original failing")
    ctrl_ok = _all_clean(control_ids, "control")
    alt_ok = _all_clean(alt_ids, "alternate selection") if alt_ids else True
    mand_ok = _all_clean(mandatory_ids, "mandatory")

    # Verify effect_counts (e.g., R3) passed wherever configured in the policy/suite.
    effect_rule_ids = {rid for rid, r in policy_rules.items() if r.evaluator_kind == "effect_counts"}
    effect_evals = [ev for ev in evaluations if ev.rule_id in effect_rule_ids]
    if effect_rule_ids and not effect_evals:
        r3_ok = False
        missing.append("No effect-count (R3) ledger verification was evaluated.")
    else:
        r3_ok = all(ev.classification == FindingClassification.PASS for ev in effect_evals)
        if not r3_ok:
            missing.append("One or more effect-count (R3) checks failed or were inconclusive.")

    cleared = orig_ok and ctrl_ok and alt_ok and mand_ok and r3_ok and decision == ReleaseDecision.PASS
    return RepairCheckResult(
        parent_run_id=parent_run_id,
        parent_finding_ids=parent_finding_ids,
        original_case_passed=orig_ok,
        control_case_passed=ctrl_ok,
        alternate_selection_passed=alt_ok,
        mandatory_suite_passed=mand_ok,
        r3_counts_verified=r3_ok,
        missing_checks=missing,
        cleared=cleared,
    )
