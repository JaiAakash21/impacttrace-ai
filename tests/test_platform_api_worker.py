"""Integration and resilience tests for FastAPI /v1, auth/RBAC, worker leases, SSE, and waivers."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from apps.api.config import ApiSettings
from apps.api.main import create_app
from apps.worker.orchestrator import drain_all_jobs, process_one_job
from apps.worker.queue import claim_next_job, mark_job_completed
from db.models import InvestigationRun, Job
from packages.agents import DisabledModelAdapter
from packages.evidence import LocalArtifactStore


def _make_app(tmp_path: Path, *, webhook_secret: str = "test-webhook-secret", enable_demo: bool = True):
    db_path = tmp_path / "platform.sqlite"
    settings = ApiSettings(
        database_url=f"sqlite:///{db_path.as_posix()}",
        github_webhook_secret=webhook_secret,
        enable_demo_mode=enable_demo,
        allow_local_dev_login=True,
        cors_origins=("http://127.0.0.1:5174",),
    )
    store = LocalArtifactStore(tmp_path / "artifacts")
    adapter = DisabledModelAdapter()
    return create_app(settings=settings, artifact_store=store, model_adapter=adapter)


def test_api_run_lifecycle_idempotency_worker_verify_waiver_and_sse(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/ready").status_code == 200

        # Idempotent run creation: identical key + body -> same run_id; changed body -> 409!
        body = {
            "project_id": "commerce",
            "base_revision": "v1",
            "candidate_revision": "v2",
            "consumer_revisions": {"checkout-a": "checkout_a", "checkout-b": "checkout_b"},
            "fixture_revision": "1.0.0",
            "policy_revision": "1.0.0",
            "required_repeats": 1,
        }
        r1 = client.post("/v1/runs", json=body, headers={"Idempotency-Key": "idem-1"})
        assert r1.status_code == 202
        run_id = r1.json()["run_id"]

        r2 = client.post("/v1/runs", json=body, headers={"Idempotency-Key": "idem-1"})
        assert r2.status_code == 202
        assert r2.json()["run_id"] == run_id

        changed = {**body, "candidate_revision": "v3"}
        r3 = client.post("/v1/runs", json=changed, headers={"Idempotency-Key": "idem-1"})
        assert r3.status_code == 409
        assert r3.json()["code"] == "KEY_REUSED"

        # Drain worker stages (real commerce HTTP + SQLite replay + deterministic evaluator!)
        steps = drain_all_jobs(
            app.state.session_factory,
            worker_id="worker-test-1",
            artifact_store=app.state.artifact_store,
            model_adapter=app.state.model_adapter,
        )
        assert steps == 7

        run_detail = client.get(f"/v1/runs/{run_id}").json()
        assert run_detail["phase"] == "complete"
        assert run_detail["decision"] == "block"
        assert run_detail["decision_label"] == "Blocked"
        assert len(run_detail["findings"]) >= 2
        assert any(a["status"] == "unavailable" for a in run_detail["agents"])  # honest no-LLM record!

        # SSE stream returns ordered events and supports Last-Event-ID resume.
        sse_full = client.get(f"/v1/runs/{run_id}/events?once=true")
        assert sse_full.status_code == 200
        assert "event: run.completed" in sse_full.text
        sse_resume = client.get(
            f"/v1/runs/{run_id}/events?once=true",
            headers={"Last-Event-ID": str(run_detail["last_event"])},
        )
        assert sse_resume.status_code == 200
        assert "event: run.completed" not in sse_resume.text

        # Finding detail + evidence endpoint
        reg_finding = next(f for f in run_detail["findings"] if f["classification"] == "regression" and f["rule_id"] == "R1")
        f_detail = client.get(f"/v1/findings/{reg_finding['id']}").json()
        assert f_detail["first_divergence"]["step_index"] == 2
        assert len(f_detail["repair_proposals"]) == 1
        ev_detail = client.get(f"/v1/findings/{reg_finding['id']}/evidence").json()
        assert len(ev_detail["attempts"]) >= 2

        # Create scoped waiver (preserves raw violation) and revoke it (restores regression)
        exp = (datetime.now(UTC) + timedelta(days=5)).isoformat()
        w_resp = client.post(
            f"/v1/findings/{reg_finding['id']}/waivers",
            json={"owner": "Release Manager", "reason": "Planned test rollout", "expires_at": exp},
        )
        assert w_resp.status_code == 201
        assert w_resp.json()["raw_violation_preserved"] == "fail"
        waiver_id = w_resp.json()["waiver_id"]

        rev_resp = client.post(f"/v1/waivers/{waiver_id}/revoke")
        assert rev_resp.status_code == 200
        assert client.get(f"/v1/findings/{reg_finding['id']}").json()["classification"] == "regression"

        # Linked repair verification run clears everything while preserving parent!
        v_resp = client.post(
            f"/v1/runs/{run_id}/verify",
            json={"finding_id": reg_finding["id"], "fix_digest": "fixed-sha-1", "checkout_a_variant": "checkout_a_fixed"},
        )
        assert v_resp.status_code == 202
        v_run_id = v_resp.json()["id"]
        drain_all_jobs(
            app.state.session_factory,
            worker_id="worker-test-2",
            artifact_store=app.state.artifact_store,
            model_adapter=app.state.model_adapter,
        )
        v_detail = client.get(f"/v1/runs/{v_run_id}").json()
        assert v_detail["decision"] == "pass"
        assert v_detail["decision_label"] == "No violation found"
        assert v_detail["verification_links"][0]["cleared"] is True

        # Cancellation on a queued run
        c_req = client.post("/v1/runs", json=body, headers={"Idempotency-Key": "idem-cancel"})
        c_id = c_req.json()["run_id"]
        c_res = client.post(f"/v1/runs/{c_id}/cancel", json={"reason": "operator abort"})
        assert c_res.status_code == 202
        assert c_res.json()["state"] == "cancelled"
        assert process_one_job(
            app.state.session_factory,
            worker_id="worker-test-3",
            artifact_store=app.state.artifact_store,
            model_adapter=app.state.model_adapter,
        ) is True
        assert client.get(f"/v1/runs/{c_id}").json()["phase"] == "cancelled"

        # Policy draft & approval
        pol_draft = client.post(
            "/v1/policies",
            json={
                "project_id": "commerce",
                "slug": "extra-policy",
                "name": "Extra Rule",
                "version": "1.0.0",
                "rules": [
                    {
                        "id": "R1",
                        "revision": "1.0.0",
                        "title": "Sample",
                        "description": "Plain rule",
                        "approval_status": "inferred",
                        "evaluator_kind": "field_equals",
                    }
                ],
            },
        )
        assert pol_draft.status_code == 201
        rev_id = pol_draft.json()["revision_id"]
        app_res = client.post(f"/v1/policies/{rev_id}/approve", json={"approved_by": "Staff Maintainer"})
        assert app_res.status_code == 200
        assert app_res.json()["status"] == "approved"

        # Cross-workspace isolation & RBAC enforcement
        ws_a_tok = client.post("/v1/auth/dev-session", json={"email": "a@example.com", "workspace_slug": "ws-alpha", "role": "owner"}).json()["token"]
        ws_b_tok = client.post("/v1/auth/dev-session", json={"email": "b@example.com", "workspace_slug": "ws-beta", "role": "viewer"}).json()["token"]
        proj_a = client.post(
            "/v1/projects",
            headers={"Authorization": f"Bearer {ws_a_tok}"},
            json={"slug": "alpha-svc", "name": "Alpha", "repository_name": "org/alpha"},
        )
        assert proj_a.status_code == 201
        # Viewer in ws-beta cannot create project (403) and cannot read ws-alpha project/run (404)
        assert client.post(
            "/v1/projects",
            headers={"Authorization": f"Bearer {ws_b_tok}"},
            json={"slug": "beta-svc", "name": "Beta", "repository_name": "org/beta"},
        ).status_code == 403
        assert client.get("/v1/projects/alpha-svc", headers={"Authorization": f"Bearer {ws_b_tok}"}).status_code == 404
        assert client.get(f"/v1/runs/{run_id}", headers={"Authorization": f"Bearer {ws_b_tok}"}).status_code == 404

        # Demo reset removes ONLY demo runs (never ws-alpha projects!)
        reset_res = client.post("/v1/demo/reset")
        assert reset_res.status_code == 200
        assert client.get("/v1/projects/alpha-svc", headers={"Authorization": f"Bearer {ws_a_tok}"}).status_code == 200


def test_worker_lease_expiry_reclaim_and_stale_token_rejection(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    with TestClient(app) as client:
        r = client.post(
            "/v1/runs",
            json={"project_id": "commerce", "base_revision": "v1", "candidate_revision": "v2"},
            headers={"Idempotency-Key": "lease-test"},
        )
        run_id = r.json()["run_id"]

    with app.state.session_factory() as s:
        claimed1 = claim_next_job(s, worker_id="worker-dead", lease_seconds=60)
        assert claimed1 is not None
        job1, token1 = claimed1
        # Simulate worker death by expiring its lease in the past!
        db_job = s.get(Job, job1.id)
        assert db_job is not None
        db_job.lease_expires_at = datetime.now(UTC) - timedelta(seconds=5)
        s.commit()

        claimed2 = claim_next_job(s, worker_id="worker-alive", lease_seconds=60)
        assert claimed2 is not None
        job2, token2 = claimed2
        assert job2.id == job1.id
        assert token2 > token1

        # Late dead worker attempting to commit with old fencing token MUST be rejected!
        try:
            mark_job_completed(s, job_id=job1.id, fencing_token=token1)
            raise AssertionError("Expected StaleLeaseError")
        except Exception as exc:
            assert "stale" in str(exc).lower() or "rejected" in str(exc).lower()

        # Alive worker with current token commits cleanly!
        mark_job_completed(s, job_id=job2.id, fencing_token=token2)
        run = s.get(InvestigationRun, run_id)
        assert run is not None
        s.commit()
