"""Durable GitHub Check Run publisher draining PublicationOutbox safely."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from db.models import (
    GitHubInstallation,
    InvestigationRun,
    PublicationOutbox,
    Repository,
)
from db.models import (
    Waiver as WaiverRow,
)
from packages.contracts.models import RunReport
from packages.github.app_client import GitHubAppClient, build_check_run_payload


def _utcnow() -> datetime:
    return datetime.now(UTC)


def publish_pending_outbox(
    session: Session,
    gh_client: GitHubAppClient,
    *,
    workspace_id: str | None = None,
    max_batch: int = 10,
    max_attempts: int = 5,
) -> list[dict[str, str]]:
    """Claim and publish pending GitHub Check Run outbox records.

    Revalidates active installation, repository access, current PR head,
    cancellation status, and waiver validity before calling GitHub.
    Updates existing check_run_id on retry to recover cleanly from ambiguous errors.
    """
    now = _utcnow()
    rows = session.scalars(
        select(PublicationOutbox)
        .where(
            PublicationOutbox.destination == "github_check",
            *([PublicationOutbox.workspace_id == workspace_id] if workspace_id else []),
            PublicationOutbox.status.in_(["pending", "failed"]),
            PublicationOutbox.attempt_count < max_attempts,
            or_(PublicationOutbox.next_retry_at.is_(None), PublicationOutbox.next_retry_at <= now),
            or_(PublicationOutbox.locked_until.is_(None), PublicationOutbox.locked_until <= now),
        )
        .order_by(PublicationOutbox.created_at.asc())
        .limit(max_batch)
        .with_for_update(skip_locked=True)
    ).all()

    results: list[dict[str, str]] = []
    for row in rows:
        run = session.get(InvestigationRun, row.run_id)
        if run is None or run.cancel_requested or run.phase == "cancelled":
            row.status = "superseded"
            row.last_error = "Run missing or cancelled."
            row.updated_at = now
            results.append({"id": row.id, "status": "superseded"})
            continue

        # Suppress publication if superseded by a newer PR head!
        if run.superseded_by_run_id:
            row.status = "superseded"
            row.last_error = f"Superseded by run {run.superseded_by_run_id}."
            row.updated_at = now
            results.append({"id": row.id, "status": "superseded"})
            continue

        newer = session.scalar(
            select(InvestigationRun).where(
                InvestigationRun.project_id == run.project_id,
                InvestigationRun.pull_request_number == run.pull_request_number,
                InvestigationRun.pull_request_number.is_not(None),
                InvestigationRun.id != run.id,
                InvestigationRun.created_at > run.created_at,
                InvestigationRun.candidate_revision != run.candidate_revision,
                InvestigationRun.phase.notin_(["cancelled", "superseded"]),
            )
        )
        if newer is not None:
            run.superseded_by_run_id = newer.id
            row.status = "superseded"
            row.last_error = f"Newer PR head active ({newer.candidate_revision[:12]})."
            row.updated_at = now
            results.append({"id": row.id, "status": "superseded"})
            continue

        repo = session.scalar(
            select(Repository).where(
                Repository.workspace_id == run.workspace_id,
                Repository.full_name == run.repository_name,
            )
        )
        if repo is None or not repo.active or repo.installation_id is None:
            row.status = "superseded"
            row.last_error = "Repository inactive or no longer connected."
            row.updated_at = now
            results.append({"id": row.id, "status": "superseded"})
            continue

        inst = session.get(GitHubInstallation, repo.installation_id)
        if inst is None or not inst.active or inst.removed_at is not None:
            row.status = "superseded"
            row.last_error = "GitHub App installation revoked or removed."
            row.updated_at = now
            results.append({"id": row.id, "status": "superseded"})
            continue

        # Revalidate payload with current waiver expiry & fork advisory safety!
        payload = dict(row.payload_json)
        if run.report_json:
            rep = RunReport.model_validate(run.report_json)
            expired_waivers = [
                w for w in session.scalars(
                    select(WaiverRow).where(
                        WaiverRow.workspace_id == run.workspace_id,
                        WaiverRow.project_id == run.project_id,
                        WaiverRow.candidate_digest == run.candidate_revision,
                    )
                ).all()
                if w.revoked_at is not None or (w.expires_at if w.expires_at.tzinfo else w.expires_at.replace(tzinfo=UTC)) <= now
            ]
            enforce = bool(repo.mode == "enforcement" and not run.is_fork)
            payload = build_check_run_payload(
                rep,
                head_sha=row.tested_revision,
                enforcement_mode=enforce,
                external_id=f"{run.id}:{row.report_version}",
            )
            if expired_waivers and payload.get("conclusion") == "success":
                payload["conclusion"] = "failure" if enforce else "action_required"
                payload["output"]["title"] = "Waiver expired — re-evaluation required"
        if run.is_fork and payload.get("conclusion") == "failure":
            # Restrict fork PRs to advisory mode initially.
            payload["conclusion"] = "action_required"

        row.attempt_count = int(row.attempt_count or 0) + 1
        row.locked_until = now + timedelta(seconds=60)
        try:
            resp = gh_client.publish_check_run(
                installation_id=inst.installation_id,
                repository_full_name=repo.full_name,
                payload=payload,
                existing_check_run_id=row.provider_check_id,
            )
            row.provider_check_id = str(resp.get("id") or row.provider_check_id or "")
            row.github_check_url = str(resp.get("html_url") or resp.get("details_url") or "")
            row.status = "published"
            row.last_error = None
            row.locked_until = None
            row.next_retry_at = None
            row.updated_at = _utcnow()
            results.append({"id": row.id, "status": "published", "check_id": row.provider_check_id})
        except Exception as exc:  # noqa: BLE001
            backoff_s = min(300, 2 ** row.attempt_count)
            row.status = "failed"
            row.last_error = str(exc)[:1000]
            row.locked_until = None
            row.next_retry_at = _utcnow() + timedelta(seconds=backoff_s)
            row.updated_at = _utcnow()
            results.append({"id": row.id, "status": "failed", "error": row.last_error})

    session.commit()
    return results
