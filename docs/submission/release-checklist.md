# Final release checklist

Use observed results to close these items. This file does not assert that pending items are complete.

- [x] Approved bootstrap merged and immutable reusable workflow (`8b9afb677818b21a663f04cb4352873e5a52bbdc`) registered in `reporting` mode.
- [x] Real provider-source regression PR #2 opened separately from product code (`codex/live-regression-proof` @ `20ab986`, kept open/draft/unmerged; 1-line change in `examples/commerce/provider/server.py`).
- [x] Hosted Render PR #2 proof: webhook → Actions `52962915147` (`prepare`/`replay`/`handoff` succeeded) → PostgreSQL OIDC ingestion → Check `163980462161` (`failure` / **Blocked**, `run_69158166351d441fac50df4aad076c3a`).
- [x] Hosted linked consumer repair verification: `a59a75ce498bab9059b8f3e37b27080342d5ba6c` → Actions `52963535808` → separate Check `163982389985` (`success` / **No violation found**, `run_0451f6168b774fe0ad835dad813e704c`) with parent **Blocked** report preserved unchanged.
- [x] PostgreSQL runtime regression/repair proof passed in CI (`backend`, `console`, `postgres-runtime`, `verify-controlled-proof`).
- [x] `deploy/free-render` verification passed 54 backend tests (1 opt-in Gemini test skipped without `GEMINI_API_KEY` in shell), Ruff, frontend build, PostgreSQL 16 Alembic upgrade/downgrade/upgrade, and `PostgresArtifactStore` engine-reconnect durability + tamper detection. Subsequent `e38972d` and `9c9c4f8` console fixes passed `tsc --noEmit && vite build` and GitHub CI.
- [x] Local Gemini key configured and controlled live agent execution recorded (`docs/submission/live-gemini.json`: `gemini-3.5-flash-lite`, 5/5 roles, 3,671 input / 945 output tokens, 85.5s, 20 attempts, 0 extra pairs). Hosted runs also exercised live Gemini `503` fallback and strict `Impact Mapper` unknown-evidence-ID rejection.
- [x] Submission deployment image built; isolated PostgreSQL readiness, SPA deep links and unprivileged startup passed. PR #3 merged and its runner pin registered.
- [x] Free Render web service and PostgreSQL database deployed (`https://impacttrace-ai-free-ftwf.onrender.com`, deploy `dep-dcr4atmgekts738pcd60` at `9c9c4f8`, `/health` and `/ready` HTTP 200, DB expires **January 30, 2027**).
- [x] Hosted App callback, webhook, Actions URL, owner login, installation `199492149`, and repository registration verified.
- [x] Approved `policy-commerce-v1` (`sha256:6b189c5b45655d10deae11116dc6a95a89f5ee8bb01b8743b31140997edc273b`) and frozen `fixture-cart-v1` (`sha256:475b078955fbd2c28e08fe89b2657929dbadbb9ee0c7ee9e846843144238bb5c`) registered in hosted workspace.
- [x] All 4 hosted PostgreSQL evidence artifacts (parent + repair) verified HTTP `200`, `backend=postgres`, `redacted=true`, exact SHA-256 match **after** Render **Restart service** (`container fz95j`), with parent **Blocked** verdict and policy/fixture intact. Receipt: `docs/submission/hosted-proof-summary.json`.
- [x] Judge access to source verified — repository `https://github.com/JaiAakash21/impacttrace-ai` is **PUBLIC** (`isPrivate: false`); proof receipts and Check Run URLs require no owner credentials.
- [x] PR #4 updated with hosted proof receipts and ready for final CI + merge review.
- [x] Silent proof walkthrough captured locally with real connected reports (`artifacts/submission/impacttrace-github-proof.webm`), plus desktop/mobile screenshots.
- [ ] Final demo video hosted/uploaded and judge-visible video URL verified (deferred per owner instruction until project work is complete).
- [ ] Devpost draft updated with hosted build URL, public source link, updated story, screenshots, and final submission ZIP (video URL deferred).
- [x] Solo creator listed (`Jai Aakash S`) and third-party/AI assistance disclosure included (`THIRD_PARTY.md`).
- [ ] Owner reviews the final Devpost preview, adds video URL, accepts terms, and presses Submit.

Independent blind scenarios and malicious-code isolation are documented limitations. They must not be represented as completed validation.
