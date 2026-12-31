"""Commerce replay adapter executing isolated provider + consumer HTTP processes."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from packages.contracts.digest import sha256_digest, sha256_file
from packages.contracts.models import (
    Consumer,
    EvidenceBundle,
    ExecutionAttemptRecord,
    FixtureSnapshot,
    Observation,
    Policy,
    Project,
    RevisionRef,
    RuleSpec,
    RunPhase,
    RunReport,
    Scenario,
    Side,
    TraceStep,
    VerificationLink,
    Workflow,
    Workspace,
    decision_display_label,
)
from packages.policy.evaluator import evaluate_evidence_bundle, evaluate_repair_verification
from packages.runner.artifacts import write_artifact_json, write_run_outputs
from packages.runner.interfaces import (
    AdapterExecutionResult,
    RegisteredAction,
    ReplayAdapter,
    ScenarioRunRequest,
)
from packages.runner.isolation import ManagedHttpService, find_free_port

REPO_ROOT = Path(__file__).resolve().parents[2]
COMMERCE_DIR = Path(__file__).resolve().parent
FIXTURES_DIR = COMMERCE_DIR / "fixtures"
VARIANTS_DIR = COMMERCE_DIR / "consumer" / "variants"


def load_fixture_snapshot(path: Path = FIXTURES_DIR / "cart_v1.json") -> FixtureSnapshot:
    raw = json.loads(path.read_text(encoding="utf-8"))
    frozen_clock = datetime.fromisoformat(raw["frozen_clock"].replace("Z", "+00:00")).astimezone(UTC)
    digest = FixtureSnapshot.compute_digest(
        raw["version"], frozen_clock, int(raw["random_seed"]), raw["currency"], raw["data"]
    )
    return FixtureSnapshot(
        id=raw["id"],
        project_id=raw["project_id"],
        version=raw["version"],
        frozen_clock=frozen_clock,
        random_seed=int(raw["random_seed"]),
        currency=raw["currency"],
        data=raw["data"],
        content_digest=digest,
    )


def load_policy(path: Path = FIXTURES_DIR / "policy_v1.json") -> Policy:
    raw = json.loads(path.read_text(encoding="utf-8"))
    rules = [RuleSpec.model_validate(r) for r in raw["rules"]]
    approved_at = (
        datetime.fromisoformat(raw["approved_at"].replace("Z", "+00:00")).astimezone(UTC)
        if raw.get("approved_at")
        else None
    )
    digest = Policy.compute_digest(raw["version"], rules)
    return Policy(
        id=raw["id"],
        project_id=raw["project_id"],
        version=raw["version"],
        rules=rules,
        approved_by=raw.get("approved_by"),
        approved_at=approved_at,
        content_digest=digest,
    )


def consumer_source_revision(variant: str) -> RevisionRef:
    path = VARIANTS_DIR / f"{variant}.py"
    return RevisionRef(
        kind="content_digest",
        value=sha256_file(path),
        label=variant,
        source_path=path.relative_to(REPO_ROOT).as_posix(),
    )


def provider_source_revision(version: str) -> RevisionRef:
    path = COMMERCE_DIR / "provider" / "server.py"
    # Combine server source digest and pinned version config so v1 and v2 have distinct immutable refs.
    digest = sha256_digest({"source_sha256": sha256_file(path), "provider_version": version})
    return RevisionRef(
        kind="content_digest",
        value=digest,
        label=f"shipping-provider-{version}",
        source_path=path.relative_to(REPO_ROOT).as_posix(),
    )


class CommerceReplayAdapter(ReplayAdapter):
    """Runs isolated shipping provider and checkout consumer processes per attempt."""

    def __init__(self, *, consumer_fault_mode: str = "",
                 provider_roots: dict[Side, Path] | None = None,
                 consumer_root: Path | None = None,
                 provider_version: str | None = None) -> None:
        self._consumer_fault_mode = consumer_fault_mode
        self._provider_roots = provider_roots or {}
        self._consumer_root = consumer_root or REPO_ROOT
        self._provider_version = provider_version

    def registered_actions(self) -> list[RegisteredAction]:
        return [
            RegisteredAction(
                id="checkout.submit",
                description="Submit shopper delivery selection through checkout into isolated test-mode ledger.",
                input_schema={
                    "type": "object",
                    "required": ["selected_delivery", "basket_minor", "currency"],
                    "properties": {
                        "selected_delivery": {"type": "string", "enum": ["standard", "express"]},
                        "basket_minor": {"type": "integer", "minimum": 0},
                        "currency": {"type": "string", "pattern": "^[A-Z]{3}$"},
                        "simulate_retry_count": {"type": "integer", "minimum": 0, "maximum": 5},
                    },
                    "additionalProperties": False,
                },
            )
        ]

    def execute_attempt(self, request: ScenarioRunRequest) -> AdapterExecutionResult:
        provider_version = self._provider_version or ("v1" if request.side == Side.BASELINE else "v2")
        consumer_variant = request.consumer_revision.label
        if consumer_variant not in ("checkout_a", "checkout_b", "checkout_a_fixed"):
            raise ValueError(f"Unknown consumer variant label: {consumer_variant!r}")

        isolation_id = f"iso-{uuid.uuid4().hex[:12]}"
        iso_dir = request.isolation_dir / isolation_id
        iso_dir.mkdir(parents=True, exist_ok=True)
        provider_db = iso_dir / "provider.sqlite"
        consumer_db = iso_dir / "consumer.sqlite"

        provider_port = find_free_port()
        consumer_port = find_free_port()
        provider_url = f"http://127.0.0.1:{provider_port}"
        consumer_url = f"http://127.0.0.1:{consumer_port}"
        clock_iso = request.frozen_clock.astimezone(UTC).isoformat().replace("+00:00", "Z")
        checkout_id = f"{request.execution_id}"

        provider_svc = ManagedHttpService(
            ["-m", "examples.commerce.provider.server"],
            env={
                "PROVIDER_HOST": "127.0.0.1",
                "PROVIDER_PORT": str(provider_port),
                "PROVIDER_VERSION": provider_version,
                "PROVIDER_DB_PATH": str(provider_db),
                "FROZEN_CLOCK": clock_iso,
            },
            health_url=f"{provider_url}/health",
            cwd=str(self._provider_roots.get(request.side, REPO_ROOT)),
        )
        consumer_env = {
            "CONSUMER_HOST": "127.0.0.1",
            "CONSUMER_PORT": str(consumer_port),
            "CONSUMER_VARIANT": consumer_variant,
            "PROVIDER_URL": provider_url,
            "CONSUMER_DB_PATH": str(consumer_db),
            "FROZEN_CLOCK": clock_iso,
        }
        if self._consumer_fault_mode:
            consumer_env["CONSUMER_FAULT_MODE"] = self._consumer_fault_mode

        consumer_svc = ManagedHttpService(
            ["-m", "examples.commerce.consumer.server"],
            env=consumer_env,
            health_url=f"{consumer_url}/health",
            cwd=str(self._consumer_root),
        )

        with provider_svc, consumer_svc, httpx.Client(timeout=10.0) as client:
            # Explicit clean reset before executing the scenario.
            client.post(f"{provider_url}/reset").raise_for_status()
            client.post(f"{consumer_url}/reset").raise_for_status()

            run_resp = client.post(
                f"{consumer_url}/checkout/run",
                json={
                    "checkout_id": checkout_id,
                    "basket_minor": request.scenario.inputs["basket_minor"],
                    "currency": request.scenario.inputs["currency"],
                    "selected_delivery": request.scenario.inputs["selected_delivery"],
                    "simulate_retry_count": request.scenario.inputs.get("simulate_retry_count", 0),
                },
            )
            run_resp.raise_for_status()
            checkout_result = run_resp.json()

            # Independent observer reads directly from consumer and provider SQLite ledgers.
            consumer_ledger_resp = client.get(
                f"{consumer_url}/ledger/state", params={"checkout_id": checkout_id}
            )
            consumer_ledger_resp.raise_for_status()
            consumer_ledger = consumer_ledger_resp.json()

            provider_ledger_resp = client.get(
                f"{provider_url}/ledger/fulfillments", params={"checkout_id": checkout_id}
            )
            provider_ledger_resp.raise_for_status()
            provider_ledger = provider_ledger_resp.json()

        steps = [TraceStep.model_validate(s) for s in checkout_result["steps"]]
        trace_id = f"trace-{request.execution_id}"
        attempt_key = (
            f"{request.run_id}:{request.scenario.id}:{request.scenario.consumer_id}:"
            f"{request.side.value}:{request.repeat}"
        )

        raw_trace = {
            "execution_id": request.execution_id,
            "attempt_key": attempt_key,
            "isolation_id": isolation_id,
            "side": request.side.value,
            "provider_version": provider_version,
            "consumer_variant": consumer_variant,
            "checkout_response": checkout_result,
            "independent_consumer_ledger": consumer_ledger,
            "independent_provider_ledger": provider_ledger,
        }
        artifact_path = request.artifact_dir / f"{request.execution_id}.json"
        artifact_ref = write_artifact_json(artifact_path, raw_trace)

        observations: list[Observation] = [
            Observation(
                id=f"{request.execution_id}:obs:0",
                execution_id=request.execution_id,
                attempt_key=attempt_key,
                step_index=2,
                field_path="ledger.fulfillment.method",
                value=provider_ledger["method"],
                value_type="str" if isinstance(provider_ledger["method"], str) else "null",
                trace_id=trace_id,
                observer="independent_ledger",
                artifact_digest=artifact_ref.sha256,
            ),
            Observation(
                id=f"{request.execution_id}:obs:1",
                execution_id=request.execution_id,
                attempt_key=attempt_key,
                step_index=3,
                field_path="ledger.charge.total_minor",
                value=consumer_ledger["total_minor"],
                value_type="int" if isinstance(consumer_ledger["total_minor"], int) else "null",
                trace_id=trace_id,
                observer="independent_ledger",
                artifact_digest=artifact_ref.sha256,
            ),
            Observation(
                id=f"{request.execution_id}:obs:2",
                execution_id=request.execution_id,
                attempt_key=attempt_key,
                step_index=3,
                field_path="ledger.charge.currency",
                value=consumer_ledger["currency"],
                value_type="str" if isinstance(consumer_ledger["currency"], str) else "null",
                trace_id=trace_id,
                observer="independent_ledger",
                artifact_digest=artifact_ref.sha256,
            ),
            Observation(
                id=f"{request.execution_id}:obs:3",
                execution_id=request.execution_id,
                attempt_key=attempt_key,
                step_index=3,
                field_path="ledger.counts.order_count",
                value=consumer_ledger["order_count"],
                value_type="int",
                trace_id=trace_id,
                observer="independent_ledger",
                artifact_digest=artifact_ref.sha256,
            ),
            Observation(
                id=f"{request.execution_id}:obs:4",
                execution_id=request.execution_id,
                attempt_key=attempt_key,
                step_index=3,
                field_path="ledger.counts.charge_count",
                value=consumer_ledger["charge_count"],
                value_type="int",
                trace_id=trace_id,
                observer="independent_ledger",
                artifact_digest=artifact_ref.sha256,
            ),
            Observation(
                id=f"{request.execution_id}:obs:5",
                execution_id=request.execution_id,
                attempt_key=attempt_key,
                step_index=3,
                field_path="ledger.counts.fulfillment_count",
                value=provider_ledger["fulfillment_count"],
                value_type="int",
                trace_id=trace_id,
                observer="independent_ledger",
                artifact_digest=artifact_ref.sha256,
            ),
        ]

        return AdapterExecutionResult(
            steps=steps,
            observations=observations,
            raw_trace=raw_trace,
            isolation_id=isolation_id,
            artifact_digest=artifact_ref.sha256,
            artifact_path=artifact_path,
        )


def build_mandatory_scenarios(fixture: FixtureSnapshot, policy: Policy) -> list[Scenario]:
    basket_minor = int(fixture.data["basket_minor"])
    rule_ids = [r.id for r in policy.rules]

    def _make(
        sid: str,
        consumer_id: str,
        workflow_id: str,
        name: str,
        selected_delivery: str,
        *,
        is_control: bool = False,
        is_alternate: bool = False,
        retry_count: int = 0,
        source: str = "required_suite",
    ) -> Scenario:
        inputs: dict[str, Any] = {
            "basket_minor": basket_minor,
            "currency": fixture.currency,
            "selected_delivery": selected_delivery,
            "simulate_retry_count": retry_count,
        }
        actions = ["checkout.submit"]
        return Scenario(
            id=sid,
            project_id=fixture.project_id,
            workflow_id=workflow_id,
            consumer_id=consumer_id,
            name=name,
            action_sequence=actions,
            inputs=inputs,
            expected_facts={
                "selected_delivery": selected_delivery,
                "basket_minor": basket_minor,
                "currency": fixture.currency,
            },
            applicable_rule_ids=rule_ids,
            mandatory=True,
            is_control=is_control,
            is_alternate_selection=is_alternate,
            normalized_input_digest=Scenario.compute_input_digest(actions, inputs),
            source=source,  # type: ignore[arg-type]
            revision="1.0.0",
        )

    return [
        _make(
            "checkout-a-standard",
            "checkout-a",
            "wf-checkout-a",
            "Checkout A · standard delivery",
            "standard",
        ),
        _make(
            "checkout-b-standard",
            "checkout-b",
            "wf-checkout-b",
            "Checkout B · standard delivery (control)",
            "standard",
            is_control=True,
        ),
        _make(
            "checkout-a-express",
            "checkout-a",
            "wf-checkout-a",
            "Checkout A · express delivery (alternate selection)",
            "express",
            is_alternate=True,
        ),
        _make(
            "checkout-b-express",
            "checkout-b",
            "wf-checkout-b",
            "Checkout B · express delivery (alternate control)",
            "express",
            is_control=True,
            is_alternate=True,
        ),
        _make(
            "checkout-a-standard-retry",
            "checkout-a",
            "wf-checkout-a",
            "Checkout A · standard delivery with client retry (R3)",
            "standard",
            retry_count=1,
        ),
    ]


def execute_commerce_run(
    *,
    output_dir: Path,
    run_id: str,
    checkout_a_variant: str = "checkout_a",
    required_repeats: int = 2,
    consumer_fault_mode: str = "",
    parent_report: RunReport | None = None,
    original_scenario_ids: list[str] | None = None,
    isolation_root: Path | None = None,
    extra_scenarios: list[Scenario] | None = None,
    policy_override: Policy | None = None,
    fixture_override: FixtureSnapshot | None = None,
    adapter_override: CommerceReplayAdapter | None = None,
    provider_revisions: tuple[RevisionRef, RevisionRef] | None = None,
    consumer_revision_overrides: dict[str, RevisionRef] | None = None,
) -> tuple[RunReport, EvidenceBundle]:
    """Execute the controlled commerce suite with real HTTP apps and isolated SQLite ledgers."""
    started_at = datetime.now(UTC)
    fixture = fixture_override or load_fixture_snapshot()
    policy = policy_override or load_policy()
    now_clock = fixture.frozen_clock

    workspace = Workspace(
        id="ws-local-controlled",
        slug="local-controlled",
        name="Local Controlled Proof Workspace",
        created_at=now_clock,
    )
    project = Project(
        id=fixture.project_id,
        workspace_id=workspace.id,
        slug="commerce-shipping-proof",
        repository="local/impacttrace-commerce-fixture",
        created_at=now_clock,
    )
    base_rev = provider_source_revision("v1")
    cand_rev = provider_source_revision("v2")
    if provider_revisions:
        base_rev, cand_rev = provider_revisions
    rev_a = consumer_source_revision(checkout_a_variant)
    rev_b = consumer_source_revision("checkout_b")
    if consumer_revision_overrides:
        rev_a = consumer_revision_overrides["checkout-a"]
        rev_b = consumer_revision_overrides["checkout-b"]
    consumers = [
        Consumer(
            id="checkout-a",
            project_id=project.id,
            slug="checkout-a",
            name="Checkout A",
            owner="Checkout team",
            repository=project.repository,
            manifest_revision="1.0.0",
            revision=rev_a,
        ),
        Consumer(
            id="checkout-b",
            project_id=project.id,
            slug="checkout-b",
            name="Checkout B",
            owner="Checkout team",
            repository=project.repository,
            manifest_revision="1.0.0",
            revision=rev_b,
        ),
    ]
    consumer_revs = {c.id: c.revision for c in consumers}
    workflows = [
        Workflow(
            id="wf-checkout-a",
            consumer_id="checkout-a",
            slug="checkout-a-flow",
            name="Checkout A order flow",
            registered_actions=["checkout.submit"],
            critical=True,
        ),
        Workflow(
            id="wf-checkout-b",
            consumer_id="checkout-b",
            slug="checkout-b-flow",
            name="Checkout B order flow",
            registered_actions=["checkout.submit"],
            critical=True,
        ),
    ]
    scenarios = build_mandatory_scenarios(fixture, policy)
    if extra_scenarios:
        existing_ids = {s.id for s in scenarios}
        for ex_sc in extra_scenarios:
            if ex_sc.id not in existing_ids:
                scenarios.append(ex_sc)
                existing_ids.add(ex_sc.id)
    adapter = adapter_override or CommerceReplayAdapter(consumer_fault_mode=consumer_fault_mode)

    run_dir = output_dir / run_id
    artifact_dir = run_dir / "artifacts"
    iso_dir = isolation_root or (run_dir / "isolation")
    artifact_dir.mkdir(parents=True, exist_ok=True)
    iso_dir.mkdir(parents=True, exist_ok=True)

    attempts: list[ExecutionAttemptRecord] = []
    observations: list[Observation] = []
    steps_by_execution: dict[str, list[TraceStep]] = {}
    artifacts = []

    for scenario in scenarios:
        c_rev = consumer_revs[scenario.consumer_id]
        for repeat in range(1, required_repeats + 1):
            for side in (Side.BASELINE, Side.CANDIDATE):
                exec_id = f"{run_id}-{scenario.id}-{side.value}-r{repeat}"
                p_rev = base_rev if side == Side.BASELINE else cand_rev
                att_start = datetime.now(UTC)
                result = adapter.execute_attempt(
                    ScenarioRunRequest(
                        run_id=run_id,
                        execution_id=exec_id,
                        scenario=scenario,
                        side=side,
                        repeat=repeat,
                        infra_retry_index=0,
                        provider_revision=p_rev,
                        consumer_revision=c_rev,
                        fixture=fixture,
                        isolation_dir=iso_dir,
                        artifact_dir=artifact_dir,
                        frozen_clock=fixture.frozen_clock,
                        seed=fixture.random_seed,
                    )
                )
                att_end = datetime.now(UTC)
                attempts.append(
                    ExecutionAttemptRecord(
                        execution_id=exec_id,
                        run_id=run_id,
                        scenario_id=scenario.id,
                        consumer_id=scenario.consumer_id,
                        side=side,
                        repeat=repeat,
                        infra_retry_index=0,
                        provider_revision=p_rev,
                        consumer_revision=c_rev,
                        fixture_digest=fixture.content_digest,
                        seed=fixture.random_seed,
                        frozen_clock=fixture.frozen_clock,
                        started_at=att_start,
                        finished_at=att_end,
                        status="completed",
                        isolation_id=result.isolation_id,
                    )
                )
                observations.extend(result.observations)
                steps_by_execution[exec_id] = result.steps
                artifacts.append(
                    write_artifact_json(artifact_dir / f"{exec_id}.meta.json", {
                        "execution_id": exec_id,
                        "isolation_id": result.isolation_id,
                        "artifact_digest": result.artifact_digest,
                    })
                )

    bundle = EvidenceBundle(
        run_id=run_id,
        policy=policy,
        fixture=fixture,
        scenarios=scenarios,
        attempts=attempts,
        observations=observations,
        steps_by_execution=steps_by_execution,
        waivers=[],
        artifacts=artifacts,
    )
    bundle_ref = write_artifact_json(run_dir / "evidence_bundle.v1.json", bundle.model_dump(mode="json"))

    eval_time = datetime.now(UTC)
    decision, summary, evaluations, findings, coverage, applied_waivers = evaluate_evidence_bundle(
        bundle,
        project_id=project.id,
        candidate_digest=cand_rev.value,
        evaluation_time=eval_time,
        required_repeats=required_repeats,
    )

    verification_link: VerificationLink | None = None
    repair_check = None
    if parent_report is not None:
        parent_revs = {c.id: c.revision.value for c in parent_report.consumers}
        after_revs = {c.id: c.revision.value for c in consumers}
        changed = sorted(cid for cid, rev in after_revs.items() if parent_revs.get(cid) != rev)
        parent_finding_ids = [
            f.id for f in parent_report.findings if f.classification.value == "regression"
        ]
        orig_ids = original_scenario_ids or sorted(
            {f.scenario_id for f in parent_report.findings if f.classification.value == "regression"}
        )
        repair_check = evaluate_repair_verification(
            parent_run_id=parent_report.run_id,
            parent_finding_ids=parent_finding_ids,
            original_scenario_ids=orig_ids,
            scenarios=scenarios,
            evaluations=evaluations,
            policy_rules={r.id: r for r in policy.rules},
            decision=decision,
        )
        verification_link = VerificationLink(
            parent_run_id=parent_report.run_id,
            parent_finding_ids=parent_finding_ids,
            fix_digest=rev_a.value,
            consumer_revisions_before=parent_revs,
            consumer_revisions_after=after_revs,
            changed_consumers=changed,
            verified_all_mandatory=repair_check.cleared,
        )

    finished_at = datetime.now(UTC)
    elapsed_ms = int((finished_at - started_at).total_seconds() * 1000)

    payload: dict[str, Any] = {
        "schema_version": "1.0.0",
        "run_id": run_id,
        "workspace": workspace.model_dump(mode="json"),
        "project": project.model_dump(mode="json"),
        "provenance": "controlled_execution",
        "phase": RunPhase.COMPLETE.value,
        "decision": decision.value,
        "decision_label": decision_display_label(decision),
        "summary": summary,
        "base_revision": base_rev.model_dump(mode="json"),
        "candidate_revision": cand_rev.model_dump(mode="json"),
        "consumers": [c.model_dump(mode="json") for c in consumers],
        "workflows": [w.model_dump(mode="json") for w in workflows],
        "policy_id": policy.id,
        "policy_version": policy.version,
        "policy_digest": policy.content_digest,
        "fixture_id": fixture.id,
        "fixture_digest": fixture.content_digest,
        "required_repeats": required_repeats,
        "started_at": started_at.isoformat().replace("+00:00", "Z"),
        "finished_at": finished_at.isoformat().replace("+00:00", "Z"),
        "elapsed_ms": elapsed_ms,
        "evaluations": [e.model_dump(mode="json") for e in evaluations],
        "findings": [f.model_dump(mode="json") for f in findings],
        "coverage": coverage.model_dump(mode="json"),
        "applied_waivers": [w.model_dump(mode="json") for w in applied_waivers],
        "artifacts": [a.model_dump(mode="json") for a in [*artifacts, bundle_ref]],
        "verification_link": verification_link.model_dump(mode="json") if verification_link else None,
        "repair_check": repair_check.model_dump(mode="json") if repair_check else None,
        "evidence_bundle_digest": bundle_ref.sha256,
        "simulated_dependencies": [
            "SQLite test-mode order, charge, and fulfillment ledgers (no real payments).",
            "Local loopback HTTP processes standing in for disposable GitHub Actions runners.",
        ],
        "limitations": [
            "Controlled execution fixture; does not represent a connected external GitHub repository.",
            "No AI agents or external model calls executed in Phase 1.",
        ],
    }
    payload["report_digest"] = RunReport.compute_report_digest(payload)
    report = RunReport.model_validate(payload)
    write_run_outputs(run_dir, report)
    return report, bundle
