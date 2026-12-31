<div align="center">

# ImpactTrace AI

**Catch the API changes that still return `200 OK` but break the business.**

Agentic semantic API regression detection, isolated differential execution, deterministic business-rule evaluation, and independently verified repair workflows.

*Built for the Zyrelyx Global AI Hackathon · React 19 · FastAPI · SQLAlchemy 2.0 · PostgreSQL / SQLite · GitHub Actions OIDC · Google Gemini*

[Quick Start](#quick-start) · [Architecture](#architecture--trust-boundaries) · [Screenshots](#console-screens) · [Verified Results](#executed-proof--benchmark-results) · [Status Matrix](#implementation--verification-status) · [Docs](#documentation)

</div>

---

![ImpactTrace AI Finding screen showing a reproduced semantic regression on Checkout A](docs/screenshots/v41/finding-1440.png)

## Why ImpactTrace AI Exists

Traditional API compatibility checks catch structural breaks—removed endpoints, missing fields, changed types, invalid status codes. They miss **semantic regressions** where the response still returns HTTP `200 OK` and matches the JSON schema, yet silently alters a business outcome:

- A shipping service changes its default delivery method from `standard` (₹50) to `express` (₹150).
- A unit normalizer returns kilograms where downstream callers expect grams (`5` vs `5,000 g`).
- A pagination endpoint silently drops or duplicates items.
- A retry creates two orders or omits a charge.
- A rounding or state-transition rule drifts for a subset of consumers.

**ImpactTrace AI helps reviewers answer one engineering question:**

> *"Can this pull request merge without breaking an existing business workflow?"*

The interface targets understanding a completed finding within ten seconds. Investigation duration depends on builds, replay and model latency. The supplied Antigravity report records one live Gemini investigation at approximately 3 minutes 16 seconds. That measurement is a reported single run, not a latency guarantee.

It combines **AI-guided discovery** with **real isolated execution** of pinned baseline and candidate builds, **independent ledger observation**, and a **pure deterministic policy engine (R1–R8)**. **An LLM never holds merge authority.**

Passing outcomes are always reported as **"No violation found"**—never `"Safe"`.

---

## Core Differentiation

1. **Three-stage trust boundary for connected PRs** — Untrusted PR code executes inside a secretless repository-owned GitHub Actions job (`contents: read` only). OIDC preparation resolves frozen run context before replay. A separate trusted `handoff` job mints a short-lived OIDC JWT (`id-token: write`) to submit sanitized observations to the control plane.
2. **Server-recomputed verdicts** — `POST /v1/runner/artifacts` validates server-owned repository, installation, workflow, harness, `head_sha` (distinct from `merge_sha`), `actions_run_id`, `actions_run_attempt`, and single-use OIDC `jti`, ignores any submitted decision, and recomputes the verdict from the observations and frozen policy.
3. **Explicit adapter isolation** — Connected PR runs always wait for verified Actions evidence and never fall back to controlled demos. Unknown adapters halt cleanly with an actionable `Inconclusive` hold.
4. **Chained 5-agent hybrid orchestration** — `Change Analyst → Impact Mapper → Probe Designer → Execution Runner → Rule Evaluator → Skeptic → Repair Agent`, operating within persisted call/token/probe budgets. Mandatory replay still executes deterministically when no LLM is configured.
5. **Pure R1–R8 deterministic evaluator** — Zero network, database, filesystem, LLM, or scenario-specific imports (AST-verified). Uses strict integer minor currency units and `Decimal`.
6. **Evidence-backed repair verification** — Proposed diffs are verified in a separate linked run against the original failure, unaffected control consumers, alternate selections, mandatory suite, and effect counts—leaving original failed evidence immutable.

---

## Architecture & Trust Boundaries

```mermaid
flowchart LR
    PR["Pull Request Opened / Synced"] --> WH["Verified Webhook<br/>(HMAC-SHA256 + dedup)"]
    WH --> API["FastAPI Control Plane<br/>(/v1 + 39-table DB)"]
    API --> Q["Durable Job Queue<br/>(60s lease, heartbeat, fencing)"]
    Q --> AG["5-Agent Orchestrator<br/>(Budgeted + Schema-Validated)"]
    PR --> PREP["GitHub Actions: prepare<br/>(OIDC + frozen context)"]
    PREP --> J1["GitHub Actions: replay<br/>(contents: read, NO secrets/OIDC)"]
    J1 -->|"2 clean pairs:<br/>base vs head + pinned consumer"| ART["Sanitized Evidence Bundle<br/>(evidence_bundle.v1.json)"]
    ART --> J2["GitHub Actions: handoff<br/>(fresh id-token: write)"]
    J2 -->|"OIDC JWT + JTI"| ING["POST /v1/runner/artifacts<br/>(Server-side Policy Eval)"]
    ING --> EV["Deterministic Engine R1–R8<br/>(No LLM, No I/O)"]
    EV --> OUT["Transactional Outbox<br/>(Durable Check Run Publisher)"]
    OUT --> GH["GitHub Check Run<br/>(Forks capped at action_required)"]
    ING --> UI["6-Screen React Console<br/>(Auth fetch-SSE + Resume)"]
```

See [ARCHITECTURE.md](ARCHITECTURE.md) and [docs/api/runner-handoff.md](docs/api/runner-handoff.md) for the full system, ER, and bidirectional webhook↔Actions handshake specifications.

---

## Deterministic Business-Rule Engine (`R1–R8`)

Every rule operates purely on validated observations and frozen policy revisions (`packages/policy/`):

| Rule | Operator | Example Assertion |
| --- | --- | --- |
| **R1** | `field_equals` | Delivered shipping method equals the shopper's selected method |
| **R2** | `reference_sum` | Charged minor-unit total equals basket + approved fixed reference fee |
| **R3** | `effect_counts` | One logical submission creates exactly 1 order, 1 charge, and 1 fulfillment |
| **R4** | `unit_conversion` | Quantity/currency conversion matches canonical unit definition (`5 kg → 5,000 g`) |
| **R5** | `half_up_rounding` | Decimal monetary rounding follows approved half-up rules (no binary float) |
| **R6** | `ordered_unique_ids` | Paginated results preserve order, completeness, and uniqueness |
| **R7** | `state_action_matrix` | Entity state permits only its approved actions |
| **R8** | `downstream_effects_once` | Required downstream business events fire exactly once |

**Verdict precedence:** `BLOCK` → `HOLD` (`Inconclusive`) → `PASS_WITH_ADVISORIES` → `PASS` (`No violation found`).  
Confirmed regressions require **2/2 clean baseline passes** and **2/2 clean candidate failures** on the same approved rule. Missing or null observations yield `INCONCLUSIVE`—never silent passes. Waivers require owner, reason, candidate digest, exact scope, and expiry; they preserve raw failed observations and are audited.

---

## Console Screens

All six screens share a calm, accessible light UI (`Inter`, `JetBrains Mono`, 8px grid, WCAG-oriented contrast, icon + text verdicts) and passed Playwright QA across `1440`, `1024`, `768`, and `390` px (`24/24` checks, `0` overflows, `0` a11y/copy issues, `0` unexpected console/page errors).

| Start & GitHub Onboarding (`/`) | Runs List (`/runs`) |
| --- | --- |
| ![Start and GitHub onboarding screen](docs/screenshots/v41/start-1440.png) | ![Runs list with server filters and pagination](docs/screenshots/v41/runs-1440.png) |

| Finding — Non-Commerce Domain (`/runs/:id`) | Fix Check — Linked Verification (`/runs/:id/verify`) |
| --- | --- |
| ![Inventory domain R4 finding showing 5,000 g vs 5 g](docs/screenshots/v41/finding-inventory-1440.png) | ![Fix verification checklist and 15/15 passing matrix](docs/screenshots/v41/fix-check-1440.png) |

| Live Run — All Roles + Auth SSE (`/runs/:id/live`) | Business Rules & Audit (`/rules`) |
| --- | --- |
| ![Live run timeline including Repair Agent](docs/screenshots/v41/live-1440.png) | ![Project-scoped business rules and audit history](docs/screenshots/v41/rules-1440.png) |

Mobile captures (`390×844`) for every screen are stored alongside desktop captures in [docs/screenshots/v41/](docs/screenshots/v41/). The approved Phase 0 synthetic reference Finding screen is preserved at `/finding-preview`.

---

## Executed Proof & Benchmark Results

### 1. Controlled Executable Application Proofs (Real HTTP + Isolated SQLite Ledgers)

- **Commerce shipping default (`examples/commerce/` — R1–R3):** Reproduces silent default flip (`standard` ₹1,050 → `express` ₹1,150) on `checkout-a` in 2/2 runs (`Blocked`), confirms control consumer `checkout-b` passes on both sides, isolates pre-existing baseline fault on `checkout-a-express`, verifies `1 order / 1 charge / 1 fulfillment` on retry, and clears `No violation found` (`5/5` mandatory scenarios, `15/15` rule checks) in a separate linked repair run.
- **Inventory & pagination (`examples/inventory/` — R4, R6–R8):** Second domain running on the exact same core policy engine and UI without commerce hardcoding—detects `5,000 g` vs `5 g` unit conversion bug, duplicate pagination IDs, invalid state transitions, and missing downstream events, and renders cleanly without any shipping labels.

### 2. Public 16-Case Benchmark (`fixture_policy_scoring`)

> **Important methodological note:** The table below scores 16 pre-built public development observation fixtures against R1–R8 (`artifacts/benchmark/benchmark_report.md`). It is kept strictly separate from live HTTP+SQLite executable proofs. **8 held-out slots remain unpopulated pending an independent author** and are *not* claimed as blind evaluation.

| Configuration | Correct Blocks | Expected Blocks | False Blocks | False Approvals | Precision | Recall |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `structural_schema_diff` | 0 | 11 | 1 | 11 | `0.0` | `0.0` |
| `fixed_replay_r1_r8` | 11 | 11 | 0 | 0 | `1.0` | `1.0` |
| `agent_guided_replay` | unavailable | — | — | — | unavailable | unavailable |

*(Without `GEMINI_API_KEY`, `agent_guided_replay` honestly reports `unavailable_no_model_credentials`. Token/cost metrics are never fabricated.)*

---

## Quick Start

Zero paid services or external API keys are required to run the controlled local stack.

### Prerequisites
- Python **3.11+** (on Windows, invoke `python -m pytest` so the right interpreter is used)
- Node.js **20+** / npm
- Docker (optional, for PostgreSQL Compose stack)

### 1. Install, Migrate & Start API
```powershell
python -m pip install -e ".[dev]"
python -m alembic upgrade head
python -m uvicorn apps.api.main:app --host 127.0.0.1 --port 8000
```
- API Docs (OpenAPI): `http://127.0.0.1:8000/docs`
- Health: `http://127.0.0.1:8000/health` · Readiness: `http://127.0.0.1:8000/ready`

### 2. Start Background Worker (Separate Terminal)
```powershell
python -m apps.worker.main
```

### 3. Start React Console (Separate Terminal)
```powershell
cd apps/console
npm ci
npm run dev -- --host 127.0.0.1 --port 5174
```
Open `http://127.0.0.1:5174/`. Click **Run demo scenario** (executes asynchronously and streams progress to `/runs/:id/live`). Demo sessions are isolated per browser via `X-Demo-Session`.

### 4. Reproducible Proofs, Benchmark, Lint & Full Test Suite
```powershell
python -m examples.commerce.cli export-schemas
python -m examples.commerce.cli run-proof --output artifacts/phase1-proof
python -m examples.inventory.cli run-proof --output artifacts/inventory-proof
python -m benchmarks.evaluator.runner --output artifacts/benchmark
ruff check packages apps examples benchmarks db tests
python -m pytest -v
cd apps/console && npm run build
```

Reviewed bootstrap CI (2026-12-31), before the additional submission deployment checks:
- `ruff check packages apps examples benchmarks db tests` → **All checks passed!**
- `python -m pytest -v` → **48 passed, 1 skipped** (`test_opt_in_live_gemini_change_analyst` skipped because `GEMINI_API_KEY` is unset)
- `npm run build` (`tsc --noEmit && vite build`) → **Passed**
- `docker compose config --quiet` → **Passed**

### 5. Docker Compose Stack
```bash
cp .env.example .env
docker compose up --build
```
Starts PostgreSQL, API, worker and the console. This topology passed a queued regression and linked-repair runtime proof locally and in GitHub CI.

---

## Repository Structure

```text
impacttrace-ai/
├── apps/
│   ├── api/                 # FastAPI /v1 service, auth, config, schemas, ingestion service
│   ├── worker/              # Durable job queue, stage orchestrator, Check Run publisher
│   └── console/             # React 19 + TS strict + Vite 7 + Tailwind 4 (6 screens)
├── packages/
│   ├── contracts/           # Frozen v1 Pydantic models + exported JSON Schemas
│   ├── policy/              # Pure deterministic R1–R8 evaluator (AST-guarded)
│   ├── runner/              # Replay isolation, ephemeral ports, artifact helpers
│   ├── agents/              # 5-role hybrid AI orchestrator + Gemini / OpenAI / Disabled adapters
│   ├── github/              # App JWT/REST client, OAuth, webhooks, OIDC, manifest preflight
│   ├── evidence/            # Secret redaction + local / S3 artifact storage
│   └── observability/       # Structured logs, request IDs, Prometheus metrics
├── db/                      # 39-table SQLAlchemy 2.0 ORM, Alembic migrations, demo seeder
├── examples/
│   ├── commerce/            # Controlled shipping-default proof (HTTP + SQLite ledgers)
│   └── inventory/           # Second domain proof (R4, R6–R8)
├── benchmarks/              # 24-case catalog (16 public dev executed, 8 held-out slots)
├── ops/                     # Dockerfiles, Nginx config, Caddyfile, backup script
├── .github/workflows/       # CI, controlled commerce proof, pinned three-stage PR replay workflow
├── docs/                    # Architecture, ADRs, API handoff spec, setup, demo kit, screenshots
└── tests/                   # Unit, integration, contract, security, agent, resilience suites
```

---

## Implementation & Verification Status

Current evidence is maintained in [docs/current-validation.md](docs/current-validation.md) and the [submission package](docs/submission/README.md). The V4.1 status matrix is historical.

| Capability | Status | Verification |
| --- | --- | --- |
| Contracts, 8 JSON Schemas & pure R1–R8 engine | **Implemented & Executed** | `test_contracts.py`, `test_policy.py` |
| Controlled Commerce & Inventory proofs + repair check | **Implemented & Executed** | `test_commerce_e2e.py`, `test_inventory_and_bench.py` |
| Explicit worker dispatch + server-recomputed OIDC ingestion | **Implemented & Executed (Local)** | `test_v41_connected_security.py` (3/3) |
| GitHub OAuth, preflight, handshake & durable Check publisher | **Implemented & Executed (Mocked REST)** | `test_v41_github_lifecycle.py` (3/3) |
| 5-agent chaining, probe alters run, rejection & outage fallback | **Implemented & Executed (Test Adapter)** | `test_v41_agents_execution.py` (3/3) |
| 6-screen React Console + auth SSE + multi-viewport QA | **Implemented & Executed** | `npm run build` + `docs/screenshots/v41/qa-report.json` (24/24) |
| Lease heartbeat renewal, fencing, concurrency, cancellation | **Implemented & Executed (SQLite)** | `test_v41_resilience.py` (3/3) |
| Pinned Actions execution on a live PR | **Executed** | [PR #2](https://github.com/JaiAakash21/impacttrace-ai/pull/2) completed handoff and received a server-evaluated Blocked Check with four findings. |
| Live Gemini API inference (`GEMINI_API_KEY`) | **User-reported live validation** | Supplied Antigravity report states five roles passed. This checkout has no matching saved live receipt or configured model key, so independent reproduction remains pending. |
| Docker Compose + PostgreSQL runtime startup | **Implemented & Executed Locally** | Four services running; migrations upgraded, downgraded and re-upgraded on PostgreSQL; queued regression blocked and linked repair passed. See [validation](docs/current-validation.md). |
| 8 held-out blind benchmark cases & WooCommerce historical run | **Pending External Author / Runtime** | Unpopulated honestly; see [woocommerce_feasibility.md](benchmarks/evaluator/woocommerce_feasibility.md) |

---

## Security & Privacy Model

- **No untrusted execution on the coordinator:** Connected PR builds run solely in repository-owned GitHub Actions runners.
- **Strict OIDC + secret isolation:** PR `replay` job receives zero secrets and zero `id-token: write`; the separate `prepare` and `handoff` jobs receive OIDC issuance. Every token `jti` is recorded in `used_oidc_jtis` to block replay attacks.
- **Connected-mode lockdown:** Setting `EXECUTION_MODE=connected_github` disables `/v1/auth/dev-session` and anonymous demo access automatically.
- **Protected AI boundaries:** Agents cannot run shell commands, invent evidence IDs, modify `.github/workflows/`, `packages/policy/`, `policies/`, `tests/`, or `.impacttrace/`, approve repairs, or merge pull requests.
- **Fork safety:** Fork pull requests are capped at advisory check conclusions (`action_required`).
- **Configuration hygiene:** All secrets live in environment variables (see [`.env.example`](.env.example)); never commit credentials or private keys.

---

## Submission package

See [docs/submission/README.md](docs/submission/README.md) for the Devpost story, architecture, walkthrough script, release gates and Render deployment. The deployment plan must be reviewed before resources are created.

## Documentation

- [ARCHITECTURE.md](ARCHITECTURE.md) — System, database ER, and agent flow diagrams
- [docs/api/runner-handoff.md](docs/api/runner-handoff.md) — Two-job Actions contract, OIDC submission schema & rejection codes
- [docs/setup/github-app-setup.md](docs/setup/github-app-setup.md) — GitHub App permissions, local OAuth callback & HTTPS webhook setup
- [docs/demo/hackathon-kit.md](docs/demo/hackathon-kit.md) — 3-minute demo script, Devpost draft & judge Q&A
- [docs/adr/](docs/adr/) — Architecture Decision Records (`0001`–`0004`)
- [V4_1_STATUS.md](V4_1_STATUS.md) · [PROJECT_STATUS.md](PROJECT_STATUS.md) · [TASKS.md](TASKS.md) · [CHANGELOG.md](CHANGELOG.md)
