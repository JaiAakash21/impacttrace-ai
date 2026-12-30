"""Second domain (inventory) E2E and public 16-case benchmark verification tests."""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from benchmarks.evaluator.runner import run_benchmark
from examples.inventory.adapter import execute_inventory_run
from packages.contracts.models import FindingClassification, ReleaseDecision


def test_inventory_domain_catches_r4_r6_r7_r8_and_clears_when_fixed(tmp_path: Path) -> None:
    iso = Path(tempfile.mkdtemp(prefix="it-inv-iso-"))
    try:
        buggy, _ = execute_inventory_run(
            output_dir=tmp_path,
            run_id="inv-buggy",
            candidate_mode="buggy",
            required_repeats=1,
            isolation_root=iso,
        )
        assert buggy.decision == ReleaseDecision.BLOCK
        by_rule = {e.rule_id: e.classification for e in buggy.evaluations}
        assert by_rule["R4"] == FindingClassification.REGRESSION
        assert by_rule["R6"] == FindingClassification.REGRESSION
        assert by_rule["R7"] == FindingClassification.REGRESSION
        assert by_rule["R8"] == FindingClassification.REGRESSION

        fixed, _ = execute_inventory_run(
            output_dir=tmp_path,
            run_id="inv-fixed",
            candidate_mode="v1",
            required_repeats=1,
            isolation_root=iso,
        )
        assert fixed.decision == ReleaseDecision.PASS
        assert fixed.decision_label == "No violation found"
    finally:
        shutil.rmtree(iso, ignore_errors=True)


def test_public_benchmark_reports_honest_metrics_and_generates_json_csv_md(tmp_path: Path) -> None:
    res = run_benchmark(tmp_path)
    assert res["public_dev_count"] == 16
    assert res["held_out_slots_pending_independent_author"] == 8
    assert (tmp_path / "benchmark_results.json").is_file()
    assert (tmp_path / "benchmark_results.csv").is_file()
    assert (tmp_path / "benchmark_report.md").is_file()

    fixed_scores = res["configurations"]["fixed_replay_r1_r8"]
    struct_scores = res["configurations"]["structural_schema_diff"]
    assert fixed_scores["recall"] == 1.0
    assert fixed_scores["false_blocks"] == 0
    assert fixed_scores["false_approvals"] == 0
    # Structural shape check misses almost all semantic regressions returning valid schemas!
    assert struct_scores["recall"] < fixed_scores["recall"]
    # Agent configuration honestly reports unavailable without API key!
    assert res["configurations"]["agent_guided_replay"]["status"] == "unavailable_no_model_credentials"
