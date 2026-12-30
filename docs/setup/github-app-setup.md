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
- `GITHUB_OIDC_ISSUER=https://token.actions.githubusercontent.com`
- `GITHUB_OIDC_AUDIENCE=impacttrace-ai`

## 3. Repository Onboarding (`.impacttrace/config.yaml`)
Copy `.github/workflows/impacttrace-verify.yml` into your repository and add `.impacttrace/config.yaml` declaring providers, consumers, health checks, reset endpoints, observation endpoints, business rules, required scenarios, authorized owners, and the pinned trusted workflow path/ref.

Validate prerequisites in the console under **Start → Connect GitHub repository → Run preflight check**, or via `POST /v1/integrations/github/preflight`.

## 4. Check Behavior
- Start in **reporting mode** (`mode: reporting`).
- Confirmed unwaived regressions report `failure`.
- Incomplete mandatory evidence reports `action_required` (reporting mode) or `failure` (enforcement mode)—never `neutral` or `skipped`.
- Never enable required branch protection automatically; a maintainer opts in after passing preflight controls.
- Superseded PR heads never publish stale checks.
