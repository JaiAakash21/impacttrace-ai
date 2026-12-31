"""PostgreSQL/SQLite durable job queue with expiring leases, heartbeats, and fencing tokens."""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session, attributes

from db.models import InvestigationRun, Job, RunEvent


class StaleLeaseError(RuntimeError):
    """Raised when a worker attempts to commit with an expired or superseded fencing token."""


def _utcnow() -> datetime:
    return datetime.now(UTC)


def append_run_event(
    session: Session,
    run: InvestigationRun,
    *,
    event_type: str,
    stage: str,
    summary: str,
    payload: dict[str, Any] | None = None,
) -> RunEvent:
    next_seq = session.scalar(
        update(InvestigationRun)
        .where(InvestigationRun.id == run.id)
        .values(last_event_seq=InvestigationRun.last_event_seq + 1)
        .returning(InvestigationRun.last_event_seq)
        .execution_options(synchronize_session=False)
    )
    if next_seq is None:
        raise ValueError("Cannot append an event to a missing run")
    attributes.set_committed_value(run, "last_event_seq", next_seq)
    evt = RunEvent(
        workspace_id=run.workspace_id,
        run_id=run.id,
        sequence=next_seq,
        event_type=event_type,
        stage=stage,
        summary=summary,
        payload_json=payload or {},
    )
    session.add(evt)
    return evt


def enqueue_stage_job(
    session: Session,
    run: InvestigationRun,
    stage: str,
    *,
    shard: int = 0,
    payload: dict[str, Any] | None = None,
    delay_seconds: float = 0.0,
    max_attempts: int = 3,
) -> Job:
    existing = session.scalar(
        select(Job).where(Job.run_id == run.id, Job.stage == stage, Job.shard == shard)
    )
    if existing is not None:
        return existing
    job = Job(
        workspace_id=run.workspace_id,
        project_id=run.project_id,
        run_id=run.id,
        stage=stage,
        shard=shard,
        status="queued",
        payload_json=payload or {},
        max_attempts=max_attempts,
        next_eligible_at=_utcnow() + timedelta(seconds=delay_seconds),
    )
    session.add(job)
    return job


def claim_next_job(
    session: Session,
    *,
    worker_id: str,
    lease_seconds: int = 60,
    max_concurrency_per_repo: int = 1,
) -> tuple[Job, int] | None:
    """Atomically claim one eligible queued job or reclaim one expired lease."""
    now = _utcnow()
    # Count active leased jobs per project to enforce concurrency limits.
    active_counts = dict(
        session.execute(
            select(Job.project_id, func.count(Job.id))
            .where(Job.status == "leased", Job.lease_expires_at > now)
            .group_by(Job.project_id)
        ).all()
    )

    candidates = session.scalars(
        select(Job)
        .where(
            or_(
                (Job.status == "queued") & (Job.next_eligible_at <= now),
                (Job.status == "leased") & (Job.lease_expires_at <= now),
            )
        )
        .order_by(Job.next_eligible_at.asc(), Job.created_at.asc())
        .limit(20)
    ).all()

    for cand in candidates:
        if active_counts.get(cand.project_id, 0) >= max_concurrency_per_repo and cand.status == "queued":
            continue
        old_token = cand.fencing_token
        old_status = cand.status
        new_token = old_token + 1
        lease_exp = now + timedelta(seconds=lease_seconds)
        res = session.execute(
            update(Job)
            .execution_options(synchronize_session="fetch")
            .where(
                Job.id == cand.id,
                Job.status == old_status,
                Job.fencing_token == old_token,
                # A failed CAS rolls back and expires ORM candidates. A later
                # candidate may refresh to a peer's newly leased row, so its
                # eligibility must be checked again in the atomic UPDATE.
                or_(
                    (Job.status == "queued") & (Job.next_eligible_at <= now),
                    (Job.status == "leased") & (Job.lease_expires_at <= now),
                ),
            )
            .values(
                status="leased",
                lease_owner=worker_id,
                fencing_token=new_token,
                lease_expires_at=lease_exp,
                heartbeat_at=now,
                attempt_count=Job.attempt_count + 1,
                updated_at=now,
            )
        )
        if res.rowcount == 1:
            session.commit()
            refreshed = session.get(Job, cand.id)
            if refreshed is not None:
                return refreshed, new_token
        session.rollback()
    return None


def heartbeat_job(
    session: Session,
    *,
    job_id: str,
    worker_id: str,
    fencing_token: int,
    lease_seconds: int = 60,
) -> bool:
    now = _utcnow()
    res = session.execute(
        update(Job)
        .where(
            Job.id == job_id,
            Job.status == "leased",
            Job.lease_owner == worker_id,
            Job.fencing_token == fencing_token,
        )
        .values(
            heartbeat_at=now,
            lease_expires_at=now + timedelta(seconds=lease_seconds),
            updated_at=now,
        )
    )
    session.commit()
    return res.rowcount == 1


def assert_lease_held(session: Session, *, job_id: str, fencing_token: int) -> Job:
    job = session.get(Job, job_id)
    if job is None or job.status != "leased" or job.fencing_token != fencing_token:
        raise StaleLeaseError(
            f"Worker lease rejected for job {job_id}: expected token {fencing_token}, "
            f"current status={job.status if job else 'missing'}, token={job.fencing_token if job else 'n/a'}."
        )
    return job


def mark_job_completed(session: Session, *, job_id: str, fencing_token: int) -> None:
    now = _utcnow()
    res = session.execute(
        update(Job)
        .where(Job.id == job_id, Job.status == "leased", Job.fencing_token == fencing_token)
        .values(status="completed", lease_expires_at=None, updated_at=now)
    )
    if res.rowcount != 1:
        raise StaleLeaseError(f"Cannot complete job {job_id}: fencing token {fencing_token} is stale.")


def reschedule_or_fail_job(
    session: Session,
    *,
    job_id: str,
    fencing_token: int,
    error_message: str,
) -> str:
    """Retry with bounded exponential backoff + jitter, or mark permanently failed."""
    job = assert_lease_held(session, job_id=job_id, fencing_token=fencing_token)
    now = _utcnow()
    job.last_error = error_message[:2000]
    job.updated_at = now
    if job.attempt_count < job.max_attempts:
        backoff = min(30.0, (2 ** job.attempt_count) + random.uniform(0.0, 0.5))
        job.status = "queued"
        job.lease_owner = None
        job.lease_expires_at = None
        job.next_eligible_at = now + timedelta(seconds=backoff)
        return "requeued"
    job.status = "failed"
    job.lease_expires_at = None
    return "failed"
