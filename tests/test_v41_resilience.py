"""V4.1 §5 resilience tests: concurrency, lease heartbeat renewal, fencing, cancellation, and outbox recovery."""

from __future__ import annotations

import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy.sql.dml import Update

from apps.worker.orchestrator import process_one_job
from apps.worker.queue import (
    StaleLeaseError,
    append_run_event,
    assert_lease_held,
    claim_next_job,
    enqueue_stage_job,
    heartbeat_job,
    mark_job_completed,
    reschedule_or_fail_job,
)
from db import create_db_engine, create_session_factory
from db.models import InvestigationRun, Job, Policy, PolicyRevision, Project, RunEvent
from db.repositories.seed import DEMO_WORKSPACE_ID, seed_demo_workspace
from db.session import Base
from packages.agents import DisabledModelAdapter
from packages.contracts.models import Policy as PolicyContract
from packages.contracts.models import RuleApprovalStatus, RuleSpec
from packages.evidence import LocalArtifactStore


def _make_run(sf: Any, proj_id: str, repo_name: str, *, adapter_kind: str = "connected_github") -> str:
    with sf() as s:
        run = InvestigationRun(
            workspace_id=DEMO_WORKSPACE_ID,
            project_id=proj_id,
            repository_name=repo_name,
            adapter_kind=adapter_kind,
            provenance="connected_pull_request" if adapter_kind == "connected_github" else "controlled_execution",
            phase="queued",
            base_revision="1" * 40,
            candidate_revision="2" * 40,
            policy_digest="sha256:" + "0" * 64,
            fixture_digest="sha256:" + "0" * 64,
            required_repeats=2,
        )
        s.add(run)
        s.flush()
        enqueue_stage_job(s, run, "discovery")
        s.commit()
        return run.id


def test_lease_heartbeat_renewal_prevents_steal_and_reclaim_fences_stale_worker(tmp_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{(tmp_path / 'lease.db').as_posix()}")
    Base.metadata.create_all(bind=engine)
    sf = create_session_factory(engine)
    with sf() as s:
        seed_demo_workspace(s)
        proj = s.query(Project).filter_by(workspace_id=DEMO_WORKSPACE_ID, slug="commerce").first()
        assert proj is not None
        proj_id, repo_name = proj.id, proj.repository_name
    run_id = _make_run(sf, proj_id, repo_name)

    # 1. Worker A claims with short 1-second lease and actively renews past the original expiry!
    with sf() as s:
        claimed_a = claim_next_job(s, worker_id="worker-a", lease_seconds=1)
        assert claimed_a is not None
        job_a, tok_a = claimed_a
        assert tok_a == 1

    time.sleep(0.6)
    with sf() as s:
        renewed = heartbeat_job(s, job_id=job_a.id, worker_id="worker-a", fencing_token=tok_a, lease_seconds=3)
        assert renewed is True

    time.sleep(0.7)  # Past original 1s lease, but still within renewed 3s window!
    with sf() as s:
        steal = claim_next_job(s, worker_id="worker-b", lease_seconds=10)
        assert steal is None, "Worker B must NOT steal a job whose lease is actively heartbeated!"

    # 2. Simulate worker-a death by expiring the lease -> Worker B reclaims with token 2!
    with sf() as s:
        j = s.get(Job, job_a.id)
        assert j is not None
        j.lease_expires_at = datetime.now(UTC) - timedelta(seconds=5)
        s.commit()

    with sf() as s:
        reclaimed = claim_next_job(s, worker_id="worker-b", lease_seconds=30)
        assert reclaimed is not None
        job_b, tok_b = reclaimed
        assert job_b.id == job_a.id
        assert tok_b == 2

    # 3. Stale Worker A attempts assert/complete/retry with token 1 -> StaleLeaseError!
    with sf() as s:
        try:
            assert_lease_held(s, job_id=job_a.id, fencing_token=tok_a)
            raise AssertionError("Expected StaleLeaseError on assert_lease_held")
        except StaleLeaseError:
            pass
        try:
            mark_job_completed(s, job_id=job_a.id, fencing_token=tok_a)
            raise AssertionError("Expected StaleLeaseError on mark_job_completed")
        except StaleLeaseError:
            pass
        try:
            reschedule_or_fail_job(s, job_id=job_a.id, fencing_token=tok_a, error_message="stale")
            raise AssertionError("Expected StaleLeaseError on reschedule_or_fail_job")
        except StaleLeaseError:
            pass

    # Worker B with valid token 2 completes cleanly!
    with sf() as s:
        mark_job_completed(s, job_id=job_b.id, fencing_token=tok_b)
        s.commit()
        final_j = s.get(Job, job_b.id)
        assert final_j is not None and final_j.status == "completed"
        assert s.get(InvestigationRun, run_id) is not None


def test_stale_run_instances_allocate_distinct_event_sequences(tmp_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{(tmp_path / 'events.db').as_posix()}")
    Base.metadata.create_all(bind=engine)
    sf = create_session_factory(engine)
    with sf() as session:
        seed_demo_workspace(session)
        project = session.query(Project).filter_by(workspace_id=DEMO_WORKSPACE_ID, slug="commerce").one()
        project_id, repository = project.id, project.repository_name
    run_id = _make_run(sf, project_id, repository)
    with sf() as first, sf() as second:
        first_run = first.get(InvestigationRun, run_id)
        stale_run = second.get(InvestigationRun, run_id)
        append_run_event(first, first_run, event_type="first", stage="discovery", summary="First writer")
        first.commit()
        append_run_event(second, stale_run, event_type="second", stage="discovery", summary="Stale writer")
        second.commit()
    with sf() as session:
        events = session.query(RunEvent).filter_by(run_id=run_id).order_by(RunEvent.sequence).all()
        assert [event.sequence for event in events] == [1, 2]
        assert session.get(InvestigationRun, run_id).last_event_seq == 2


def test_refreshed_candidate_cannot_steal_a_peers_unexpired_lease(tmp_path: Path, monkeypatch) -> None:
    engine = create_db_engine(f"sqlite:///{(tmp_path / 'claim-race.db').as_posix()}")
    Base.metadata.create_all(bind=engine)
    sf = create_session_factory(engine)
    with sf() as session:
        seed_demo_workspace(session)
        project = session.query(Project).filter_by(workspace_id=DEMO_WORKSPACE_ID, slug="commerce").one()
        project_id, repository = project.id, project.repository_name
    _make_run(sf, project_id, repository)
    _make_run(sf, project_id, repository)
    with sf() as claimant:
        execute = claimant.execute
        injected = False

        def race(statement, *args, **kwargs):
            nonlocal injected
            if isinstance(statement, Update) and not injected:
                injected = True
                # Both candidates were selected before a peer won their leases.
                # The first failed CAS expires the remaining ORM candidate.
                with sf() as peer:
                    assert claim_next_job(peer, worker_id="peer", max_concurrency_per_repo=2)
                    assert claim_next_job(peer, worker_id="peer", max_concurrency_per_repo=2)
            return execute(statement, *args, **kwargs)

        monkeypatch.setattr(claimant, "execute", race)
        assert claim_next_job(claimant, worker_id="late", max_concurrency_per_repo=2) is None
    with sf() as session:
        jobs = session.query(Job).all()
        assert len(jobs) == 2
        assert all(job.lease_owner == "peer" and job.fencing_token == 1 for job in jobs)


def test_concurrent_workers_and_mid_run_cancellation(tmp_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{(tmp_path / 'conc.db').as_posix()}")
    Base.metadata.create_all(bind=engine)
    sf = create_session_factory(engine)
    with sf() as s:
        seed_demo_workspace(s)
        base_proj = s.query(Project).filter_by(workspace_id=DEMO_WORKSPACE_ID, slug="commerce").first()
        assert base_proj is not None
        # Create 3 distinct projects so repo-concurrency=1 lets workers run concurrently across repos.
        run_ids: list[str] = []
        for idx in range(3):
            p = Project(
                workspace_id=DEMO_WORKSPACE_ID,
                slug=f"svc-{idx}",
                name=f"Svc {idx}",
                repository_name=f"acme/svc-{idx}",
                adapter_kind="connected_github",
            )
            s.add(p)
            s.flush()
            r = InvestigationRun(
                workspace_id=DEMO_WORKSPACE_ID,
                project_id=p.id,
                repository_name=p.repository_name,
                adapter_kind="connected_github",
                provenance="connected_pull_request",
                phase="queued",
                base_revision="1" * 40,
                candidate_revision="2" * 40,
                policy_digest="sha256:" + "0" * 64,
                fixture_digest="sha256:" + "0" * 64,
                required_repeats=2,
            )
            s.add(r)
            s.flush()
            enqueue_stage_job(s, r, "discovery")
            run_ids.append(r.id)
        s.commit()

    store = LocalArtifactStore(tmp_path / "store")
    adapter = DisabledModelAdapter()

    # Cancel run 0 right away so it halts before replay.
    with sf() as s:
        r0 = s.get(InvestigationRun, run_ids[0])
        assert r0 is not None
        r0.cancel_requested = True
        r0.cancel_reason = "Operator cancelled"
        s.commit()

    def _worker_loop(wid: str) -> None:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            worked = process_one_job(
                sf,
                worker_id=wid,
                artifact_store=store,
                model_adapter=adapter,
                max_concurrency_per_repo=1,
            )
            if not worked:
                with sf() as session:
                    pending = session.query(Job).filter(Job.status.in_(["queued", "leased"])).count()
                if pending == 0:
                    return
                # A peer can own work or a transient retry can be scheduled.
                # Match the real daemon's polling instead of treating idle as completion.
                time.sleep(0.02)

    t1 = threading.Thread(target=_worker_loop, args=("w1",))
    t2 = threading.Thread(target=_worker_loop, args=("w2",))
    t1.start()
    t2.start()
    t1.join(timeout=35)
    t2.join(timeout=35)
    assert not t1.is_alive() and not t2.is_alive(), "Workers did not finish within the test deadline"

    with sf() as s:
        r0 = s.get(InvestigationRun, run_ids[0])
        assert r0 is not None and r0.phase == "cancelled"
        for rid in run_ids[1:]:
            rx = s.get(InvestigationRun, rid)
            assert rx is not None and rx.phase == "awaiting_evidence"
            # No duplicate jobs per stage!
            stages = [j.stage for j in s.query(Job).filter_by(run_id=rid).all()]
            assert len(stages) == len(set(stages))


def test_approved_policy_revision_binds_next_run_digest(tmp_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{(tmp_path / 'pol.db').as_posix()}")
    Base.metadata.create_all(bind=engine)
    sf = create_session_factory(engine)
    with sf() as s:
        seed_demo_workspace(s)
        proj = s.query(Project).filter_by(workspace_id=DEMO_WORKSPACE_ID, slug="commerce").first()
        assert proj is not None
        rules = [
            RuleSpec(
                id="R1",
                revision="2.0.0",
                title="Strict method check",
                description="Approved rule v2",
                approval_status=RuleApprovalStatus.APPROVED,
                approved_by="owner@acme.dev",
                evaluator_kind="field_equals",
                config={"expected_fact_key": "method", "observed_field_path": "obs.method"},
            )
        ]
        pol_c = PolicyContract(
            id="pol-v2",
            project_id=proj.id,
            version="2.0.0",
            rules=rules,
            approved_by="owner@acme.dev",
            approved_at=datetime.now(UTC),
            content_digest=PolicyContract.compute_digest("2.0.0", rules),
        )
        p_row = Policy(
            id="pol-v2",
            workspace_id=DEMO_WORKSPACE_ID,
            project_id=proj.id,
            slug="strict-v2",
            name="Strict V2",
            current_version="2.0.0",
        )
        s.add(p_row)
        s.flush()
        rev = PolicyRevision(
            workspace_id=DEMO_WORKSPACE_ID,
            policy_id=p_row.id,
            version="2.0.0",
            status="approved",
            rules_json=[r.model_dump(mode="json") for r in rules],
            content_digest=pol_c.content_digest,
            approved_by="owner@acme.dev",
            approved_at=datetime.now(UTC),
        )
        s.add(rev)
        s.commit()

    from apps.api.auth import AuthContext
    from apps.api.main import _create_run_record
    from apps.api.schemas import CreateRunRequest

    with sf() as s:
        proj = s.query(Project).filter_by(workspace_id=DEMO_WORKSPACE_ID, slug="commerce").first()
        assert proj is not None
        ctx = AuthContext(
            user_id="usr_test",
            email="owner@acme.dev",
            name="Owner",
            workspace_id=DEMO_WORKSPACE_ID,
            role="operator",
        )
        run = _create_run_record(
            s,
            ctx=ctx,
            project=proj,
            req=CreateRunRequest(
                project_id="commerce",
                base_revision="v1",
                candidate_revision="v2",
                policy_revision="2.0.0",
            ),
            provenance="controlled_execution",
        )
        s.commit()
        assert run.policy_digest == pol_c.content_digest
