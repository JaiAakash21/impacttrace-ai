"""Tests for fixture API, approved-policy pinning, artifact retrieval, and PostgreSQL storage."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from apps.api.auth import AuthContext, create_session_token
from apps.api.config import ApiSettings
from apps.api.main import _create_run_record, create_app
from apps.api.schemas import CreateRunRequest
from db import create_db_engine
from db.models import (
    AuditLog,
    EvidenceArtifact,
    Policy,
    PolicyRevision,
    Project,
    User,
    Workspace,
    WorkspaceMembership,
)
from db.session import Base
from packages.agents import DisabledModelAdapter
from packages.contracts.models import (
    FixtureSnapshot,
    RuleApprovalStatus,
    RuleSpec,
)
from packages.contracts.models import (
    Policy as PolicyContract,
)
from packages.evidence import ArtifactStoreError, LocalArtifactStore, build_artifact_store


def _make_auth_headers(app, *, email: str, ws_slug: str, role: str) -> tuple[dict[str, str], str]:
    with app.state.session_factory() as s:
        ws = Workspace(slug=ws_slug, name=ws_slug.title(), is_demo=False)
        s.add(ws)
        s.flush()
        u = User(email=email, name=email, is_active=True)
        s.add(u)
        s.flush()
        s.add(WorkspaceMembership(workspace_id=ws.id, user_id=u.id, role=role, active=True))
        tok, _ = create_session_token(s, user_id=u.id, workspace_id=ws.id)
        s.commit()
        return {"Authorization": f"Bearer {tok}"}, ws.id


def test_fixtures_api_approved_policy_pinning_and_artifact_integrity(tmp_path: Path) -> None:
    store = LocalArtifactStore(tmp_path / "store")
    cfg = ApiSettings(
        database_url=f"sqlite:///{(tmp_path / 'fx.db').as_posix()}",
        execution_mode="connected_github",
        enable_demo_mode=False,
        allow_local_dev_login=False,
    )
    app = create_app(
        settings=cfg,
        artifact_store=store,
        model_adapter=DisabledModelAdapter(),
        auto_create_schema=True,
        auto_seed_demo=False,
    )
    with TestClient(app) as client:
        owner_hdr, ws_id = _make_auth_headers(app, email="owner@acme.dev", ws_slug="acme", role="owner")
        other_hdr, _other_ws = _make_auth_headers(app, email="other@evil.dev", ws_slug="evil", role="owner")
        with app.state.session_factory() as s:
            proj = Project(
                workspace_id=ws_id,
                slug="acme-repo",
                name="Acme Repo",
                repository_name="acme/repo",
                adapter_kind="connected_github",
                is_demo=False,
            )
            s.add(proj)
            s.commit()
            proj_id = proj.id

        clock = "2026-12-30T00:00:00Z"
        fx_data = {"basket_minor": 100000, "price_list_minor": {"standard": 5000, "express": 15000}}
        expected_digest = FixtureSnapshot.compute_digest(
            "1.0.0", datetime(2026, 12, 30, tzinfo=UTC), 42, "INR", fx_data
        )
        body = {
            "project_id": "acme-repo",
            "slug": "fixture-cart-v1",
            "version": "1.0.0",
            "frozen_clock": clock,
            "random_seed": 42,
            "currency": "INR",
            "data": fx_data,
            "expected_digest": expected_digest,
        }
        # Reject wrong expected_digest
        assert client.post("/v1/fixtures", headers=owner_hdr, json={**body, "expected_digest": "sha256:" + "0" * 64}).status_code == 422
        # Register cleanly + idempotent repeat + conflicting data rejected
        r1 = client.post("/v1/fixtures", headers=owner_hdr, json=body)
        assert r1.status_code == 201, r1.text
        assert r1.json()["content_digest"] == expected_digest
        r2 = client.post("/v1/fixtures", headers=owner_hdr, json=body)
        assert r2.status_code == 201 and r2.json()["status"] == "already_registered"
        r_conflict = client.post(
            "/v1/fixtures",
            headers=owner_hdr,
            json={**body, "expected_digest": None, "data": {**fx_data, "basket_minor": 999}},
        )
        assert r_conflict.status_code == 409
        # Cross-workspace list stays empty
        assert client.get("/v1/fixtures", headers=other_hdr).json()["items"] == []
        assert len(client.get("/v1/fixtures?project_id=acme-repo", headers=owner_hdr).json()["items"]) == 1

        # Draft policy revision must NOT be selected for connected_pull_request runs!
        with app.state.session_factory() as s:
            pol = Policy(workspace_id=ws_id, project_id=proj_id, slug="rules", name="Rules", current_version="1.0.0")
            s.add(pol)
            s.flush()
            rule = RuleSpec(
                id="R1",
                revision="1.0.0",
                title="Method",
                description="Method check",
                approval_status=RuleApprovalStatus.INFERRED,
                evaluator_kind="field_equals",
                config={"expected_fact_key": "m", "observed_field_path": "o.m"},
            )
            s.add(
                PolicyRevision(
                    workspace_id=ws_id,
                    policy_id=pol.id,
                    version="1.0.0",
                    status="draft",
                    rules_json=[rule.model_dump(mode="json")],
                    content_digest=PolicyContract.compute_digest("1.0.0", [rule]),
                )
            )
            s.flush()
            proj_row = s.get(Project, proj_id)
            assert proj_row is not None
            run = _create_run_record(
                s,
                ctx=AuthContext(user_id="gh", email="gh@local", name="GH", workspace_id=ws_id, role="operator"),
                project=proj_row,
                req=CreateRunRequest(project_id="acme-repo", base_revision="1" * 40, candidate_revision="2" * 40),
                provenance="connected_pull_request",
            )
            s.flush()
            assert run.policy_revision_id is None, "Draft policy must never bind to connected PR run!"
            assert run.fixture_digest == expected_digest

            # Store evidence artifact and verify authenticated retrieval + tamper rejection
            stored = store.put_json(f"{ws_id}/{run.id}/evidence.json", {"ok": True}, redact=True)
            art = EvidenceArtifact(
                workspace_id=ws_id,
                run_id=run.id,
                storage_backend=stored.backend,
                storage_key=stored.key,
                media_type=stored.media_type,
                sha256=stored.sha256,
                size_bytes=stored.size_bytes,
                redacted=True,
                retention_until=stored.retention_until,
            )
            s.add(art)
            s.commit()
            run_id, art_id, art_key, art_sha = run.id, art.id, stored.key, stored.sha256
            assert s.query(AuditLog).filter_by(workspace_id=ws_id, action="fixture_registered").count() == 1

        # Cross-workspace denied
        assert client.get(f"/v1/runs/{run_id}/artifacts/{art_id}", headers=other_hdr).status_code == 404
        # Owner gets validated bytes + digest headers
        ok_art = client.get(f"/v1/runs/{run_id}/artifacts/{art_id}", headers=owner_hdr)
        assert ok_art.status_code == 200
        assert ok_art.headers["X-Artifact-SHA256"] == art_sha
        # Tampering raises 409 integrity failure
        store.put_bytes(art_key, b'{"tampered": true}')
        assert client.get(f"/v1/runs/{run_id}/artifacts/{art_id}", headers=owner_hdr).status_code == 409


def test_postgres_artifact_store_rejects_sqlite(tmp_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{(tmp_path / 's.db').as_posix()}")
    Base.metadata.create_all(bind=engine)
    with pytest.raises(ArtifactStoreError, match="PostgreSQL"):
        build_artifact_store(backend="postgres", engine=engine, local_dir=tmp_path)


@pytest.mark.skipif(not os.getenv("TEST_POSTGRES_URL"), reason="TEST_POSTGRES_URL not configured")
def test_postgres_artifact_store_survives_engine_reconnect(tmp_path: Path) -> None:
    url = os.environ["TEST_POSTGRES_URL"]
    e1 = create_db_engine(url)
    store1 = build_artifact_store(backend="postgres", engine=e1, local_dir=tmp_path)
    payload = b'{"evidence":"durable-across-restart","count":20}\n'
    saved = store1.put_bytes("ws_test/run_test/bundle.json", payload, media_type="application/json")
    assert saved.backend == "postgres"
    e1.dispose()

    # Fresh engine simulating service restart / redeploy without any local disk!
    e2 = create_db_engine(url)
    store2 = build_artifact_store(backend="postgres", engine=e2, local_dir=tmp_path / "unused")
    loaded = store2.get_bytes(saved.key, expected_sha256=saved.sha256)
    assert loaded == payload
    with pytest.raises(ArtifactStoreError, match="Integrity check failed"):
        store2.get_bytes(saved.key, expected_sha256="sha256:" + "0" * 64)
    # Tamper directly in PostgreSQL table and confirm integrity check catches it.
    with e2.begin() as conn:
        conn.execute(text("UPDATE artifact_bodies SET body = :b WHERE key = :k"), {"b": b"corrupt", "k": saved.key})
    with pytest.raises(ArtifactStoreError, match="Integrity check failed"):
        store2.get_bytes(saved.key, expected_sha256=saved.sha256)
    assert store2.delete(saved.key) is True
    e2.dispose()
