# ImpactTrace AI

> **Catch the API changes that still return 200 OK but break the business.**

ImpactTrace AI detects **semantic API regressions** by combining AI-guided discovery, **isolated differential execution** of pinned baseline and candidate builds, **independent ledger observation**, and a **pure deterministic business-rule engine (R1–R8)**—followed by minimal repair review and linked verification runs.

An LLM never holds merge authority.

## What Is Built (Status Matrix)

| Component | Status | Notes |
| --- | --- | --- |
| Shared v1 Pydantic contracts & 8 JSON Schemas (`packages/contracts/`) | **Implemented & Executed** | Strict `extra="forbid"`, integer minor money units, SHA-256 content digests |
| Pure deterministic R1–R8 policy engine (`packages/policy/`) | **Implemented & Executed** | Zero network/DB/model/scenario imports (AST-verified) |
| Isolated differential replay runner (`packages/runner/`) | **Implemented & Executed** | Ephemeral loopback ports, temp SQLite DBs per attempt, redaction |
| Controlled Commerce app (`examples/commerce/`) | **Implemented & Executed** | Real HTTP provider v1/v2, consumers A/B/A-fixed, SQLite ledgers |
| Controlled Inventory app (`examples/inventory/`) | **Implemented & Executed** | Second domain proving R4/R6/R7/R8 without commerce hardcoding |
| SQLAlchemy 2.0 + Alembic schema (`db/`) | **Implemented & Executed** | 36 tables, `upgrade head`/`downgrade base`/`upgrade head` verified |
| FastAPI `/v1` backend + SSE (`apps/api/`) | **Implemented & Executed** | Idempotency, RBAC, workspace isolation, waivers, policies, webhooks, OIDC |
| Durable worker queue (`apps/worker/`) | **Implemented & Executed** | 60s leases, 15s heartbeat, fencing tokens, transactional outbox |
| 6-screen React + TS Console (`apps/console/`) | **Implemented & Executed** | Finding, Fix check, Live run, Runs list, Rules, Start & onboarding |
| Public 16-case benchmark (`benchmarks/`) | **Implemented & Executed** | JSON/CSV/MD reports; 8 held-out slots pending independent author |
| 5-agent hybrid AI orchestrator (`packages/agents/`) | **Implemented (local fallback tested)** | `GeminiModelAdapter` (`google-genai`), OpenAI-compat, honest `DisabledModelAdapter` |
| GitHub App, webhooks, OIDC & Checks API (`packages/github/`) | **Implemented (externally unverified)** | HMAC/OIDC/preflight unit-tested; live App installation awaits credentials |
| Docker Compose & Caddy HTTPS (`ops/`, `docker-compose.yml`) | **Authored (daemon not running locally)** | Validated statically; run `docker compose up --build` on Docker host |
| WooCommerce Blocks 4.0/4.1/4.2 reproduction | **Pending external runtime** | Feasibility documented in `benchmarks/evaluator/woocommerce_feasibility.md` |

## Quick Start (Windows / Linux — Zero Paid Services Required)

### 1. Backend & Migrations
```powershell
python -m pip install -e ".[dev]"
python -m alembic upgrade head
python -m uvicorn apps.api.main:app --host 127.0.0.1 --port 8000
```
API docs: `http://127.0.0.1:8000/docs` · Health: `http://127.0.0.1:8000/health`

### 2. Optional Background Worker
```powershell
python -m apps.worker.main
```
(The Start screen's "Run demo scenario" also supports synchronous execution for instant local review.)

### 3. Frontend Console
```powershell
cd apps/console
npm ci
npm run dev -- --host 127.0.0.1 --port 5174
```
Open `http://127.0.0.1:5174/`. The approved Phase 0 synthetic Finding screen is also preserved at `/finding-preview`.

### 4. Reproducible Proof, Benchmark & Tests
```powershell
python -m examples.commerce.cli export-schemas
python -m examples.commerce.cli run-proof --output artifacts/phase1-proof
python -m benchmarks.evaluator.runner --output artifacts/benchmark
ruff check packages apps examples benchmarks db tests
python -m pytest -v
```
*(On Windows, prefer `python -m pytest` so Python 3.11 is used consistently.)*

### 5. Docker Compose (Production-Style Stack)
```bash
cp .env.example .env
docker compose up --build
```

## Documentation
- [ARCHITECTURE.md](ARCHITECTURE.md) — System, database ER, and agent flow diagrams
- [docs/setup/github-app-setup.md](docs/setup/github-app-setup.md) — GitHub App & Actions OIDC onboarding
- [docs/demo/hackathon-kit.md](docs/demo/hackathon-kit.md) — 3-minute script, Devpost draft, Q&A
- [docs/adr/](docs/adr/) — Architecture Decision Records (`0001`–`0004`)
- [TASKS.md](TASKS.md) · [PROJECT_STATUS.md](PROJECT_STATUS.md) · [CHANGELOG.md](CHANGELOG.md)

## Security & Trust Boundaries
- Untrusted connected PR code executes only in repository-owned GitHub-hosted Linux runners with zero App/model keys.
- All reports disclose provenance (`static_mock`, `controlled_execution`, `historical_reproduction`, `connected_pull_request`).
- Passing outcomes are labeled **"No violation found"**, never "Safe".
- See `.env.example` for configuration; never commit real credentials.
