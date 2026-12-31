# Third-party components and development assistance

ImpactTrace uses upstream libraries, hosted APIs, pretrained models and build tools. Their own licenses and service terms continue to apply. See `pyproject.toml` and `apps/console/package-lock.json` for declared/resolved dependencies.

Core dependencies include FastAPI, Starlette, Uvicorn, SQLAlchemy, Alembic, psycopg2, Pydantic, httpx, PyYAML, PyJWT, boto3, google-genai, React, React Router, TypeScript, Vite, Tailwind CSS, TanStack Query, Zustand, Zod and Lucide. UI fonts are Inter and JetBrains Mono, distributed through Fontsource. Tests use pytest, jsonschema, Ruff and Playwright. PostgreSQL and SQLite provide persistence and controlled business ledgers.

GitHub Apps and GitHub Actions provide installation authorization, signed events, OIDC identities and repository-owned execution. Reusable workflow actions credit `actions/checkout`, `actions/setup-python`, `actions/upload-artifact` and `actions/download-artifact`; their reviewed commit pins are in the workflow file. Render is the prepared deployment target. Google Gemini is the model provider when an owner supplies a valid key.

The project was developed with AI coding assistance, including the user's Antigravity workflow and Codex review/integration work. Generated proposals and code were exercised through tests and live integration; this does not establish independent benchmark performance. The project's recorded Git history begins during December 2026. Team members should add any earlier code, templates, assets or external sources they introduced before submitting.

Commerce and inventory business inputs are controlled fixtures. Execution produces actual local HTTP responses and test-mode ledger effects. No real payment was made. Separate sample UI data is labelled synthetic. No protected music or third-party recording is included.
