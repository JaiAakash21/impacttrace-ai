# Final release checklist

Use observed results to close these items. This file does not assert that pending items are complete.

- [x] Approved bootstrap merged and immutable reusable workflow registered in reporting mode.
- [x] Real provider-source regression PR opened separately from the product code.
- [x] Actions prepare/replay/handoff completed and server published a Blocked semantic Check.
- [x] PostgreSQL runtime regression/repair proof passed in CI.
- [x] `deploy/free-render` verification passed 54 backend tests (1 opt-in Gemini test skipped without `GEMINI_API_KEY` in shell), Ruff, frontend build, PostgreSQL 16 Alembic upgrade/downgrade/upgrade, and `PostgresArtifactStore` engine-reconnect durability + tamper detection.
- [x] Linked connected consumer repair has a completed independent result with unchanged parent digest.
- [x] Local Gemini key configured and current live agent execution recorded with measured role/probe results (`docs/submission/live-gemini.json`: `gemini-3.5-flash-lite`, 5/5 roles, 3,671 input / 945 output tokens, 85.5s, 20 attempts, 0 extra pairs).
- [x] Submission deployment image built; isolated PostgreSQL readiness, SPA deep links and unprivileged startup passed. PR #3 merged and its runner pin was registered.
- [x] Free Render web service and PostgreSQL database deployed (`https://impacttrace-ai-free-ftwf.onrender.com`, `/health` and `/ready` HTTP 200, DB expires January 30, 2027); restart persistence verified locally against PostgreSQL 16 (`test_v41_free_render_postgres.py`) and pending hosted proof/redeploy check after owner sign-in.
- [x] Hosted App callback, webhook, Actions URL, owner login, installation and repository registration verified.
- [ ] Approve policy in hosted workspace and run connected regression proof.
- [ ] Judge access to source and evidence verified without sharing owner credentials.
- [x] Silent proof walkthrough captured locally with real connected reports, plus desktop/mobile screenshots.
- [ ] Final video uploaded and its judge-visible link verified; add narration/live model trace if required.
- [ ] Devpost story, live build URL, source link, video and architecture/setup notes filled.
- [ ] All team members listed and third-party/AI assistance disclosure included.
- [ ] Owner reviews the final entry and submits it.

Independent blind scenarios and malicious-code isolation are documented limitations. They must not be represented as completed validation.
