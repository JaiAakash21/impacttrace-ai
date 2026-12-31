> See [current submission architecture](docs/submission/architecture.md) for the three-stage connected runner, linked repairs and deployment topology. This document includes earlier design diagrams.

# ImpactTrace AI — Architecture

## 1. End-to-End System Flow

```mermaid
flowchart TD
    PR["Pull Request Opened / Synchronized"] --> WH["GitHub Webhook (HMAC-SHA256)"]
    WH --> API["FastAPI /v1 Control Plane"]
    UI["React + TS Console (6 Screens)"] --> API
    API --> DB[("PostgreSQL / SQLite\nRuns, Leases, Outbox, Audit")]
    DB --> W["Durable Worker\n(60s Lease / 15s Heartbeat / Fencing)"]
    W --> A["5-Agent Orchestrator\n(Budgets & Strict Handoffs)"]
    W --> EX["Isolated Execution Plane\n(GitHub Actions Linux / Local Loopback)"]
    EX --> B["Baseline Provider + Pinned Consumer"]
    EX --> C["Candidate Provider + Same Consumer"]
    B --> OBS["Independent Ledger Observer"]
    C --> OBS
    OBS --> ART[("Private Artifact Store\nLocal FS / S3-compatible")]
    OBS --> EVAL["Pure Deterministic R1-R8 Evaluator\n(No AI / No Network / No DB)"]
    EVAL --> OUT["Publication Outbox\n(Check Run & Console Report)"]
    OUT --> CHK["GitHub Check Run\nImpactTrace AI — Semantic Compatibility"]
    OUT --> UI
```

## 2. Five-Agent Hybrid Autonomy Loop

```mermaid
flowchart LR
    DIFF["Scoped PR Diff & Metadata"] --> CA["1. Change Analyst\n(Hypotheses + Citations)"]
    CA --> IM["2. Impact Mapper\n(Consumers + Control + Gaps)"]
    IM --> PD["3. Probe Designer\n(Registered Actions Only)"]
    PD --> RUN["Isolated Differential Replay"]
    RUN --> EV["Pure R1-R8 Rule Evaluator\n(Authoritative)"]
    EV --> SK["4. Skeptic\n(Controls, Repeats, Minimize)"]
    SK -->|"Needs Rerun / Shrink"| PD
    EV -->|"Confirmed Regression"| RA["5. Repair Agent\n(Proposed Diff Only)"]
    RA --> H["Human Review & Linked Verification Run"]
```

## 3. Core Database Relationships

```mermaid
erDiagram
    WORKSPACES ||--o{ WORKSPACE_MEMBERSHIPS : has
    USERS ||--o{ WORKSPACE_MEMBERSHIPS : joins
    WORKSPACES ||--o{ PROJECTS : owns
    GITHUB_INSTALLATIONS ||--o{ REPOSITORIES : authorizes
    REPOSITORIES ||--o| PROJECTS : maps
    PROJECTS ||--o{ CONSUMERS : tracks
    CONSUMERS ||--o{ WORKFLOWS : exposes
    PROJECTS ||--o{ POLICIES : defines
    POLICIES ||--o{ POLICY_REVISIONS : versions
    POLICY_REVISIONS ||--o{ BUSINESS_RULES : contains
    PROJECTS ||--o{ FIXTURES : freezes
    PROJECTS ||--o{ INVESTIGATION_RUNS : executes
    INVESTIGATION_RUNS ||--o{ JOBS : schedules
    INVESTIGATION_RUNS ||--o{ EXECUTION_ATTEMPTS : runs
    EXECUTION_ATTEMPTS ||--o{ OBSERVATIONS : records
    EXECUTION_ATTEMPTS ||--o{ TRACE_STEPS : captures
    INVESTIGATION_RUNS ||--o{ FINDINGS : produces
    FINDINGS ||--o{ REPAIR_PROPOSALS : receives
    FINDINGS ||--o{ WAIVERS : scopes
    INVESTIGATION_RUNS ||--o{ VERIFICATION_RUNS : links
    INVESTIGATION_RUNS ||--o{ RUN_EVENTS : streams
    INVESTIGATION_RUNS ||--o{ PUBLICATION_OUTBOX : publishes
```

## 4. Trust Boundaries

1. **Control Plane (`apps/api`, `apps/worker`, `db/`):** Holds GitHub App credentials, webhook secret, session signing, and model keys. Never executes untrusted PR code.
2. **Execution Plane (GitHub Actions / controlled local sandboxes):** Runs pinned baseline and candidate provider builds against the same consumer build with zero privileged secrets.
3. **Evidence Plane (`packages/evidence/`):** Redacts secrets before persistence, enforces path/size limits, and verifies SHA-256 digests on read.
4. **Policy Plane (`packages/policy/`):** Zero network/DB/FS/LLM imports (enforced by AST test in `tests/test_policy.py`).
5. **AI Layer (`packages/agents/`):** Strictly typed handoff envelopes, unregistered-action rejection, unknown-evidence-ID rejection, protected-path guards on repairs, hard call/token ceilings, and honest unavailable fallback.
