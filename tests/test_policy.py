"""Pure deterministic policy evaluator tests (R1-R8, waivers, repeats, purity)."""

from __future__ import annotations

import ast
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from packages.contracts.digest import sha256_digest
from packages.contracts.models import (
    EvidenceBundle,
    ExecutionAttemptRecord,
    FindingClassification,
    FixtureSnapshot,
    Observation,
    Policy,
    ReleaseDecision,
    RevisionRef,
    RuleApprovalStatus,
    RuleSpec,
    RuleStatus,
    Scenario,
    Side,
    TraceStep,
    Waiver,
)
from packages.policy.evaluator import (
    evaluate_evidence_bundle,
    evaluate_repair_verification,
    find_first_divergence,
)
from packages.policy.rules import evaluate_single_rule

POLICY_DIR = Path(__file__).resolve().parents[1] / "packages" / "policy"
NOW = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
DIGEST_A = sha256_digest({"a": 1})
DIGEST_BASE = sha256_digest({"rev": "base"})
DIGEST_CAND = sha256_digest({"rev": "cand"})


def test_policy_package_has_no_forbidden_imports_or_scenario_literals() -> None:
    forbidden_modules = {
        "httpx",
        "requests",
        "urllib",
        "socket",
        "subprocess",
        "sqlite3",
        "sqlalchemy",
        "psycopg2",
        "openai",
        "anthropic",
        "google",
        "pydantic_ai",
        "os",
        "pathlib",
    }
    forbidden_literals = {"standard", "express", "checkout", "1050", "1150", "INR"}

    for py_file in POLICY_DIR.glob("*.py"):
        src = py_file.read_text(encoding="utf-8")
        tree = ast.parse(src, filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] not in forbidden_modules, (
                        f"Forbidden import {alias.name} in {py_file.name}"
                    )
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] not in forbidden_modules, (
                    f"Forbidden import {node.module} in {py_file.name}"
                )
            elif isinstance(node, ast.Constant) and isinstance(node.value, str | int):
                val = str(node.value)
                assert val not in forbidden_literals, (
                    f"Hardcoded scenario literal {node.value!r} in {py_file.name}"
                )


def _fixture(data: dict[str, Any], currency: str = "USD") -> FixtureSnapshot:
    return FixtureSnapshot(
        id="fix-1",
        project_id="proj-1",
        version="1.0.0",
        frozen_clock=NOW,
        random_seed=7,
        currency=currency,
        data=data,
        content_digest=FixtureSnapshot.compute_digest("1.0.0", NOW, 7, currency, data),
    )


def _policy(rules: list[RuleSpec]) -> Policy:
    return Policy(
        id="pol-1",
        project_id="proj-1",
        version="1.0.0",
        rules=rules,
        approved_by="Reviewer Team",
        approved_at=NOW,
        content_digest=Policy.compute_digest("1.0.0", rules),
    )


def _scenario(
    sid: str,
    rule_ids: list[str],
    expected_facts: dict[str, Any],
    *,
    consumer_id: str = "c1",
    workflow_id: str = "wf1",
    mandatory: bool = True,
    is_control: bool = False,
    is_alternate: bool = False,
) -> Scenario:
    actions = ["act.run"]
    inputs = {"sid": sid}
    return Scenario(
        id=sid,
        project_id="proj-1",
        workflow_id=workflow_id,
        consumer_id=consumer_id,
        name=sid,
        action_sequence=actions,
        inputs=inputs,
        expected_facts=expected_facts,
        applicable_rule_ids=rule_ids,
        mandatory=mandatory,
        is_control=is_control,
        is_alternate_selection=is_alternate,
        normalized_input_digest=Scenario.compute_input_digest(actions, inputs),
        source="required_suite",
        revision="1.0.0",
    )


def _obs(
    exec_id: str,
    field_path: str,
    value: Any,
    idx: int = 0,
    observer: str = "independent_ledger",
) -> Observation:
    return Observation(
        id=f"{exec_id}:{idx}",
        execution_id=exec_id,
        attempt_key=exec_id,
        step_index=idx,
        field_path=field_path,
        value=value,
        value_type=type(value).__name__,
        trace_id=f"t-{exec_id}",
        observer=observer,  # type: ignore[arg-type]
        artifact_digest=DIGEST_A,
    )


def _attempt(
    exec_id: str,
    sid: str,
    side: Side,
    repeat: int,
    fixture_digest: str,
    *,
    consumer_id: str = "c1",
    status: str = "completed",
    retry_idx: int = 0,
    finish_offset_s: int = 0,
) -> ExecutionAttemptRecord:
    return ExecutionAttemptRecord(
        execution_id=exec_id,
        run_id="run-1",
        scenario_id=sid,
        consumer_id=consumer_id,
        side=side,
        repeat=repeat,
        infra_retry_index=retry_idx,
        provider_revision=RevisionRef(kind="content_digest", value=DIGEST_BASE if side == Side.BASELINE else DIGEST_CAND),
        consumer_revision=RevisionRef(kind="content_digest", value=DIGEST_A),
        fixture_digest=fixture_digest,
        seed=7,
        frozen_clock=NOW,
        started_at=NOW,
        finished_at=NOW + timedelta(seconds=1 + finish_offset_s),
        status=status,  # type: ignore[arg-type]
        isolation_id=f"iso-{exec_id}",
    )


def test_rules_r4_to_r8_declarative_evaluation() -> None:
    fx = _fixture(
        {
            "unit_conversions": {"major->minor": 100, "min->sec": 60},
            "state_action_matrix": {"OPEN": ["cancel", "view"], "CLOSED": ["view"]},
        }
    )

    # R2: null monetary observation is INCONCLUSIVE (missing charge evidence)
    r2 = RuleSpec(
        id="R2",
        revision="1.0.0",
        title="Independent sum",
        description="Matches reference price.",
        approval_status=RuleApprovalStatus.APPROVED,
        approved_by="Ops",
        evaluator_kind="reference_sum",
    )
    s2 = _scenario("s2", ["R2"], {"base_minor": 1000, "currency": "USD", "selection_key": "tier_a"})
    fx_price = _fixture({"price_list_minor": {"tier_a": 500}})
    null_out = evaluate_single_rule(
        r2,
        s2,
        fx_price,
        [_obs("e0", "ledger.total_minor", None, 0), _obs("e0", "ledger.currency", None, 1)],
    )
    assert null_out.status == RuleStatus.INCONCLUSIVE

    # R4: unit conversion (50 major -> 5000 minor)
    r4 = RuleSpec(
        id="R4",
        revision="1.0.0",
        title="Canonical units",
        description="Convert accurately.",
        approval_status=RuleApprovalStatus.APPROVED,
        approved_by="Ops",
        evaluator_kind="unit_conversion",
    )
    s4 = _scenario("s4", ["R4"], {"source_value": 50, "source_unit": "major", "canonical_unit": "minor"})
    assert evaluate_single_rule(r4, s4, fx, [_obs("e1", "observed.canonical_value", 5000, 0), _obs("e1", "observed.canonical_unit", "minor", 1)]).status == RuleStatus.PASS
    assert evaluate_single_rule(r4, s4, fx, [_obs("e1", "observed.canonical_value", 50, 0), _obs("e1", "observed.canonical_unit", "minor", 1)]).status == RuleStatus.FAIL

    # R5: decimal half-up rounding once across invoice
    r5 = RuleSpec(
        id="R5",
        revision="1.0.0",
        title="Half-up rounding once",
        description="Sum then round.",
        approval_status=RuleApprovalStatus.APPROVED,
        approved_by="Ops",
        evaluator_kind="half_up_rounding",
        config={"quantum": "0.01", "minor_units_per_major": 100},
    )
    s5 = _scenario("s5", ["R5"], {"raw_amounts": ["0.005", "0.005"]})
    assert evaluate_single_rule(r5, s5, fx, [_obs("e2", "observed.rounded_minor", 1)]).status == RuleStatus.PASS
    assert evaluate_single_rule(r5, s5, fx, [_obs("e2", "observed.rounded_minor", 2)]).status == RuleStatus.FAIL

    # R6: ordered unique IDs (detects duplicates, missing IDs, ordering errors)
    r6 = RuleSpec(
        id="R6",
        revision="1.0.0",
        title="Ordered unique IDs",
        description="Ascending by sort_key then id.",
        approval_status=RuleApprovalStatus.APPROVED,
        approved_by="Ops",
        evaluator_kind="ordered_unique_ids",
    )
    s6 = _scenario(
        "s6",
        ["R6"],
        {
            "expected_ordered_records": [
                {"id": "b", "sort_key": "2026-01-01T00:00:00Z"},
                {"id": "a", "sort_key": "2026-01-01T00:00:00Z"},
                {"id": "c", "sort_key": "2026-01-02T00:00:00Z"},
            ]
        },
    )
    assert evaluate_single_rule(r6, s6, fx, [_obs("e3", "observed.ordered_ids", ["a", "b", "c"])]).status == RuleStatus.PASS
    assert evaluate_single_rule(r6, s6, fx, [_obs("e3", "observed.ordered_ids", ["a", "b", "b", "c"])]).status == RuleStatus.FAIL
    assert evaluate_single_rule(r6, s6, fx, [_obs("e3", "observed.ordered_ids", ["a", "c"])]).status == RuleStatus.FAIL
    assert evaluate_single_rule(r6, s6, fx, [_obs("e3", "observed.ordered_ids", ["b", "a", "c"])]).status == RuleStatus.FAIL

    # R7: state-to-action matrix + unknown state rejection
    r7 = RuleSpec(
        id="R7",
        revision="1.0.0",
        title="State matrix",
        description="Preserve allowed actions.",
        approval_status=RuleApprovalStatus.APPROVED,
        approved_by="Ops",
        evaluator_kind="state_action_matrix",
    )
    s7 = _scenario("s7", ["R7"], {})
    assert evaluate_single_rule(r7, s7, fx, [_obs("e4", "observed.state", "CLOSED", 0), _obs("e4", "observed.allowed_actions", ["view"], 1)]).status == RuleStatus.PASS
    assert evaluate_single_rule(r7, s7, fx, [_obs("e4", "observed.state", "CLOSED", 0), _obs("e4", "observed.allowed_actions", ["cancel", "view"], 1)]).status == RuleStatus.FAIL
    assert evaluate_single_rule(r7, s7, fx, [_obs("e4", "observed.state", "HELD_UNKNOWN", 0), _obs("e4", "observed.allowed_actions", ["dispatch"], 1)]).status == RuleStatus.FAIL

    # R8: downstream effects exactly once
    r8 = RuleSpec(
        id="R8",
        revision="1.0.0",
        title="Downstream effects once",
        description="Every required effect happens once.",
        approval_status=RuleApprovalStatus.APPROVED,
        approved_by="Ops",
        evaluator_kind="downstream_effects_once",
    )
    s8 = _scenario("s8", ["R8"], {"required_effects": ["inventory", "receipt"]})
    assert evaluate_single_rule(r8, s8, fx, [_obs("e5", "ledger.downstream_effects", {"inventory": 1, "receipt": 1})]).status == RuleStatus.PASS
    assert evaluate_single_rule(r8, s8, fx, [_obs("e5", "ledger.downstream_effects", {"inventory": 1})]).status == RuleStatus.FAIL


def test_untrusted_observer_and_flaky_repeats_hold_clearance() -> None:
    fx = _fixture({"price_list_minor": {"tier_a": 500}})
    r1 = RuleSpec(
        id="R1",
        revision="1.0.0",
        title="Tier check",
        description="Matches tier.",
        approval_status=RuleApprovalStatus.APPROVED,
        approved_by="Owner",
        evaluator_kind="field_equals",
        config={"expected_fact_key": "tier", "observed_field_path": "ledger.tier", "require_independent_observer": True},
    )
    sc = _scenario("s1", ["R1"], {"tier": "tier_a"})
    attempts = [
        _attempt("b1", "s1", Side.BASELINE, 1, fx.content_digest),
        _attempt("b2", "s1", Side.BASELINE, 2, fx.content_digest),
        _attempt("c1", "s1", Side.CANDIDATE, 1, fx.content_digest),
        _attempt("c2", "s1", Side.CANDIDATE, 2, fx.content_digest),
    ]
    # Non-independent observer rejected -> INCONCLUSIVE -> HOLD
    obs_untrusted = [
        _obs("b1", "ledger.tier", "tier_a", observer="http_response"),
        _obs("b2", "ledger.tier", "tier_a", observer="independent_ledger"),
        _obs("c1", "ledger.tier", "tier_b", observer="independent_ledger"),
        _obs("c2", "ledger.tier", "tier_b", observer="independent_ledger"),
    ]
    bundle = EvidenceBundle(run_id="run-1", policy=_policy([r1]), fixture=fx, scenarios=[sc], attempts=attempts, observations=obs_untrusted)
    dec, _, _, findings, cov, _ = evaluate_evidence_bundle(bundle, project_id="proj-1", candidate_digest=DIGEST_CAND, evaluation_time=NOW)
    assert dec == ReleaseDecision.HOLD
    assert findings[0].classification == FindingClassification.INCONCLUSIVE
    assert cov.mandatory_rules_missing == 1

    # Flaky candidate (fail once, pass once) -> INCONCLUSIVE -> HOLD
    obs_flaky = [
        _obs("b1", "ledger.tier", "tier_a"),
        _obs("b2", "ledger.tier", "tier_a"),
        _obs("c1", "ledger.tier", "tier_b"),
        _obs("c2", "ledger.tier", "tier_a"),
    ]
    bundle2 = EvidenceBundle(run_id="run-1", policy=_policy([r1]), fixture=fx, scenarios=[sc], attempts=attempts, observations=obs_flaky)
    dec2, _, _, findings2, _, _ = evaluate_evidence_bundle(bundle2, project_id="proj-1", candidate_digest=DIGEST_CAND, evaluation_time=NOW)
    assert dec2 == ReleaseDecision.HOLD
    assert findings2[0].classification == FindingClassification.INCONCLUSIVE


def test_waiver_scoping_expiry_revocation_and_head_change() -> None:
    fx = _fixture({})
    r1 = RuleSpec(
        id="R1",
        revision="1.0.0",
        title="Tier check",
        description="Matches tier.",
        approval_status=RuleApprovalStatus.APPROVED,
        approved_by="Owner",
        evaluator_kind="field_equals",
        config={"expected_fact_key": "tier", "observed_field_path": "ledger.tier"},
    )
    sc = _scenario("s1", ["R1"], {"tier": "tier_a"})
    attempts = [
        _attempt("b1", "s1", Side.BASELINE, 1, fx.content_digest),
        _attempt("b2", "s1", Side.BASELINE, 2, fx.content_digest),
        _attempt("c1", "s1", Side.CANDIDATE, 1, fx.content_digest),
        _attempt("c2", "s1", Side.CANDIDATE, 2, fx.content_digest),
    ]
    obs = [
        _obs("b1", "ledger.tier", "tier_a"),
        _obs("b2", "ledger.tier", "tier_a"),
        _obs("c1", "ledger.tier", "tier_b"),
        _obs("c2", "ledger.tier", "tier_b"),
    ]

    valid_waiver = Waiver(
        id="w1",
        project_id="proj-1",
        rule_id="R1",
        rule_revision="1.0.0",
        workflow_id="wf1",
        consumer_id="c1",
        candidate_digest=DIGEST_CAND,
        owner="Release Lead",
        reason="Planned migration",
        created_at=NOW,
        expires_at=NOW + timedelta(days=2),
    )

    # Active waiver preserves raw FAIL violation while changing decision to pass_with_advisories
    b_ok = EvidenceBundle(run_id="run-1", policy=_policy([r1]), fixture=fx, scenarios=[sc], attempts=attempts, observations=obs, waivers=[valid_waiver])
    dec, _, _, findings, _, applied = evaluate_evidence_bundle(b_ok, project_id="proj-1", candidate_digest=DIGEST_CAND, evaluation_time=NOW)
    assert dec == ReleaseDecision.PASS_WITH_ADVISORIES
    assert findings[0].raw_violation == RuleStatus.FAIL
    assert findings[0].classification == FindingClassification.INTENDED_CHANGE
    assert applied[0].id == "w1"

    # Expired waiver -> blocks again
    dec_exp, _, _, findings_exp, _, _ = evaluate_evidence_bundle(
        b_ok, project_id="proj-1", candidate_digest=DIGEST_CAND, evaluation_time=NOW + timedelta(days=3)
    )
    assert dec_exp == ReleaseDecision.BLOCK
    assert findings_exp[0].classification == FindingClassification.REGRESSION

    # Changed candidate head digest -> waiver invalidated -> blocks again
    new_head = sha256_digest({"rev": "cand-v2"})
    dec_head, _, _, _, _, _ = evaluate_evidence_bundle(
        b_ok, project_id="proj-1", candidate_digest=new_head, evaluation_time=NOW
    )
    assert dec_head == ReleaseDecision.BLOCK

    # Revoked waiver -> blocks again
    revoked = valid_waiver.model_copy(update={"revoked_at": NOW})
    b_rev = b_ok.model_copy(update={"waivers": [revoked]})
    dec_rev, _, _, _, _, _ = evaluate_evidence_bundle(
        b_rev, project_id="proj-1", candidate_digest=DIGEST_CAND, evaluation_time=NOW
    )
    assert dec_rev == ReleaseDecision.BLOCK


def test_inferred_rule_pre_existing_baseline_fault_and_infra_retry_lineage() -> None:
    fx = _fixture({})
    r_inf = RuleSpec(
        id="R1",
        revision="1.0.0",
        title="Inferred rule",
        description="Advisory only.",
        approval_status=RuleApprovalStatus.INFERRED,
        approved_by=None,
        evaluator_kind="field_equals",
        config={"expected_fact_key": "k", "observed_field_path": "obs.k"},
    )
    sc = _scenario("s1", ["R1"], {"k": "ok"})
    attempts = [
        _attempt("b1", "s1", Side.BASELINE, 1, fx.content_digest),
        _attempt("b2", "s1", Side.BASELINE, 2, fx.content_digest),
        # Failed infra attempt on candidate repeat 1 + successful retry + later duplicate completed retry
        _attempt("c1-err", "s1", Side.CANDIDATE, 1, fx.content_digest, status="infra_error", retry_idx=0),
        _attempt("c1-ok", "s1", Side.CANDIDATE, 1, fx.content_digest, status="completed", retry_idx=1, finish_offset_s=2),
        _attempt("c1-late", "s1", Side.CANDIDATE, 1, fx.content_digest, status="completed", retry_idx=2, finish_offset_s=5),
        _attempt("c2", "s1", Side.CANDIDATE, 2, fx.content_digest),
    ]
    obs = [
        _obs("b1", "obs.k", "ok"),
        _obs("b2", "obs.k", "ok"),
        _obs("c1-ok", "obs.k", "diff"),
        _obs("c1-late", "obs.k", "ok"),  # later retry must NOT override first completed!
        _obs("c2", "obs.k", "diff"),
    ]
    bundle = EvidenceBundle(run_id="run-1", policy=_policy([r_inf]), fixture=fx, scenarios=[sc], attempts=attempts, observations=obs)
    dec, _, _, findings, cov, _ = evaluate_evidence_bundle(bundle, project_id="proj-1", candidate_digest=DIGEST_CAND, evaluation_time=NOW)
    assert dec == ReleaseDecision.PASS_WITH_ADVISORIES
    assert findings[0].classification == FindingClassification.NEEDS_REVIEW
    assert cov.infra_errors == 1
    assert "c1-ok" in findings[0].paired_execution_ids
    assert "c1-late" not in findings[0].paired_execution_ids


def test_pre_existing_does_not_mask_new_regression() -> None:
    fx = _fixture({})
    r1 = RuleSpec(
        id="R1", revision="1.0.0", title="Existing", description="d",
        approval_status=RuleApprovalStatus.APPROVED, approved_by="O",
        evaluator_kind="field_equals",
        config={"expected_fact_key": "a", "observed_field_path": "o.a"},
    )
    r2 = RuleSpec(
        id="R2", revision="1.0.0", title="New", description="d",
        approval_status=RuleApprovalStatus.APPROVED, approved_by="O",
        evaluator_kind="field_equals",
        config={"expected_fact_key": "b", "observed_field_path": "o.b"},
    )
    sc = _scenario("s1", ["R1", "R2"], {"a": 1, "b": 2})
    attempts = [
        _attempt("b1", "s1", Side.BASELINE, 1, fx.content_digest),
        _attempt("b2", "s1", Side.BASELINE, 2, fx.content_digest),
        _attempt("c1", "s1", Side.CANDIDATE, 1, fx.content_digest),
        _attempt("c2", "s1", Side.CANDIDATE, 2, fx.content_digest),
    ]
    obs = [
        _obs("b1", "o.a", 99), _obs("b1", "o.b", 2, 1),
        _obs("b2", "o.a", 99), _obs("b2", "o.b", 2, 1),
        _obs("c1", "o.a", 99), _obs("c1", "o.b", 88, 1),
        _obs("c2", "o.a", 99), _obs("c2", "o.b", 88, 1),
    ]
    bundle = EvidenceBundle(run_id="run-1", policy=_policy([r1, r2]), fixture=fx, scenarios=[sc], attempts=attempts, observations=obs)
    dec, _, _, findings, _, _ = evaluate_evidence_bundle(bundle, project_id="proj-1", candidate_digest=DIGEST_CAND, evaluation_time=NOW)
    assert dec == ReleaseDecision.BLOCK
    by_rule = {f.rule_id: f.classification for f in findings}
    assert by_rule["R1"] == FindingClassification.PRE_EXISTING
    assert by_rule["R2"] == FindingClassification.REGRESSION


def test_find_first_divergence_ignores_volatile_fields() -> None:
    base = [
        TraceStep(index=0, title="Init", operation="GET /init", request={}, response={"ok": True, "request_id": "1"}, source_location="a.py:1", code_line="x"),
        TraceStep(index=1, title="Compute", operation="POST /calc", request={}, response={"val": 10, "timestamp": "t1"}, source_location="a.py:5", code_line="y"),
    ]
    cand = [
        TraceStep(index=0, title="Init", operation="GET /init", request={}, response={"ok": True, "request_id": "2"}, source_location="a.py:1", code_line="x"),
        TraceStep(index=1, title="Compute", operation="POST /calc", request={}, response={"val": 20, "timestamp": "t2"}, source_location="a.py:5", code_line="y"),
    ]
    div = find_first_divergence(base, cand)
    assert div is not None
    assert div.step_index == 1
    assert div.baseline_response["val"] == 10
    assert div.candidate_response["val"] == 20


def test_repair_verification_requires_r3_and_control() -> None:
    r3 = RuleSpec(
        id="R3", revision="1.0.0", title="Counts", description="d",
        approval_status=RuleApprovalStatus.APPROVED, approved_by="O",
        evaluator_kind="effect_counts",
        config={"expected_counts": {"order_count": 1}, "observed_count_paths": {"order_count": "ledger.c"}},
    )
    sc_orig = _scenario("orig", ["R3"], {})
    res = evaluate_repair_verification(
        parent_run_id="r1",
        parent_finding_ids=["f1"],
        original_scenario_ids=["orig"],
        scenarios=[sc_orig],
        evaluations=[],
        policy_rules={"R3": r3},
        decision=ReleaseDecision.PASS,
    )
    assert res.cleared is False
    assert res.control_case_passed is False
    assert res.r3_counts_verified is False
