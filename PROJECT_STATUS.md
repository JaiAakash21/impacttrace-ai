> Historical implementation record. Current results and release gates are in [docs/current-validation.md](docs/current-validation.md) and [docs/submission/README.md](docs/submission/README.md).

# ImpactTrace AI — Project Status

- **Last updated:** 2026-12-30
- **Current phase:** V4.1 hardening complete locally; externally gated integrations clearly documented in `V4_1_STATUS.md`
- **Active workspace:** `C:\Users\keshv\.gemini\antigravity\scratch\impacttrace-ai`

## Completed & Executed Locally
- **V4.1 Hardening (Commits `986bbf7`, `1068b60`, `324fa89`, `cb4c00e` + §5):**
  - Explicit worker adapter dispatch (connected runs await evidence; unknown adapters hold; zero fallback to demos).
  - Server-owned OIDC + `jti` replay protection, separate `head_sha` vs `merge_sha`, idempotent retries, conflicting duplicate rejection, and server-side verdict recomputation (`apps/api/services/ingestion.py`).
  - GitHub OAuth flow with single-use `OAuthState`, connected-mode lockdown disabling dev-login/demo, installation linking, live repo discovery/preflight, bidirectional webhook↔Actions handshake, fork advisory cap, two-job isolated `.github/workflows/impacttrace-verify.yml`, and durable Check Run publisher (`apps/worker/publisher.py`).
  - Chained 5-agent loop where validated Probe Designer proposals alter executed HTTP+SQLite scenarios, rejected probes cannot execute, Repair Agent generates reviewable diffs (fixture fallback strictly confined to controlled commerce), and separated fixture-policy scoring in `benchmarks/evaluator/runner.py`.
  - All 6 frontend screens upgraded (OAuth/repo picker/live preflight, isolated session async demo, server filters & pagination, multi-finding selector, immutable fix digest requirement, dynamic Fix check, Repair Agent + auth fetch-SSE resume, project-scoped Rules with draft editing & revision diff) and verified at `1440`, `1024`, `768`, `390` px (`24/24` checks, `0` overflows, `0` a11y/copy issues, `0` unexpected errors).
  - Local full verification: `ruff check packages apps examples benchmarks db tests` (**All checks passed!**), `python -m pytest -v` (**35 passed, 1 skipped**), `npm run build` (**Passed**), `docker compose config --quiet` (**Passed**), Alembic clean DB migration to `3f7d8e2465b2 (head)`.
- **Phase 0 & 1:** Finding review (approved), v1 Pydantic contracts + 8 JSON schemas, pure R1–R8 policy engine, isolated HTTP/SQLite commerce proof + linked repair verification (15/15 pytest).
- **Phase 2:** `packages/observability`, `packages/evidence`, 36-table SQLAlchemy 2.0 schema + Alembic migration (`upgrade`/`downgrade`/`upgrade` verified), FastAPI `/v1` API + SSE + RBAC + workspace isolation + idempotency + waivers + policy approvals, durable worker with 60s leases & fencing tokens.
- **Phase 3:** `packages/github` (App client, Check Run publisher, HMAC webhooks, RS256 OIDC verifier, `.impacttrace/config.yaml` preflight), stale PR head superseding, reusable Actions template.
- **Phase 4:** `packages/agents` (`google-genai` Gemini adapter, OpenAI-compatible adapter, honest `DisabledModelAdapter`, 5 roles, strict handoff envelopes, budget tracker, protected-path security guard).
- **Phase 5:** Complete 6-screen React 19 + TS + Tailwind + Router + TanStack Query + Zustand + Zod console wired live to `http://127.0.0.1:8000` (`tsc --noEmit && vite build` clean, 1440×900 & 390×844 screenshots inspected).
- **Phase 6:** Second domain (`examples/inventory/` catching R4/R6/R7/R8), public 16-case benchmark (`fixed_replay_r1_r8`: 11/11 blocks, 0 false blocks vs `structural_schema_diff`: 0/11 blocks, 1 false block; JSON/CSV/MD written).
- **Phase 7 & 8:** Dockerfiles, `docker-compose.yml`, `Caddyfile`, `backup.sh`, `.github/workflows/ci.yml`, `README.md`, `ARCHITECTURE.md` (Mermaid diagrams), GitHub App setup guide, hackathon demo kit.

## Externally Unverified / Pending Authorization
- Live **Gemini API** inference (`GEMINI_API_KEY` not set — `agent_guided_replay` honestly reported as `unavailable_no_model_credentials`).
- Live **GitHub App** installation, webhook delivery, and Check Run publication (`GITHUB_APP_ID`, private key, webhook secret not configured).
- **Docker Compose** runtime (`docker compose up --build` — Docker Desktop daemon not running on this host).
- Remote **S3-compatible object storage** and production **PostgreSQL** host.
- **8 held-out benchmark slots** (`03, 06, 09, 12, 15, 18, 21, 24`) pending independent authoring outside model context.
- **WooCommerce Blocks 4.0/4.1/4.2** historical runtime reproduction (requires PHP/WordPress/Docker runtime).
- Push to `https://github.com/JaiAakash21/impacttrace-ai` (kept local until authorized).

## Defects Caught & Resolved During Build
1. `packages/policy/rules.py`: Missing/null monetary observation returned `FAIL` instead of `INCONCLUSIVE` — fixed so missing charge evidence holds clearance.
2. `packages/agents/orchestrator.py`: `.lstrip("./")` stripped the leading dot from `.github/workflows/...` — fixed with `removeprefix("./")` so protected-path checks cannot be bypassed.
3. `apps/worker/orchestrator.py`: `f.consumer_slug` attribute typo on Pydantic `Finding` — fixed to `f.consumer_id`.
4. `examples/inventory/adapter.py`: Digest mismatch because optional `None` fields were omitted before `compute_report_digest` — fixed.
5. `apps/api/main.py`: `get_finding` returned only `paired_execution_ids[:2]` (baseline repeats only), leaving `New` step response `{}` — fixed to return all paired executions.
6. `apps/console`: Fix check matrix table overflow at 1440px, Runs list action button wrapping, Live run mobile ID wrap, and `formatMoneyValue` formatting of count dicts — all fixed and re-verified.
7. Python 3.11 host compatibility: Upgraded `fastapi` to `0.170.5` for Starlette `1.11.2`; note `opentelemetry-api` pinned at `1.42.1` to match installed `opentelemetry-sdk 1.42.1` (use dedicated venv/Docker in production).

## Current integration session

GitHub App registration is prepared in the browser under JaiAakash21. Creation and selected-repository installation await the requested access confirmation. No App credentials have been captured in this checkout.

Docker and PostgreSQL validation are complete locally, including migration 4d6a92b713ef, queued regression run_3c3aae681484449bae4d01a4c0696e49 and linked passing repair run_44db525e73d0472f96f3257abf8a8bb4. Earlier entries marking Docker stopped are historical. See docs/current-validation.md for evidence.

The user supplied a live Gemini result claiming 5/5 roles, 6,644 tokens and 28 attempts. Matching saved reports and credentials were not found in this checkout. Treat those figures as reported until their artifacts are available. The ten-second target concerns reviewer comprehension of completed evidence, not execution duration.
