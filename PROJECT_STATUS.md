# ImpactTrace AI — Project Status

- **Last updated:** 2026-12-30
- **Current phase:** All V4.0 development phases (0–8) implemented locally & verified against running stack
- **Active workspace:** `C:\Users\keshv\.gemini\antigravity\scratch\impacttrace-ai`

## Completed & Executed Locally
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
