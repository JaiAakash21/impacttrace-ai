"""Contract validation, immutability, digest, and JSON Schema tests."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import jsonschema
import pytest
from pydantic import ValidationError

from examples.commerce.adapter import load_fixture_snapshot, load_policy
from packages.contracts.models import (
    Money,
    Policy,
    ReleaseDecision,
    RuleApprovalStatus,
    RuleSpec,
    Scenario,
    Waiver,
    decision_display_label,
)
from packages.contracts.schema_export import export_schemas


def test_money_requires_strict_integer_minor_units_and_iso_currency() -> None:
    m = Money(amount_minor=105000, currency="INR")
    assert m.amount_minor == 105000
    assert m.currency == "INR"

    with pytest.raises(ValidationError):
        Money(amount_minor=1050.5, currency="INR")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        Money(amount_minor=True, currency="INR")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        Money(amount_minor=100, currency="inr")
    with pytest.raises(ValidationError):
        Money(amount_minor=100, currency="INR", extra_field="nope")  # type: ignore[call-arg]


def test_policy_and_fixture_reject_tampered_digests_and_naive_timestamps() -> None:
    policy = load_policy()
    with pytest.raises(ValidationError):
        Policy.model_validate({**policy.model_dump(), "content_digest": "sha256:" + "0" * 64})

    fixture = load_fixture_snapshot()
    with pytest.raises(ValidationError):
        fixture.model_validate({**fixture.model_dump(), "content_digest": "sha256:" + "f" * 64})

    with pytest.raises(ValidationError):
        Waiver(
            id="w1",
            project_id="p1",
            rule_id="R2",
            rule_revision="1.0.0",
            workflow_id="wf1",
            consumer_id="c1",
            candidate_digest="sha256:" + "a" * 64,
            owner="Owner",
            reason="Valid reason",
            created_at=datetime(2026, 12, 30, 0, 0),  # naive!
            expires_at=datetime(2026, 12, 31, 0, 0, tzinfo=UTC),
        )


def test_approved_rule_requires_approver_and_decision_never_says_safe() -> None:
    with pytest.raises(ValidationError):
        RuleSpec(
            id="R1",
            revision="1.0.0",
            title="Rule",
            description="Desc",
            approval_status=RuleApprovalStatus.APPROVED,
            approved_by=None,
            evaluator_kind="field_equals",
        )

    for dec in ReleaseDecision:
        assert "safe" not in decision_display_label(dec).lower()
    assert decision_display_label(ReleaseDecision.PASS) == "No violation found"


def test_scenario_rejects_mismatched_input_digest() -> None:
    with pytest.raises(ValidationError):
        Scenario(
            id="s1",
            project_id="p1",
            workflow_id="wf1",
            consumer_id="c1",
            name="Test",
            action_sequence=["a"],
            inputs={"x": 1},
            expected_facts={"x": 1},
            applicable_rule_ids=["R1"],
            normalized_input_digest="sha256:" + "1" * 64,
            source="required_suite",
            revision="1.0.0",
        )


def test_exported_json_schemas_validate_domain_models(tmp_path: Path) -> None:
    written = export_schemas(tmp_path)
    assert len(written) == 8
    policy_schema = json.loads((tmp_path / "policy.v1.schema.json").read_text(encoding="utf-8"))
    policy = load_policy()
    jsonschema.validate(instance=policy.model_dump(mode="json"), schema=policy_schema)
