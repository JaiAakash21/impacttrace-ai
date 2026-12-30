"""End-to-end controlled commerce execution tests (real HTTP + isolated SQLite ledgers)."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from examples.commerce.adapter import execute_commerce_run
from packages.contracts.models import (
    FindingClassification,
    ReleaseDecision,
    RuleStatus,
    RunReport,
)


def test_real_execution_reproduces_regression_control_baseline_fault_and_verified_repair(
    tmp_path: Path,
) -> None:
    iso_dir = Path(tempfile.mkdtemp(prefix="impacttrace-test-iso-"))
    try:
        # 1. Execute unpatched Checkout A against real v1 and v2 provider processes.
        parent, parent_bundle = execute_commerce_run(
            output_dir=tmp_path,
            run_id="e2e-unpatched",
            checkout_a_variant="checkout_a",
            required_repeats=2,
            isolation_root=iso_dir,
        )

        # Every attempt ran in a unique isolated SQLite sandbox.
        iso_ids = [a.isolation_id for a in parent_bundle.attempts]
        assert len(iso_ids) == len(set(iso_ids)) == 20  # 5 scenarios * 2 repeats * 2 sides

        assert parent.provenance == "controlled_execution"
        assert parent.decision == ReleaseDecision.BLOCK
        assert parent.decision_label == "Blocked"
        assert parent.coverage.mandatory_scenarios_completed == 5
        assert parent.coverage.mandatory_scenarios_total == 5
        assert parent.coverage.mandatory_rules_missing == 0
        assert parent.coverage.infra_errors == 0

        eval_map = {(e.scenario_id, e.rule_id): e for e in parent.evaluations}

        # Checkout A standard: R1 and R2 fail 2/2 on v2 (regression); R3 passes 2/2!
        e_a_r1 = eval_map[("checkout-a-standard", "R1")]
        assert e_a_r1.classification == FindingClassification.REGRESSION
        assert e_a_r1.baseline_observed == "standard"
        assert e_a_r1.candidate_observed == "express"
        assert e_a_r1.baseline_pass_count == 2
        assert e_a_r1.candidate_fail_count == 2

        e_a_r2 = eval_map[("checkout-a-standard", "R2")]
        assert e_a_r2.classification == FindingClassification.REGRESSION
        assert e_a_r2.baseline_observed == {"amount_minor": 105000, "currency": "INR"}
        assert e_a_r2.candidate_observed == {"amount_minor": 115000, "currency": "INR"}

        e_a_r3 = eval_map[("checkout-a-standard", "R3")]
        assert e_a_r3.classification == FindingClassification.PASS
        assert e_a_r3.candidate_observed == {
            "order_count": 1,
            "charge_count": 1,
            "fulfillment_count": 1,
        }

        # First divergence dynamically identified at step 2 (POST /shipping/quote).
        reg_finding = next(
            f for f in parent.findings
            if f.scenario_id == "checkout-a-standard" and f.rule_id == "R1"
        )
        assert reg_finding.first_divergence is not None
        assert reg_finding.first_divergence.step_index == 2
        assert reg_finding.first_divergence.baseline_response["method"] == "standard"
        assert reg_finding.first_divergence.candidate_response["method"] == "express"

        # Checkout B control passes all rules on both versions.
        for rid in ("R1", "R2", "R3"):
            assert eval_map[("checkout-b-standard", rid)].classification == FindingClassification.PASS
            assert eval_map[("checkout-b-express", rid)].classification == FindingClassification.PASS

        # Checkout A express exposes baseline fault (v1 failed, v2 passed by chance).
        e_exp_r1 = eval_map[("checkout-a-express", "R1")]
        assert e_exp_r1.classification == FindingClassification.BASELINE_FAULT
        assert e_exp_r1.baseline_fail_count == 2
        assert e_exp_r1.candidate_pass_count == 2

        # Retry scenario verifies R3 idempotent counts from real SQLite ledger.
        assert eval_map[("checkout-a-standard-retry", "R3")].classification == FindingClassification.PASS
        assert eval_map[("checkout-a-standard-retry", "R3")].candidate_observed == {
            "order_count": 1,
            "charge_count": 1,
            "fulfillment_count": 1,
        }

        # Capture parent report file snapshot before repair run.
        parent_report_path = tmp_path / "e2e-unpatched" / "report.v1.json"
        parent_before_bytes = parent_report_path.read_bytes()

        # 2. Execute linked repair verification with patched Checkout A consumer.
        repair, _ = execute_commerce_run(
            output_dir=tmp_path,
            run_id="e2e-repair",
            checkout_a_variant="checkout_a_fixed",
            required_repeats=2,
            parent_report=parent,
            isolation_root=iso_dir,
        )

        # Parent evidence preserved byte-for-byte.
        assert parent_report_path.read_bytes() == parent_before_bytes

        # Repair run links changed consumer digest and clears every check.
        assert repair.verification_link is not None
        assert repair.verification_link.parent_run_id == parent.run_id
        assert repair.verification_link.changed_consumers == ["checkout-a"]
        assert (
            repair.verification_link.consumer_revisions_after["checkout-a"]
            != repair.verification_link.consumer_revisions_before["checkout-a"]
        )
        assert repair.decision == ReleaseDecision.PASS
        assert repair.decision_label == "No violation found"
        assert repair.findings == []
        assert repair.repair_check is not None
        assert repair.repair_check.cleared is True
        assert repair.repair_check.original_case_passed is True
        assert repair.repair_check.control_case_passed is True
        assert repair.repair_check.alternate_selection_passed is True
        assert repair.repair_check.mandatory_suite_passed is True
        assert repair.repair_check.r3_counts_verified is True

        # Round-trip Pydantic digest validation from persisted JSON.
        reloaded = RunReport.model_validate(
            json.loads((tmp_path / "e2e-repair" / "report.v1.json").read_text(encoding="utf-8"))
        )
        assert reloaded.report_digest == repair.report_digest
    finally:
        import shutil
        shutil.rmtree(iso_dir, ignore_errors=True)


def test_r3_catches_real_duplicate_order_and_missing_charge_from_sqlite(tmp_path: Path) -> None:
    iso_dir = Path(tempfile.mkdtemp(prefix="impacttrace-neg-iso-"))
    try:
        dup_report, _ = execute_commerce_run(
            output_dir=tmp_path,
            run_id="neg-dup-order",
            checkout_a_variant="checkout_b",
            required_repeats=2,
            consumer_fault_mode="duplicate_order_on_retry",
            isolation_root=iso_dir,
        )
        dup_evals = {(e.scenario_id, e.rule_id): e for e in dup_report.evaluations}
        r3_dup = dup_evals[("checkout-a-standard-retry", "R3")]
        assert r3_dup.raw_violation == RuleStatus.FAIL
        assert r3_dup.classification == FindingClassification.PRE_EXISTING
        assert r3_dup.candidate_observed["order_count"] == 2
        assert dup_report.decision == ReleaseDecision.PASS_WITH_ADVISORIES

        skip_report, _ = execute_commerce_run(
            output_dir=tmp_path,
            run_id="neg-skip-charge",
            checkout_a_variant="checkout_b",
            required_repeats=2,
            consumer_fault_mode="skip_charge",
            isolation_root=iso_dir,
        )
        skip_evals = {(e.scenario_id, e.rule_id): e for e in skip_report.evaluations}
        r3_skip = skip_evals[("checkout-a-standard", "R3")]
        assert r3_skip.raw_violation == RuleStatus.FAIL
        assert r3_skip.candidate_observed["charge_count"] == 0
        # Missing charge total holds R2 as inconclusive -> HOLD decision!
        assert skip_report.decision == ReleaseDecision.HOLD
    finally:
        import shutil
        shutil.rmtree(iso_dir, ignore_errors=True)
