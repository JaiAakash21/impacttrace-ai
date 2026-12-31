"""Request/response Pydantic schemas for the /v1 REST API."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ErrorResponse(_Strict):
    code: str
    message: str
    request_id: str
    retryable: bool = False
    field_details: dict[str, Any] = Field(default_factory=dict)


class CreateRunRequest(_Strict):
    project_id: str = Field(min_length=1)
    base_revision: str = Field(min_length=1)
    candidate_revision: str = Field(min_length=1)
    consumer_revisions: dict[str, str] = Field(default_factory=dict)
    fixture_revision: str = Field(default="1.0.0", min_length=1)
    policy_revision: str = Field(default="1.0.0", min_length=1)
    pull_request_number: int | None = None
    required_repeats: int = Field(default=2, ge=1, le=5)
    checkout_a_variant: Literal["checkout_a", "checkout_b", "checkout_a_fixed", "buggy", "fixed"] = "checkout_a"
    consumer_fault_mode: Literal["", "duplicate_order_on_retry", "skip_charge"] = ""


class CreateRunResponse(_Strict):
    run_id: str
    state: str
    status_url: str


class VerifyRunRequest(_Strict):
    finding_id: str | None = None
    fix_digest: str = Field(min_length=1)
    fix_target: Literal["consumer", "provider"] = "consumer"
    checkout_a_variant: Literal["checkout_a_fixed", "checkout_b", "checkout_a", "fixed"] = "checkout_a_fixed"


class CancelRunRequest(_Strict):
    reason: str = Field(min_length=1, max_length=1000)


class CreateWaiverRequest(_Strict):
    owner: str = Field(min_length=1, max_length=255)
    reason: str = Field(min_length=1, max_length=2000)
    expires_at: datetime
    candidate_digest: str | None = None


class CreateProjectRequest(_Strict):
    slug: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=255)
    repository_name: str = Field(min_length=1, max_length=255)
    domain: str = Field(default="generic", max_length=64)
    adapter_kind: str = Field(default="commerce_controlled", max_length=64)


class CreatePolicyDraftRequest(_Strict):
    project_id: str = Field(min_length=1)
    slug: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=255)
    version: str = Field(min_length=1, max_length=64)
    description: str = ""
    rules: list[dict[str, Any]] = Field(min_length=1)


class UpdatePolicyDraftRequest(_Strict):
    description: str | None = None
    rules: list[dict[str, Any]] = Field(min_length=1)


class ApprovePolicyRequest(_Strict):
    approved_by: str | None = None


class RegisterFixtureRequest(_Strict):
    project_id: str = Field(min_length=1)
    slug: str = Field(min_length=1, max_length=128)
    version: str = Field(min_length=1, max_length=64)
    frozen_clock: datetime
    random_seed: int = Field(strict=True)
    currency: str = Field(min_length=3, max_length=3)
    data: dict[str, Any]
    expected_digest: str | None = None


class DevLoginRequest(_Strict):
    email: str = Field(min_length=3, max_length=255)
    name: str = Field(default="Local Engineer", min_length=1, max_length=255)
    workspace_slug: str = Field(default="demo-controlled", min_length=1, max_length=128)
    role: Literal["owner", "maintainer", "operator", "reviewer", "viewer"] = "owner"


class LinkInstallationRequest(_Strict):
    installation_id: int = Field(gt=0)
    account_login: str = Field(min_length=1, max_length=255)
    account_type: Literal["Organization", "User"] = "Organization"
    permissions: dict[str, Any] = Field(default_factory=dict)


class RegisterRepositoryRequest(_Strict):
    installation_id: int = Field(gt=0)
    full_name: str = Field(min_length=3, max_length=255)
    project_slug: str | None = None
    project_name: str | None = None
    domain: str = Field(default="connected", max_length=64)
    mode: Literal["reporting", "enforcement"] = "reporting"
    trusted_workflow_path: str = ".github/workflows/impacttrace-verify.yml"
    trusted_workflow_sha: str | None = Field(default=None, pattern=r"^[0-9a-f]{40}$")


class RepoPreflightRequest(_Strict):
    repository_full_name: str = Field(min_length=1)
    config_yaml: str | None = None
    has_oidc_workflow_pin: bool = False
    ref: str | None = None


class DemoStartRequest(_Strict):
    variant: Literal["checkout_a", "checkout_a_fixed"] = "checkout_a"
    execute_synchronously: bool = False
    domain: Literal["commerce", "inventory"] = "commerce"
