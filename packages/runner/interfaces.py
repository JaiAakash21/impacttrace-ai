"""Domain-agnostic replay adapter and registered action interfaces."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from packages.contracts.models import (
    FixtureSnapshot,
    Observation,
    RevisionRef,
    Scenario,
    Side,
    TraceStep,
)


@dataclass(frozen=True)
class RegisteredAction:
    id: str
    description: str
    input_schema: dict[str, Any]


@dataclass(frozen=True)
class ScenarioRunRequest:
    run_id: str
    execution_id: str
    scenario: Scenario
    side: Side
    repeat: int
    infra_retry_index: int
    provider_revision: RevisionRef
    consumer_revision: RevisionRef
    fixture: FixtureSnapshot
    isolation_dir: Path
    artifact_dir: Path
    frozen_clock: datetime
    seed: int


@dataclass(frozen=True)
class AdapterExecutionResult:
    steps: list[TraceStep]
    observations: list[Observation]
    raw_trace: dict[str, Any]
    isolation_id: str
    artifact_digest: str
    artifact_path: Path


class ReplayAdapter(ABC):
    """Protocol implemented by domain adapters (commerce fixture, connected repos, etc.)."""

    @abstractmethod
    def registered_actions(self) -> list[RegisteredAction]:
        """Return all actions this adapter allows scenarios to invoke."""

    @abstractmethod
    def execute_attempt(self, request: ScenarioRunRequest) -> AdapterExecutionResult:
        """Execute one isolated attempt and collect trace + independent observations."""
