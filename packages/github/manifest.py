"""Versioned .impacttrace/config.yaml schema validation and preflight checks."""

from __future__ import annotations

from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from packages.contracts.digest import sha256_digest


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ServiceActionConfig(_Strict):
    build: str | None = None
    start: str = Field(min_length=1)
    health_url: str = Field(min_length=1)
    reset_url: str | None = None
    observe_url: str | None = None
    timeout_seconds: int = Field(default=30, ge=5, le=300)


class ProviderConfig(_Strict):
    id: str = Field(min_length=1)
    owner: str = Field(min_length=1)
    actions: ServiceActionConfig


class ConsumerConfig(_Strict):
    id: str = Field(min_length=1)
    owner: str = Field(min_length=1)
    repository: str = Field(min_length=1)
    workflow_id: str = Field(min_length=1)
    is_control: bool = False
    pinned_revision: str | None = Field(default=None, pattern=r"^[0-9a-f]{40}$")
    actions: ServiceActionConfig


class ScenarioRefConfig(_Strict):
    id: str = Field(min_length=1)
    consumer_id: str = Field(min_length=1)
    action_id: str = Field(min_length=1)
    inputs: dict[str, Any] = Field(default_factory=dict)
    mandatory: bool = True


class LimitsConfig(_Strict):
    max_model_calls: int = Field(default=8, ge=0, le=50)
    max_probe_rounds: int = Field(default=3, ge=0, le=10)
    max_input_tokens: int = Field(default=30000, ge=0, le=200000)
    max_output_tokens: int = Field(default=4000, ge=0, le=32000)
    max_extra_scenario_pairs: int = Field(default=6, ge=0, le=30)
    replay_attempt_timeout_seconds: int = Field(default=30, ge=5, le=300)
    run_timeout_seconds: int = Field(default=600, ge=30, le=3600)


class TrustedWorkflowConfig(_Strict):
    path: str = Field(min_length=1)
    ref: str = Field(min_length=1)
    sha: str | None = None


class ImpactTraceRepoConfig(_Strict):
    version: Literal["1.0.0"]
    project_id: str = Field(min_length=1)
    providers: list[ProviderConfig] = Field(min_length=1)
    consumers: list[ConsumerConfig] = Field(min_length=1)
    business_rules: list[str] = Field(min_length=1)
    required_scenarios: list[ScenarioRefConfig] = Field(min_length=1)
    authorized_owners: list[str] = Field(min_length=1)
    trusted_workflow: TrustedWorkflowConfig
    mode: Literal["reporting", "enforcement"] = "reporting"
    limits: LimitsConfig = Field(default_factory=LimitsConfig)

    def content_digest(self) -> str:
        return sha256_digest(self.model_dump(mode="json"))


class PreflightReport(_Strict):
    ready: bool
    mode: Literal["reporting", "enforcement"]
    missing_prerequisites: list[str]
    warnings: list[str]
    config_digest: str | None = None


def parse_repo_config_yaml(raw_yaml: str) -> ImpactTraceRepoConfig:
    parsed = yaml.safe_load(raw_yaml)
    if not isinstance(parsed, dict):
        raise ValueError(".impacttrace/config.yaml must contain a YAML mapping object.")
    try:
        return ImpactTraceRepoConfig.model_validate(parsed)
    except ValidationError as exc:
        raise ValueError(f"Invalid .impacttrace/config.yaml: {exc}") from exc


def run_preflight_checks(
    config: ImpactTraceRepoConfig | None,
    *,
    has_installation: bool,
    has_oidc_workflow_pin: bool,
    has_approved_policy: bool,
) -> PreflightReport:
    missing: list[str] = []
    warnings: list[str] = []
    if not has_installation:
        missing.append("GitHub App installation is not connected to this workspace.")
    if config is None:
        missing.append("Missing .impacttrace/config.yaml in the target repository.")
        return PreflightReport(
            ready=False,
            mode="reporting",
            missing_prerequisites=missing,
            warnings=warnings,
        )

    consumer_ids = {c.id for c in config.consumers}
    for sc in config.required_scenarios:
        if sc.consumer_id not in consumer_ids:
            missing.append(f"Required scenario '{sc.id}' references unknown consumer '{sc.consumer_id}'.")

    for provider in config.providers:
        if not provider.actions.reset_url:
            warnings.append(f"Provider '{provider.id}' has no reset_url; ensure runner creates fresh state per attempt.")
    for consumer in config.consumers:
        if not consumer.actions.observe_url:
            warnings.append(f"Consumer '{consumer.id}' lacks observe_url; ledger-level rules (R3/R8) may report inconclusive.")

    if not any(c.is_control for c in config.consumers):
        warnings.append("No control consumer marked (is_control: true); false-positive isolation will be weaker.")
    if not has_approved_policy:
        missing.append("At least one maintainer-approved business rule policy revision is required.")
    if not has_oidc_workflow_pin:
        missing.append("Trusted workflow revision (path + pinned SHA) has not been approved by a maintainer.")
    if config.mode == "enforcement" and not has_oidc_workflow_pin:
        missing.append("Enforcement mode requires a pinned trusted workflow SHA.")

    return PreflightReport(
        ready=len(missing) == 0,
        mode=config.mode,
        missing_prerequisites=missing,
        warnings=warnings,
        config_digest=config.content_digest(),
    )
