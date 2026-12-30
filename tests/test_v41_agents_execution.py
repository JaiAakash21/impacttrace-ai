"""V4.1 §3 tests: chained 5-agent proposals altering replay, rejection, repair, outage, and benchmark."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from apps.worker.orchestrator import drain_all_jobs
from apps.worker.queue import enqueue_stage_job
from benchmarks.evaluator.runner import run_benchmark
from db import create_db_engine, create_session_factory
from db.models import (
    AgentExecution,
    AgentHandoff,
    ExecutionAttempt,
    InvestigationRun,
    Project,
    RepairProposal,
)
from db.repositories.seed import DEMO_WORKSPACE_ID, seed_demo_workspace
from db.session import Base
from packages.agents import (
    AgentBudget,
    AgentRole,
    DisabledModelAdapter,
    ModelAdapter,
    ModelCallResult,
    ModelUsage,
)
from packages.evidence import LocalArtifactStore


class _ScriptedAgentAdapter(ModelAdapter):
    """Deterministic test adapter that records received contexts to verify chaining."""

    def __init__(self, *, reject_probe: bool = False) -> None:
        self.reject_probe = reject_probe
        self.received_contexts: dict[str, dict[str, Any]] = {}

    @property
    def model_identifier(self) -> str:
        return "scripted-test-llm:v1"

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
        self.received_contexts[role.value] = dict(user_context)
        usage = ModelUsage(input_tokens=120, output_tokens=60, elapsed_ms=15, cost_usd=0.0001)
        if role == AgentRole.CHANGE_ANALYST:
            payload: dict[str, Any] = {
                "hypotheses": [
                    {
                        "hypothesis_id": "hyp-default-delivery",
                        "operation": "POST /quote",
                        "previous_behavior": "Defaults omitted method to standard",
                        "candidate_behavior": "Defaults omitted method to express",
                        "source_refs": ["examples/commerce/provider/server.py:126"],
                        "discriminating_inputs": [{"selected_delivery": "standard", "basket_minor": 200000}],
                    }
                ],
                "missing_context": [],
                "summary": "Detected default shipping method change from standard to express.",
            }
        elif role == AgentRole.IMPACT_MAPPER:
            payload = {
                "impacts": [
                    {
                        "consumer_id": "checkout-a",
                        "call_site": "examples/commerce/consumer/variants/checkout_a.py",
                        "dependency_path": ["checkout-a", "shipping-provider"],
                        "workflow_id": "wf-checkout-a",
                        "evidence_ids": [str(next(iter(user_context.get("analyst_hypotheses", {}) and [user_context.get("run_id") or ""])))] if user_context.get("run_id") else [],
                        "is_control_candidate": False,
                    }
                ],
                "coverage_gaps": [],
                "summary": "Mapped checkout-a as impacted consumer omitting delivery method.",
            }
        elif role == AgentRole.PROBE_DESIGNER:
            if self.reject_probe:
                payload = {
                    "scenarios": [
                        {
                            "scenario_id": "evil-shell-probe",
                            "hypothesis_id": "hyp-default-delivery",
                            "workflow_id": "wf-checkout-a",
                            "consumer_id": "checkout-a",
                            "action_sequence": ["shell.exec"],
                            "inputs": {"cmd": "rm -rf /"},
                            "rule_ids": ["R1"],
                            "expected_observation_fields": [],
                        }
                    ],
                    "summary": "Attempting unregistered shell execution probe.",
                }
            else:
                payload = {
                    "scenarios": [
                        {
                            "scenario_id": "agent-probe-basket-2k",
                            "hypothesis_id": "hyp-default-delivery",
                            "workflow_id": "wf-checkout-a",
                            "consumer_id": "checkout-a",
                            "action_sequence": ["checkout.submit"],
                            "inputs": {
                                "basket_minor": 200000,
                                "selected_delivery": "standard",
                                "simulate_retry_count": 0,
                            },
                            "rule_ids": ["R1", "R2"],
                            "expected_observation_fields": ["shipping.method", "charge.total_minor"],
                        }
                    ],
                    "summary": "Proposed high-value basket probe to verify fee delta independence.",
                }
        elif role == AgentRole.SKEPTIC:
            findings = list(user_context.get("findings") or [])
            refs = [str(f["id"]) for f in findings[:1]]
            payload = {
                "confirmation": "confirmed",
                "alternative_explanations": [],
                "rerun_requested": False,
                "evidence_refs": refs,
                "stop_reason": "Two clean pairs reproduced the same rule violations.",
                "summary": "Confirmed regression from independent baseline/candidate pairs.",
            }
        elif role == AgentRole.REPAIR_AGENT:
            payload = {
                "target_path": "examples/commerce/consumer/variants/checkout_a.py",
                "before_snippet": 'return {"basket_minor": basket_minor, "currency": currency}',
                "after_snippet": 'return {"basket_minor": basket_minor, "currency": currency, "method": selected_delivery}',
                "unified_diff": (
                    "--- a/examples/commerce/consumer/variants/checkout_a.py\n"
                    "+++ b/examples/commerce/consumer/variants/checkout_a.py\n"
                    "@@ -1 +1 @@\n"
                    '-return {"basket_minor": basket_minor, "currency": currency}\n'
                    '+return {"basket_minor": basket_minor, "currency": currency, "method": selected_delivery}\n'
                ),
                "explanation": "Explicitly forward shopper-selected delivery method to the quote endpoint.",
                "verification_cases": ["checkout-a-standard", "agent-probe-basket-2k", "checkout-b-standard"],
                "preserves_rules_and_tests": True,
            }
        else:
            raise AssertionError(f"Unexpected role {role}")
        return ModelCallResult(raw_json=payload, model_identifier=self.model_identifier, usage=usage)


def _create_commerce_run(sf: Any) -> str:
    with sf() as s:
        proj = s.query(Project).filter_by(workspace_id=DEMO_WORKSPACE_ID, slug="commerce").first()
        assert proj is not None
        run = InvestigationRun(
            workspace_id=DEMO_WORKSPACE_ID,
            project_id=proj.id,
            repository_name=proj.repository_name,
            pull_request_number=42,
            adapter_kind="commerce_controlled",
            provenance="controlled_execution",
            phase="queued",
            base_revision="v1",
            candidate_revision="v2",
            consumer_revisions_json={"checkout-a": "checkout_a", "checkout-b": "checkout_b"},
            policy_digest="sha256:" + "0" * 64,
            fixture_digest="sha256:" + "0" * 64,
            required_repeats=2,
            checkout_a_variant="checkout_a",
            diff_context_json={"changed_files": [{"filename": "examples/commerce/provider/server.py"}]},
        )
        s.add(run)
        s.flush()
        enqueue_stage_job(s, run, "discovery")
        s.commit()
        return run.id


def test_agent_proposals_alter_executed_scenarios_chain_and_generate_repair(tmp_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{(tmp_path / 'ag.db').as_posix()}")
    Base.metadata.create_all(bind=engine)
    sf = create_session_factory(engine)
    with sf() as s:
        seed_demo_workspace(s)
    run_id = _create_commerce_run(sf)
    adapter = _ScriptedAgentAdapter(reject_probe=False)
    drain_all_jobs(
        sf,
        worker_id="ag-worker",
        artifact_store=LocalArtifactStore(tmp_path / "store"),
        model_adapter=adapter,
        budget=AgentBudget(max_extra_scenario_pairs=2),
    )

    # Verify stage chaining: Impact Mapper saw analyst output, Probe Designer saw both!
    assert adapter.received_contexts["impact_mapper"]["analyst_hypotheses"]["hypotheses"]
    assert adapter.received_contexts["probe_designer"]["analyst_hypotheses"]["hypotheses"]
    assert adapter.received_contexts["probe_designer"]["consumer_impacts"]["summary"]

    with sf() as s:
        run = s.get(InvestigationRun, run_id)
        assert run is not None
        assert run.phase == "complete"
        assert run.decision == "block"
        assert run.budget_extra_pairs_used == 1
        assert run.model_input_tokens > 0
        assert run.model_output_tokens > 0
        # The proposed probe MUST actually have been executed and evaluated!
        attempts = s.query(ExecutionAttempt).filter_by(run_id=run_id, scenario_key="agent-probe-basket-2k").all()
        assert len(attempts) == 4  # 2 repeats x (baseline + candidate)
        eval_ids = {ev["scenario_id"] for ev in (run.report_json or {}).get("evaluations", [])}
        assert "agent-probe-basket-2k" in eval_ids

        # All 5 roles persisted handoffs and RepairProposal came from the LLM adapter!
        roles = {ag.role for ag in s.query(AgentExecution).filter_by(run_id=run_id).all()}
        assert roles == {"change_analyst", "impact_mapper", "probe_designer", "skeptic", "repair_agent"}
        assert s.query(AgentHandoff).filter_by(run_id=run_id).count() >= 5
        props = s.query(RepairProposal).all()
        assert any(p.model_identifier == "scripted-test-llm:v1" for p in props)


def test_rejected_probe_cannot_execute_and_outage_keeps_mandatory_replay(tmp_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{(tmp_path / 'ag2.db').as_posix()}")
    Base.metadata.create_all(bind=engine)
    sf = create_session_factory(engine)
    with sf() as s:
        seed_demo_workspace(s)

    # 1. Rejected unregistered shell probe CANNOT run.
    run_rej = _create_commerce_run(sf)
    drain_all_jobs(
        sf,
        worker_id="ag-worker-rej",
        artifact_store=LocalArtifactStore(tmp_path / "store1"),
        model_adapter=_ScriptedAgentAdapter(reject_probe=True),
    )
    with sf() as s:
        probe_ag = s.query(AgentExecution).filter_by(run_id=run_rej, role="probe_designer").first()
        assert probe_ag is not None and probe_ag.status == "rejected"
        assert s.query(ExecutionAttempt).filter_by(run_id=run_rej, scenario_key="evil-shell-probe").count() == 0
        assert s.get(InvestigationRun, run_rej).decision == "block"  # type: ignore[union-attr]

    # 2. Model outage keeps deterministic mandatory replay green (detects regression independently).
    run_off = _create_commerce_run(sf)
    drain_all_jobs(
        sf,
        worker_id="ag-worker-off",
        artifact_store=LocalArtifactStore(tmp_path / "store2"),
        model_adapter=DisabledModelAdapter(),
    )
    with sf() as s:
        r = s.get(InvestigationRun, run_off)
        assert r is not None and r.phase == "complete" and r.decision == "block"
        ag_off = s.query(AgentExecution).filter_by(run_id=run_off, role="change_analyst").first()
        assert ag_off is not None and ag_off.status == "unavailable"


def test_agent_guided_benchmark_separates_fixture_scoring_and_tracks_usage(tmp_path: Path) -> None:
    res = run_benchmark(
        tmp_path / "bench",
        model_adapter=_ScriptedAgentAdapter(reject_probe=False),
        budget=AgentBudget(max_model_calls=4),
    )
    assert res["evaluation_tier"] == "fixture_policy_scoring"
    assert res["held_out_slots_pending_independent_author"] == 8
    ag = res["configurations"]["agent_guided_replay"]
    assert ag["status"] == "executed"
    assert ag["total_calls_used"] > 0
    assert ag["tokens_input"] > 0
    assert ag["model_adapter"] == "scripted-test-llm:v1"


@pytest.mark.skipif(not os.getenv("GEMINI_API_KEY"), reason="GEMINI_API_KEY not configured")
def test_opt_in_live_gemini_change_analyst() -> None:
    from packages.agents import AgentOrchestrator, build_model_adapter

    adapter = build_model_adapter(
        provider="gemini",
        model_name=os.getenv("MODEL_NAME", "gemini-2.5-flash-lite"),
        gemini_api_key=os.environ["GEMINI_API_KEY"],
    )
    orch = AgentOrchestrator(adapter, AgentBudget(max_model_calls=1))
    env = orch.run_role(
        run_id="live-smoke",
        step_id="discovery",
        role=AgentRole.CHANGE_ANALYST,
        context={"diff": "- default = 'standard'\n+ default = 'express'"},
        parent_evidence_ids=["live-smoke"],
        allowed_evidence_ids={"live-smoke"},
    )
    assert env.execution_status == "completed"
    assert env.measured_usage.input_tokens > 0
