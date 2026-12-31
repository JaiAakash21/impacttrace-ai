# Deployment and judge setup

## Free submission instance

The deployed service uses `render.free.yaml` on `deploy/free-render` (merged into `main` via PR #4). One free Docker web service in Singapore (`srv-dcr3ftuc6qcc738bgcj0`, active deploy `dep-dcr4atmgekts738pcd60` at `9c9c4f8df1cf969fc6e74565e3641b3f9722d34e`) runs the console, API, and worker. One free PostgreSQL 16 instance (`impacttrace-submission-free`) stores reports and evidence bytes. **The free database expires January 30, 2027.** Export all evidence bundles, reports, and database backups before expiry. The free service can sleep while idle. [Hosted console](https://impacttrace-ai-free-ftwf.onrender.com)

Verified live hosted configuration:

- GitHub App installation `199492149` linked for `JaiAakash21/impacttrace-ai` with reusable workflow pin `8b9afb677818b21a663f04cb4352873e5a52bbdc` in `reporting` mode.
- Approved policy `policy-commerce-v1` v`1.0.0` (`polrev_b26403063ec2457d98d66bcdc791b79b`, `sha256:6b189c5b45655d10deae11116dc6a95a89f5ee8bb01b8743b31140997edc273b`) approved by `keshvajaiaakash@gmail.com`.
- Frozen fixture `fixture-cart-v1` v`1.0.0` (`fix_96ab9ab1c1b74acab03d39e0c2147e97`, `sha256:475b078955fbd2c28e08fe89b2657929dbadbb9ee0c7ee9e846843144238bb5c`).
- Authenticated SHA-256 artifact retrieval verified after a Render **Restart service** event (`container fz95j`) via `GET /v1/runs/{run_id}/artifacts/{artifact_id}` (and the `/runs/:id/live` **Verify integrity** button) for all four parent and repair artifacts (`HTTP 200`, `backend=postgres`, `redacted=true`).
- Hosted proof receipt: [hosted-proof-summary.json](hosted-proof-summary.json).

## Paid deployment alternative

`render.yaml` plans one Docker web service in Singapore, one persistent evidence disk, and a PostgreSQL 16 database. The public origin serves both console and API. `ops/start_submission.py` normalizes the database URL, requires deployment secrets, disables local login/demo privileges, derives OAuth/cross-origin settings, migrates the database, drops privileges, and supervises API plus worker.

1. Review a Blueprint plan from this repository and branch. The web service, disk, and database are paid resources. Applying the reviewed plan requires owner approval; planning alone does not deploy.
2. Supply the App ID, private key, webhook secret, OAuth client ID/secret, and Gemini key as Render secret environment values. A strong session secret is generated. Never place values in `render.yaml`, source, screenshots, or the submission.
3. Configure the GitHub App callback to `https://<service>/v1/auth/github/callback`, homepage to the service, webhook to `https://<service>/v1/webhooks/github`, and the Actions variable `IMPACTTRACE_API_URL` to `https://<service>`.
4. Sign in on the hosted instance. Link only the authorized installation/repository, register the reviewed reusable workflow SHA in reporting mode, and import/approve the reference rules and fixture on `/rules`.
5. Run a connected proof against the hosted instance and verify artifact integrity after a restart.

The disk in `render.yaml` constrains that topology to one backend instance. For multiple instances, use separate API/workers and the PostgreSQL or S3-compatible artifact backend. Configure backups and verify restoration before production use. [Blueprint reference](https://render.com/docs/blueprint-spec)

## Local inspection

For a clean controlled reference demonstration, use the normal Compose configuration with no production secrets and `EXECUTION_MODE=controlled_local`:

```sh
docker compose up --build -d --wait
python ops/verify_runtime.py
```

Use isolated ports if local services already occupy 8000/5174. Do not enable anonymous write/demo routes on a public connected deployment.

## Judge access

The source repository is **PUBLIC**: https://github.com/JaiAakash21/impacttrace-ai. Judges can inspect source code, workflows, tests, PR #2 regression Checks (`163980462161` & `163982389985`), and redacted proof receipts directly without credentials. The hosted console keeps connected workspace findings behind GitHub OAuth sign-in — never include an owner session token in Devpost or video.
