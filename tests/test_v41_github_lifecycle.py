"""V4.1 §2 contract tests: OAuth, connected lockdown, repo preflight, handshake, and check publisher."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from apps.api.config import ApiSettings
from apps.api.main import create_app
from apps.worker.orchestrator import process_one_job
from apps.worker.publisher import publish_pending_outbox
from db.models import (
    GitHubInstallation,
    InvestigationRun,
    Project,
    PublicationOutbox,
    Repository,
    Workspace,
)
from packages.agents import DisabledModelAdapter
from packages.evidence import LocalArtifactStore
from packages.github.app_client import GitHubAppClient

WEBHOOK_SECRET = "whsec-v41-test"
REPO_NAME = "acme/billing-api"
REPO_ID = 777888999
INST_ID = 555111

MANIFEST_YAML = """
version: "1.0.0"
project_id: billing-api
providers:
  - id: billing
    owner: billing-team
    actions:
      start: "python server.py"
      health_url: "http://127.0.0.1:8080/health"
consumers:
  - id: invoice-worker
    owner: billing-team
    repository: acme/invoice-worker
    workflow_id: wf-invoice
    is_control: true
    actions:
      start: "python worker.py"
      health_url: "http://127.0.0.1:8090/health"
business_rules: ["R1"]
required_scenarios:
  - id: sc-invoice
    consumer_id: invoice-worker
    action_id: invoice.create
authorized_owners: ["billing-team"]
trusted_workflow:
  path: .github/workflows/impacttrace-verify.yml
  ref: refs/heads/main
"""


def _gen_priv_pem() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("ascii")


def _sign(body: bytes) -> str:
    return "sha256=" + hmac.new(WEBHOOK_SECRET.encode("utf-8"), body, hashlib.sha256).hexdigest()


class _FakeGitHub:
    def __init__(self) -> None:
        self.check_calls: list[dict[str, Any]] = []
        self.fail_next_check = False
        self.last_check_id = 9001

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/login/oauth/access_token":
            return httpx.Response(200, json={"access_token": "ghu_mock_token"})
        if path == "/user":
            return httpx.Response(200, json={"login": "alice-dev", "name": "Alice Dev", "email": "alice@acme.dev"})
        if path == f"/app/installations/{INST_ID}/access_tokens":
            return httpx.Response(201, json={"token": "ghs_mock_inst_token"})
        if path == "/installation/repositories":
            return httpx.Response(
                200,
                json={
                    "repositories": [
                        {"id": REPO_ID, "full_name": REPO_NAME, "default_branch": "main", "private": True}
                    ]
                },
            )
        if path == f"/repos/{REPO_NAME}":
            return httpx.Response(200, json={"id": REPO_ID, "full_name": REPO_NAME, "default_branch": "main"})
        if path.startswith(f"/repos/{REPO_NAME}/actions/runs/"):
            run_id = int(path.rsplit("/", 1)[1])
            return httpx.Response(200, json={
                "id": run_id, "run_attempt": 1,
                "head_sha": ("2" if run_id == 3332 else "1") * 40,
                "path": ".github/workflows/impacttrace-verify.yml" if run_id == 3332 else ".github/workflows/caller.yml",
                "referenced_workflows": [] if run_id == 9999 else [{
                    "path": f"{REPO_NAME}/.github/workflows/impacttrace-verify.yml@" + "a" * 40,
                    "sha": ("b" if run_id == 9998 else "a") * 40,
                }],
                "conclusion": "success" if run_id == 3332 else "failure",
            })
        if path == f"/repos/{REPO_NAME}/contents/.impacttrace/config.yaml":
            enc = base64.b64encode(MANIFEST_YAML.encode("utf-8")).decode("ascii")
            return httpx.Response(200, json={"encoding": "base64", "content": enc, "sha": "blob_cfg_123"})
        if path == f"/repos/{REPO_NAME}/contents/.github/workflows/impacttrace-verify.yml":
            enc = base64.b64encode(b"name: verify\n").decode("ascii")
            return httpx.Response(200, json={"encoding": "base64", "content": enc, "sha": "blob_wf_456"})
        if path.endswith("/pulls/12/files"):
            return httpx.Response(
                200,
                json=[
                    {
                        "filename": "billing/defaults.py",
                        "status": "modified",
                        "additions": 1,
                        "deletions": 1,
                        "patch": "@@ -4 +4 @@\n-default='standard'\n+default='express'",
                    }
                ],
            )
        if path == f"/repos/{REPO_NAME}/check-runs" and request.method == "POST":
            payload = json.loads(request.content.decode("utf-8"))
            self.check_calls.append({"method": "POST", "path": path, "payload": payload})
            if self.fail_next_check:
                self.fail_next_check = False
                return httpx.Response(502, json={"message": "Bad gateway"})
            cid = self.last_check_id
            self.last_check_id += 1
            return httpx.Response(
                201,
                json={"id": cid, "html_url": f"https://github.com/{REPO_NAME}/runs/{cid}"},
            )
        if path.startswith(f"/repos/{REPO_NAME}/check-runs/") and request.method == "PATCH":
            payload = json.loads(request.content.decode("utf-8"))
            self.check_calls.append({"method": "PATCH", "path": path, "payload": payload})
            cid = int(path.rsplit("/", 1)[1])
            return httpx.Response(
                200,
                json={"id": cid, "html_url": f"https://github.com/{REPO_NAME}/runs/{cid}"},
            )
        return httpx.Response(404, json={"message": f"Unhandled mock path: {request.method} {path}"})


def _build_app(tmp_path: Path, gh: _FakeGitHub, *, execution_mode: str = "connected_github") -> tuple[Any, GitHubAppClient]:
    priv = _gen_priv_pem()
    client = GitHubAppClient(
        app_id="12345",
        private_key_pem=priv,
        transport=httpx.MockTransport(gh.handler),
    )
    cfg = ApiSettings(
        database_url=f"sqlite:///{(tmp_path / 'ghlife.db').as_posix()}",
        execution_mode=execution_mode,
        allow_local_dev_login=True,
        enable_demo_mode=True,
        github_app_id="12345",
        github_private_key=priv,
        github_webhook_secret=WEBHOOK_SECRET,
        github_client_id="Iv1.mockclient",
        github_client_secret="mocksecret",
    )
    app = create_app(
        settings=cfg,
        artifact_store=LocalArtifactStore(tmp_path / "store"),
        model_adapter=DisabledModelAdapter(),
        github_client=client,
        auto_create_schema=True,
        auto_seed_demo=(execution_mode != "connected_github"),
    )
    return app, client


def test_connected_mode_disables_dev_login_and_demo_and_completes_oauth_preflight(tmp_path: Path) -> None:
    gh = _FakeGitHub()
    app, _ = _build_app(tmp_path, gh, execution_mode="connected_github")
    with TestClient(app) as client:
        # Connected mode locks down dev-login, anonymous runs, and demo routes!
        assert client.post("/v1/auth/dev-session", json={"email": "x@y.com"}).status_code == 403
        assert client.get("/v1/runs").status_code == 401
        assert client.post("/v1/demo/start", json={}).status_code == 403

        # OAuth login creates single-use state
        r_login = client.get("/v1/auth/github/login?redirect_path=/runs&format=json")
        assert r_login.status_code == 200
        state = r_login.json()["state"]
        assert "github.com/login/oauth/authorize" in r_login.json()["authorization_url"]

        # Callback exchanges code, returns session token, and separates user from installation access
        r_cb = client.get(f"/v1/auth/github/callback?code=mockcode&state={state}&format=json")
        assert r_cb.status_code == 200, r_cb.text
        tok = r_cb.json()["token"]
        headers = {"Authorization": f"Bearer {tok}"}
        assert r_cb.json()["workspace"]["is_demo"] is False

        # Replaying consumed OAuth state fails!
        assert client.get(f"/v1/auth/github/callback?code=mockcode&state={state}&format=json").status_code == 403

        # User has NO linked installations until explicitly linked
        st = client.get("/v1/integrations/github", headers=headers).json()
        assert st["installations"] == []

        # Link installation & discover repositories via mocked GitHub REST API
        r_link = client.post(
            "/v1/integrations/github/installations",
            headers=headers,
            json={"installation_id": INST_ID, "account_login": "acme"},
        )
        assert r_link.status_code == 201

        r_avail = client.get(
            f"/v1/integrations/github/installations/{INST_ID}/available-repositories",
            headers=headers,
        )
        assert r_avail.status_code == 200
        assert r_avail.json()["items"][0]["full_name"] == REPO_NAME

        # Register repo + project
        r_reg = client.post(
            "/v1/integrations/github/repositories",
            headers=headers,
            json={
                "installation_id": INST_ID,
                "full_name": REPO_NAME,
                "trusted_workflow_sha": "f" * 40,
            },
        )
        assert r_reg.status_code == 201
        proj_id = r_reg.json()["project_id"]
        assert r_reg.json()["github_repo_id"] == REPO_ID

        # Policy draft edit + diff + immutability + authenticated approver check
        r_pol = client.post(
            "/v1/policies",
            headers=headers,
            json={
                "project_id": proj_id,
                "slug": "billing-pol",
                "name": "Billing Policy",
                "version": "1.0.0",
                "description": "v1",
                "rules": [
                    {
                        "id": "R1",
                        "revision": "1.0.0",
                        "title": "Method match",
                        "description": "Original rule",
                        "approval_status": "inferred",
                        "evaluator_kind": "field_equals",
                        "config": {"expected_fact_key": "method", "observed_field_path": "obs.method"},
                    }
                ],
            },
        )
        assert r_pol.status_code == 201
        pol_id = r_pol.json()["policy_id"]
        rev_id = r_pol.json()["revision_id"]

        # Edit draft before approval
        r_edit = client.put(
            f"/v1/policies/revisions/{rev_id}",
            headers=headers,
            json={
                "rules": [
                    {
                        "id": "R1",
                        "revision": "1.0.0",
                        "title": "Method match v1",
                        "description": "Updated draft rule",
                        "approval_status": "inferred",
                        "evaluator_kind": "field_equals",
                        "config": {"expected_fact_key": "method", "observed_field_path": "obs.method"},
                    }
                ]
            },
        )
        assert r_edit.status_code == 200

        # Cannot spoof another approver identity!
        assert client.post(
            f"/v1/policies/{rev_id}/approve",
            headers=headers,
            json={"approved_by": "spoofed@evil.dev"},
        ).status_code == 403

        # Approve as authenticated user
        r_app = client.post(f"/v1/policies/{rev_id}/approve", headers=headers, json={})
        assert r_app.status_code == 200
        assert r_app.json()["approved_by"] == "alice@acme.dev"

        # Editing approved revision is blocked (immutable)!
        assert client.put(f"/v1/policies/revisions/{rev_id}", headers=headers, json={"rules": [{"id": "R1", "revision": "1.0.0", "title": "x", "description": "x", "approval_status": "inferred", "evaluator_kind": "field_equals", "config": {}}]}).status_code == 409

        # Create v2 draft and diff against v1
        client.post(
            "/v1/policies",
            headers=headers,
            json={
                "project_id": proj_id,
                "slug": "billing-pol",
                "name": "Billing Policy",
                "version": "2.0.0",
                "description": "v2",
                "rules": [
                    {
                        "id": "R1",
                        "revision": "2.0.0",
                        "title": "Method match v2",
                        "description": "Tightened",
                        "approval_status": "inferred",
                        "evaluator_kind": "field_equals",
                        "config": {"expected_fact_key": "method", "observed_field_path": "obs.method"},
                    }
                ],
            },
        )
        r_diff = client.get(f"/v1/policies/{pol_id}/diff?from_rev=1.0.0&to_rev=2.0.0", headers=headers)
        assert r_diff.status_code == 200
        assert r_diff.json()["changes"][0]["change"] == "modified"

        # Server-side GitHub API preflight reads config.yaml & workflow blob SHA from GitHub!
        r_pf = client.post(
            "/v1/integrations/github/preflight",
            headers=headers,
            json={"repository_full_name": REPO_NAME},
        )
        assert r_pf.status_code == 200, r_pf.text
        pf = r_pf.json()
        assert pf["source"] == "github_api"
        assert pf["ready"] is True
        assert pf["workflow_blob_sha"] == "f" * 40

        # Cross-workspace user cannot claim installation already linked to alice's workspace!
        with app.state.session_factory() as s:
            ws_b = Workspace(slug="other-ws", name="Other", is_demo=False)
            s.add(ws_b)
            s.flush()
            from apps.api.auth import create_session_token
            from db.models import User, WorkspaceMembership
            ub = User(email="bob@other.dev", name="Bob", is_active=True)
            s.add(ub)
            s.flush()
            s.add(WorkspaceMembership(workspace_id=ws_b.id, user_id=ub.id, role="owner", active=True))
            bob_tok, _ = create_session_token(s, user_id=ub.id, workspace_id=ws_b.id)
            s.commit()
        assert client.post(
            "/v1/integrations/github/installations",
            headers={"Authorization": f"Bearer {bob_tok}"},
            json={"installation_id": INST_ID, "account_login": "acme"},
        ).status_code == 409


def test_webhook_handshake_both_orders_pr_closed_and_durable_publisher(tmp_path: Path) -> None:
    gh = _FakeGitHub()
    app, gh_client = _build_app(tmp_path, gh, execution_mode="connected_github")
    with TestClient(app) as client:
        with app.state.session_factory() as s:
            ws = Workspace(slug="acme", name="Acme", is_demo=False)
            s.add(ws)
            s.flush()
            inst = GitHubInstallation(workspace_id=ws.id, installation_id=INST_ID, account_login="acme", active=True)
            s.add(inst)
            s.flush()
            repo = Repository(
                workspace_id=ws.id,
                installation_id=inst.id,
                github_repo_id=REPO_ID,
                full_name=REPO_NAME,
                mode="enforcement",
                trusted_workflow_path=".github/workflows/impacttrace-verify.yml",
                trusted_workflow_sha="a" * 40,
                active=True,
            )
            s.add(repo)
            s.flush()
            proj = Project(
                workspace_id=ws.id,
                repository_id=repo.id,
                slug="billing",
                name="Billing",
                repository_name=REPO_NAME,
                domain="billing",
                adapter_kind="connected_github",
            )
            s.add(proj)
            s.commit()
            ws_id, proj_id, inst_pk = ws.id, proj.id, inst.id

        def _post_wh(event: str, delivery: str, body: dict[str, Any]) -> Any:
            if event == "workflow_run":
                body["workflow_run"].setdefault("path", ".github/workflows/impacttrace-verify.yml")
            raw = json.dumps(body).encode("utf-8")
            return client.post(
                "/v1/webhooks/github",
                content=raw,
                headers={
                    "X-GitHub-Event": event,
                    "X-GitHub-Delivery": delivery,
                    "X-Hub-Signature-256": _sign(raw),
                },
            )

        # PR acknowledgement has no GitHub API round trip. The worker enriches it.
        head_a = "1" * 40
        r_pr = _post_wh("pull_request", "del-a1", {
            "action": "opened",
            "installation": {"id": INST_ID},
            "repository": {"id": REPO_ID, "full_name": REPO_NAME},
            "pull_request": {
                "number": 12,
                "base": {"sha": "0" * 40, "repo": {"id": REPO_ID, "fork": False}},
                "head": {"sha": head_a, "repo": {"id": REPO_ID, "fork": False}},
            },
        })
        assert r_pr.status_code == 202
        run_a = r_pr.json()["run_id"]
        assert process_one_job(
            app.state.session_factory, worker_id="enricher", artifact_store=app.state.artifact_store,
            model_adapter=DisabledModelAdapter(), github_client=gh_client,
        )
        with app.state.session_factory() as s:
            row = s.get(InvestigationRun, run_a)
            assert row is not None
            assert row.diff_context_json["changed_files"][0]["filename"] == "billing/defaults.py"

        # An unrelated CI failure must not bind or complete this investigation.
        unrelated = _post_wh("workflow_run", "unrelated-ci", {
            "action": "completed",
            "installation": {"id": INST_ID},
            "repository": {"id": REPO_ID, "full_name": REPO_NAME},
            "workflow_run": {"id": 9999, "run_attempt": 1, "head_sha": head_a, "conclusion": "failure"},
        })
        assert unrelated.json()["status"] == "ignored_unrelated_workflow"
        wrong_pin = _post_wh("workflow_run", "wrong-workflow-pin", {
            "action": "completed",
            "installation": {"id": INST_ID},
            "repository": {"id": REPO_ID, "full_name": REPO_NAME},
            "workflow_run": {"id": 9998, "run_attempt": 1, "head_sha": head_a, "conclusion": "failure"},
        })
        assert wrong_pin.json()["status"] == "ignored_unrelated_workflow"
        with app.state.session_factory() as session:
            investigation = session.get(InvestigationRun, run_a)
            assert investigation.actions_run_id is None
            assert investigation.phase != "complete"

        # Approved workflow failure marks run inconclusive + queues check outbox.
        r_wf_fail = _post_wh("workflow_run", "del-a2", {
            "action": "completed",
            "installation": {"id": INST_ID},
            "repository": {"id": REPO_ID, "full_name": REPO_NAME},
            "workflow_run": {"id": 3331, "run_attempt": 1, "head_sha": head_a, "conclusion": "failure"},
        })
        assert r_wf_fail.status_code == 202
        assert r_wf_fail.json()["run_id"] == run_a

        # Order B: workflow_run arrives BEFORE PR webhook -> converges to SAME run!
        head_b = "2" * 40
        r_wf_first = _post_wh("workflow_run", "del-b1", {
            "action": "completed",
            "installation": {"id": INST_ID},
            "repository": {"id": REPO_ID, "full_name": REPO_NAME},
            "workflow_run": {"id": 3332, "run_attempt": 1, "head_sha": head_b, "base_sha": "0" * 40, "conclusion": "success"},
        })
        assert r_wf_first.status_code == 202
        run_b = r_wf_first.json()["run_id"]
        r_pr_second = _post_wh("pull_request", "del-b2", {
            "action": "opened",
            "installation": {"id": INST_ID},
            "repository": {"id": REPO_ID, "full_name": REPO_NAME},
            "pull_request": {
                "number": 14,
                "base": {"sha": "0" * 40, "repo": {"id": REPO_ID, "fork": False}},
                "head": {"sha": head_b, "repo": {"id": REPO_ID, "fork": True}},
            },
        })
        assert r_pr_second.status_code == 202
        assert r_pr_second.json()["run_id"] == run_b  # Converged!
        with app.state.session_factory() as s:
            rb = s.get(InvestigationRun, run_b)
            assert rb is not None and rb.is_fork is True and rb.enforcement_mode is False

        # PR closed cancels run_b cleanly
        assert _post_wh("pull_request", "del-b3", {
            "action": "closed",
            "installation": {"id": INST_ID},
            "repository": {"id": REPO_ID, "full_name": REPO_NAME},
            "pull_request": {"number": 14},
        }).status_code == 202
        with app.state.session_factory() as s:
            rb = s.get(InvestigationRun, run_b)
            assert rb is not None and rb.phase == "cancelled"

        # Drain workflow-fail outbox entry from run_a BEFORE inserting run_c so run_c's retry test is isolated.
        with app.state.session_factory() as s:
            publish_pending_outbox(s, gh_client)

        # Test durable publisher: transient 502 retry + check_run_id persistence + PATCH update!
        sample_report = json.loads(Path("packages/contracts/examples/checkout_regression_report.v1.json").read_text(encoding="utf-8"))
        head_c = "3" * 40
        with app.state.session_factory() as s:
            run_c = InvestigationRun(
                workspace_id=ws_id,
                project_id=proj_id,
                repository_name=REPO_NAME,
                pull_request_number=15,
                provenance="connected_pull_request",
                phase="complete",
                decision="block",
                decision_label="Blocked",
                base_revision="0" * 40,
                candidate_revision=head_c,
                policy_digest="sha256:" + "0" * 64,
                fixture_digest="sha256:" + "0" * 64,
                is_fork=True,  # Fork PR MUST be capped to action_required!
                enforcement_mode=False,
                report_json=sample_report,
            )
            s.add(run_c)
            s.flush()
            out_c = PublicationOutbox(
                workspace_id=ws_id,
                run_id=run_c.id,
                tested_revision=head_c,
                destination="github_check",
                report_version=1,
                payload_json={},
                status="pending",
            )
            s.add(out_c)
            s.commit()
            out_c_id, run_c_id = out_c.id, run_c.id

        # Simulate transient 502 -> fails with backoff, no crash
        gh.fail_next_check = True
        with app.state.session_factory() as s:
            res1 = publish_pending_outbox(s, gh_client)
            assert any(r["id"] == out_c_id and r["status"] == "failed" for r in res1)
            row = s.get(PublicationOutbox, out_c_id)
            assert row is not None
            row.next_retry_at = datetime.now(UTC) - timedelta(seconds=1)
            s.commit()

        # Retry succeeds, persists check ID + URL, and caps fork PR conclusion to action_required!
        with app.state.session_factory() as s:
            res2 = publish_pending_outbox(s, gh_client)
            assert any(r["id"] == out_c_id and r["status"] == "published" for r in res2)
            row = s.get(PublicationOutbox, out_c_id)
            assert row is not None and row.provider_check_id is not None and row.provider_check_id.isdigit()
            cid = row.provider_check_id
            assert f"/{REPO_NAME}/runs/{cid}" in (row.github_check_url or "")
            # Confirm fork conclusion was capped at action_required (NOT failure!)
            last_post = [c for c in gh.check_calls if c["method"] == "POST"][-1]
            assert last_post["payload"]["conclusion"] == "action_required"

            # Now test re-publish with existing_check_run_id uses PATCH!
            row.status = "pending"
            s.commit()
        with app.state.session_factory() as s:
            publish_pending_outbox(s, gh_client)
            assert any(c["method"] == "PATCH" and c["path"].endswith(f"/{cid}") for c in gh.check_calls)

            # Test revoked installation suppresses publication!
            inst = s.get(GitHubInstallation, inst_pk)
            assert inst is not None
            inst.active = False
            out_rev = PublicationOutbox(
                workspace_id=ws_id,
                run_id=run_c_id,
                tested_revision=head_c,
                destination="github_check",
                report_version=2,
                payload_json={},
                status="pending",
            )
            s.add(out_rev)
            s.commit()
            rev_id = out_rev.id
        with app.state.session_factory() as s:
            publish_pending_outbox(s, gh_client)
            assert s.get(PublicationOutbox, rev_id).status == "superseded"  # type: ignore[union-attr]


def test_isolated_demo_sessions_do_not_interfere(tmp_path: Path) -> None:
    gh = _FakeGitHub()
    app, _ = _build_app(tmp_path, gh, execution_mode="controlled_local")
    with TestClient(app) as client:
        ra = client.post("/v1/demo/start", headers={"X-Demo-Session": "session-a"}, json={"execute_synchronously": False})
        rb = client.post("/v1/demo/start", headers={"X-Demo-Session": "session-b"}, json={"execute_synchronously": False})
        assert ra.status_code == 202 and rb.status_code == 202
        id_a, id_b = ra.json()["run_id"], rb.json()["run_id"]

        # Reset session A only -> session B run still exists!
        r_reset = client.post("/v1/demo/reset", headers={"X-Demo-Session": "session-a"})
        assert r_reset.status_code == 200 and r_reset.json()["deleted_runs"] == 1
        with app.state.session_factory() as s:
            assert s.get(InvestigationRun, id_a) is None
            assert s.get(InvestigationRun, id_b) is not None
