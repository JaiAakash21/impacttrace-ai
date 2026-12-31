# ImpactTrace AI submission package

ImpactTrace finds API changes whose response shape remains valid while the business outcome changes. It runs a fixed consumer against both provider revisions and evaluates independent observations against approved business rules.

- **Public repository:** https://github.com/JaiAakash21/impacttrace-ai
- **Hosted console (free Render tier, DB expires January 30, 2027):** https://impacttrace-ai-free-ftwf.onrender.com

## Inspect the hosted end-to-end proof (live Render + PostgreSQL + GitHub Actions)

- [Provider regression PR #2](https://github.com/JaiAakash21/impacttrace-ai/pull/2) (`codex/live-regression-proof` @ `20ab986fe6c758cfd53c02161f509f2d214c66e7` vs `d2323949b8c53a5185b132e47c6cb8f5bcd4c1f3`) changes one real provider source line from a standard to an express default. This deliberate regression remains open, draft, and unmerged.
- **Approved policy:** `policy-commerce-v1` v`1.0.0` (`polrev_b26403063ec2457d98d66bcdc791b79b`, `sha256:6b189c5b45655d10deae11116dc6a95a89f5ee8bb01b8743b31140997edc273b`, approved by `keshvajaiaakash@gmail.com`).
- **Frozen fixture:** `fixture-cart-v1` v`1.0.0` (`fix_96ab9ab1c1b74acab03d39e0c2147e97`, `sha256:475b078955fbd2c28e08fe89b2657929dbadbb9ee0c7ee9e846843144238bb5c`).
- **Hosted regression run:** `run_69158166351d441fac50df4aad076c3a` (`69.82s`); [Actions run `52962915147`](https://github.com/JaiAakash21/impacttrace-ai/actions/runs/52962915147) (`prepare`, `replay`, `handoff` all succeeded); [published semantic Check `163980462161`](https://github.com/JaiAakash21/impacttrace-ai/runs/163980462161) reports `failure` / **Blocked** (`5/5` scenarios, `15` rule checks, 4 confirmed regressions + 2 baseline faults). During this live run Gemini briefly returned `503 UNAVAILABLE` on the first 3 stages while mandatory deterministic evaluation still ran and blocked; `Skeptic` and `Repair Agent` recovered (`3,733` tokens, `$0.00275`).
- **Hosted linked repair verification:** `run_0451f6168b774fe0ad835dad813e704c` (`125.82s`) for reviewed consumer fix `a59a75ce498bab9059b8f3e37b27080342d5ba6c`; [Actions run `52963535808`](https://github.com/JaiAakash21/impacttrace-ai/actions/runs/52963535808); [separate repair Check `163982389985`](https://github.com/JaiAakash21/impacttrace-ai/runs/163982389985) reports `success` / **No violation found** (`5/5` mandatory scenarios, `15/15` checks passed, report digest `sha256:46d3514d1604cf6dde629c3d1c65b6de63c9defe594727233d1cd8c25c24214a`). `Impact Mapper` was strictly rejected for citing unknown evidence IDs (`2,361` tokens, `$0.00187`). The parent **Blocked** report remains unchanged.
- **Post-restart PostgreSQL artifact durability:** After restarting the free Render web service (`container fz95j`), all four stored evidence artifacts (`art_4f2ba277…`, `art_d75d7ec9…`, `art_380c294d…`, `art_bc61b9f6…`) returned HTTP `200`, `backend=postgres`, `redacted=true`, and exact SHA-256 verification via `GET /v1/runs/{run_id}/artifacts/{artifact_id}`. See [hosted proof receipt](hosted-proof-summary.json).

Earlier local-coordinator proof records remain separately archived in [proof-summary.json](proof-summary.json) (`run_a9319284a12d46f68885e275cf958efd` / `run_281bf8209ded41319822c3dc4bd01a74`, Actions `52907889965` & `52910136725`).

The commerce inputs are controlled fixtures. The source checkouts, HTTP execution, SQLite business effects, GitHub delivery, OIDC handoff, PostgreSQL storage, and GitHub Check publication are real. Payments are simulated test charges with no production customer data.

## Package contents

- [Hosted proof receipt](hosted-proof-summary.json)
- [Prior local proof receipt](proof-summary.json)
- [Controlled live Gemini receipt](live-gemini.json)
- [Devpost story](devpost-story.md)
- [Technical walkthrough script](walkthrough.md)
- [Architecture and failure handling](architecture.md)
- [Deployment and judge setup](deployment.md)
- [Release checklist](release-checklist.md)
- [Third-party and AI assistance disclosure](../../THIRD_PARTY.md)

## Verified engineering checks

- Local verification on `c1a9cd2` passed `54 passed, 1 skipped` backend tests (`test_opt_in_live_gemini_change_analyst` skipped with `GEMINI_API_KEY` unset), Ruff, PostgreSQL 16 Alembic upgrade/downgrade/upgrade, and frontend build. Subsequent `e38972d` and `9c9c4f8` UI fixes passed `tsc --noEmit && vite build` and full GitHub CI (`backend`, `console`, `postgres-runtime`, `verify-controlled-proof`).
- In the separate live controlled checkout run ([live-gemini.json](live-gemini.json)), all five roles completed with `gemini-3.5-flash-lite` using `3,671` input and `945` output tokens over `85.5s` (`20` attempts, `0` extra scenario pairs, `Blocked`).
- The repair Check uses a separate name, `ImpactTrace AI — Repair Verification`, scoped to the reviewed fixed consumer. Promote the consumer fix before relying on it for a provider release.
