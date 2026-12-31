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

GitHub CI on the preceding revision passed the console build, controlled commerce proof and PostgreSQL runtime proof. Its backend concurrency failure led to the lease fix above. Submission revision c096664 passed all backend, frontend, PostgreSQL runtime and controlled commerce CI jobs. It recorded 50 tests passed and one opt-in Gemini test skipped. Later publication/UI corrections have focused regression coverage and require the final CI check.

Current CI evidence is linked in docs/submission/README.md. The public benchmark remains fixture policy scoring, separate from independent AI discovery performance.

The isolated local frontend is `http://127.0.0.1:15174` and API is `http://127.0.0.1:18000`. Four Compose services run with connected mode, demo disabled and development login disabled. The temporary HTTPS endpoint is configured in both the GitHub App webhook and the Actions repository variable. It must be updated when the tunnel changes.

## Remaining release gates

1. The owner approved and merged bootstrap PR #1. Trusted workflow ce8b7c1d6b1da35b3756b0fc17c82709df84fbc7 and consumer pin 72ec020d4a7c271978c682ae5948f902ef8f63a1 were registered. PR #3 subsequently merged and the owner approved and registered runner 8b9afb677818b21a663f04cb4352873e5a52bbdc.
2. Live PR #2 produced a Blocked semantic Check with four confirmed findings. Linked consumer verification run_281bf8209ded41319822c3dc4bd01a74 passed all five mandatory scenarios and 15 rule checks. Its separate Repair Verification Check preserves the original blocked semantic Check. Parent digest recomputation matched the stored failing report. See docs/submission/README.md for links.
3. Configure `GEMINI_API_KEY` locally to reproduce live model-assisted discovery. No Gemini credential was available in this checkout. The user's separate live report remains user-reported.
4. The submission image built and passed isolated PostgreSQL startup, SPA/API route and UID1000 checks. Render is connected, but its Blueprint plan failed with need_payment_info. Billing setup and a reviewed deployment approval are still required.
5. Run independent blind benchmarks and historical reproductions. Public policy fixtures measure evaluator behavior, not independent discovery performance.
6. Validate stronger isolation before enabling a required merge gate. The reference observer shares the runner OS with executed code, so protection against a deliberately malicious candidate has not been established. Keep reporting mode.

The commerce adapter is a reference integration. Other repositories need their own reviewed executable adapter and approved business rules.

## Reproduce the controlled runtime proof

Against an isolated stack in `controlled_local` mode:

```powershell
python ops/verify_runtime.py --url http://127.0.0.1:18000 --output artifacts/postgres-runtime-proof
```

Do not enable local demo privileges on the publicly exposed connected instance to run this proof.

A silent local proof video and exported connected reports are available in artifacts/submission/. The new Finding and Fix check screens were exercised at 1440 and 390 pixels with no horizontal overflow or page errors. A completed verification is selected in newest-first order.
