# Changelog

All notable changes to ImpactTrace AI are recorded here.

## [0.4.1] — 2026-12-30 (V4.1 Security, GitHub Lifecycle, Agent Chaining & UX Hardening)
- Enforced explicit worker adapter dispatch and server-recomputed OIDC evidence ingestion with `jti` replay protection and `merge_sha` separation (`986bbf7`).
- Added GitHub OAuth flow, connected-mode lockdown, installation linking, GitHub-API repo preflight, bidirectional webhook↔Actions handshake, two-job isolated workflow template, and durable Check Run publisher (`1068b60`).
- Chained 5-agent proposals into real commerce replay execution, enforced unregistered probe rejection, and added agent-guided benchmark path separated from fixture policy scoring (`324fa89`).
- Upgraded all 6 React screens (`Start`, `Runs`, `Finding`, `Fix check`, `Live run`, `Rules`) with multi-viewport Playwright QA at 1440, 1024, 768, and 390 px (`cb4c00e`).
- Added `tests/test_v41_resilience.py` verifying lease heartbeat renewal, reclaim fencing, concurrent workers, cancellation, and policy revision binding; full suite `35 passed, 1 skipped`, `ruff check` clean.

## [0.4.0] — 2026-12-30 (V4.0 Full Local Stack Complete)
- **Phase 2:** Added `packages/observability`, `packages/evidence` (local + S3), `db/` (36-table SQLAlchemy 2.0 ORM + Alembic migration + demo seeder), `apps/api` (FastAPI `/v1`, SSE `Last-Event-ID`, RBAC, workspace isolation, idempotency, waivers, policy approvals), and `apps/worker` (60s lease, 15s heartbeat, fencing tokens, transactional outbox).
- **Phase 3:** Added `packages/github` (GitHub App JWT/token client, Check Run publisher, HMAC webhook verifier, RS256 OIDC verifier, `.impacttrace/config.yaml` preflight), stale-head superseding, and `.github/workflows/impacttrace-verify.yml`.
- **Phase 4:** Added `packages/agents` (`GeminiModelAdapter`, `OpenAICompatibleModelAdapter`, `DisabledModelAdapter`, 5 typed roles, budget enforcement, protected-path guard).
- **Phase 5:** Upgraded `apps/console` to all 6 live screens (`Start`, `Runs`, `Finding`, `Fix check`, `Live run`, `Rules`) plus preserved `/finding-preview`; fixed live `New` step trace, table wrapping, and mobile layout after Playwright visual review.
- **Phase 6:** Added second domain `examples/inventory/` (R4/R6/R7/R8), public 16-case benchmark (`benchmarks/` -> JSON/CSV/MD), and WooCommerce Blocks feasibility report.
- **Phase 7–8:** Added Dockerfiles, `docker-compose.yml`, `Caddyfile`, `backup.sh`, `.github/workflows/ci.yml`, `README.md`, `ARCHITECTURE.md`, GitHub App setup guide, and hackathon demo kit.

## [0.1.0] — 2026-12-30 (Phase 0 & Phase 1)
- Phase 0: Reviewed and hardened approved Finding screen (`apps/console/src/finding.ts`, `FindingScreen.tsx`, `style.css`).
- Phase 1: Implemented `packages/contracts`, `packages/policy` (pure R1–R8), `packages/runner`, `examples/commerce`, `.github/workflows/controlled-commerce-proof.yml`, and 15 passing tests.
