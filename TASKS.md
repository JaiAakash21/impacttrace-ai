> Historical implementation record. Current results and release gates are in [docs/current-validation.md](docs/current-validation.md) and [docs/submission/README.md](docs/submission/README.md).

# ImpactTrace AI — Master Implementation Checklist (V4.0)

- [x] **Phase 0 — Foundation & Finding review** (verified starter, defects fixed, 1440/390 screenshots, approved)
- [x] **Phase 1 — Deterministic execution foundation** (v1 Pydantic contracts, 8 JSON schemas, pure R1–R8 evaluator, real HTTP/SQLite commerce proof, linked repair verification, Phase 1 Actions template)
- [x] **Phase 2 — Backend, database, durable worker & storage**
  - [x] `packages/evidence` (local + S3-compatible artifact storage, redaction, size limits, SHA-256 verification)
  - [x] `packages/observability` (structured JSON logging, request IDs, secret scrubbing, metrics registry)
  - [x] `db/` SQLAlchemy 2.0 models (36 tables), Alembic initial migration (`upgrade`/`downgrade`/`upgrade` verified), demo seeder
  - [x] `apps/api` FastAPI `/v1` REST + SSE (`Last-Event-ID`), auth/RBAC, workspace isolation, idempotency, waivers, policy approvals, audit logs
  - [x] `apps/worker` durable queue (60s lease, 15s heartbeat, fencing tokens, transactional outbox, crash recovery, cancellation)
  - [x] Integration & resilience tests passing
- [x] **Phase 3 — Real GitHub integration** (implemented & unit/integration tested; live App installation awaits external credentials)
  - [x] `packages/github` App JWT/installation tokens, Check Run publisher (`ImpactTrace AI — Semantic Compatibility`), HMAC webhook verifier, RS256 OIDC verifier, `.impacttrace/config.yaml` schema validator & preflight checker
  - [x] Trusted OIDC runner artifact ingestion endpoint (`POST /v1/runner/artifacts`) + stale PR head superseding
  - [x] `.github/workflows/impacttrace-verify.yml` reusable workflow template (minimum permissions, zero secrets in untrusted build)
- [x] **Phase 4 — Hybrid autonomous AI system** (implemented & unit-tested; live Gemini inference awaits `GEMINI_API_KEY`)
  - [x] `packages/agents` (`GeminiModelAdapter` via `google-genai`, `OpenAICompatibleModelAdapter`, honest `DisabledModelAdapter`)
  - [x] 5 specialized roles with strict Pydantic handoff envelopes, unregistered-action rejection, unknown-evidence-ID rejection, protected-path guard (`removeprefix` security bug caught & fixed!)
  - [x] Hard budget ceilings (8 calls, 3 rounds, 30k in / 4k out tokens, 6 extra pairs, 20s timeout) + deterministic fallback
- [x] **Phase 5 — Complete 6-screen frontend (`apps/console`)**
  - [x] Shared design system, Router, TanStack Query, Zustand, Zod, typed API client
  - [x] All 6 live screens + preserved Phase 0 `/finding-preview`
  - [x] Production build (`tsc --noEmit && vite build`) + live Playwright screenshots at 1440×900 & 390×844 across all screens
- [x] **Phase 6 — Second domain, benchmark harness & validation**
  - [x] `examples/inventory/` second domain proving R4/R6/R7/R8 without commerce hardcoding
  - [x] `benchmarks/` 24-case catalog (16 public dev executed -> JSON/CSV/MD; 8 held-out slots pending independent author)
  - [x] WooCommerce Blocks 4.0/4.1/4.2 feasibility documented honestly (unverified runtime without PHP/WP/Docker)
- [x] **Phase 7 — Production hardening**
  - [x] Dockerfiles (`api`, `worker`, `console`) + `docker-compose.yml` + `Caddyfile` + `nginx.conf` + `backup.sh`
  - [x] `.github/workflows/ci.yml` full backend + migration + benchmark + console CI
  - [x] Note: Docker Desktop daemon is not running locally; runtime `docker compose up --build` pending Docker host
- [x] **Phase 8 — Hackathon readiness & documentation**
  - [x] `README.md`, `ARCHITECTURE.md` (Mermaid system, agent flow, ER diagrams), GitHub App setup guide, hackathon demo kit & Q&A, real screenshots under `docs/screenshots/`
