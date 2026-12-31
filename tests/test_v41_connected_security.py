"""V4.1 §1 security tests: explicit adapter dispatch & server-recomputed OIDC ingestion."""

from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

import apps.worker.orchestrator as orch_mod
import examples.inventory.adapter as inv_adapter_mod
from apps.api.auth import create_session_token
from apps.api.config import ApiSettings
from apps.api.main import create_app
from apps.worker.orchestrator import drain_all_jobs
from db.models import (
    Finding,
    GitHubInstallation,
    InvestigationRun,
    Policy,
    PolicyRevision,
    Project,
    PublicationOutbox,
    Repository,
    User,
    VerificationRun,
    Workspace,
    WorkspaceMembership,
)
from packages.agents import DisabledModelAdapter
from packages.contracts.digest import sha256_digest
from packages.contracts.models import (
    EvidenceBundle,
    ExecutionAttemptRecord,
    FixtureSnapshot,
    Observation,
    RevisionRef,
    RuleApprovalStatus,
    RuleSpec,
    Scenario,
    Side,
    TraceStep,
)
from packages.contracts.models import (
    Policy as PolicyContract,
)
from packages.evidence import LocalArtifactStore

ISSUER = "https://token.actions.githubusercontent.com"
AUDIENCE = "impacttrace-ai"
REPO_NAME = "acme/payments-api"
REPO_ID = 987654321
INST_ID = 424242
BASE_SHA = "1" * 40
HEAD_SHA = "2" * 40
MERGE_SHA = "3" * 40
WF_PATH = ".github/workflows/impacttrace-verify.yml"
WF_SHA = "a" * 40
WF_REF = f"{REPO_NAME}/{WF_PATH}@{WF_SHA}"
HARNESS_SHA = "b" * 40
CONSUMER_REV = "c" * 40


def _gen_rsa_pair() -> tuple[str, str]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    priv = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("ascii")
    pub = key.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")
    return priv, pub


def _mint_oidc(
    priv_pem: str,
    *,
    repo: str = REPO_NAME,
    repo_id: int = REPO_ID,
    workflow_ref: str = WF_REF,
    sha: str = HEAD_SHA,
    run_id: str = "777001",
    run_attempt: str = "1",
    jti: str | None = None,
) -> str:
    now = int(time.time())
    claims = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": f"repo:{repo}:pull_request",
        "repository": repo,
        "repository_id": str(repo_id),
        "job_workflow_ref": workflow_ref,
        "sha": sha,
        "run_id": run_id,
        "run_attempt": run_attempt,
        "jti": jti or f"jti-{uuid.uuid4().hex}",
        "iat": now - 5,
        "exp": now + 300,
    }
    return jwt.encode(claims, priv_pem, algorithm="RS256")


def _make_policy_and_fixture() -> tuple[PolicyContract, FixtureSnapshot]:
    rules = [
        RuleSpec(
            id="R1",
            revision="1.0.0",
            title="Delivered method matches selection",
            description="Delivered method must equal selected method.",
            approval_status=RuleApprovalStatus.APPROVED,
            approved_by="owner@acme.dev",
            evaluator_kind="field_equals",
            config={"expected_fact_key": "selected_method", "observed_field_path": "shipping.method"},
            mandatory=True,
            applies_to_workflows=["wf-pay"],
        )
    ]
    pol = PolicyContract(
        id="pol-acme",
        project_id="proj-acme",
        version="1.0.0",
        rules=rules,
        approved_by="owner@acme.dev",
        approved_at=datetime.now(UTC),
        content_digest=PolicyContract.compute_digest("1.0.0", rules),
    )
    clk = datetime(2026, 1, 1, tzinfo=UTC)
    fx_data = {"currency": "INR"}
    fx = FixtureSnapshot(
        id="fx-acme",
        project_id="proj-acme",
        version="1.0.0",
        frozen_clock=clk,
        random_seed=42,
        currency="INR",
        data=fx_data,
        content_digest=FixtureSnapshot.compute_digest("1.0.0", clk, 42, "INR", fx_data),
    )
    return pol, fx


def _make_bundle(
    *,
    run_id: str,
    policy: PolicyContract,
    fixture: FixtureSnapshot,
    candidate_method: str = "express",
    baseline_consumer_rev: str = CONSUMER_REV,
    candidate_consumer_rev: str = CONSUMER_REV,
    empty_obs: bool = False,
    include_control: bool = False,
) -> EvidenceBundle:
    inputs = {"selected_method": "standard"}
    sc = Scenario(
        id="sc-standard",
        project_id=policy.project_id,
        workflow_id="wf-pay",
        consumer_id="checkout-svc",
        name="Standard method preserved",
        action_sequence=["quote.fetch"],
        inputs=inputs,
        expected_facts={"selected_method": "standard"},
        applicable_rule_ids=["R1"],
        mandatory=True,
        is_control=False,
        is_alternate_selection=False,
        normalized_input_digest=Scenario.compute_input_digest(["quote.fetch"], inputs),
        source="required_suite",
        revision="1.0.0",
    )
    now = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    attempts: list[ExecutionAttemptRecord] = []
    obs_list: list[Observation] = []
    steps_map: dict[str, list[TraceStep]] = {}
    for side, prov_sha, cons_rev, val in [
        (Side.BASELINE, BASE_SHA, baseline_consumer_rev, "standard"),
        (Side.CANDIDATE, HEAD_SHA, candidate_consumer_rev, candidate_method),
    ]:
        for rep in (1, 2):
            ex_id = f"{run_id}-{side.value}-{rep}"
            att = ExecutionAttemptRecord(
                execution_id=ex_id,
                run_id=run_id,
                scenario_id=sc.id,
                consumer_id=sc.consumer_id,
                side=side,
                repeat=rep,
                infra_retry_index=0,
                provider_revision=RevisionRef(kind="git_sha", value=prov_sha),
                consumer_revision=RevisionRef(kind="git_sha", value=cons_rev),
                fixture_digest=fixture.content_digest,
                seed=42,
                frozen_clock=fixture.frozen_clock,
                started_at=now,
                finished_at=now + timedelta(seconds=1),
                status="completed",
                isolation_id=f"iso-{side.value}-{rep}",
            )
            attempts.append(att)
            if not empty_obs:
                obs_list.append(
                    Observation(
                        id=f"obs-{ex_id}-method",
                        execution_id=ex_id,
                        attempt_key=att.attempt_key,
                        step_index=1,
                        field_path="shipping.method",
                        value=val,
                        value_type="string",
                        trace_id=f"tr-{ex_id}",
                        observer="independent_ledger",
                        artifact_digest=sha256_digest({"method": val}),
                    )
                )
            steps_map[ex_id] = [
                TraceStep(
                    index=1,
                    title="Provider quote response",
                    operation="quote.fetch",
                    request={"selected_method": "standard"},
                    response={"method": val},
                    source_location="service/quote.py:12",
                    code_line="return {'method': method}",
                    status_code=200,
                )
            ]
    scenarios = [sc]
    if include_control:
        control = sc.model_copy(update={"id": "sc-control", "is_control": True})
        scenarios.append(control)
        for att in list(attempts):
            copied = att.model_copy(update={"execution_id": "control-" + att.execution_id, "scenario_id": control.id})
            attempts.append(copied)
            steps_map[copied.execution_id] = steps_map[att.execution_id]
            for obs in [o for o in list(obs_list) if o.execution_id == att.execution_id]:
                obs_list.append(obs.model_copy(update={
                    "id": "control-" + obs.id, "execution_id": copied.execution_id, "attempt_key": copied.attempt_key,
                }))
    return EvidenceBundle(
        run_id=run_id,
        policy=policy,
        fixture=fixture,
        scenarios=scenarios,
        attempts=attempts,
        observations=obs_list,
        steps_by_execution=steps_map,
    )


def _setup_env(tmp_path: Path) -> tuple[Any, TestClient, str, dict[str, Any]]:
    priv_pem, pub_pem = _gen_rsa_pair()
    db_path = tmp_path / "sec.db"
    cfg = ApiSettings(
        database_url=f"sqlite:///{db_path}",
        enable_demo_mode=False,
        allow_local_dev_login=False,
        github_oidc_issuer=ISSUER,
        github_oidc_audience=AUDIENCE,
        artifact_backend="local",
        local_artifact_dir=tmp_path / "store",
    )
    app = create_app(
        settings=cfg,
        artifact_store=LocalArtifactStore(tmp_path / "store"),
        model_adapter=DisabledModelAdapter(),
        oidc_public_key_pem=pub_pem,
        auto_create_schema=True,
        auto_seed_demo=False,
    )
    from db.session import Base

    Base.metadata.create_all(bind=app.state.engine)
    pol, fx = _make_policy_and_fixture()
    with app.state.session_factory() as s:
        ws = Workspace(slug="acme-ws", name="Acme", is_demo=False)
        s.add(ws)
        s.flush()
        inst = GitHubInstallation(
            workspace_id=ws.id,
            installation_id=INST_ID,
            account_login="acme",
            active=True,
        )
        s.add(inst)
        s.flush()
        repo = Repository(
            workspace_id=ws.id,
            installation_id=inst.id,
            github_repo_id=REPO_ID,
            full_name=REPO_NAME,
            mode="reporting",
            trusted_workflow_path=WF_PATH,
            trusted_workflow_sha=WF_SHA,
            active=True,
        )
        s.add(repo)
        s.flush()
        proj = Project(
            id="proj-acme",
            workspace_id=ws.id,
            repository_id=repo.id,
            slug="payments",
            name="Payments",
            repository_name=REPO_NAME,
            domain="payments",
            adapter_kind="connected_github",
            is_demo=False,
        )
        s.add(proj)
        s.flush()
        pol_row = Policy(
            id="pol-acme",
            workspace_id=ws.id,
            project_id=proj.id,
            slug="payments-pol",
            name="Payments Policy",
            current_version="1.0.0",
        )
        s.add(pol_row)
        s.flush()
        pol_rev = PolicyRevision(
            workspace_id=ws.id,
            policy_id=pol_row.id,
            version="1.0.0",
            status="approved",
            rules_json=[r.model_dump(mode="json") for r in pol.rules],
            content_digest=pol.content_digest,
            approved_by="owner@acme.dev",
            approved_at=datetime.now(UTC),
        )
        s.add(pol_rev)
        s.flush()
        run = InvestigationRun(
            workspace_id=ws.id,
            project_id=proj.id,
            repository_name=REPO_NAME,
            github_repository_id=REPO_ID,
            github_installation_id=INST_ID,
            pull_request_number=19,
            approved_workflow_ref=WF_REF,
            approved_harness_sha=HARNESS_SHA,
            adapter_kind="connected_github",
            provenance="connected_pull_request",
            phase="awaiting_evidence",
            base_revision=BASE_SHA,
            candidate_revision=HEAD_SHA,
            consumer_revisions_json={"checkout-svc": CONSUMER_REV},
            policy_revision_id=pol_rev.id,
            policy_digest=pol.content_digest,
            fixture_digest=fx.content_digest,
            required_repeats=2,
        )
        s.add(run)
        s.commit()
        ctx = {
            "ws_id": ws.id,
            "inst_pk": inst.id,
            "repo_pk": repo.id,
            "proj_id": proj.id,
            "run_id": run.id,
            "policy": pol,
            "fixture": fx,
        }
    return app, TestClient(app), priv_pem, ctx


def _submission(ctx: dict[str, Any], bundle: EvidenceBundle, **overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "run_id": ctx["run_id"],
        "workspace_id": ctx["ws_id"],
        "repository": REPO_NAME,
        "repository_id": REPO_ID,
        "pull_request_number": 19,
        "base_sha": BASE_SHA,
        "head_sha": HEAD_SHA,
        "merge_sha": MERGE_SHA,
        "actions_run_id": "777001",
        "actions_run_attempt": "1",
        "workflow_ref": WF_REF,
        "harness_sha": HARNESS_SHA,
        "evidence_bundle": bundle.model_dump(mode="json"),
    }
    body.update(overrides)
    return body


def test_worker_never_routes_connected_or_unknown_adapters_to_controlled_demos(tmp_path: Path, monkeypatch: Any) -> None:
    def _boom(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("Controlled demo executor MUST NOT be called for connected or unknown adapters!")

    monkeypatch.setattr(orch_mod, "execute_commerce_run", _boom)
    monkeypatch.setattr(inv_adapter_mod, "execute_inventory_run", _boom)

    app, _client, _priv, ctx = _setup_env(tmp_path)
    from apps.worker.queue import enqueue_stage_job

    with app.state.session_factory() as s:
        run_conn = s.get(InvestigationRun, ctx["run_id"])
        assert run_conn is not None
        enqueue_stage_job(s, run_conn, "replay")

        proj_unk = Project(
            workspace_id=ctx["ws_id"],
            slug="mystery",
            name="Mystery",
            repository_name="acme/mystery",
            domain="other",
            adapter_kind="unknown_custom_adapter",
            is_demo=False,
        )
        s.add(proj_unk)
        s.flush()
        run_unk = InvestigationRun(
            workspace_id=ctx["ws_id"],
            project_id=proj_unk.id,
            repository_name="acme/mystery",
            adapter_kind="unknown_custom_adapter",
            provenance="controlled_execution",
            phase="queued",
            base_revision=BASE_SHA,
            candidate_revision=HEAD_SHA,
            policy_digest=ctx["policy"].content_digest,
            fixture_digest=ctx["fixture"].content_digest,
            required_repeats=2,
        )
        s.add(run_unk)
        s.flush()
        enqueue_stage_job(s, run_unk, "replay")
        unk_id = run_unk.id
        s.commit()

    drain_all_jobs(
        app.state.session_factory,
        worker_id="sec-worker",
        artifact_store=app.state.artifact_store,
        model_adapter=DisabledModelAdapter(),
    )

    with app.state.session_factory() as s:
        rc = s.get(InvestigationRun, ctx["run_id"])
        assert rc is not None
        assert rc.phase == "awaiting_evidence"
        assert rc.decision is None
        ru = s.get(InvestigationRun, unk_id)
        assert ru is not None
        assert ru.phase == "complete"
        assert ru.decision == "hold"
        assert ru.decision_label == "Inconclusive"
        assert "unsupported execution adapter" in ru.summary.lower()


def test_runner_ingestion_recomputes_verdict_and_enforces_idempotency_and_jti(tmp_path: Path) -> None:
    app, client, priv_pem, ctx = _setup_env(tmp_path)
    bundle = _make_bundle(run_id=ctx["run_id"], policy=ctx["policy"], fixture=ctx["fixture"], candidate_method="express")

    # Submit forged "pass" decision alongside failing observations!
    jti1 = "jti-first-attempt"
    tok1 = _mint_oidc(priv_pem, jti=jti1)
    r1 = client.post(
        "/v1/runner/artifacts",
        headers={"Authorization": f"Bearer {tok1}"},
        json=_submission(ctx, bundle, submitted_decision="pass"),
    )
    assert r1.status_code == 202, r1.text
    d1 = r1.json()
    assert d1["status"] == "accepted"
    assert d1["server_recomputed"] is True
    assert d1["ignored_submitted_decision"] is True
    assert d1["decision"] == "block"
    assert d1["verified_sha"] == HEAD_SHA
    assert d1["merge_sha"] == MERGE_SHA

    # Replaying exact same JTI is rejected!
    r_replay = client.post(
        "/v1/runner/artifacts",
        headers={"Authorization": f"Bearer {tok1}"},
        json=_submission(ctx, bundle),
    )
    assert r_replay.status_code == 403
    assert r_replay.json()["code"] == "OIDC_TOKEN_REPLAYED"

    # Identical retry with a fresh JTI is idempotent (no duplicate findings or outbox rows)!
    tok2 = _mint_oidc(priv_pem, jti="jti-retry-ok")
    r2 = client.post(
        "/v1/runner/artifacts",
        headers={"Authorization": f"Bearer {tok2}"},
        json=_submission(ctx, bundle),
    )
    assert r2.status_code == 202
    assert r2.json()["status"] == "idempotent_replay"
    assert r2.json()["report_digest"] == d1["report_digest"]

    # Conflicting bundle with fresh JTI is rejected with 409!
    bundle_diff = _make_bundle(
        run_id=ctx["run_id"], policy=ctx["policy"], fixture=ctx["fixture"], candidate_method="standard"
    )
    tok3 = _mint_oidc(priv_pem, jti="jti-conflict")
    r3 = client.post(
        "/v1/runner/artifacts",
        headers={"Authorization": f"Bearer {tok3}"},
        json=_submission(ctx, bundle_diff),
    )
    assert r3.status_code == 409
    assert r3.json()["code"] == "CONFLICTING_DUPLICATE"

    with app.state.session_factory() as s:
        run = s.get(InvestigationRun, ctx["run_id"])
        assert run is not None and run.decision == "block" and run.merge_sha == MERGE_SHA
        assert run.candidate_revision == HEAD_SHA
        assert len(s.query(Finding).filter_by(run_id=run.id).all()) == 1
        assert len(s.query(PublicationOutbox).filter_by(run_id=run.id, destination="github_check").all()) == 1


def test_connected_consumer_repair_preserves_provider_and_parent_evidence(tmp_path: Path) -> None:
    app, client, private_key, ctx = _setup_env(tmp_path)
    original = _make_bundle(run_id=ctx["run_id"], policy=ctx["policy"], fixture=ctx["fixture"], include_control=True)
    response = client.post("/v1/runner/artifacts", headers={"Authorization": f"Bearer {_mint_oidc(private_key)}"},
                           json=_submission(ctx, original))
    assert response.status_code == 202, response.text
    parent_digest = response.json()["report_digest"]
    with app.state.session_factory() as session:
        owner = User(email="repair-owner@acme.dev", name="Owner", is_active=True)
        session.add(owner)
        session.flush()
        session.add(WorkspaceMembership(workspace_id=ctx["ws_id"], user_id=owner.id, role="owner", active=True))
        token, _ = create_session_token(session, user_id=owner.id, workspace_id=ctx["ws_id"])
        session.commit()
    fix_sha = "d" * 40
    older = client.post(f"/v1/runs/{ctx['run_id']}/verify", headers={"Authorization": f"Bearer {token}"},
                        json={"fix_digest": "e" * 40})
    assert older.status_code == 202
    created = client.post(f"/v1/runs/{ctx['run_id']}/verify", headers={"Authorization": f"Bearer {token}"},
                          json={"fix_digest": fix_sha})
    assert created.status_code == 202, created.text
    repair_id = created.json()["id"]
    with app.state.session_factory() as session:
        repair = session.get(InvestigationRun, repair_id)
        assert (repair.base_revision, repair.candidate_revision) == (BASE_SHA, HEAD_SHA)
        assert repair.consumer_revisions_json == {"checkout-svc": fix_sha}
        assert repair.policy_digest == ctx["policy"].content_digest
        assert repair.fixture_digest == ctx["fixture"].content_digest
    fixed = _make_bundle(run_id=repair_id, policy=ctx["policy"], fixture=ctx["fixture"], candidate_method="standard",
                         baseline_consumer_rev=fix_sha, candidate_consumer_rev=fix_sha, include_control=True)
    missing_control = fixed.model_copy(update={"scenarios": [s for s in fixed.scenarios if not s.is_control]})
    rejected = client.post("/v1/runner/artifacts", headers={"Authorization": f"Bearer {_mint_oidc(private_key, run_id='777002')}"},
                           json=_submission({**ctx, "run_id": repair_id}, missing_control, actions_run_id="777002"))
    assert rejected.status_code == 409 and rejected.json()["code"] == "REPAIR_SUITE_DRIFT"
    ingested = client.post("/v1/runner/artifacts", headers={"Authorization": f"Bearer {_mint_oidc(private_key, run_id='777002')}"},
                           json=_submission({**ctx, "run_id": repair_id}, fixed, actions_run_id="777002", pull_request_number=None))
    assert ingested.status_code == 202, ingested.text
    assert ingested.json()["decision"] == "pass"
    with app.state.session_factory() as session:
        repair = session.get(InvestigationRun, repair_id)
        assert repair.report_json["repair_check"]["cleared"] is True
        assert repair.report_json["verification_link"]["consumer_revisions_after"] == {"checkout-svc": fix_sha}
        link = session.query(VerificationRun).filter_by(verification_run_id=repair_id).one()
        assert link.cleared is True
        publication = session.query(PublicationOutbox).filter_by(run_id=repair_id).one()
        assert publication.payload_json["name"] == "ImpactTrace AI — Repair Verification"
        parent = session.get(InvestigationRun, ctx["run_id"])
        assert parent.report_digest == parent_digest and parent.decision == "block"
    parent_detail = client.get(f"/v1/runs/{ctx['run_id']}", headers={"Authorization": f"Bearer {token}"}).json()
    assert parent_detail["verification_links"][0]["verification_run_id"] == repair_id
    assert parent_detail["verification_links"][0]["cleared"] is True
    assert parent_detail["verification_links"][1]["verification_run_id"] == older.json()["id"]


def test_runner_ingestion_rejects_mismatches_stale_cancelled_empty_and_inactive(tmp_path: Path) -> None:
    app, client, priv_pem, ctx = _setup_env(tmp_path)
    bundle = _make_bundle(run_id=ctx["run_id"], policy=ctx["policy"], fixture=ctx["fixture"])

    # Unknown extra field rejected strictly.
    tok = _mint_oidc(priv_pem)
    assert client.post(
        "/v1/runner/artifacts",
        headers={"Authorization": f"Bearer {tok}"},
        json=_submission(ctx, bundle, unexpected_admin=True),
    ).status_code == 422

    # Empty observations rejected.
    empty_b = _make_bundle(run_id=ctx["run_id"], policy=ctx["policy"], fixture=ctx["fixture"], empty_obs=True)
    assert client.post(
        "/v1/runner/artifacts",
        headers={"Authorization": f"Bearer {_mint_oidc(priv_pem)}"},
        json=_submission(ctx, empty_b),
    ).status_code == 422

    # Cross-workspace rejected.
    r_ws = client.post(
        "/v1/runner/artifacts",
        headers={"Authorization": f"Bearer {_mint_oidc(priv_pem)}"},
        json=_submission(ctx, bundle, workspace_id="ws_attacker"),
    )
    assert r_ws.status_code == 403 and r_ws.json()["code"] == "CROSS_WORKSPACE"

    # Merge SHA substituted for head_sha rejected.
    r_sha = client.post(
        "/v1/runner/artifacts",
        headers={"Authorization": f"Bearer {_mint_oidc(priv_pem, sha=MERGE_SHA)}"},
        json=_submission(ctx, bundle, head_sha=MERGE_SHA),
    )
    assert r_sha.status_code == 409 and r_sha.json()["code"] == "HEAD_SHA_MISMATCH"

    # Repository ID mismatch rejected.
    r_rid = client.post(
        "/v1/runner/artifacts",
        headers={"Authorization": f"Bearer {_mint_oidc(priv_pem, repo_id=111)}"},
        json=_submission(ctx, bundle, repository_id=111),
    )
    assert r_rid.status_code == 409 and r_rid.json()["code"] == "REPO_ID_MISMATCH"

    # Harness SHA mismatch rejected.
    r_h = client.post(
        "/v1/runner/artifacts",
        headers={"Authorization": f"Bearer {_mint_oidc(priv_pem)}"},
        json=_submission(ctx, bundle, harness_sha="f" * 40),
    )
    assert r_h.status_code == 409 and r_h.json()["code"] == "HARNESS_SHA_MISMATCH"

    # Workflow ref mismatch rejected.
    r_wf = client.post(
        "/v1/runner/artifacts",
        headers={"Authorization": f"Bearer {_mint_oidc(priv_pem, workflow_ref='evil/repo/.github/workflows/x.yml@main')}"},
        json=_submission(ctx, bundle, workflow_ref="evil/repo/.github/workflows/x.yml@main"),
    )
    assert r_wf.status_code == 403

    # Consumer revision drift between baseline & candidate rejected.
    drift_b = _make_bundle(
        run_id=ctx["run_id"],
        policy=ctx["policy"],
        fixture=ctx["fixture"],
        baseline_consumer_rev=CONSUMER_REV,
        candidate_consumer_rev="e" * 40,
    )
    r_dr = client.post(
        "/v1/runner/artifacts",
        headers={"Authorization": f"Bearer {_mint_oidc(priv_pem)}"},
        json=_submission(ctx, drift_b),
    )
    assert r_dr.status_code == 409 and r_dr.json()["code"] == "CONSUMER_REVISION_DRIFT"

    # Pinned consumer mismatch (both sides changed) rejected.
    mm_b = _make_bundle(
        run_id=ctx["run_id"],
        policy=ctx["policy"],
        fixture=ctx["fixture"],
        baseline_consumer_rev="d" * 40,
        candidate_consumer_rev="d" * 40,
    )
    r_mm = client.post(
        "/v1/runner/artifacts",
        headers={"Authorization": f"Bearer {_mint_oidc(priv_pem)}"},
        json=_submission(ctx, mm_b),
    )
    assert r_mm.status_code == 409 and r_mm.json()["code"] == "CONSUMER_REVISION_MISMATCH"

    # Inactive installation rejected.
    with app.state.session_factory() as s:
        inst = s.get(GitHubInstallation, ctx["inst_pk"])
        assert inst is not None
        inst.active = False
        s.commit()
    r_in = client.post(
        "/v1/runner/artifacts",
        headers={"Authorization": f"Bearer {_mint_oidc(priv_pem)}"},
        json=_submission(ctx, bundle),
    )
    assert r_in.status_code == 403 and r_in.json()["code"] == "INSTALLATION_INACTIVE"

    # Re-activate installation, then mark superseded → 409 STALE_SUPERSEDED_RUN.
    with app.state.session_factory() as s:
        inst = s.get(GitHubInstallation, ctx["inst_pk"])
        assert inst is not None
        inst.active = True
        run = s.get(InvestigationRun, ctx["run_id"])
        assert run is not None
        run.superseded_by_run_id = "run_newer"
        s.commit()
    r_sup = client.post(
        "/v1/runner/artifacts",
        headers={"Authorization": f"Bearer {_mint_oidc(priv_pem)}"},
        json=_submission(ctx, bundle),
    )
    assert r_sup.status_code == 409 and r_sup.json()["code"] == "STALE_SUPERSEDED_RUN"

    # Clear superseded, mark cancelled → 409 RUN_CANCELLED.
    with app.state.session_factory() as s:
        run = s.get(InvestigationRun, ctx["run_id"])
        assert run is not None
        run.superseded_by_run_id = None
        run.cancel_requested = True
        s.commit()
    r_can = client.post(
        "/v1/runner/artifacts",
        headers={"Authorization": f"Bearer {_mint_oidc(priv_pem)}"},
        json=_submission(ctx, bundle),
    )
    assert r_can.status_code == 409 and r_can.json()["code"] == "RUN_CANCELLED"


def test_runner_context_resolves_canonical_id_and_rejects_wrong_workflow(tmp_path: Path) -> None:
    app, client, private, ctx = _setup_env(tmp_path)
    body = {
        "repository": REPO_NAME, "repository_id": str(REPO_ID),
        "base_sha": BASE_SHA, "head_sha": HEAD_SHA,
        "actions_run_id": "777001", "actions_run_attempt": "1",
        "pull_request_number": 19,
    }
    assert client.post("/v1/runner/context", json=body).status_code == 401
    token = _mint_oidc(private)
    mismatch = client.post("/v1/runner/context", json=body,
                           headers={"Authorization": f"Bearer {token}"})
    assert mismatch.status_code == 403
    assert mismatch.json()["code"] == "HARNESS_PIN_MISMATCH"
    with app.state.session_factory() as session:
        run = session.get(InvestigationRun, ctx["run_id"])
        run.approved_harness_sha = WF_SHA
        session.commit()
    result = client.post("/v1/runner/context", json=body,
                         headers={"Authorization": f"Bearer {token}"})
    assert result.status_code == 200, result.text
    assert result.json()["run_id"] == ctx["run_id"]
    assert result.json()["consumer_revisions"] == {"checkout-svc": CONSUMER_REV}
    branch_claims = jwt.decode(token, options={"verify_signature": False})
    branch_claims["job_workflow_ref"] = f"{REPO_NAME}/{WF_PATH}@refs/heads/main"
    branch_claims["job_workflow_sha"] = WF_SHA
    branch_token = jwt.encode(branch_claims, private, algorithm="RS256")
    assert client.post("/v1/runner/context", json=body,
                       headers={"Authorization": f"Bearer {branch_token}"}).status_code == 200
    branch_claims["job_workflow_sha"] = "d" * 40
    unapproved = jwt.encode(branch_claims, private, algorithm="RS256")
    assert client.post("/v1/runner/context", json=body,
                       headers={"Authorization": f"Bearer {unapproved}"}).status_code == 403
    with app.state.session_factory() as session:
        run = session.get(InvestigationRun, ctx["run_id"])
        assert run.actions_run_id == "777001"
    wrong = _mint_oidc(private, workflow_ref=WF_REF + "-unapproved")
    assert client.post("/v1/runner/context", json=body,
                      headers={"Authorization": f"Bearer {wrong}"}).status_code == 403
    moved = {**body, "head_sha": "9" * 40}
    assert client.post("/v1/runner/context", json=moved,
                      headers={"Authorization": f"Bearer {token}"}).status_code == 409
    with app.state.session_factory() as session:
        run = session.get(InvestigationRun, ctx["run_id"])
        run.approved_workflow_ref = f"{REPO_NAME}/{WF_PATH}@refs/heads/main"
        session.commit()
    unpinned_context = client.post("/v1/runner/context", json=body,
                                  headers={"Authorization": f"Bearer {token}"})
    assert unpinned_context.status_code == 409
    assert unpinned_context.json()["code"] == "WORKFLOW_NOT_APPROVED"
    bundle = _make_bundle(run_id=ctx["run_id"], policy=ctx["policy"], fixture=ctx["fixture"])
    unpinned_ingestion = client.post("/v1/runner/artifacts", json=_submission(ctx, bundle),
                                    headers={"Authorization": f"Bearer {token}"})
    assert unpinned_ingestion.status_code == 409
    assert unpinned_ingestion.json()["code"] == "MISSING_WORKFLOW_PIN"
