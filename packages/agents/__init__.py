"""Provider-independent 5-agent hybrid AI system with strict typed handoffs and budgets."""

from packages.agents.adapters import (
    DisabledModelAdapter,
    GeminiModelAdapter,
    ModelAdapter,
    ModelCallResult,
    ModelUnavailableError,
    ModelUsage,
    OpenAICompatibleModelAdapter,
    build_model_adapter,
)
from packages.agents.contracts import (
    AgentBudget,
    AgentHandoffEnvelope,
    AgentRole,
    ChangeAnalystPayload,
    ImpactMapperPayload,
    ProbeDesignerPayload,
    RepairAgentPayload,
    SkepticPayload,
)
from packages.agents.orchestrator import AgentOrchestrator, BudgetTracker, PolicyViolationError

__all__ = [
    "AgentBudget",
    "AgentHandoffEnvelope",
    "AgentOrchestrator",
    "AgentRole",
    "BudgetTracker",
    "ChangeAnalystPayload",
    "DisabledModelAdapter",
    "GeminiModelAdapter",
    "ImpactMapperPayload",
    "ModelAdapter",
    "ModelCallResult",
    "ModelUnavailableError",
    "ModelUsage",
    "OpenAICompatibleModelAdapter",
    "PolicyViolationError",
    "ProbeDesignerPayload",
    "RepairAgentPayload",
    "SkepticPayload",
    "build_model_adapter",
]
