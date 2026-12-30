# ADR 0003 — GitHub App, Actions OIDC, and Trust Boundaries

- **Status:** Accepted (Phase 3)
- **Date:** 2026-12-30

## Decisions

1. **Zero untrusted execution on the control plane:** Connected repository code executes only in disposable repository-owned GitHub-hosted Linux runners (`.github/workflows/impacttrace-verify.yml`). No GitHub App keys, model keys, or production secrets enter untrusted PR build jobs.
2. **Minimum GitHub App permissions:** Read PRs, selected contents, and Actions metadata; write Checks (`ImpactTrace AI — Semantic Compatibility`). Never assumes read-only permissions can dispatch workflows.
3. **Cryptographic verification before acceptance:**
   - Webhooks verify `X-Hub-Signature-256` with constant-time HMAC-SHA256 and deduplicate `(installation_id, delivery_id)` before returning `202`.
   - Runner artifact handoffs verify RS256 GitHub Actions OIDC JWTs (issuer, audience, repository, trusted workflow ref prefix, commit SHA, run ID, expiry).
4. **Fail-closed required checks:** Confirmed unwaived regressions emit `failure`. Required holds emit `action_required` (reporting mode) or `failure` (enforcement mode). Never emits `neutral` or `skipped` for required holds. Superseded PR heads never publish late checks.
