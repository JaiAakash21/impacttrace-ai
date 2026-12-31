> Historical implementation record. Current results and release gates are in [docs/current-validation.md](docs/current-validation.md) and [docs/submission/README.md](docs/submission/README.md).

# ImpactTrace AI V4.1 — Verification & Gap Status Matrix

- **Updated:** 2026-12-30
- **Branch:** `main` (local only — NOT pushed to GitHub pending authorization)
- **Full backend check:** `ruff check packages apps examples benchmarks db tests` → **All checks passed!**
- **Full backend suite:** `python -m pytest -v` → **35 passed, 1 skipped (`test_opt_in_live_gemini_change_analyst`: `GEMINI_API_KEY` not configured)**
- **Frontend build:** `npm run build` (`tsc --noEmit && vite build`) → **Passed (`index-D_zWsFSm.js`, 481.74 kB)**
- **Playwright QA:** `24/24` checks across `1440`, `1024`, `768`, `390` px → **0 overflows, 0 a11y/copy issues, 0 unexpected console/page errors**
- **Docker Compose static validation:** `docker compose config --quiet` → **Passed** (Docker Desktop daemon stopped locally; PostgreSQL runtime unverified)

## Requirement Status Matrix

| V4.1 Requirement | Classification | Verification / Evidence |
| --- | --- | --- |
| 1. Explicit adapter dispatch; connected runs await evidence; unknown adapters hold | IMPLEMENTED AND EXECUTED (LOCAL) | `tests/test_v41_connected_security.py::test_worker_never_routes_connected_or_unknown_adapters_to_controlled_demos` (both controlled executors monkeypatched to fail if called) |
| 1. Server-owned identity/revisions, OIDC + JTI replay check, `merge_sha` separation, server-recomputed verdict, idempotent retry, conflicting dupe rejection | IMPLEMENTED AND EXECUTED (LOCAL) | `tests/test_v41_connected_security.py` (3/3 passed; forged `"submitted_decision": "pass"` overridden to `block`) |
| 2. GitHub OAuth login/callback/state CSRF, connected mode disables dev-login & anonymous demo, installation linking, repo discovery, GitHub-API preflight, repo registration | IMPLEMENTED AND EXECUTED (MOCKED GITHUB REST) | `tests/test_v41_github_lifecycle.py` (3/3 passed via `httpx.MockTransport`) |
| 2. Bidirectional webhook↔Actions handshake (either order), PR closed, workflow failure, fork advisory cap, durable Check Run publisher w/ retry & PATCH recovery | IMPLEMENTED AND EXECUTED (MOCKED GITHUB REST) | `tests/test_v41_github_lifecycle.py` (`action_required` fork cap, 502 retry, `provider_check_id` PATCH recovery, revoked install suppression) |
| 2. Two-job isolated `.github/workflows/impacttrace-verify.yml` (`replay` secretless; `handoff` holds `id-token: write`) | IMPLEMENTED BUT EXTERNALLY UNVERIFIED | `.github/workflows/impacttrace-verify.yml`, `docs/api/runner-handoff.md` |
| 3. Chained 5-agent loop; validated Probe Designer proposal alters executed scenario set; rejected unregistered probe cannot run; Repair Agent diff; outage keeps mandatory replay | IMPLEMENTED AND EXECUTED (DETERMINISTIC TEST ADAPTER) | `tests/test_v41_agents_execution.py` (`agent-probe-basket-2k` executed 4 HTTP+SQLite attempts; `evil-shell-probe` rejected with 0 attempts) |
| 3. Agent-guided benchmark path separated from fixture policy scoring; 8 held-out slots unpopulated | IMPLEMENTED AND EXECUTED (LOCAL) | `benchmarks/evaluator/runner.py` (`evaluation_tier: fixture_policy_scoring`) |
| 4. All 6 screens upgraded (OAuth/repo onboarding, async demo, isolated sessions, server filters/pagination, finding selector, real fix digest input, dynamic Fix check, Repair Agent + auth fetch-SSE resume, project-scoped Rules + draft edit + revision diff) | IMPLEMENTED AND EXECUTED (LOCAL) | `docs/screenshots/v41/qa-report.json` + 13 PNG captures inspected (`5,000 g` vs `5 g`, aligned filters, Repair Agent unavailable state, 0 `"Safe"` strings) |
| 5. Concurrent workers, lease heartbeat renewal preventing steal, worker death reclaim + stale fencing, mid-run cancellation, approved policy binds next run | IMPLEMENTED AND EXECUTED (SQLITE) | `tests/test_v41_resilience.py` (3/3 passed in 7.17s) |
| 5. Controlled commerce & inventory HTTP+SQLite proofs + linked repair verification | IMPLEMENTED AND EXECUTED (CONTROLLED) | `test_commerce_e2e.py`, `test_inventory_and_bench.py`, local demo DB seeded (`run_c644...`, `run_6400...`, `run_a18d...`) |
| Live GitHub App PR check run on authorized sandbox repository | EXTERNALLY BLOCKED | Requires GitHub App credentials, webhook tunnel/HTTPS endpoint, repo authorization, and push approval |
| Live Gemini API inference (`GEMINI_API_KEY`) | EXTERNALLY BLOCKED | `test_opt_in_live_gemini_change_analyst` skipped honestly (no credentials) |
| Live Docker Compose / PostgreSQL runtime startup & recovery | EXTERNALLY BLOCKED | Docker Desktop daemon not running on this Windows host (`npipe:////./pipe/dockerDesktopLinuxEngine` unavailable) |
| 8 held-out blind benchmark scenarios & WooCommerce Blocks historical runtime | PENDING INDEPENDENT AUTHOR / RUNTIME | Unpopulated honestly; not claimed as executed |

## Exact Next Integration Test (Once Authorized)
1. Start Docker Desktop and run `docker compose up --build` to verify PostgreSQL migrations (`alembic upgrade head`), API, worker, and console end-to-end against Postgres.
2. Provide `GEMINI_API_KEY` locally and run `python -m pytest tests/test_v41_agents_execution.py -k test_opt_in_live_gemini_change_analyst -v`.
3. Create a private sandbox GitHub repository, install the GitHub App (minimum permissions per `docs/setup/github-app-setup.md`), configure `IMPACTTRACE_API_URL` and `IMPACTTRACE_HARNESS_SHA` (and SHA-pin action versions in `.github/workflows/impacttrace-verify.yml`), open a PR introducing a semantic default change, capture the real PR URL, Actions run attempts, head SHA, and Check Run URL, then push a reviewed repair commit and confirm a separate linked run passes while preserving the original failing evidence.
