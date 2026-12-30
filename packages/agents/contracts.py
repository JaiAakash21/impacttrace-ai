"""Strict Pydantic v2 schemas for agent roles, budgets, and handoff envelopes."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AgentRole(str, Enum):
    CHANGE_ANALYST = "change_analyst"
    IMPACT_MAPPER = "impact_mapper"
    PROBE_DESIGNER = "probe_designer"
    SKEPTIC = "skeptic"
    REPAIR_AGENT = "repair_agent"


class AgentBudget(_Strict):
    max_model_calls: int = Field(default=8, ge=0, le=50)
    max_probe_rounds: int = Field(default=3, ge=0, le=10)
    max_input_tokens: int = Field(default=30000, ge=0, le=200000)
    max_output_tokens: int = Field(default=4000, ge=0, le=32000)
    max_extra_scenario_pairs: int = Field(default=6, ge=0, le=30)
    model_call_timeout_seconds: float = Field(default=20.0, ge=1.0, le=120.0)


class MeasuredUsage(_Strict):
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    elapsed_ms: int = Field(default=0, ge=0)
    cost_usd: float = Field(default=0.0, ge=0.0)
    cost_estimated: bool = False


class BehavioralHypothesis(_Strict):
    hypothesis_id: str = Field(min_length=1)
    operation: str = Field(min_length=1)
    previous_behavior: str = Field(min_length=1)
    candidate_behavior: str = Field(min_length=1)
    source_refs: list[str] = Field(min_length=1)
    discriminating_inputs: list[dict[str, Any]] = Field(default_factory=list)
    uncertainty: str = ""


class ChangeAnalystPayload(_Strict):
    hypotheses: list[BehavioralHypothesis] = Field(default_factory=list)
    missing_context: list[str] = Field(default_factory=list)
    summary: str = Field(min_length=1)


class ConsumerImpact(_Strict):
    consumer_id: str = Field(min_length=1)
    call_site: str = Field(min_length=1)
    dependency_path: list[str] = Field(default_factory=list)
    workflow_id: str = Field(min_length=1)
    evidence_ids: list[str] = Field(default_factory=list)
    is_control_candidate: bool = False
    gaps: list[str] = Field(default_factory=list)


class ImpactMapperPayload(_Strict):
    impacts: list[ConsumerImpact] = Field(default_factory=list)
    coverage_gaps: list[str] = Field(default_factory=list)
    summary: str = Field(min_length=1)


class ProposedScenario(_Strict):
    scenario_id: str = Field(min_length=1)
    hypothesis_id: str = Field(min_length=1)
    workflow_id: str = Field(min_length=1)
    consumer_id: str = Field(min_length=1)
    action_sequence: list[str] = Field(min_length=1)
    inputs: dict[str, Any] = Field(default_factory=dict)
    rule_ids: list[str] = Field(default_factory=list)
    expected_observation_fields: list[str] = Field(default_factory=list)


class ProbeDesignerPayload(_Strict):
    scenarios: list[ProposedScenario] = Field(default_factory=list)
    summary: str = Field(min_length=1)


class SkepticPayload(_Strict):
    confirmation: Literal["confirmed", "needs_rerun", "baseline_fault_suspected", "inconclusive"]
    alternative_explanations: list[str] = Field(default_factory=list)
    smaller_reproducer_inputs: dict[str, Any] | None = None
    rerun_requested: bool = False
    evidence_refs: list[str] = Field(default_factory=list)
    stop_reason: str = ""
    summary: str = Field(min_length=1)


class RepairAgentPayload(_Strict):
    target_path: str = Field(min_length=1)
    before_snippet: str
    after_snippet: str
    unified_diff: str = Field(min_length=1)
    explanation: str = Field(min_length=1)
    verification_cases: list[str] = Field(min_length=1)
    preserves_rules_and_tests: Literal[True] = True


class AgentHandoffEnvelope(_Strict):
    run_id: str = Field(min_length=1)
    role: AgentRole
    step_id: str = Field(min_length=1)
    schema_version: str = "1.0.0"
    parent_evidence_ids: list[str] = Field(default_factory=list)
    validated_payload: dict[str, Any] = Field(default_factory=dict)
    model_identifier: str = Field(min_length=1)
    prompt_revision: str = Field(min_length=1)
    timestamp: datetime
    measured_usage: MeasuredUsage = Field(default_factory=MeasuredUsage)
    execution_status: Literal["completed", "unavailable", "budget_exhausted", "rejected", "failed"]

    @field_validator("timestamp")
    @classmethod
    def _ensure_utc(cls, v: datetime) -> datetime:
        if v.tzinfo is None:
            raise ValueError("Agent handoff timestamp must be timezone-aware UTC.")
        return v.astimezone(UTC)
