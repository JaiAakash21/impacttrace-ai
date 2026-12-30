"""Unit & integration tests for GitHub webhooks, OIDC, manifest preflight, and 5-agent orchestrator."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from pydantic import BaseModel

from apps.api.config import ApiSettings
from apps.api.main import create_app
from db.models import InvestigationRun, Project, Repository
from packages.agents import (
    AgentBudget,
    AgentOrchestrator,
    AgentRole,
    BudgetTracker,
    DisabledModelAdapter,
    ModelAdapter,
    ModelCallResult,
    ModelUsage,
)
from packages.contracts.models import ReleaseDecision, RunReport
from packages.evidence import LocalArtifactStore
from packages.github import (
    OidcVerificationError,
    build_check_run_payload,
    parse_repo_config_yaml,
    run_preflight_checks,
    verify_github_oidc_token,
)


def _sign(body: bytes, secret: str) -> str:
    return "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


def test_webhook_hmac_dedup_and_stale_pr_head_superseding(tmp_path: Path) -> None:
    secret = "whsec-unit-test"
    settings = ApiSettings(
        database_url=f"sqlite:///{(tmp_path / 'gh.sqlite').as_posix()}",
        github_webhook_secret=secret,
        enable_demo_mode=True,
    )
    app = create_app(settings=settings, artifact_store=LocalArtifactStore(tmp_path / "store"))
    with TestClient(app) as client:
        # Register repo + project mapping
        with app.state.session_factory() as s:
            repo = Repository(workspace_id="ws_demo_controlled", full_name="acme/shipping", mode="reporting")
            s.add(repo)
            s.flush()
            proj = Project(
                workspace_id="ws_demo_controlled",
                repository_id=repo.id,
                slug="acme-shipping",
                name="Acme Shipping",
                repository_name="acme/shipping",
                adapter_kind="connected",
            )
            s.add(proj)
            s.commit()

        pr_body_1 = json.dumps({
            "action": "opened",
            "installation": {"id": 999},
            "repository": {"id": 123, "full_name": "acme/shipping"},
            "pull_request": {
                "number": 7,
                "base": {"sha": "base111", "repo": {"id": 123, "fork": False}},
                "head": {"sha": "head111", "repo": {"id": 123, "fork": False}},
            },
        }).encode("utf-8")

        # Invalid signature -> 401
        bad = client.post(
            "/v1/webhooks/github",
            content=pr_body_1,
            headers={"X-GitHub-Event": "pull_request", "X-GitHub-Delivery": "d-1", "X-Hub-Signature-256": "sha256=bad"},
        )
        assert bad.status_code == 401

        # Valid delivery -> queues run
        ok1 = client.post(
            "/v1/webhooks/github",
            content=pr_body_1,
            headers={"X-GitHub-Event": "pull_request", "X-GitHub-Delivery": "d-1", "X-Hub-Signature-256": _sign(pr_body_1, secret)},
        )
        assert ok1.status_code == 202
        run1 = ok1.json()["run_id"]

        # Duplicate delivery -> returns SAME run_id
        dup = client.post(
            "/v1/webhooks/github",
            content=pr_body_1,
            headers={"X-GitHub-Event": "pull_request", "X-GitHub-Delivery": "d-1", "X-Hub-Signature-256": _sign(pr_body_1, secret)},
        )
        assert dup.status_code == 202
        assert dup.json()["status"] == "duplicate"
        assert dup.json()["run_id"] == run1

        # New synchronize push supersedes older run!
        pr_body_2 = json.dumps({
            "action": "synchronize",
            "installation": {"id": 999},
            "repository": {"id": 123, "full_name": "acme/shipping"},
            "pull_request": {
                "number": 7,
                "base": {"sha": "base111", "repo": {"id": 123, "fork": False}},
                "head": {"sha": "head222", "repo": {"id": 123, "fork": False}},
            },
        }).encode("utf-8")
        ok2 = client.post(
            "/v1/webhooks/github",
            content=pr_body_2,
            headers={"X-GitHub-Event": "pull_request", "X-GitHub-Delivery": "d-2", "X-Hub-Signature-256": _sign(pr_body_2, secret)},
        )
        assert ok2.status_code == 202
        run2 = ok2.json()["run_id"]
        with app.state.session_factory() as s:
            old_run = s.get(InvestigationRun, run1)
            assert old_run is not None
            assert old_run.phase == "superseded"
            assert old_run.superseded_by_run_id == run2


def test_oidc_verification_and_manifest_preflight() -> None:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    priv_pem = private_key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    pub_pem = private_key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    now = int(time.time())
    valid_token = jwt.encode(
        {
            "iss": "https://token.actions.githubusercontent.com",
            "aud": "impacttrace-ai",
            "repository": "acme/shipping",
            "sha": "abc123",
            "run_id": "444",
            "run_attempt": "1",
            "job_workflow_ref": "acme/shipping/.github/workflows/impacttrace-verify.yml@refs/heads/main",
            "iat": now,
            "exp": now + 300,
        },
        priv_pem,
        algorithm="RS256",
    )
    claims = verify_github_oidc_token(
        valid_token,
        expected_issuer="https://token.actions.githubusercontent.com",
        expected_audience="impacttrace-ai",
        expected_repository="acme/shipping",
        expected_workflow_ref_prefix="acme/shipping/.github/workflows/impacttrace-verify.yml",
        expected_sha="abc123",
        public_key_pem=pub_pem,
    )
    assert claims.sha == "abc123"

    # Wrong repository rejected
    try:
        verify_github_oidc_token(
            valid_token,
            expected_issuer="https://token.actions.githubusercontent.com",
            expected_audience="impacttrace-ai",
            expected_repository="evil/other",
            public_key_pem=pub_pem,
        )
        raise AssertionError("Should fail repo mismatch")
    except OidcVerificationError:
        pass

    # Manifest parsing & preflight diagnostics
    cfg = parse_repo_config_yaml("""
version: "1.0.0"
project_id: acme-shipping
providers:
  - id: shipping
    owner: platform
    actions:
      start: "python server.py"
      health_url: "http://127.0.0.1:8080/health"
consumers:
  - id: checkout-a
    owner: checkout
    repository: acme/checkout
    workflow_id: wf-a
    is_control: false
    actions:
      start: "npm start"
      health_url: "http://127.0.0.1:3000/health"
business_rules: ["R1", "R2"]
required_scenarios:
  - id: s1
    consumer_id: checkout-a
    action_id: checkout.submit
authorized_owners: ["platform"]
trusted_workflow:
  path: .github/workflows/impacttrace-verify.yml
  ref: refs/heads/main
""")
    pf_missing = run_preflight_checks(cfg, has_installation=False, has_oidc_workflow_pin=False, has_approved_policy=False)
    assert pf_missing.ready is False
    assert len(pf_missing.missing_prerequisites) == 3

    pf_ok = run_preflight_checks(cfg, has_installation=True, has_oidc_workflow_pin=True, has_approved_policy=True)
    assert pf_ok.ready is True


def test_check_run_never_emits_neutral_or_skipped_for_holds() -> None:
    sample = json.loads(Path("packages/contracts/examples/checkout_regression_report.v1.json").read_text(encoding="utf-8"))
    report = RunReport.model_validate(sample)
    block_payload = build_check_run_payload(report, head_sha="head123", enforcement_mode=True)
    assert block_payload["conclusion"] == "failure"

    hold_dict = {**sample, "decision": ReleaseDecision.HOLD.value, "decision_label": "Inconclusive"}
    hold_dict["report_digest"] = RunReport.compute_report_digest(hold_dict)
    hold_rep = RunReport.model_validate(hold_dict)
    hold_enforce = build_check_run_payload(hold_rep, head_sha="head123", enforcement_mode=True)
    assert hold_enforce["conclusion"] == "failure"
    hold_report = build_check_run_payload(hold_rep, head_sha="head123", enforcement_mode=False)
    assert hold_report["conclusion"] == "action_required"


class _FakeAdapter(ModelAdapter):
    def __init__(self, response: dict[str, Any], in_tok: int = 100, out_tok: int = 50) -> None:
        self._response = response
        self._in = in_tok
        self._out = out_tok

    @property
    def model_identifier(self) -> str:
        return "test-fake-adapter"

    @property
    def available(self) -> bool:
        return True

    def generate_structured(
        self,
        *,
        role: AgentRole,
        system_prompt: str,
        user_context: dict[str, Any],
        response_model: type[BaseModel],
        timeout_seconds: float,
    ) -> ModelCallResult:
        return ModelCallResult(
            raw_json=self._response,
            model_identifier=self.model_identifier,
            usage=ModelUsage(input_tokens=self._in, output_tokens=self._out, elapsed_ms=10, cost_usd=0.0),
        )


def test_agent_orchestrator_enforces_unavailable_boundaries_and_budgets() -> None:
    # 1. Unavailable adapter honestly reports unavailable without fabricating output
    disabled_orch = AgentOrchestrator(DisabledModelAdapter())
    env_off = disabled_orch.run_role(
        run_id="r1", step_id="discovery", role=AgentRole.CHANGE_ANALYST, context={}, parent_evidence_ids=["e1"]
    )
    assert env_off.execution_status == "unavailable"
    assert env_off.measured_usage.input_tokens == 0

    # 2. Rejects unregistered action in Probe Designer
    bad_probe = AgentOrchestrator(_FakeAdapter({
        "scenarios": [{
            "scenario_id": "s-evil",
            "hypothesis_id": "h1",
            "workflow_id": "wf1",
            "consumer_id": "c1",
            "action_sequence": ["shell.rm_rf"],
            "inputs": {},
            "rule_ids": ["R1"],
            "expected_observation_fields": [],
        }],
        "summary": "bad",
    }))
    env_probe = bad_probe.run_role(
        run_id="r1", step_id="probe", role=AgentRole.PROBE_DESIGNER,
        context={}, parent_evidence_ids=[], registered_action_ids={"checkout.submit"},
    )
    assert env_probe.execution_status == "rejected"

    # 3. Rejects invented evidence ID in Skeptic
    bad_skep = AgentOrchestrator(_FakeAdapter({
        "confirmation": "confirmed",
        "evidence_refs": ["invented-id-999"],
        "summary": "hallucinated",
    }))
    env_skep = bad_skep.run_role(
        run_id="r1", step_id="confirm", role=AgentRole.SKEPTIC,
        context={}, parent_evidence_ids=["real-1"], allowed_evidence_ids={"real-1"},
    )
    assert env_skep.execution_status == "rejected"

    # 4. Rejects Repair Agent touching protected workflow / policy / tests
    bad_repair = AgentOrchestrator(_FakeAdapter({
        "target_path": ".github/workflows/impacttrace-verify.yml",
        "before_snippet": "a",
        "after_snippet": "b",
        "unified_diff": "-a\n+b",
        "explanation": "weaken ci",
        "verification_cases": ["s1"],
        "preserves_rules_and_tests": True,
    }))
    env_rep = bad_repair.run_role(
        run_id="r1", step_id="repair", role=AgentRole.REPAIR_AGENT, context={}, parent_evidence_ids=[],
    )
    assert env_rep.execution_status == "rejected"

    # 5. Enforces call budget ceiling
    tracker = BudgetTracker(AgentBudget(max_model_calls=1))
    ok_orch = AgentOrchestrator(_FakeAdapter({"hypotheses": [], "missing_context": [], "summary": "ok"}))
    first = ok_orch.run_role(
        run_id="r1", step_id="s1", role=AgentRole.CHANGE_ANALYST, context={}, parent_evidence_ids=[], tracker=tracker
    )
    second = ok_orch.run_role(
        run_id="r1", step_id="s2", role=AgentRole.CHANGE_ANALYST, context={}, parent_evidence_ids=[], tracker=tracker
    )
    assert first.execution_status == "completed"
    assert second.execution_status == "budget_exhausted"
    assert datetime.now(UTC) >= first.timestamp
