# ADR 0001 — Phase 1 Shared Contract, Pure Evaluator, and Controlled Proof

- **Status:** Accepted (Phase 1)
- **Date:** 2026-12-30
- **Scope:** `packages/contracts`, `packages/policy`, `packages/runner`, `examples/commerce`

## Context

ImpactTrace AI evaluates whether a proposed provider change breaks real consumer workflows while returning schema-valid responses. Phase 0 established the approved Finding UI using static synthetic data. Before adding FastAPI, PostgreSQL, GitHub App webhooks, or AI agents, we need a strict versioned data contract, a pure deterministic policy evaluator, and real executable baseline/candidate applications that prove semantic regression detection and repair verification end to end.

## Decisions

1. **Strict versioned Pydantic v2 contracts (`schema_version = "1.0.0"`):**
   - All domain records use `extra="forbid"`, UTC timestamps, explicit ISO-4217 currency codes, and **integer minor monetary units** (`amount_minor`, e.g., paise for `INR`). Floating-point money is prohibited.
   - Immutable content digests (`sha256` over canonical sorted-key UTF-8 JSON) pin policies, fixtures, normalized scenario inputs, artifacts, evidence bundles, and reports.
   - JSON Schemas are exported deterministically to `packages/contracts/schemas/*.v1.schema.json` for cross-language and future OpenAPI/console use.

2. **Four orthogonal status dimensions:**
   - `RunPhase` tracks execution lifecycle (`queued → discovery → replay → evaluation → reporting → complete`, plus `cancelled`, `superseded`, `system_error`).
   - `RuleStatus` tracks raw observed rule outcomes (`pass`, `fail`, `inconclusive`, `not_tested`, `not_applicable`) and is never erased by waivers.
   - `FindingClassification` captures pairwise comparison outcomes (`regression`, `pre_existing`, `baseline_fault`, `needs_review`, `inconclusive`, `intended_change`, `pass`, `system_error`).
   - `ReleaseDecision` drives merge clearance (`block`, `hold`, `pass_with_advisories`, `pass`, `system_error`). Passing runs are labeled `"No violation found"`, never `"Safe"`.

3. **Pure deterministic policy evaluator (`packages/policy`):**
   - Zero network, database, filesystem, subprocess, or model SDK dependencies (enforced by an AST import-purity test).
   - Evaluates declarative rules **R1–R8** using fixture/input-derived expectations—never the provider's own quote and never hardcoded checkout strings.
   - Requires `required_repeats` (default `2`) clean completed pairs before confirming a `regression`. Infrastructure retries generate distinct `execution_id` values under the same logical `(run_id, scenario_id, consumer_id, side, repeat)` key, keeping retry history separate from confirmation evidence.
   - Waivers bind strictly to `(project_id, rule_id, rule_revision, workflow_id, consumer_id, candidate_digest)` and require non-revoked status with `expires_at > evaluation_time`. Changing the candidate digest or expiring a waiver immediately causes the regression to block again.
   - Precedence: unwaived `regression` (`block`) > mandatory `inconclusive` (`hold`) > advisories/waivers/pre-existing/inferred (`pass_with_advisories`) > clean mandatory pass (`pass`).

4. **Isolated executable commerce fixture (`examples/commerce`):**
   - Provider (`v1`, `v2`) and consumers (`checkout_a`, `checkout_b`, `checkout_a_fixed`) run as separate HTTP servers on ephemeral loopback ports with isolated temporary SQLite ledgers per attempt.
   - Every report records `provenance = "controlled_execution"` and labels simulated dependencies (`test-mode payment ledger`) honestly.
   - First-divergence detection compares normalized baseline and candidate step traces dynamically—no step index or expected failure is hardcoded in the runner or evaluator.
   - Independent observation reads orders, test charges, and fulfillments directly from the SQLite ledger (never trusting only the checkout quote response).

5. **Phase 2 GitHub Actions compatibility:**
   - `examples/commerce/manifest.json` defines the versioned repository manifest structure (`build`, `health`, `reset`, `test`, `observe`) expected by future connected repositories.
   - `.github/workflows/controlled-commerce-proof.yml` runs the controlled proof on disposable Linux runners with `permissions: contents: read` and zero secrets.

## Consequences & Trade-offs

- **Pro:** Fast, reproducible, zero-external-cost Phase 1 proof with strong isolation and testable contracts.
- **Con:** Local SQLite ledgers and loopback HTTP simulate the deployment topology of Phase 2; PostgreSQL persistence, GitHub App OIDC identity, independent remote observers, and multi-agent discovery remain out of scope until Phases 2–3.
