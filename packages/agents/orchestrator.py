"""Budget-controlled, schema-validated 5-agent orchestrator with strict tool boundaries."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ValidationError

from packages.agents.adapters import ModelAdapter, ModelUnavailableError
from packages.agents.contracts import (
    AgentBudget,
    AgentHandoffEnvelope,
    AgentRole,
    ChangeAnalystPayload,
    ImpactMapperPayload,
    MeasuredUsage,
    ProbeDesignerPayload,
    RepairAgentPayload,
    SkepticPayload,
)
from packages.agents.prompts import PROMPT_REVISION, ROLE_INSTRUCTIONS
from packages.evidence.redaction import redact_payload

_PROTECTED_PATH_PREFIXES = (
    ".github/workflows/",
    "packages/policy/",
    "policies/",
    "tests/",
    ".impacttrace/",
)

_ROLE_SCHEMAS: dict[AgentRole, type[BaseModel]] = {
    AgentRole.CHANGE_ANALYST: ChangeAnalystPayload,
    AgentRole.IMPACT_MAPPER: ImpactMapperPayload,
    AgentRole.PROBE_DESIGNER: ProbeDesignerPayload,
    AgentRole.SKEPTIC: SkepticPayload,
    AgentRole.REPAIR_AGENT: RepairAgentPayload,
}


class PolicyViolationError(ValueError):
    """Raised when an agent proposal violates tool, path, action, or evidence boundaries."""


class BudgetTracker:
    def __init__(self, budget: AgentBudget) -> None:
        self.budget = budget
        self.calls_used = 0
        self.probe_rounds_used = 0
        self.input_tokens_used = 0
        self.output_tokens_used = 0
        self.extra_pairs_used = 0

    def can_call(self, *, is_probe_round: bool = False) -> tuple[bool, str | None]:
        if self.calls_used >= self.budget.max_model_calls:
            return False, f"Model call budget exhausted ({self.calls_used}/{self.budget.max_model_calls})."
        if is_probe_round and self.probe_rounds_used >= self.budget.max_probe_rounds:
            return False, f"Probe round budget exhausted ({self.probe_rounds_used}/{self.budget.max_probe_rounds})."
        if self.input_tokens_used >= self.budget.max_input_tokens:
            return False, f"Input token budget exhausted ({self.input_tokens_used}/{self.budget.max_input_tokens})."
        if self.output_tokens_used >= self.budget.max_output_tokens:
            return False, f"Output token budget exhausted ({self.output_tokens_used}/{self.budget.max_output_tokens})."
        return True, None

    def record(self, *, input_tokens: int, output_tokens: int, is_probe_round: bool = False) -> None:
        self.calls_used += 1
        if is_probe_round:
            self.probe_rounds_used += 1
        self.input_tokens_used += input_tokens
        self.output_tokens_used += output_tokens


def _validate_role_boundaries(
    role: AgentRole,
    parsed: BaseModel,
    *,
    allowed_evidence_ids: set[str],
    registered_action_ids: set[str],
) -> None:
    if isinstance(parsed, ImpactMapperPayload):
        for imp in parsed.impacts:
            unknown = [eid for eid in imp.evidence_ids if eid not in allowed_evidence_ids]
            if unknown:
                raise PolicyViolationError(f"Impact mapper cited unknown evidence IDs: {unknown}")
    elif isinstance(parsed, ProbeDesignerPayload):
        for sc in parsed.scenarios:
            invalid_actions = [a for a in sc.action_sequence if a not in registered_action_ids]
            if invalid_actions:
                raise PolicyViolationError(f"Probe designer proposed unregistered actions: {invalid_actions}")
    elif isinstance(parsed, SkepticPayload):
        unknown = [eid for eid in parsed.evidence_refs if eid not in allowed_evidence_ids]
        if unknown:
            raise PolicyViolationError(f"Skeptic cited unknown evidence IDs: {unknown}")
    elif isinstance(parsed, RepairAgentPayload):
        norm = parsed.target_path.replace("\\", "/")
        while norm.startswith("./"):
            norm = norm.removeprefix("./")
        norm = norm.lstrip("/")
        if ".." in norm.split("/"):
            raise PolicyViolationError(f"Repair target path escapes repository root: {parsed.target_path}")
        for prefix in _PROTECTED_PATH_PREFIXES:
            if norm.startswith(prefix):
                raise PolicyViolationError(
                    f"Repair agent cannot modify protected path '{parsed.target_path}'."
                )


class AgentOrchestrator:
    """Runs bounded, schema-validated agent steps with deterministic fallback on outage."""

    def __init__(self, adapter: ModelAdapter, budget: AgentBudget | None = None) -> None:
        self._adapter = adapter
        self._budget = budget or AgentBudget()

    def run_role(
        self,
        *,
        run_id: str,
        step_id: str,
        role: AgentRole,
        context: dict[str, Any],
        parent_evidence_ids: list[str],
        allowed_evidence_ids: set[str] | None = None,
        registered_action_ids: set[str] | None = None,
        tracker: BudgetTracker | None = None,
    ) -> AgentHandoffEnvelope:
        bt = tracker or BudgetTracker(self._budget)
        is_probe = role == AgentRole.PROBE_DESIGNER
        now = datetime.now(UTC)
        known_ev = allowed_evidence_ids if allowed_evidence_ids is not None else set(parent_evidence_ids)
        reg_actions = registered_action_ids or set()

        can_go, reason = bt.can_call(is_probe_round=is_probe)
        if not can_go:
            return AgentHandoffEnvelope(
                run_id=run_id,
                role=role,
                step_id=step_id,
                parent_evidence_ids=parent_evidence_ids,
                validated_payload={"reason": reason},
                model_identifier=self._adapter.model_identifier,
                prompt_revision=PROMPT_REVISION,
                timestamp=now,
                execution_status="budget_exhausted",
            )

        if not self._adapter.available:
            return AgentHandoffEnvelope(
                run_id=run_id,
                role=role,
                step_id=step_id,
                parent_evidence_ids=parent_evidence_ids,
                validated_payload={
                    "reason": "AI model adapter is not configured; deterministic mandatory checks run independently."
                },
                model_identifier=self._adapter.model_identifier,
                prompt_revision=PROMPT_REVISION,
                timestamp=now,
                execution_status="unavailable",
            )

        schema_cls = _ROLE_SCHEMAS[role]
        sanitized_context = redact_payload(context)
        try:
            call_res = self._adapter.generate_structured(
                role=role,
                system_prompt=ROLE_INSTRUCTIONS[role],
                user_context=sanitized_context,
                response_model=schema_cls,
                timeout_seconds=bt.budget.model_call_timeout_seconds,
            )
            bt.record(
                input_tokens=call_res.usage.input_tokens,
                output_tokens=call_res.usage.output_tokens,
                is_probe_round=is_probe,
            )
            # Post-check token budget ceiling honestly while preserving actual usage.
            if (
                bt.input_tokens_used > bt.budget.max_input_tokens
                or bt.output_tokens_used > bt.budget.max_output_tokens
            ):
                return AgentHandoffEnvelope(
                    run_id=run_id,
                    role=role,
                    step_id=step_id,
                    parent_evidence_ids=parent_evidence_ids,
                    validated_payload={"reason": "Token ceiling exceeded by provider usage."},
                    model_identifier=call_res.model_identifier,
                    prompt_revision=PROMPT_REVISION,
                    timestamp=datetime.now(UTC),
                    measured_usage=MeasuredUsage(
                        input_tokens=call_res.usage.input_tokens,
                        output_tokens=call_res.usage.output_tokens,
                        elapsed_ms=call_res.usage.elapsed_ms,
                        cost_usd=call_res.usage.cost_usd,
                        cost_estimated=call_res.usage.cost_estimated,
                    ),
                    execution_status="budget_exhausted",
                )

            parsed = schema_cls.model_validate(call_res.raw_json)
            _validate_role_boundaries(
                role,
                parsed,
                allowed_evidence_ids=known_ev,
                registered_action_ids=reg_actions,
            )
            return AgentHandoffEnvelope(
                run_id=run_id,
                role=role,
                step_id=step_id,
                parent_evidence_ids=parent_evidence_ids,
                validated_payload=parsed.model_dump(mode="json"),
                model_identifier=call_res.model_identifier,
                prompt_revision=PROMPT_REVISION,
                timestamp=datetime.now(UTC),
                measured_usage=MeasuredUsage(
                    input_tokens=call_res.usage.input_tokens,
                    output_tokens=call_res.usage.output_tokens,
                    elapsed_ms=call_res.usage.elapsed_ms,
                    cost_usd=call_res.usage.cost_usd,
                    cost_estimated=call_res.usage.cost_estimated,
                ),
                execution_status="completed",
            )
        except ModelUnavailableError as exc:
            return AgentHandoffEnvelope(
                run_id=run_id,
                role=role,
                step_id=step_id,
                parent_evidence_ids=parent_evidence_ids,
                validated_payload={"reason": str(exc)},
                model_identifier=self._adapter.model_identifier,
                prompt_revision=PROMPT_REVISION,
                timestamp=datetime.now(UTC),
                execution_status="unavailable",
            )
        except (ValidationError, PolicyViolationError) as exc:
            return AgentHandoffEnvelope(
                run_id=run_id,
                role=role,
                step_id=step_id,
                parent_evidence_ids=parent_evidence_ids,
                validated_payload={"reason": f"Agent proposal rejected: {exc}"},
                model_identifier=self._adapter.model_identifier,
                prompt_revision=PROMPT_REVISION,
                timestamp=datetime.now(UTC),
                execution_status="rejected",
            )
