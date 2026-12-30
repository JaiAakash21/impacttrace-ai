"""Inventory domain replay adapter reusing generic contracts, policy, and runner."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path

import httpx

from examples.inventory.server import SNAPSHOT_RECORDS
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
    RuleApprovalStatus,
    RuleSpec,
    RunPhase,
    RunReport,
    Scenario,
    Side,
    TraceStep,
    Workflow,
    Workspace,
    decision_display_label,
)
from packages.policy.evaluator import evaluate_evidence_bundle
from packages.runner.artifacts import write_artifact_json, write_run_outputs
from packages.runner.isolation import ManagedHttpService, find_free_port

REPO_ROOT = Path(__file__).resolve().parents[2]
SERVER_PATH = Path(__file__).resolve().parent / "server.py"


def build_inventory_policy(now: datetime) -> Policy:
    rules = [
        RuleSpec(
            id="R4",
            revision="1.0.0",
            title="Convert weight to canonical grams",
            description="Kilogram input must convert to integer grams using factor 1000.",
            approval_status=RuleApprovalStatus.APPROVED,
            approved_by="Warehouse team",
            evaluator_kind="unit_conversion",
        ),
        RuleSpec(
            id="R6",
            revision="1.0.0",
            title="Paginated history preserves order and uniqueness",
            description="Order history returns all snapshot IDs exactly once sorted by timestamp then ID.",
            approval_status=RuleApprovalStatus.APPROVED,
            approved_by="Warehouse team",
            evaluator_kind="ordered_unique_ids",
        ),
        RuleSpec(
            id="R7",
            revision="1.0.0",
            title="State preserves allowed actions",
            description="Known states permit only approved actions; unknown states require review.",
            approval_status=RuleApprovalStatus.APPROVED,
            approved_by="Warehouse team",
            evaluator_kind="state_action_matrix",
        ),
        RuleSpec(
            id="R8",
            revision="1.0.0",
            title="Downstream effects emitted once",
            description="Accepted events create inventory and receipt effects exactly once.",
            approval_status=RuleApprovalStatus.APPROVED,
            approved_by="Warehouse team",
            evaluator_kind="downstream_effects_once",
        ),
    ]
    return Policy(
        id="policy-inventory-v1",
        project_id="proj-inventory",
        version="1.0.0",
        rules=rules,
        approved_by="Warehouse team",
        approved_at=now,
        content_digest=Policy.compute_digest("1.0.0", rules),
    )


def build_inventory_fixture(now: datetime) -> FixtureSnapshot:
    data = {
        "unit_conversions": {"kg->g": 1000},
        "state_action_matrix": {
            "RESERVED": ["cancel", "dispatch", "review"],
            "SHIPPED": ["review"],
        },
    }
    return FixtureSnapshot(
        id="fixture-inventory-v1",
        project_id="proj-inventory",
        version="1.0.0",
        frozen_clock=now,
        random_seed=99,
        currency="USD",
        data=data,
        content_digest=FixtureSnapshot.compute_digest("1.0.0", now, 99, "USD", data),
    )


def _run_inventory_attempt(
    *,
    mode: str,
    exec_id: str,
    run_id: str,
    scenario: Scenario,
    side: Side,
    repeat: int,
    iso_dir: Path,
    artifact_dir: Path,
    frozen_clock: datetime,
) -> tuple[list[TraceStep], list[Observation], str]:
    iso_id = f"inv-{uuid.uuid4().hex[:10]}"
    db_path = iso_dir / iso_id / "inventory.sqlite"
    port = find_free_port()
    base_url = f"http://127.0.0.1:{port}"
    clock_iso = frozen_clock.astimezone(UTC).isoformat().replace("+00:00", "Z")
    svc = ManagedHttpService(
        ["-m", "examples.inventory.server"],
        env={"INV_HOST": "127.0.0.1", "INV_PORT": str(port), "INV_MODE": mode, "INV_DB_PATH": str(db_path), "FROZEN_CLOCK": clock_iso},
        health_url=f"{base_url}/health",
        cwd=str(REPO_ROOT),
    )
    obs_list: list[Observation] = []
    steps: list[TraceStep] = []
    attempt_key = f"{run_id}:{scenario.id}:{scenario.consumer_id}:{side.value}:{repeat}"
    with svc, httpx.Client(timeout=10.0) as client:
        client.post(f"{base_url}/reset").raise_for_status()
        if scenario.id == "inv-unit-kg-to-g":
            req = {"value": 5, "unit": "kg"}
            resp = client.post(f"{base_url}/weight/normalize", json=req).json()
            steps.append(TraceStep(index=0, title="Normalize package weight", operation="POST /weight/normalize", request=req, response=resp, source_location="examples/inventory/server.py:92", code_line="grams = weight_kg if mode == 'buggy' else weight_kg * 1000", status_code=200))
            art = write_artifact_json(artifact_dir / f"{exec_id}.json", {"req": req, "resp": resp})
            obs_list.append(Observation(id=f"{exec_id}:0", execution_id=exec_id, attempt_key=attempt_key, step_index=0, field_path="observed.canonical_value", value=resp["canonical_value"], value_type="int", trace_id=f"t-{exec_id}", observer="http_response", artifact_digest=art.sha256))
            obs_list.append(Observation(id=f"{exec_id}:1", execution_id=exec_id, attempt_key=attempt_key, step_index=0, field_path="observed.canonical_unit", value=resp["canonical_unit"], value_type="str", trace_id=f"t-{exec_id}", observer="http_response", artifact_digest=art.sha256))
        elif scenario.id == "inv-pagination-history":
            resp = client.get(f"{base_url}/history/pages").json()
            steps.append(TraceStep(index=0, title="Fetch paginated order history", operation="GET /history/pages", request={"pages": 2}, response=resp, source_location="examples/inventory/server.py:67", code_line="page1, page2 = ids[:2], ids[1:] if buggy else ids[2:]", status_code=200))
            art = write_artifact_json(artifact_dir / f"{exec_id}.json", {"resp": resp})
            obs_list.append(Observation(id=f"{exec_id}:0", execution_id=exec_id, attempt_key=attempt_key, step_index=0, field_path="observed.ordered_ids", value=resp["combined_ids"], value_type="list", trace_id=f"t-{exec_id}", observer="http_response", artifact_digest=art.sha256))
        elif scenario.id == "inv-state-actions":
            resp = client.post(f"{base_url}/state/actions", json={}).json()
            steps.append(TraceStep(index=0, title="Resolve allowed warehouse actions", operation="POST /state/actions", request={}, response=resp, source_location="examples/inventory/server.py:98", code_line="allowed_actions = ...", status_code=200))
            art = write_artifact_json(artifact_dir / f"{exec_id}.json", {"resp": resp})
            obs_list.append(Observation(id=f"{exec_id}:0", execution_id=exec_id, attempt_key=attempt_key, step_index=0, field_path="observed.state", value=resp["state"], value_type="str", trace_id=f"t-{exec_id}", observer="http_response", artifact_digest=art.sha256))
            obs_list.append(Observation(id=f"{exec_id}:1", execution_id=exec_id, attempt_key=attempt_key, step_index=0, field_path="observed.allowed_actions", value=resp["allowed_actions"], value_type="list", trace_id=f"t-{exec_id}", observer="http_response", artifact_digest=art.sha256))
        elif scenario.id == "inv-downstream-effects":
            client.post(f"{base_url}/events/accept", json={"operation_id": exec_id}).raise_for_status()
            ledger = client.get(f"{base_url}/ledger/effects", params={"operation_id": exec_id}).json()
            steps.append(TraceStep(index=0, title="Accept event and inspect ledger effects", operation="POST /events/accept", request={"operation_id": exec_id}, response=ledger, source_location="examples/inventory/server.py:107", code_line='effects = ["inventory"] if mode == "buggy" else ["inventory", "receipt"]', status_code=200))
            art = write_artifact_json(artifact_dir / f"{exec_id}.json", {"ledger": ledger})
            obs_list.append(Observation(id=f"{exec_id}:0", execution_id=exec_id, attempt_key=attempt_key, step_index=0, field_path="ledger.downstream_effects", value=ledger["effects"], value_type="dict", trace_id=f"t-{exec_id}", observer="independent_ledger", artifact_digest=art.sha256))
    return steps, obs_list, iso_id


def execute_inventory_run(
    *,
    output_dir: Path,
    run_id: str,
    candidate_mode: str = "buggy",
    required_repeats: int = 2,
    isolation_root: Path | None = None,
) -> tuple[RunReport, EvidenceBundle]:
    """Execute the second domain (inventory) end to end without any commerce logic."""
    started_at = datetime.now(UTC)
    now = datetime(2026, 12, 30, 0, 0, tzinfo=UTC)
    fixture = build_inventory_fixture(now)
    policy = build_inventory_policy(now)
    ws = Workspace(id="ws-inv", slug="inventory-demo", name="Inventory Proof Workspace", created_at=now)
    proj = Project(id="proj-inventory", workspace_id=ws.id, slug="inventory", repository="warehouse / inventory-api", created_at=now)
    base_rev = RevisionRef(kind="content_digest", value=sha256_digest({"src": sha256_file(SERVER_PATH), "mode": "v1"}), label="inventory-v1")
    cand_rev = RevisionRef(kind="content_digest", value=sha256_digest({"src": sha256_file(SERVER_PATH), "mode": candidate_mode}), label=f"inventory-{candidate_mode}")
    con_rev = RevisionRef(kind="content_digest", value=sha256_digest({"client": "warehouse-client-v1"}), label="warehouse-client")
    consumer = Consumer(id="warehouse-client", project_id=proj.id, slug="warehouse-client", name="Warehouse Client", owner="Warehouse team", repository=proj.repository, manifest_revision="1.0.0", revision=con_rev)
    wf = Workflow(id="wf-warehouse", consumer_id=consumer.id, slug="warehouse-ops", name="Warehouse operations", registered_actions=["inventory.exec"], critical=True)

    def _sc(sid: str, name: str, rule_id: str, expected: dict[str, object]) -> Scenario:
        inputs = {"scenario": sid}
        return Scenario(
            id=sid, project_id=proj.id, workflow_id=wf.id, consumer_id=consumer.id, name=name,
            action_sequence=["inventory.exec"], inputs=inputs, expected_facts=expected,
            applicable_rule_ids=[rule_id], mandatory=True,
            normalized_input_digest=Scenario.compute_input_digest(["inventory.exec"], inputs),
            source="required_suite", revision="1.0.0",
        )

    scenarios = [
        _sc("inv-unit-kg-to-g", "Package weight kg -> g conversion", "R4", {"source_value": 5, "source_unit": "kg", "canonical_unit": "g"}),
        _sc("inv-pagination-history", "Paginated order history completeness", "R6", {"expected_ordered_records": SNAPSHOT_RECORDS}),
        _sc("inv-state-actions", "State-to-action matrix check", "R7", {}),
        _sc("inv-downstream-effects", "Accepted event downstream effects", "R8", {"required_effects": ["inventory", "receipt"]}),
    ]

    run_dir = output_dir / run_id
    art_dir = run_dir / "artifacts"
    iso_dir = isolation_root or (run_dir / "isolation")
    art_dir.mkdir(parents=True, exist_ok=True)
    iso_dir.mkdir(parents=True, exist_ok=True)

    attempts: list[ExecutionAttemptRecord] = []
    observations: list[Observation] = []
    steps_map: dict[str, list[TraceStep]] = {}
    for sc in scenarios:
        for rep in range(1, required_repeats + 1):
            for side, mode, prev in ((Side.BASELINE, "v1", base_rev), (Side.CANDIDATE, candidate_mode, cand_rev)):
                exec_id = f"{run_id}-{sc.id}-{side.value}-r{rep}"
                st_at = datetime.now(UTC)
                steps, obs, iso_id = _run_inventory_attempt(
                    mode=mode, exec_id=exec_id, run_id=run_id, scenario=sc,
                    side=side, repeat=rep, iso_dir=iso_dir, artifact_dir=art_dir, frozen_clock=now,
                )
                en_at = datetime.now(UTC)
                attempts.append(ExecutionAttemptRecord(
                    execution_id=exec_id, run_id=run_id, scenario_id=sc.id, consumer_id=consumer.id,
                    side=side, repeat=rep, infra_retry_index=0, provider_revision=prev, consumer_revision=con_rev,
                    fixture_digest=fixture.content_digest, seed=99, frozen_clock=now,
                    started_at=st_at, finished_at=en_at, status="completed", isolation_id=iso_id,
                ))
                observations.extend(obs)
                steps_map[exec_id] = steps

    bundle = EvidenceBundle(run_id=run_id, policy=policy, fixture=fixture, scenarios=scenarios, attempts=attempts, observations=observations, steps_by_execution=steps_map)
    bundle_ref = write_artifact_json(run_dir / "evidence_bundle.v1.json", bundle.model_dump(mode="json"))
    decision, summary, evals, findings, coverage, waivers = evaluate_evidence_bundle(
        bundle, project_id=proj.id, candidate_digest=cand_rev.value, evaluation_time=datetime.now(UTC), required_repeats=required_repeats
    )
    finished_at = datetime.now(UTC)
    payload = {
        "schema_version": "1.0.0", "run_id": run_id,
        "workspace": ws.model_dump(mode="json"), "project": proj.model_dump(mode="json"),
        "provenance": "controlled_execution", "phase": RunPhase.COMPLETE.value,
        "decision": decision.value, "decision_label": decision_display_label(decision),
        "summary": summary, "base_revision": base_rev.model_dump(mode="json"),
        "candidate_revision": cand_rev.model_dump(mode="json"),
        "consumers": [consumer.model_dump(mode="json")], "workflows": [wf.model_dump(mode="json")],
        "policy_id": policy.id, "policy_version": policy.version, "policy_digest": policy.content_digest,
        "fixture_id": fixture.id, "fixture_digest": fixture.content_digest,
        "required_repeats": required_repeats,
        "started_at": started_at.isoformat().replace("+00:00", "Z"),
        "finished_at": finished_at.isoformat().replace("+00:00", "Z"),
        "elapsed_ms": int((finished_at - started_at).total_seconds() * 1000),
        "evaluations": [e.model_dump(mode="json") for e in evals],
        "findings": [f.model_dump(mode="json") for f in findings],
        "coverage": coverage.model_dump(mode="json"),
        "applied_waivers": [w.model_dump(mode="json") for w in waivers],
        "artifacts": [bundle_ref.model_dump(mode="json")],
        "verification_link": None,
        "repair_check": None,
        "evidence_bundle_digest": bundle_ref.sha256,
        "simulated_dependencies": ["SQLite test-mode downstream effects ledger (no external queue)."],
        "limitations": ["Controlled local execution demonstrating domain independence beyond commerce."],
    }
    payload["report_digest"] = RunReport.compute_report_digest(payload)
    report = RunReport.model_validate(payload)
    write_run_outputs(run_dir, report)
    return report, bundle
