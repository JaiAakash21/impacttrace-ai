# ImpactTrace AI V4.1 — Verification & Gap Status Matrix

- **Updated:** 2026-12-30
- **Baseline:** 12 local commits ending at `ff48dd5` on `main`

## Confirmed Baseline Gaps (From Checkout Inspection)
1. **CRITICAL — Connected runs fell into commerce executor** (`apps/worker/orchestrator.py`): `else: execute_commerce_run(...)` executed local commerce code for unknown or connected adapters.
2. **CRITICAL — Runner ingestion trusted submitted `report.decision`** (`apps/api/main.py`): `/v1/runner/artifacts` did not enforce server-owned revisions/installation/workflow/attempt/JTI replay checks or recompute verdicts server-side from observations.
3. **GitHub lifecycle incomplete:** Missing GitHub OAuth flow (`/v1/auth/github/login`, `/callback`), installation linking, GitHub API repo discovery/file read preflight, durable Check Run publisher worker, and real two-job isolated `.github/workflows/impacttrace-verify.yml`.
4. **AI not chained into execution:** Agents didn't pass real diff/mapping/probe/skeptic outputs downstream, Probe Designer proposals didn't alter executed scenario sets, and Repair Agent wasn't invoked on verified failures.
5. **Frontend screens gaps:**
   - Start: pasted-only preflight, synchronous demo start, no OAuth/repo picker.
   - Runs: missing consumer, PR, and date-range filters + explicit pagination controls.
   - Finding: no multi-finding selector/deep-link, hardcoded `checkout-a-fixed-${Date.now()}` digest & variant.
   - Fix check: hardcoded `"Checkout B"` and `"express"` shipping labels.
   - Live run: missing Repair Agent role, no auth-safe SSE resume / snapshot recovery.
   - Rules: hardcoded `project_id: 'commerce'`, no draft edit or revision diff.
6. **Runtime verification:** Docker Desktop daemon is not running locally (`npipe:////./pipe/dockerDesktopLinuxEngine` unavailable), so PostgreSQL Docker Compose runtime verification remains externally blocked while SQLite concurrent-worker/lease/outbox tests execute locally.

## Requirement Status
| Requirement | Status | Test / Artifact |
| --- | --- | --- |
| 1. Explicit adapter dispatch + no demo fallback | PASS (LOCAL) | `tests/test_v41_connected_security.py` (3/3 passed) |
| 1. Server-owned OIDC ingestion + recomputed verdict | PASS (LOCAL) | `tests/test_v41_connected_security.py` (3/3 passed) |
| 2. GitHub OAuth, install linking, repo preflight, publisher, workflow | PASS (LOCAL) | `tests/test_v41_github_lifecycle.py` (3/3 passed) |
| 3. Chained 5-agent execution + probe alters run + repair diff | PASS (LOCAL) | `tests/test_v41_agents_execution.py` (3/3 passed; live Gemini skipped w/o key) |
| 4. All 6 screens V4.1 UX + Playwright 1440/1024/768/390 | PASS (LOCAL) | `docs/screenshots/v41/qa-report.json` (24/24 checks, 0 overflow, 0 errors) |
| 5. Concurrent workers, lease renewal, outbox, Docker Compose | PENDING | `tests/test_v41_resilience.py` |
| External: Live GitHub PR check & live Gemini run | EXTERNALLY BLOCKED (no credentials/authorization) | — |
