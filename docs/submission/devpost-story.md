# ImpactTrace AI

**Catch the API changes that still return 200 OK but break the business.**

## Inspiration

An API can keep the same endpoints, fields, types and successful status codes while changing what a customer receives or pays. A provider default changing from standard to express delivery can make an unchanged checkout charge more than the shopper selected. A release reviewer needs to see the business failure, its first divergence and reproducible evidence.

## What it does

ImpactTrace investigates a GitHub pull request and executes the same pinned consumer against the old and new provider source trees. An approved policy checks outcomes such as delivery selection, charged totals and exactly-once order/charge effects. Two clean baseline/candidate pairs support a confirmed regression. Missing evidence produces an inconclusive hold. Existing baseline faults are reported separately.

The reviewer gets a Finding screen with old/new outcomes, request/response/code evidence, controls, rule provenance and testing limits. A reviewed repair runs separately against the original cases and preserves the failing report.

## How we built it

Five bounded agent roles handle change analysis, impact mapping, probe design, skeptical review and repair proposals. Gemini outputs pass typed validation and action allowlists before proposals affect execution. A deterministic rule engine decides from observations.

The control plane uses FastAPI, PostgreSQL, SQLAlchemy, durable jobs with fenced leases and a publication outbox. Repository-owned GitHub Actions performs execution. A pinned reusable workflow separates preparation, secretless replay and OIDC handoff. The server verifies identity and revisions, recomputes rules, and publishes a GitHub Check. React and TypeScript provide six review and onboarding screens.

## Challenges

Real integration exposed issues that isolated demos missed: PostgreSQL identifier capacity, worker claim races, concurrent event sequences, webhook latency, and unrelated CI workflows binding to an investigation. We added targeted regressions and exercised the flow on an actual pull request. Repair verification also needed explicit consumer/provider targets and immutable policy, fixture and scenario lineage.

## Accomplishments

The authorized provider-change PR completed GitHub Actions evidence handoff and received a server-evaluated Blocked check with four confirmed findings. CI exercised both the frontend and PostgreSQL runtime. The project supports deterministic mandatory checks when the model is unavailable and labels unavailable AI roles.

## What we learned

Useful agent systems need testable authority boundaries, trustworthy evidence and clear failure states. Model suggestions are valuable when they can be executed and independently checked. A passing result is scoped to tested rules and cases, so the product says “No violation found.”

## What's next

Validate stronger observer isolation against malicious candidate code, add reviewed adapters for more application stacks, and evaluate agent discovery on independently authored blind cases. The included commerce adapter is a reference integration; other repositories require their own approved rules and adapter.

## Built with

Python, FastAPI, PostgreSQL, SQLite, SQLAlchemy, Alembic, Pydantic, Google Gemini, GitHub Apps, GitHub Actions OIDC, React, TypeScript, Vite, Tailwind CSS, TanStack Query, Zustand, Zod and Playwright.

## Final fields to verify

The public console is https://impacttrace-ai-free-ftwf.onrender.com. Include every team member in the Devpost team and provide judges access to the private repository or an approved source distribution. The linked repair cleared in the recorded GitHub proof. A separate controlled live run completed all five Gemini roles in 85.5 seconds with 3,671 input and 945 output tokens. The hosted workspace policy and hosted regression proof are still pending.
