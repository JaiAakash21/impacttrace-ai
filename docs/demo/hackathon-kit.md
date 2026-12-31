> Superseded demo draft. Use the current [submission package](../submission/README.md) and [walkthrough](../submission/walkthrough.md). The historical claims below describe an earlier checkpoint.

# ImpactTrace AI — Hackathon Demo & Submission Kit

*(Draft only — nothing has been submitted or published externally.)*

## 1. Three-Minute Demo Script

- **0:00–0:20 (Problem):** Open `/` (`Start`). Explain that schema checks miss silent business changes that still return `200 OK` (e.g., default shipping method flipping from standard `₹50` to express `₹150`).
- **0:20–0:55 (Real Execution):** Click **Run demo scenario**. Show that fresh isolated HTTP provider (`v1`, `v2`) and consumer (`checkout_a`, `checkout_b`) processes execute with independent SQLite order/charge/fulfillment ledgers.
- **0:55–1:40 (Finding):** On `/runs/:id`, walk through the 10-second verdict (`Blocked`), Old (`₹1,050`) vs New (`₹1,150`) vs With fix (`Not run yet`), Step 2 auto-expanded `First difference` (`Request`/`Response`/`Code line`), real R3 ledger counts, control `Checkout B`, and isolated pre-existing express fault.
- **1:40–2:15 (Repair & Verify):** Click **Review proposed fix** → inspect minimal diff → click **Run linked fix verification**. Show `/runs/:verifyId/live` timeline (distinguishing AI agents from the deterministic Rule Evaluator) and `/runs/:verifyId/verify` checklist (`No violation found`, all 5 mandatory cases & R3 counts cleared, parent evidence untouched).
- **2:15–2:45 (Generalization & Rules):** Open `/runs` (second **Inventory** domain catching R4/R6/R7/R8!) and `/rules` (immutable approvals, scoped waivers, audit trail).
- **2:45–3:00 (Honesty & Limits):** Show `benchmark_report.md` (16 public cases executed, 8 held-out slots pending independent authoring, live Gemini/GitHub App awaiting external credentials).

## 2. Technical Differentiation
1. **AI discovery + real execution + independent deterministic evaluation + verified repair** (LLMs never approve merges).
2. **Pure R1–R8 policy engine** (AST-verified zero network/DB/model/scenario literals).
3. **Domain-independent** (proven on both Commerce shipping defaults and Warehouse inventory/pagination/state/events).
4. **Trust-boundary engineering** (disposable Actions runners, OIDC claim verification, fencing-token leases, transactional outbox, stale-head suppression, raw violation preserved under waivers).

## 3. Judge Q&A Prep
- **Why not just `oasdiff` or Pact?** Schema diffs check structure and types. Both `v1` and `v2` return HTTP 200 with identical JSON schemas while charging customers ₹100 extra.
- **Why not let an LLM judge the PR?** LLMs are nondeterministic and prompt-injectable. ImpactTrace uses agents for discovery and hypotheses while a pure deterministic evaluator issues verdicts from independent observations.
- **What happens if the LLM API is down?** Mandatory replay and R1–R8 evaluation run completely without any model call, and the Live run timeline honestly marks unavailable AI roles.
- **Is the benchmark blind?** No—only the 16 public dev cases are executed so far. Slots `03, 06, 09, 12, 15, 18, 21, 24` are reserved for an independent author to populate outside model context.

## 4. Devpost Story Draft
- **Name:** ImpactTrace AI
- **Tagline:** Catch the API changes that still return 200 OK but break the business.
- **Built with:** React 19, TypeScript, Vite, Tailwind CSS, TanStack Query, Zustand, Zod, Python 3.11, FastAPI, SQLAlchemy 2, Alembic, PostgreSQL/SQLite, Pydantic v2, `google-genai`, PyJWT, Playwright.
- **Known Limitations:** Live Gemini API calls, live GitHub App installation, remote S3 storage, Docker Compose runtime verification, and WooCommerce Blocks 4.0–4.2 historical runtime await external credentials/hosts.
