# ImpactTrace AI — Runner Adapter & OIDC Handoff Contract (V4.1)

Connected repositories execute untrusted pull request code strictly inside their own
GitHub Actions environment. The ImpactTrace control plane **never** executes untrusted
repository code directly and **never** accepts a runner-submitted release verdict.

## Three-Job Trust Boundary

The caller pins the reusable workflow to an approved immutable commit.

0. **`prepare` job (`permissions: contents: read, id-token: write`)**:
   - Resolves its own reusable workflow SHA from GitHub OIDC and checks out that harness.
   - Calls `POST /v1/runner/context` before executing repository code.
   - Downloads the canonical run ID, frozen policy and fixture, and fixed consumer pins.

1. **`replay` job (`permissions: contents: read`)**:
   - No secrets, no coordinator tokens, no model API keys, no `id-token: write`.
   - Checks out `_base/`, `_head/`, `_consumer/` and the independently pinned `_harness/`.
   - The observer adapter is loaded from `_harness/`; configuration is approved on the base revision.
   - Executes two clean pairs (`repeat = 1, 2`) against the **same pinned consumer revision**.
   - Writes sanitized `EvidenceBundle` JSON (`evidence_bundle.v1.json`) and rejects empty output.
   - Uploads `impacttrace-evidence-<run_id>-<run_attempt>`.

2. **`handoff` job (`needs: replay`, `permissions: id-token: write`)**:
   - Downloads the sanitized artifact.
   - Requests a short-lived GitHub Actions OIDC token (`aud = impacttrace-ai`).
   - Sends `POST /v1/runner/artifacts` with `Authorization: Bearer <OIDC_JWT>`.
   - Fork PRs are restricted to advisory mode; check conclusions never auto-escalate to `failure`.

## Webhook ↔ Actions Bidirectional Handshake

Either event may arrive first:

- **Webhook arrives first** (`pull_request` `opened`/`synchronize`/`reopened`):
  Creates `InvestigationRun` in `awaiting_evidence`, pins `base_sha`, `head_sha`, `repository_id`,
  `installation_id`, `approved_workflow_ref`, `policy_digest`, and `fixture_digest`.
- **Actions `workflow_run` arrives first**:
  Stores the verified `actions_run_id` / `actions_run_attempt` binding on the matching
  `(repository, head_sha)` record; if the run does not exist yet, creates an awaiting record
  associated by `(repository_id, head_sha)` so both orders converge to one canonical run.

## Submission Schema (`POST /v1/runner/artifacts`)

```json
{
  "run_id": "run_...",
  "workspace_id": "ws_...",
  "repository": "org/repo",
  "repository_id": 123456789,
  "pull_request_number": 42,
  "base_sha": "<40-char base commit>",
  "head_sha": "<40-char PR head commit>",
  "merge_sha": "<optional 40-char synthetic merge commit>",
  "actions_run_id": "9988776655",
  "actions_run_attempt": "1",
  "workflow_ref": "org/repo/.github/workflows/impacttrace-verify.yml@<sha>",
  "harness_sha": "<40-char approved observer harness sha>",
  "evidence_bundle": { "...": "EvidenceBundle v1.0.0" }
}
```

Unknown top-level fields return HTTP `422`. Any deprecated `submitted_decision` value is
ignored and recorded in the audit log. The API **always** recomputes the decision from
`evidence_bundle` using the server-owned frozen `PolicyRevision` and active `Waiver` rows.

## Executable Adapter CLI Contract

Repositories provide `.impacttrace/adapter.py` on the approved base branch accepting:

```bash
python _harness/.impacttrace/adapter.py \
  --base-dir _base \
  --head-dir _head \
  --consumer-dir _consumer \
  --base-sha <sha> \
  --head-sha <sha> \
  --consumer-revision <pinned-digest-or-sha> \
  --repeats 2 \
  --run-id <run_id> \
  --context impacttrace-context.json \
  --output artifacts/runner-output/evidence_bundle.v1.json
```

See `examples/commerce/adapter.py` and `examples/inventory/adapter.py` for complete
reference implementations emitting `EvidenceBundle` v1.0.0 with independent ledger observations.

## Rejection Codes

| HTTP | Code | Meaning |
| --- | --- | --- |
| 401 | `MISSING_OIDC_TOKEN` | Missing Bearer JWT |
| 403 | `OIDC_VERIFICATION_FAILED` | Signature, issuer, audience, repo, repo ID, workflow ref, SHA, run ID, or attempt mismatch |
| 403 | `OIDC_TOKEN_REPLAYED` | Token `jti` already consumed |
| 403 | `CROSS_WORKSPACE` | Submission workspace mismatches run workspace |
| 403 | `INSTALLATION_INACTIVE` | GitHub App installation inactive or revoked |
| 409 | `RUN_CANCELLED` / `STALE_SUPERSEDED_RUN` | Run cancelled or superseded by newer PR head |
| 409 | `HEAD_SHA_MISMATCH` / `BASE_SHA_MISMATCH` | Revision mismatch (merge SHA never substitutes for head SHA) |
| 409 | `CONSUMER_REVISION_DRIFT` | Baseline and candidate used different consumer revisions |
| 409 | `POLICY_DIGEST_MISMATCH` / `FIXTURE_DIGEST_MISMATCH` | Submitted digest mismatches pinned server record |
| 409 | `CONFLICTING_DUPLICATE` | Run already ingested different evidence or attempt |
| 422 | `EMPTY_EVIDENCE` / `INVALID_OBSERVATION_BUNDLE` | Empty bundle or strict schema failure |


## Prepared reusable workflow update

Use impacttrace-replay.yml at a reviewed immutable commit. Its three jobs are prepare, replay and handoff. Prepare calls POST /v1/runner/context with an Actions OIDC token, exact repository and PR revisions and the Actions attempt. The response supplies the canonical run ID, frozen policy and fixture and fixed consumer revisions. No pending/actions fallback IDs are used.

The workflow SHA is taken from the signed job_workflow_sha claim, and the API validates it against the approved workflow pin. Checkout of the harness in trusted jobs uses that SHA rather than caller-controlled code. Actions are pinned to resolved commits.

The commerce adapter additionally requires --consumer-dir and --context. It validates all three Git checkout SHAs, uses the same provider flag on both sides so source changes drive differences, and runs both sides against the same consumer checkout. The supplied adapter is specific to this reference application.

A caller workflow must reference the reusable workflow by its reviewed commit SHA. Register that reusable workflow path and SHA in repository onboarding. Review the policy and fixture before enabling execution. Reporting mode remains appropriate while validating isolation and live handoff.
