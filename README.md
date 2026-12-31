<div align="center">

# ImpactTrace AI

**Catch the API changes that still return `200 OK` but break the business.**

Agentic semantic API regression detection, isolated differential execution, deterministic business-rule evaluation, and independently verified repair workflows.

[![CI](https://github.com/JaiAakash21/impacttrace-ai/actions/workflows/ci.yml/badge.svg)](https://github.com/JaiAakash21/impacttrace-ai/actions)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-1D4ED8?style=flat-square&logo=python&logoColor=white)
![React 19](https://img.shields.io/badge/React-19-0F172A?style=flat-square&logo=react&logoColor=61DAFB)
![PostgreSQL 16](https://img.shields.io/badge/PostgreSQL-16-1D4ED8?style=flat-square&logo=postgresql&logoColor=white)
![GitHub Actions OIDC](https://img.shields.io/badge/GitHub%20Actions-OIDC-067647?style=flat-square&logo=githubactions&logoColor=white)
![Google Gemini](https://img.shields.io/badge/AI-Google%20Gemini-4285F4?style=flat-square&logo=googlegemini&logoColor=white)

*Built for the Zyrelyx Global AI Hackathon*

**[Live Console](https://impacttrace-ai-free-ftwf.onrender.com)** · **[Hosted Proof](#live-hosted-proof)** · **[Architecture](#architecture)** · **[Screens](#console-screens)** · **[Quick Start](#quick-start)** · **[Docs](#documentation)**

</div>

---

![ImpactTrace AI Finding screen showing a reproduced semantic regression on Checkout A](docs/screenshots/submission/connected-finding-1440.png)

## The Problem

Traditional API compatibility tools detect structural breaks—removed endpoints, missing fields, changed types, and invalid status codes. They miss **semantic regressions** where the HTTP status stays `200 OK` and the JSON schema stays valid, yet the customer experiences the wrong business outcome:

| Change | HTTP Status | Schema Check | Business Impact |
| --- | :---: | :---: | --- |
| Shipping provider flips default `standard` → `express` | `200 OK` | Passes | Shopper is charged `₹150` instead of `₹50` |
| Unit normalizer returns `kg` where callers expect `g` | `200 OK` | Passes | Downstream records `5` instead of `5,000 g` |
| Pagination silently drops or duplicates an ID | `200 OK` | Passes | Orders or inventory rows disappear |
| Retry writes two orders or skips a charge | `200 OK` | Passes | Duplicate fulfillment or lost revenue |

**ImpactTrace AI answers one engineering question:**

> *"Can this pull request merge without breaking an existing business workflow?"*

It combines **bounded AI-guided investigation**, **isolated execution of pinned provider and consumer source trees**, **independent ledger observations**, and a **pure deterministic policy engine (`R1–R8`)**. **An LLM never holds merge authority.** Passing checks always say **"No violation found"**—never `"Safe"`.

---

## Live Hosted Proof

Everything below was executed end to end against the live Render deployment, managed PostgreSQL 16 database, GitHub App installation `199492149`, pinned reusable workflow `8b9afb677818b21a663f04cb4352873e5a52bbdc` (`reporting` mode), and real GitHub Actions runners. Full receipt: [`docs/submission/hosted-proof-summary.json`](docs/submission/hosted-proof-summary.json).

| Artifact | Result | Link / Identifier |
| --- | --- | --- |
| **Live Hosted Console** | HTTP `200` (`/health`, `/ready`) | [`impacttrace-ai-free-ftwf.onrender.com`](https://impacttrace-ai-free-ftwf.onrender.com) *(free DB expires Jan 30, 2027)* |
| **Approved Policy & Fixture** | Immutable SHA-256 digests | `policy-commerce-v1` `sha256:6b189c5b…c273b` · `fixture-cart-v1` `sha256:475b0789…bb5c` |
| **Deliberate Regression PR #2** | Open, draft, unmerged (1-line diff) | [PR #2](https://github.com/JaiAakash21/impacttrace-ai/pull/2) (`examples/commerce/provider/server.py`: `standard` → `express`) |
| **Hosted Regression Run** | **`Blocked`** (`69.82s`, `5/5`, `15` checks) | `run_69158166351d441fac50df4aad076c3a` · [Actions `52962915147`](https://github.com/JaiAakash21/impacttrace-ai/actions/runs/52962915147) · [Check `163980462161`](https://github.com/JaiAakash21/impacttrace-ai/runs/163980462161) |
| **Findings on PR #2** | `4` new regressions · `2` baseline faults | `R1`/`R2` failed `2/2` on `checkout-a`; control `checkout-b` passed `2/2` |
| **Linked Consumer Repair** | **`No violation found`** (`125.82s`, `5/5`, `15/15`) | `run_0451f6168b774fe0ad835dad813e704c` (`a59a75ce`) · [Actions `52963535808`](https://github.com/JaiAakash21/impacttrace-ai/actions/runs/52963535808) · [Check `163982389985`](https://github.com/JaiAakash21/impacttrace-ai/runs/163982389985) |
| **Original Verdict Integrity** | Parent **`Blocked`** preserved | Separate Check name: `ImpactTrace AI — Repair Verification` |
| **Post-Restart Durability** | `4/4` artifacts SHA-256 verified | Retrieved `HTTP 200` (`backend=postgres`, `redacted=true`) after Render restart (`fz95j`) |
| **Deployment PR #4** | Merged (`8/8` checks green) | [PR #4](https://github.com/JaiAakash21/impacttrace-ai/pull/4) (`26e4220`) |

> **Honest AI behavior observed in live runs:** During the hosted PR #2 regression, Gemini (`gemini-3.5-flash-lite`) returned transient `503 UNAVAILABLE` errors on early stages—yet deterministic replay still completed and published the **Blocked** Check, and `Skeptic` + `Repair Agent` recovered (`3,733` tokens, `$0.00275`). During the hosted repair run, our strict validator rejected an `Impact Mapper` output citing unknown evidence IDs (`2,361` tokens, `$0.00187`). In a separate controlled local run ([`live-gemini.json`](docs/submission/live-gemini.json)), all five roles completed in `85.5s` (`3,671` input / `945` output tokens, `20` attempts, `0` extra pairs).

*Controlled fixture disclosure:* Checkout inputs and test charges are simulated fixtures with no production customer data. GitHub webhooks, source checkouts, Actions execution, HTTP/SQLite ledger observations, OIDC handoff, PostgreSQL storage, and GitHub Check publication are real.

---

## Research & Engineering Effort

Building ImpactTrace AI required solving real distributed-systems, security, and CI/CD problems rather than stopping at a demo UI:

- **Silent semantic failure research:** Studied why schema-valid HTTP `200 OK` changes escape OpenAPI/type checks (default flips, minor-unit drift, decimal rounding, pagination drops, retry duplicates, and state-machine drift) and designed the pure `R1–R8` operator model with integer minor units and `Decimal`. We also evaluated historical open-source regressions for reproduction feasibility ([`benchmarks/evaluator/woocommerce_feasibility.md`](benchmarks/evaluator/woocommerce_feasibility.md)) and documented dependency constraints honestly.
- **Trust-boundary engineering:** Hardened GitHub Actions execution into three separate jobs (`prepare`, secretless `replay`, and single-use OIDC `handoff`) after discovering that unrelated repository workflows could bind to an active investigation, and enforced server-side verdict recomputation against pinned workflow and consumer revisions.
- **Production integration fixes:** Real PostgreSQL and live GitHub runs exposed identifier-length constraints, worker lease-claim races, concurrent event sequence collisions, webhook latency timeouts, and unauthenticated `401` sign-in UX dead-ends—each resolved with targeted regression tests (`tests/test_v41_*.py`).
- **Durability & resilience:** Built PostgreSQL-backed redacted artifact storage (`artifact_bodies`) verified via SHA-256 across container restarts, fenced worker heartbeats, transactional Check Run outbox recovery, and graceful degradation when external model APIs return `503` or invalid citations.

---

## Core Features

1. **Three-stage trust boundary for connected PRs** — Untrusted PR code executes inside a secretless GitHub Actions `replay` job (`contents: read` only). Separate `prepare` and `handoff` jobs hold `id-token: write` to resolve frozen context and submit sanitized observations via single-use OIDC JWTs.
2. **Server-recomputed verdicts** — `POST /v1/runner/artifacts` validates repository, installation, workflow pin, harness SHA, `head_sha` (distinct from `merge_sha`), `actions_run_id`, `actions_run_attempt`, and replay-protected `jti`. It ignores any runner-proposed verdict and recomputes decisions server-side from frozen policies.
3. **5-agent bounded AI orchestration** — `Change Analyst → Impact Mapper → Probe Designer → Execution Runner → Rule Evaluator → Skeptic → Repair Agent` operate under strict Pydantic schemas, persisted call/token/probe budgets, and evidence-ID allowlists. Mandatory replay continues deterministically during model outages.
4. **Pure deterministic rule engine (`R1–R8`)** — AST-guarded module with zero LLM, network, database, or filesystem imports. Uses integer minor currency units and `Decimal`.
5. **Linked repair verification** — Proposed consumer or provider fixes run in a separate linked execution across the original failing case, unaffected controls, alternate selections, mandatory suite, and effect counts—leaving parent failing evidence immutable.
6. **PostgreSQL durability & artifact integrity** — Runs, fenced worker jobs, audit logs, and redacted evidence artifact bodies live in PostgreSQL 16. Authenticated downloads verify SHA-256 server-side and in the browser UI (`/runs/:id/live`).

---

## Architecture

```mermaid
flowchart LR
    PR["Pull Request Opened / Synced"] --> WH["Verified Webhook<br/>(HMAC-SHA256 + dedup)"]
    WH --> API["FastAPI Control Plane<br/>(/v1 + PostgreSQL 16)"]
    API --> Q["Durable Job Queue<br/>(fenced leases + heartbeat)"]
    Q --> AG["5 Bounded AI Roles<br/>(propose only)"]
    PR --> PREP["Actions: prepare<br/>(OIDC + frozen context)"]
    PREP --> J1["Actions: replay<br/>(contents: read, NO secrets)"]
    J1 -->|"2 clean pairs:<br/>base vs head + pinned consumer"| ART["Sanitized Observations<br/>(evidence_bundle.v1.json)"]
    ART --> J2["Actions: handoff<br/>(fresh id-token: write)"]
    J2 -->|"OIDC JWT + JTI"| ING["POST /v1/runner/artifacts<br/>(Server-side Eval)"]
    ING --> EV["Pure Rules R1–R8<br/>(No LLM, No I/O)"]
    EV --> OUT["Transactional Outbox<br/>(Durable Check Publisher)"]
    OUT --> GH["GitHub Check Run"]
    ING --> PG["PostgreSQL Artifact Store<br/>(SHA-256 Verified)"]
    ING --> UI["6-Screen React Console<br/>(SSE + Artifact Verify UI)"]
```

See [ARCHITECTURE.md](ARCHITECTURE.md) and [docs/api/runner-handoff.md](docs/api/runner-handoff.md) for the database ER model, agent handoff contract, and webhook↔Actions protocol.

---

## Deterministic Business-Rule Engine (`R1–R8`)

| Rule | Operator | Business Assertion |
| --- | --- | --- |
| **R1** | `field_equals` | Delivered shipping method equals shopper selection |
| **R2** | `reference_sum` | Charged minor-unit total equals basket + fixed approved reference fee |
| **R3** | `effect_counts` | One logical submission creates exactly 1 order, 1 charge, and 1 fulfillment |
| **R4** | `unit_conversion` | Quantity/currency conversion matches canonical unit (`5 kg → 5,000 g`) |
| **R5** | `half_up_rounding` | Decimal rounding follows half-up rules (no binary float) |
| **R6** | `ordered_unique_ids` | Paginated results preserve order, completeness, and uniqueness |
| **R7** | `state_action_matrix` | Entity state permits only approved actions |
| **R8** | `downstream_effects_once` | Required downstream business events fire exactly once |

**Verdict precedence:** `BLOCK` → `HOLD` (`Inconclusive`) → `PASS_WITH_ADVISORIES` → `PASS` (`No violation found`). Confirmed regressions require **2/2 clean baseline passes** and **2/2 clean candidate failures**. Missing or null observations yield `INCONCLUSIVE`—never silent passes. Waivers require owner identity, reason, candidate digest, exact scope, and expiry while preserving raw failed observations.

---

## Console Screens

All six screens share a calm, accessible light UI (`Inter`, `JetBrains Mono`, 8px grid, icon + text verdicts) verified across `1440`, `1024`, `768`, and `390` px (`0` horizontal overflow, `0` unexpected console errors).

| Start & GitHub Onboarding (`/`) | Runs List (`/runs`) |
| --- | --- |
| ![Start and GitHub onboarding screen](docs/screenshots/v41/start-1440.png) | ![Runs list with server filters and pagination](docs/screenshots/v41/runs-1440.png) |

| Finding — Non-Commerce Domain (`/runs/:id`) | Fix Check — Linked Verification (`/runs/:id/verify`) |
| --- | --- |
| ![Inventory domain R4 finding showing 5,000 g vs 5 g](docs/screenshots/v41/finding-inventory-1440.png) | ![Fix verification checklist and 15/15 passing matrix](docs/screenshots/v41/fix-check-1440.png) |

| Live Run — Roles + SSE (`/runs/:id/live`) | Business Rules & Audit (`/rules`) |
| --- | --- |
| ![Live run timeline including Repair Agent](docs/screenshots/v41/live-1440.png) | ![Project-scoped business rules and audit history](docs/screenshots/v41/rules-1440.png) |

---

## Multi-Domain Proofs & Public Benchmark

### Controlled Executable Applications (Real HTTP + Isolated SQLite Ledgers)
- **Commerce shipping default (`examples/commerce/`, R1–R3):** Reproduces the `standard` (`₹1,050`) → `express` (`₹1,150`) default flip on `checkout-a` in `2/2` runs, confirms control `checkout-b` passes on both sides, isolates pre-existing baseline faults on `checkout-a-express`, verifies retry effect counts (`1/1/1`), and clears `No violation found` (`5/5` scenarios, `15/15` checks) in a separate linked repair run.
- **Inventory & pagination (`examples/inventory/`, R4, R6–R8):** Second domain running on the exact same rule engine and UI with zero commerce hardcoding—catches `5,000 g` vs `5 g` unit errors, duplicate pagination IDs, invalid state transitions, and missing downstream events.

### Public 16-Case Development Benchmark (`fixture_policy_scoring`)

> Scores 16 pre-built public development observation fixtures against `R1–R8` ([`artifacts/benchmark/benchmark_report.md`](artifacts/benchmark/benchmark_report.md)), kept strictly separate from live HTTP+SQLite proofs. **8 held-out slots remain unpopulated pending an independent author** and are not claimed as blind evaluation.

| Configuration | Correct Blocks | Expected Blocks | False Blocks | False Approvals | Precision | Recall |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `structural_schema_diff` | 0 | 11 | 1 | 11 | `0.0` | `0.0` |
| `fixed_replay_r1_r8` | 11 | 11 | 0 | 0 | `1.0` | `1.0` |
| `agent_guided_replay` | unavailable | — | — | — | unavailable | unavailable |

*(When run without `GEMINI_API_KEY`, `agent_guided_replay` reports `unavailable_no_model_credentials` honestly instead of inventing metrics.)*

---

## Quick Start

Zero paid services or external API keys are required to run the controlled local stack.

### Option A — Docker Compose (PostgreSQL + API + Worker + Console)
```bash
cp .env.example .env
docker compose up --build
```

### Option B — Native Local Development (Python 3.11+ & Node 20+)
```powershell
# Terminal 1 — API
python -m pip install -e ".[dev]"
python -m alembic upgrade head
python -m uvicorn apps.api.main:app --host 127.0.0.1 --port 8000

# Terminal 2 — Background Worker
python -m apps.worker.main

# Terminal 3 — React Console
cd apps/console
npm ci
npm run dev -- --host 127.0.0.1 --port 5174
```

Open `http://127.0.0.1:5174/` and click **Run demo scenario** (API OpenAPI docs: `http://127.0.0.1:8000/docs`).

### Reproducible Proofs, Lint & Tests
```powershell
python -m examples.commerce.cli export-schemas
python -m examples.commerce.cli run-proof --output artifacts/phase1-proof
python -m examples.inventory.cli run-proof --output artifacts/inventory-proof
python -m benchmarks.evaluator.runner --output artifacts/benchmark
ruff check packages apps examples benchmarks db tests
python -m pytest -v
cd apps/console && npm run build
```

Latest verified suite on `c1a9cd2` (with PostgreSQL 16): **`54 passed, 1 skipped`** (`test_opt_in_live_gemini_change_analyst` skipped without `GEMINI_API_KEY` in shell), Ruff clean, Alembic `upgrade head → downgrade base → upgrade head` passed, and console TypeScript + Vite build passed. Subsequent PR #4 commits (`e38972d`, `9c9c4f8`, `19ea8ab`) passed all `8/8` GitHub CI and live hosted verification checks.

---

## Security & Trust Boundaries

- **No untrusted execution on the coordinator** — Connected PR builds run solely inside repository-owned GitHub Actions runners.
- **OIDC & secret isolation** — PR `replay` receives zero secrets and zero `id-token: write`. Single-use token `jti` values are persisted to block replay attacks.
- **Connected-mode lockdown** — `EXECUTION_MODE=connected_github` automatically disables `/v1/auth/dev-session` and anonymous demo access.
- **Protected policy & AI boundaries** — Agents cannot execute shell commands, invent evidence IDs, edit `.github/workflows/`, `packages/policy/`, `policies/`, `tests/`, or `.impacttrace/`, approve repairs, or merge pull requests.
- **Fork safety** — Fork pull requests are capped at advisory check conclusions (`action_required`).
- **Configuration hygiene** — All secrets come from environment variables (see [`.env.example`](.env.example)); never commit credentials or private keys.

---

## Repository Structure

```text
impacttrace-ai/
├── apps/
│   ├── api/                 # FastAPI /v1 service, auth, config, OIDC ingestion, fixture/artifact APIs
│   ├── worker/              # Durable PostgreSQL job queue, stage orchestrator, Check Run publisher
│   └── console/             # React 19 + TS strict + Vite 7 + Tailwind 4 (6 screens)
├── packages/
│   ├── contracts/           # Frozen v1 Pydantic models + exported JSON Schemas
│   ├── policy/              # Pure deterministic R1–R8 evaluator (AST-guarded)
│   ├── runner/              # Replay isolation, ephemeral ports, artifact helpers
│   ├── agents/              # 5-role hybrid AI orchestrator (Gemini / OpenAI / Disabled adapters)
│   ├── github/              # App JWT/REST client, OAuth, webhooks, OIDC, manifest preflight
│   ├── evidence/            # Secret redaction + local / PostgreSQL / S3 artifact storage
│   └── observability/       # Structured logs, request IDs, Prometheus metrics
├── db/                      # SQLAlchemy 2.0 ORM, Alembic migrations (incl. artifact_bodies)
├── examples/
│   ├── commerce/            # Shipping-default reference proof (HTTP + SQLite ledgers)
│   └── inventory/           # Second domain proof (R4, R6–R8)
├── benchmarks/              # 24-case catalog (16 public dev executed, 8 held-out slots)
├── ops/                     # Dockerfiles, Nginx, Caddyfile, Actions OIDC handoff script
├── .github/workflows/       # CI, controlled commerce proof, pinned three-stage PR replay workflow
├── docs/                    # Architecture, ADRs, runner handoff spec, submission receipts & screenshots
└── tests/                   # Unit, contract, security, agent, resilience, and PostgreSQL tests
```

---

## Known Limitations & Disclosures

- **Controlled fixtures:** The commerce and inventory proofs use controlled test fixtures and simulated charges (no real payment processor or production customer data).
- **Observer isolation:** In the GitHub Actions reference runner, candidate code and observer share a disposable runner OS; containment against deliberately malicious candidate code is future work.
- **Benchmark scope:** The 8 held-out benchmark slots await an independent author and are not claimed as blind evaluation.
- **Free-tier hosting:** The free Render PostgreSQL database expires **January 30, 2027**; export evidence and backups before expiry.
- **Third-party & AI disclosure:** See [`THIRD_PARTY.md`](THIRD_PARTY.md).

---

## Documentation

- [ARCHITECTURE.md](ARCHITECTURE.md) — System, database ER, and agent orchestration diagrams
- [docs/submission/README.md](docs/submission/README.md) — Complete hackathon submission package & proof links
- [docs/submission/hosted-proof-summary.json](docs/submission/hosted-proof-summary.json) — Machine-readable hosted proof receipt
- [docs/submission/deployment.md](docs/submission/deployment.md) — Render & local Docker deployment guide
- [docs/api/runner-handoff.md](docs/api/runner-handoff.md) — Three-stage Actions contract & OIDC submission schema
- [docs/setup/github-app-setup.md](docs/setup/github-app-setup.md) — GitHub App permissions, OAuth callback & webhook setup
- [docs/adr/](docs/adr/) — Architecture Decision Records (`0001`–`0004`)
- [CHANGELOG.md](CHANGELOG.md) · [THIRD_PARTY.md](THIRD_PARTY.md)
