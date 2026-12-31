"""Resolve a coordinator run before a trusted Actions job starts replay."""
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from apps.api.services.ingestion import IngestionError
from db.models import Fixture, GitHubInstallation, InvestigationRun, PolicyRevision, Repository
from packages.github.manifest import parse_repo_config_yaml
from packages.github.oidc import OidcVerificationError, verify_github_oidc_token


class RunnerContextRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    repository: str
    repository_id: str = Field(pattern=r"^[0-9]+$")
    base_sha: str = Field(pattern=r"^[0-9a-f]{40}$")
    head_sha: str = Field(pattern=r"^[0-9a-f]{40}$")
    actions_run_id: str
    actions_run_attempt: str = "1"
    pull_request_number: int | None = None
    run_id: str | None = None


def resolve_runner_context(session, body, token, settings, github, public_key=None) -> dict[str, Any]:
    repo = session.scalar(select(Repository).where(
        Repository.full_name == body.repository,
        Repository.github_repo_id == int(body.repository_id),
        Repository.active.is_(True),
    ))
    if repo is None:
        raise IngestionError(404, "REPOSITORY_NOT_REGISTERED", "Register the repository before starting Actions.")
    inst = session.get(GitHubInstallation, repo.installation_id)
    if inst is None or not inst.active or inst.removed_at or inst.workspace_id != repo.workspace_id:
        raise IngestionError(403, "INSTALLATION_INACTIVE", "The App installation is inactive.")
    query = select(InvestigationRun).where(
        InvestigationRun.workspace_id == repo.workspace_id,
        InvestigationRun.repository_name == repo.full_name,
        InvestigationRun.base_revision == body.base_sha,
        InvestigationRun.candidate_revision == body.head_sha,
        InvestigationRun.provenance == "connected_pull_request",
        InvestigationRun.phase.notin_(["complete", "cancelled", "superseded", "system_error"]),
    )
    if body.run_id:
        query = query.where(InvestigationRun.id == body.run_id)
    if body.pull_request_number is not None:
        query = query.where(InvestigationRun.pull_request_number == body.pull_request_number)
    run = session.scalar(query.order_by(InvestigationRun.created_at.desc()).with_for_update())
    if run is None:
        raise IngestionError(409, "WAITING_FOR_RUN", "The PR webhook has not registered this revision yet. Retry.")
    if run.cancel_requested or run.superseded_by_run_id:
        raise IngestionError(409, "STALE_RUN", "This run is cancelled or superseded.")
    if run.phase in {"queued", "discovery", "impact_mapping", "probe_design"}:
        raise IngestionError(409, "WAITING_FOR_ANALYSIS", "Wait for bounded analysis before replay.")
    workflow = run.approved_workflow_ref
    if not workflow and repo.trusted_workflow_path and repo.trusted_workflow_sha:
        workflow = f"{repo.full_name}/{repo.trusted_workflow_path}@{repo.trusted_workflow_sha}"
    pin = workflow.rsplit("@", 1)[-1] if workflow else ""
    if len(pin) != 40 or any(c not in "0123456789abcdef" for c in pin):
        raise IngestionError(409, "WORKFLOW_NOT_APPROVED", "Approve the trusted workflow revision before replay.")
    try:
        claims = verify_github_oidc_token(
            token, expected_issuer=settings.github_oidc_issuer,
            expected_audience=settings.github_oidc_audience,
            expected_repository=repo.full_name, expected_repository_id=body.repository_id,
            expected_workflow_ref_prefix=workflow, expected_run_id=body.actions_run_id,
            expected_run_attempt=body.actions_run_attempt, require_jti=True,
            public_key_pem=public_key,
        )
    except OidcVerificationError as error:
        raise IngestionError(403, "OIDC_VERIFICATION_FAILED", str(error)) from error
    merge_sha = None
    if body.pull_request_number is not None and github.is_configured:
        pr = github.get_pull_request(installation_id=inst.installation_id,
            repository_full_name=repo.full_name, pull_number=body.pull_request_number)
        if pr["head"]["sha"] != body.head_sha or pr["base"]["sha"] != body.base_sha or pr["state"] != "open":
            raise IngestionError(409, "PR_MOVED", "The live PR no longer matches the requested revisions.")
        merge_sha = pr.get("merge_commit_sha")
    if claims.sha != body.head_sha and (not merge_sha or claims.sha != merge_sha):
        raise IngestionError(403, "SHA_MISMATCH", "The token does not identify this head or its verified merge.")
    if run.actions_run_id and (run.actions_run_id != claims.run_id or run.actions_run_attempt != claims.run_attempt):
        raise IngestionError(409, "ACTIONS_BINDING_CONFLICT", "Another Actions attempt is already bound to this run.")
    if not run.consumer_revisions_json:
        manifest_file = github.get_repository_file(
            installation_id=inst.installation_id, repository_full_name=repo.full_name,
            path=".impacttrace/config.yaml", ref=run.base_revision)
        if manifest_file is None:
            raise IngestionError(409, "MANIFEST_MISSING", "The approved base revision has no manifest.")
        manifest = parse_repo_config_yaml(manifest_file[0])
        pins = {consumer.id: consumer.pinned_revision for consumer in manifest.consumers}
        if not pins or not all(pins.values()):
            raise IngestionError(409, "CONSUMER_PIN_MISSING", "Pin every consumer revision in the base manifest.")
        if any(consumer.repository != repo.full_name for consumer in manifest.consumers):
            raise IngestionError(409, "EXTERNAL_CONSUMER_UNSUPPORTED", "Register an approved adapter for external consumer repositories.")
        run.consumer_revisions_json = pins
    run.actions_run_id = claims.run_id
    run.actions_run_attempt = claims.run_attempt
    run.merge_sha = merge_sha
    workflow_sha = str(claims.raw_claims.get("job_workflow_sha") or claims.raw_claims.get("workflow_sha") or workflow.rsplit("@", 1)[-1])
    if run.approved_harness_sha and run.approved_harness_sha != workflow_sha:
        raise IngestionError(403, "HARNESS_PIN_MISMATCH", "Reusable workflow differs from the approved harness.")
    run.approved_harness_sha = workflow_sha
    policy_row = session.get(PolicyRevision, run.policy_revision_id) if run.policy_revision_id else None
    fixture_row = session.get(Fixture, run.fixture_id) if run.fixture_id else None
    policy_data = None if policy_row is None else {
        "id": policy_row.policy_id, "project_id": run.project_id, "version": policy_row.version,
        "rules": policy_row.rules_json, "approved_by": policy_row.approved_by,
        "approved_at": policy_row.approved_at.isoformat() if policy_row.approved_at else None,
        "content_digest": policy_row.content_digest,
    }
    fixture_data = None if fixture_row is None else {
        "id": fixture_row.id, "project_id": run.project_id, "version": fixture_row.version,
        "frozen_clock": fixture_row.frozen_clock.isoformat(), "random_seed": fixture_row.random_seed,
        "currency": fixture_row.currency, "data": fixture_row.data_json,
        "content_digest": fixture_row.content_digest,
    }
    session.commit()
    return {
        "run_id": run.id, "workspace_id": run.workspace_id,
        "policy": policy_data, "fixture": fixture_data,
        "repository": repo.full_name, "repository_id": str(repo.github_repo_id),
        "base_sha": run.base_revision, "head_sha": run.candidate_revision,
        "merge_sha": run.merge_sha, "consumer_revisions": run.consumer_revisions_json,
        "policy_digest": run.policy_digest, "fixture_digest": run.fixture_digest,
        "harness_sha": run.approved_harness_sha,
        "required_repeats": run.required_repeats,
        "extra_probes": run.extra_probe_scenarios_json or [],
        "actions_run_id": claims.run_id, "actions_run_attempt": claims.run_attempt,
    }
