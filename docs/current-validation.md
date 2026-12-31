# Current implementation validation

The working checkout is the existing Antigravity repository. Changes are published on `codex/github-live-integration` for review in PR #1.

## Implemented and exercised

- Six React screens, frontend type check and production build.
- Deterministic business-rule evaluator and controlled commerce and inventory execution.
- PostgreSQL migrations, asynchronous worker, durable publication outbox and linked repair verification.
- Migration `4d6a92b713ef` expands execution identifiers and their foreign keys to 512 characters. PostgreSQL upgrade, downgrade and upgrade were exercised.
- Real PostgreSQL regression `run_3c3aae681484449bae4d01a4c0696e49` blocked and linked repair `run_44db525e73d0472f96f3257abf8a8bb4` passed. The original report digest remained unchanged. Reports are in `artifacts/postgres-runtime-proof/`.
- GitHub App `impacttrace-ai-jaiaakash21` was created and installed only on `JaiAakash21/impacttrace-ai`. OAuth, repository discovery and registration succeeded.
- Genuine GitHub pull-request and workflow webhook deliveries were accepted. A connected investigation was created and its inconclusive check was published. This validates webhook reception and publication, but does not demonstrate semantic evidence from Actions.
- The live exercise exposed unrelated CI binding to the semantic investigation. Workflow completion now requires API-verified identity matching the registered workflow or its exact reusable pin. Unrelated workflows and mismatched pins have regression coverage.
- Connected preparation resolves a canonical run ID before execution. GitHub OIDC verifies repository, workflow pin, Actions attempt and revisions. The server supplies frozen policy, fixture and consumer pins.
- The reference Actions adapter executes actual baseline/candidate Git source trees with a fixed consumer. The core independently evaluates submitted observations and schedules confirmation and reporting.
- A worker lease race found during repeated testing now rechecks eligibility in the atomic claim. A deterministic regression covers refreshed ORM candidates. All four resilience tests passed five consecutive repetitions after the fix.
- Actions preparation retries bounded transient gateway/network failures and coordinator readiness, while immediately rejecting identity and approval failures.
- Credentials and tunnel diagnostics are excluded from Git and container builds.

## Validation evidence

GitHub CI on the preceding revision passed the console build, controlled commerce proof and PostgreSQL runtime proof. Its backend concurrency failure led to the lease fix above. Fresh CI is required for the final revision.

The earlier Linux backend suite passed 39 tests with one opt-in model test skipped. New handoff, workflow and lease cases have been added since that result. See the latest CI results for the current total.

The isolated local frontend is `http://127.0.0.1:15174` and API is `http://127.0.0.1:18000`. Four Compose services run with connected mode, demo disabled and development login disabled. The temporary HTTPS endpoint is configured in both the GitHub App webhook and the Actions repository variable. It must be updated when the tunnel changes.

## Remaining release gates

1. Review and approve the exact reusable workflow and consumer pins in `docs/github-live-review.md`, then make the bootstrap manifest available on the approved base branch. The bootstrap PR cannot supply its own approved baseline.
2. Run an authorized provider regression PR through Actions evidence ingestion and GitHub Check publication, then separately verify a reviewed consumer repair.
3. Configure `GEMINI_API_KEY` locally to reproduce live model-assisted discovery. No Gemini credential was available in this checkout. The user's separate live report remains user-reported.
4. Establish durable public hosting and persistent artifact storage before treating the temporary local tunnel as a deployment.
5. Run independent blind benchmarks and historical reproductions. Public policy fixtures measure evaluator behavior, not independent discovery performance.
6. Validate stronger isolation before enabling a required merge gate. The reference observer shares the runner OS with executed code, so protection against a deliberately malicious candidate has not been established. Keep reporting mode.

The commerce adapter is a reference integration. Other repositories need their own reviewed executable adapter and approved business rules.

## Reproduce the controlled runtime proof

Against an isolated stack in `controlled_local` mode:

```powershell
python ops/verify_runtime.py --url http://127.0.0.1:18000 --output artifacts/postgres-runtime-proof
```

Do not enable local demo privileges on the publicly exposed connected instance to run this proof.
