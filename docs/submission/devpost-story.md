# ImpactTrace AI

**Catch the API changes that still return 200 OK but break the business.**

## Inspiration

An API can keep the same endpoints, fields, types, and HTTP 200 status codes while silently changing what a customer receives or pays. A shipping provider default changing from standard to express delivery makes an unchanged checkout charge more than the shopper selected. Release reviewers need to see the business failure, its first divergence, and reproducible evidence—not just a structural schema diff.

## What it does

ImpactTrace investigates a GitHub pull request and executes the same pinned consumer build against both baseline and candidate provider source trees. Approved deterministic rules (R1–R8) evaluate independent observations such as delivery selection, charged totals in minor currency units, and exactly-once order/charge/fulfillment effects. Two clean pairs confirm a regression; missing evidence yields an inconclusive hold; pre-existing baseline faults are reported separately.

Reviewers get a Finding screen with old/new outcomes, request/response/code evidence, control consumer results, rule provenance, and testing limits. A reviewed repair runs in a separate linked verification execution against the original mandatory cases while preserving the original failing report.

## How we built it

Five bounded AI agent roles handle change analysis, impact mapping, probe design, skeptical review, and repair proposals. Google Gemini (`gemini-3.5-flash-lite`) outputs pass strict Pydantic validation, evidence-ID checks, and action allowlists before any proposal can affect execution. An independent, pure deterministic rule engine—never an LLM—decides every merge verdict.

The control plane runs FastAPI, PostgreSQL 16 (storing both relational metadata and redacted evidence artifact bytes), SQLAlchemy, Alembic, a durable worker with fenced leases, and a transactional publication outbox. Repository-owned GitHub Actions performs execution inside a pinned reusable workflow (`8b9afb677818b21a663f04cb4352873e5a52bbdc`) separating `prepare`, secretless `replay`, and OIDC `handoff`. React, TypeScript, Vite, Tailwind CSS, TanStack Query, Zustand, and Zod power six review and onboarding screens.

## Challenges

Real GitHub and hosted deployment integration surfaced issues isolated demos miss: PostgreSQL identifier capacity, worker claim races, concurrent event sequences, webhook latency, chicken-and-egg unauthenticated UI flows, and unrelated CI workflows attempting to bind to an investigation. We added targeted regressions, strict approved-policy binding, a maintainer policy/fixture JSON import UI, and client+server SHA-256 artifact integrity verification.

During our live hosted regression run, Gemini also returned a real transient `503 UNAVAILABLE` spike on the first three stages—and during repair verification our strict validator caught and rejected an `Impact Mapper` output citing an unknown evidence ID. Both proved the core architecture in production: deterministic replay still completed and blocked accurately when AI was degraded, and invalid AI citations were blocked automatically.

## Accomplishments

- **Live hosted regression proof (PR #2, open/draft/unmerged):** GitHub webhook → Render coordinator → Actions [`52962915147`](https://github.com/JaiAakash21/impacttrace-ai/actions/runs/52962915147) (`prepare`/`replay`/`handoff` succeeded) → PostgreSQL OIDC ingestion → Check [`163980462161`](https://github.com/JaiAakash21/impacttrace-ai/runs/163980462161) (**Blocked**, `5/5` scenarios, `15` rule checks, 4 confirmed regressions + 2 baseline faults, `69.82s`).
- **Live hosted linked repair verification:** Consumer fix `a59a75ce498bab9059b8f3e37b27080342d5ba6c` → Actions [`52963535808`](https://github.com/JaiAakash21/impacttrace-ai/actions/runs/52963535808) → separate Check [`163982389985`](https://github.com/JaiAakash21/impacttrace-ai/runs/163982389985) (**No violation found**, `5/5` scenarios, `15/15` checks, `125.82s`) while preserving the parent **Blocked** verdict.
- **Restart-durable PostgreSQL evidence:** Restarted the free Render service (`container fz95j`) and verified all four redacted artifacts returned HTTP `200`, `backend=postgres`, and exact SHA-256 digest matches.
- **Separate controlled live Gemini run (`docs/submission/live-gemini.json`):** All five roles completed on `gemini-3.5-flash-lite` in `85.5s` (`3,671` input / `945` output tokens, `20` attempts, `0` extra scenario pairs, **Blocked**).

## What we learned

Useful agentic systems need testable authority boundaries, verifiable evidence provenance, and honest failure states. AI is most valuable when it proposes hypotheses, probes, and diffs that real execution and deterministic policy rules independently verify. Because passing checks only cover tested rules and scenarios, the product reports **"No violation found"** rather than "Safe."

## What's next

Strengthen observer isolation against malicious candidate code, add reviewed adapters for additional application stacks, evaluate agent discovery on independently authored blind benchmarks, and export evidence before the free Render PostgreSQL database expires on **January 30, 2027**.

## Built with

Python, FastAPI, PostgreSQL, SQLite, SQLAlchemy, Alembic, Pydantic, Google Gemini, GitHub Apps, GitHub Actions OIDC, React, TypeScript, Vite, Tailwind CSS, TanStack Query, Zustand, Zod, Docker, and Playwright.

## Links & limitations

- **Live console:** https://impacttrace-ai-free-ftwf.onrender.com (free Render tier; database expires January 30, 2027; connected workspace findings require GitHub OAuth)
- **Public source repository:** https://github.com/JaiAakash21/impacttrace-ai
- **Disclosures:** Commerce inputs are controlled fixtures with simulated test charges (no production customer data). Independent blind scenarios and hostile candidate-code observer isolation are documented limitations. Third-party and AI assistance disclosure is in `THIRD_PARTY.md`.
