"""Strict v1 Pydantic domain models for ImpactTrace AI.

Separates:
- RunPhase (execution lifecycle)
- RuleStatus (raw rule outcome)
- FindingClassification (pairwise comparison outcome)
- ReleaseDecision (release gate verdict)
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import Enum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from packages.contracts.digest import sha256_digest

SCHEMA_VERSION = "1.0.0"

UtcDatetime = datetime
CurrencyCode = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
DigestStr = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]

ProvenanceKind = Literal[
    "static_mock",
    "controlled_execution",
    "historical_reproduction",
    "connected_pull_request",
]

RuleEvaluatorKind = Literal[
    "field_equals",
    "reference_sum",
    "effect_counts",
    "unit_conversion",
    "half_up_rounding",
    "ordered_unique_ids",
    "state_action_matrix",
    "downstream_effects_once",
]

ObserverKind = Literal[
    "independent_ledger",
    "http_response",
    "fixture_snapshot",
    "harness",
]

AttemptStatus = Literal["completed", "infra_error", "timeout", "cancelled"]
ScenarioSource = Literal[
    "required_suite",
    "agent_proposed",
    "regression_saved",
    "repair_verification",
]
FindingDisposition = Literal[
    "open",
    "waived",
    "pre_existing_reported",
    "needs_review",
    "resolved_verified",
    "hold_inconclusive",
    "none",
]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)


class FrozenModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=False)


def _ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise ValueError("Timestamp must be timezone-aware (UTC).")
    return value.astimezone(UTC)


class RunPhase(str, Enum):
    QUEUED = "queued"
    DISCOVERY = "discovery"
    REPLAY = "replay"
    EVALUATION = "evaluation"
    REPORTING = "reporting"
    COMPLETE = "complete"
    CANCELLED = "cancelled"
    SUPERSEDED = "superseded"
    SYSTEM_ERROR = "system_error"


class Side(str, Enum):
    BASELINE = "baseline"
    CANDIDATE = "candidate"


class RuleStatus(str, Enum):
    PASS = "pass"
    FAIL = "fail"
    INCONCLUSIVE = "inconclusive"
    NOT_TESTED = "not_tested"
    NOT_APPLICABLE = "not_applicable"


class RuleApprovalStatus(str, Enum):
    APPROVED = "approved"
    INFERRED = "inferred"


class FindingClassification(str, Enum):
    REGRESSION = "regression"
    PRE_EXISTING = "pre_existing"
    BASELINE_FAULT = "baseline_fault"
    NEEDS_REVIEW = "needs_review"
    INCONCLUSIVE = "inconclusive"
    INTENDED_CHANGE = "intended_change"
    PASS = "pass"
    SYSTEM_ERROR = "system_error"


class ReleaseDecision(str, Enum):
    BLOCK = "block"
    HOLD = "hold"
    PASS_WITH_ADVISORIES = "pass_with_advisories"
    PASS = "pass"
    SYSTEM_ERROR = "system_error"


_DECISION_LABELS: dict[ReleaseDecision, str] = {
    ReleaseDecision.BLOCK: "Blocked",
    ReleaseDecision.HOLD: "Inconclusive",
    ReleaseDecision.PASS_WITH_ADVISORIES: "Pass with advisories",
    ReleaseDecision.PASS: "No violation found",
    ReleaseDecision.SYSTEM_ERROR: "System error",
}


def decision_display_label(decision: ReleaseDecision) -> str:
    """Return reviewer-facing verdict label. Never returns 'Safe'."""
    return _DECISION_LABELS[decision]


class Money(FrozenModel):
    """Exact monetary amount in integer minor units (e.g., paise for INR)."""

    amount_minor: int = Field(strict=True)
    currency: CurrencyCode


class Workspace(FrozenModel):
    id: str = Field(min_length=1)
    slug: str = Field(min_length=1)
    name: str = Field(min_length=1)
    created_at: UtcDatetime

    @field_validator("created_at")
    @classmethod
    def _check_utc(cls, v: datetime) -> datetime:
        return _ensure_utc(v)


class Project(FrozenModel):
    id: str = Field(min_length=1)
    workspace_id: str = Field(min_length=1)
    slug: str = Field(min_length=1)
    repository: str = Field(min_length=1)
    created_at: UtcDatetime

    @field_validator("created_at")
    @classmethod
    def _check_utc(cls, v: datetime) -> datetime:
        return _ensure_utc(v)


class RevisionRef(FrozenModel):
    kind: Literal["git_sha", "content_digest", "image_digest"]
    value: str = Field(min_length=1)
    label: str | None = None
    source_path: str | None = None


class Consumer(FrozenModel):
    id: str = Field(min_length=1)
    project_id: str = Field(min_length=1)
    slug: str = Field(min_length=1)
    name: str = Field(min_length=1)
    owner: str = Field(min_length=1)
    repository: str = Field(min_length=1)
    manifest_revision: str = Field(min_length=1)
    revision: RevisionRef


class Workflow(FrozenModel):
    id: str = Field(min_length=1)
    consumer_id: str = Field(min_length=1)
    slug: str = Field(min_length=1)
    name: str = Field(min_length=1)
    registered_actions: list[str] = Field(min_length=1)
    critical: bool = True


class RuleSpec(FrozenModel):
    id: str = Field(pattern=r"^R[1-9][0-9]*$")
    revision: str = Field(min_length=1)
    title: str = Field(min_length=1)
    description: str = Field(min_length=1)
    approval_status: RuleApprovalStatus
    approved_by: str | None = None
    evaluator_kind: RuleEvaluatorKind
    config: dict[str, Any] = Field(default_factory=dict)
    mandatory: bool = True
    applies_to_workflows: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _require_approver_for_approved_rule(self) -> RuleSpec:
        if self.approval_status == RuleApprovalStatus.APPROVED and not (
            self.approved_by and self.approved_by.strip()
        ):
            raise ValueError(f"Approved rule {self.id} must specify approved_by.")
        return self


class Policy(FrozenModel):
    id: str = Field(min_length=1)
    project_id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    rules: list[RuleSpec] = Field(min_length=1)
    approved_by: str | None = None
    approved_at: UtcDatetime | None = None
    content_digest: DigestStr

    @field_validator("approved_at")
    @classmethod
    def _check_utc(cls, v: datetime | None) -> datetime | None:
        return _ensure_utc(v) if v is not None else None

    @staticmethod
    def compute_digest(version: str, rules: list[RuleSpec]) -> str:
        return sha256_digest({"version": version, "rules": [r.model_dump(mode="json") for r in rules]})

    @model_validator(mode="after")
    def _check_digest_and_uniqueness(self) -> Policy:
        seen: set[str] = set()
        for rule in self.rules:
            if rule.id in seen:
                raise ValueError(f"Duplicate rule ID in policy: {rule.id}")
            seen.add(rule.id)
        expected = self.compute_digest(self.version, self.rules)
        if self.content_digest != expected:
            raise ValueError(
                f"Policy content_digest mismatch: got {self.content_digest}, expected {expected}"
            )
        return self


class FixtureSnapshot(FrozenModel):
    id: str = Field(min_length=1)
    project_id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    frozen_clock: UtcDatetime
    random_seed: int = Field(strict=True)
    currency: CurrencyCode
    data: dict[str, Any]
    content_digest: DigestStr

    @field_validator("frozen_clock")
    @classmethod
    def _check_utc(cls, v: datetime) -> datetime:
        return _ensure_utc(v)

    @staticmethod
    def compute_digest(
        version: str,
        frozen_clock: datetime,
        random_seed: int,
        currency: str,
        data: dict[str, Any],
    ) -> str:
        return sha256_digest(
            {
                "version": version,
                "frozen_clock": _ensure_utc(frozen_clock),
                "random_seed": random_seed,
                "currency": currency,
                "data": data,
            }
        )

    @model_validator(mode="after")
    def _check_digest(self) -> FixtureSnapshot:
        expected = self.compute_digest(
            self.version, self.frozen_clock, self.random_seed, self.currency, self.data
        )
        if self.content_digest != expected:
            raise ValueError(
                f"Fixture content_digest mismatch: got {self.content_digest}, expected {expected}"
            )
        return self


class Scenario(FrozenModel):
    id: str = Field(min_length=1)
    project_id: str = Field(min_length=1)
    workflow_id: str = Field(min_length=1)
    consumer_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    action_sequence: list[str] = Field(min_length=1)
    inputs: dict[str, Any]
    expected_facts: dict[str, Any]
    applicable_rule_ids: list[str] = Field(min_length=1)
    mandatory: bool = True
    is_control: bool = False
    is_alternate_selection: bool = False
    normalized_input_digest: DigestStr
    source: ScenarioSource
    revision: str = Field(min_length=1)

    @staticmethod
    def compute_input_digest(action_sequence: list[str], inputs: dict[str, Any]) -> str:
        return sha256_digest({"action_sequence": action_sequence, "inputs": inputs})

    @model_validator(mode="after")
    def _check_input_digest(self) -> Scenario:
        expected = self.compute_input_digest(self.action_sequence, self.inputs)
        if self.normalized_input_digest != expected:
            raise ValueError(
                f"Scenario {self.id} input digest mismatch: got {self.normalized_input_digest}, expected {expected}"
            )
        return self


class ExecutionAttemptRecord(FrozenModel):
    execution_id: str = Field(min_length=1)
    run_id: str = Field(min_length=1)
    scenario_id: str = Field(min_length=1)
    consumer_id: str = Field(min_length=1)
    side: Side
    repeat: int = Field(ge=1, strict=True)
    infra_retry_index: int = Field(ge=0, strict=True, default=0)
    provider_revision: RevisionRef
    consumer_revision: RevisionRef
    fixture_digest: DigestStr
    seed: int = Field(strict=True)
    frozen_clock: UtcDatetime
    started_at: UtcDatetime
    finished_at: UtcDatetime
    status: AttemptStatus
    error_message: str | None = None
    isolation_id: str = Field(min_length=1)

    @field_validator("frozen_clock", "started_at", "finished_at")
    @classmethod
    def _check_utc(cls, v: datetime) -> datetime:
        return _ensure_utc(v)

    @property
    def attempt_key(self) -> str:
        return f"{self.run_id}:{self.scenario_id}:{self.consumer_id}:{self.side.value}:{self.repeat}"


class TraceStep(FrozenModel):
    index: int = Field(ge=0, strict=True)
    title: str = Field(min_length=1)
    operation: str = Field(min_length=1)
    request: dict[str, Any]
    response: dict[str, Any]
    source_location: str = Field(min_length=1)
    code_line: str = Field(min_length=1)
    status_code: int | None = None


class Observation(FrozenModel):
    id: str = Field(min_length=1)
    execution_id: str = Field(min_length=1)
    attempt_key: str = Field(min_length=1)
    step_index: int = Field(ge=0, strict=True)
    field_path: str = Field(min_length=1)
    value: Any
    value_type: str = Field(min_length=1)
    trace_id: str = Field(min_length=1)
    observer: ObserverKind
    artifact_digest: DigestStr


class Waiver(FrozenModel):
    id: str = Field(min_length=1)
    project_id: str = Field(min_length=1)
    finding_id: str | None = None
    rule_id: str = Field(pattern=r"^R[1-9][0-9]*$")
    rule_revision: str = Field(min_length=1)
    workflow_id: str = Field(min_length=1)
    consumer_id: str = Field(min_length=1)
    candidate_digest: str = Field(min_length=1)
    owner: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    created_at: UtcDatetime
    expires_at: UtcDatetime
    revoked_at: UtcDatetime | None = None

    @field_validator("created_at", "expires_at", "revoked_at")
    @classmethod
    def _check_utc(cls, v: datetime | None) -> datetime | None:
        return _ensure_utc(v) if v is not None else None

    @field_validator("owner", "reason")
    @classmethod
    def _nonblank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Waiver owner and reason must be non-blank.")
        return v.strip()


class FirstDivergence(FrozenModel):
    step_index: int = Field(ge=0, strict=True)
    title: str = Field(min_length=1)
    baseline_response: dict[str, Any]
    candidate_response: dict[str, Any]
    source_location: str = Field(min_length=1)
    code_line: str = Field(min_length=1)


class RuleEvaluationDetail(FrozenModel):
    scenario_id: str = Field(min_length=1)
    consumer_id: str = Field(min_length=1)
    workflow_id: str = Field(min_length=1)
    rule_id: str = Field(pattern=r"^R[1-9][0-9]*$")
    rule_revision: str = Field(min_length=1)
    approval_status: RuleApprovalStatus
    mandatory: bool
    baseline_statuses: list[RuleStatus]
    candidate_statuses: list[RuleStatus]
    baseline_expected: Any = None
    baseline_observed: Any = None
    candidate_expected: Any = None
    candidate_observed: Any = None
    baseline_pass_count: int = Field(ge=0)
    baseline_fail_count: int = Field(ge=0)
    candidate_pass_count: int = Field(ge=0)
    candidate_fail_count: int = Field(ge=0)
    raw_violation: RuleStatus
    classification: FindingClassification
    applied_waiver_id: str | None = None
    evidence_observation_ids: list[str]
    notes: str


class Finding(FrozenModel):
    id: str = Field(min_length=1)
    run_id: str = Field(min_length=1)
    project_id: str = Field(min_length=1)
    scenario_id: str = Field(min_length=1)
    workflow_id: str = Field(min_length=1)
    consumer_id: str = Field(min_length=1)
    rule_id: str = Field(pattern=r"^R[1-9][0-9]*$")
    rule_revision: str = Field(min_length=1)
    expected_value: Any = None
    baseline_observed_value: Any = None
    candidate_observed_value: Any = None
    paired_attempt_keys: list[str]
    paired_execution_ids: list[str]
    raw_violation: RuleStatus
    classification: FindingClassification
    disposition: FindingDisposition
    applied_waiver_id: str | None = None
    first_divergence: FirstDivergence | None = None
    evidence_observation_ids: list[str]
    explanation: str
    repair_run_ids: list[str] = Field(default_factory=list)


class VerificationLink(FrozenModel):
    parent_run_id: str = Field(min_length=1)
    parent_finding_ids: list[str] = Field(min_length=1)
    fix_digest: str = Field(min_length=1)
    consumer_revisions_before: dict[str, str]
    consumer_revisions_after: dict[str, str]
    changed_consumers: list[str]
    verified_all_mandatory: bool | None = None


class ArtifactRef(FrozenModel):
    key: str = Field(min_length=1)
    media_type: str = Field(min_length=1)
    sha256: DigestStr
    size_bytes: int = Field(ge=0, strict=True)
    redacted: bool = True


class EvidenceBundle(FrozenModel):
    schema_version: str = SCHEMA_VERSION
    run_id: str = Field(min_length=1)
    policy: Policy
    fixture: FixtureSnapshot
    scenarios: list[Scenario]
    attempts: list[ExecutionAttemptRecord]
    observations: list[Observation]
    steps_by_execution: dict[str, list[TraceStep]] = Field(default_factory=dict)
    waivers: list[Waiver] = Field(default_factory=list)
    artifacts: list[ArtifactRef] = Field(default_factory=list)


class CoverageSummary(FrozenModel):
    mandatory_scenarios_total: int = Field(ge=0)
    mandatory_scenarios_completed: int = Field(ge=0)
    mandatory_rules_evaluated: int = Field(ge=0)
    mandatory_rules_missing: int = Field(ge=0)
    consumers_covered: list[str]
    rules_covered: list[str]
    infra_errors: int = Field(ge=0)
    untested_rules: list[str]


class RepairCheckResult(FrozenModel):
    parent_run_id: str = Field(min_length=1)
    parent_finding_ids: list[str]
    original_case_passed: bool
    control_case_passed: bool
    alternate_selection_passed: bool
    mandatory_suite_passed: bool
    r3_counts_verified: bool
    missing_checks: list[str]
    cleared: bool


class RunReport(FrozenModel):
    schema_version: str = SCHEMA_VERSION
    run_id: str = Field(min_length=1)
    workspace: Workspace
    project: Project
    provenance: ProvenanceKind
    phase: RunPhase
    decision: ReleaseDecision
    decision_label: str
    summary: str
    base_revision: RevisionRef
    candidate_revision: RevisionRef
    consumers: list[Consumer]
    workflows: list[Workflow]
    policy_id: str = Field(min_length=1)
    policy_version: str = Field(min_length=1)
    policy_digest: DigestStr
    fixture_id: str = Field(min_length=1)
    fixture_digest: DigestStr
    required_repeats: int = Field(ge=1, strict=True)
    started_at: UtcDatetime
    finished_at: UtcDatetime
    elapsed_ms: int = Field(ge=0, strict=True)
    evaluations: list[RuleEvaluationDetail]
    findings: list[Finding]
    coverage: CoverageSummary
    applied_waivers: list[Waiver] = Field(default_factory=list)
    artifacts: list[ArtifactRef] = Field(default_factory=list)
    verification_link: VerificationLink | None = None
    repair_check: RepairCheckResult | None = None
    evidence_bundle_digest: DigestStr
    report_digest: DigestStr
    simulated_dependencies: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)

    @field_validator("started_at", "finished_at")
    @classmethod
    def _check_utc(cls, v: datetime) -> datetime:
        return _ensure_utc(v)

    @staticmethod
    def compute_report_digest(payload: dict[str, Any]) -> str:
        body = {k: v for k, v in payload.items() if k != "report_digest"}
        return sha256_digest(body)

    @model_validator(mode="after")
    def _verify_report_digest(self) -> RunReport:
        expected = self.compute_report_digest(self.model_dump(mode="json"))
        if self.report_digest != expected:
            raise ValueError(
                f"RunReport report_digest mismatch: got {self.report_digest}, expected {expected}"
            )
        return self
