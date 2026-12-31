# GitHub App & Actions OIDC Setup Guide

## 1. Minimum GitHub App Permissions
- **Repository permissions:**
  - `Contents`: Read-only
  - `Pull requests`: Read-only
  - `Actions`: Read-only (metadata; repository owns execution)
  - `Checks`: Read & write (publishes `ImpactTrace AI — Semantic Compatibility`)
- **Subscribed events:**
  - `pull_request` (`opened`, `synchronize`, `reopened`, `closed`)
  - `installation` / `installation_repositories`
  - `workflow_run` (`completed`)

## 2. Configure Environment Variables
Set these in `.env` (never commit secrets):
- `GITHUB_APP_ID`
- `GITHUB_PRIVATE_KEY`
- `GITHUB_WEBHOOK_SECRET`
- `GITHUB_CLIENT_ID` (OAuth sign-in)
- `GITHUB_CLIENT_SECRET` (OAuth sign-in)
- `GITHUB_OAUTH_REDIRECT_URL=http://127.0.0.1:8000/v1/auth/github/callback`
- `FRONTEND_URL=http://127.0.0.1:5174`
- `GITHUB_OIDC_ISSUER=https://token.actions.githubusercontent.com`
- `GITHUB_OIDC_AUDIENCE=impacttrace-ai`
- `EXECUTION_MODE=connected_github` (automatically disables `/v1/auth/dev-session` and anonymous demo privileges)

## 2b. Local OAuth Callback & HTTPS Webhook Tunnel
1. Register `http://127.0.0.1:8000/v1/auth/github/callback` as the GitHub App **Callback URL** for local testing.
2. Expose local port `8000` over HTTPS using an approved tunnel (e.g., `cloudflared tunnel --url http://127.0.0.1:8000`) and point the GitHub App **Webhook URL** to `https://<tunnel-host>/v1/webhooks/github`.
3. Never commit tunnel keys, App private keys, or webhook secrets.
4. Note: user OAuth login is strictly separate from App installation access; an authenticated user must explicitly link an authorized installation to their workspace (`POST /v1/integrations/github/installations`).

## 3. Repository Onboarding (`.impacttrace/config.yaml`)
The caller `.github/workflows/impacttrace-verify.yml` must reference the reviewed reusable `.github/workflows/impacttrace-replay.yml` by an immutable commit SHA. The reusable workflow separates `prepare`, secretless `replay` and OIDC-only `handoff`. Add `.impacttrace/config.yaml` to the approved base branch, pin every consumer, and supply an approved harness adapter. See [runner-handoff.md](../api/runner-handoff.md) for the adapter contract.

Set the repository variable `IMPACTTRACE_API_URL`. Register the reusable workflow path and exact SHA in the console. Its signed `job_workflow_sha` determines the harness checkout. Validate prerequisites under **Start → Connect GitHub repository → Run preflight check**, or via `POST /v1/integrations/github/preflight`.

## 4. Check Behavior
- Start in **reporting mode** (`mode: reporting`).
- Confirmed unwaived regressions report `failure`.
- Incomplete mandatory evidence reports `action_required` (reporting mode) or `failure` (enforcement mode)—never `neutral` or `skipped`.
- Never enable required branch protection automatically; a maintainer opts in after passing preflight controls.
- Superseded PR heads never publish stale checks.
