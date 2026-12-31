# Deployment and judge setup

## Free submission instance

The deployed service uses render.free.yaml on deploy/free-render. One free Docker web service in Singapore runs the console, API and worker. One free PostgreSQL 16 instance stores reports and evidence bytes. The database expires January 30, 2027. Export the evidence before expiry. The free service can sleep while idle. [Hosted console](https://impacttrace-ai-free-ftwf.onrender.com)

The owner signed in on the hosted site, linked installation 199492149 and registered JaiAakash21/impacttrace-ai with runner pin 8b9afb677818b21a663f04cb4352873e5a52bbdc in reporting mode. The signed webhook and Actions URL point to the hosted site. The approved policy and fixture still need registration in the hosted workspace before a hosted regression proof. Use `POST /v1/policies` + `POST /v1/policies/{id}/approve` and `POST /v1/fixtures` (added on `deploy/free-render`) while authenticated as the workspace owner. Retrieve stored PostgreSQL evidence with SHA-256 verification via `GET /v1/runs/{run_id}/artifacts/{artifact_id}`.

**Important expiration note:** Free Render PostgreSQL database `impacttrace-submission-free` expires **January 30, 2027**. Export all evidence bundles, reports, and database backups before expiry.

## Paid deployment alternative

`render.yaml` plans one Docker web service in Singapore, one persistent evidence disk and a PostgreSQL 16 database. The public origin serves both console and API. `ops/start_submission.py` normalizes the database URL, requires deployment secrets, disables local login/demo privileges, derives OAuth/cross-origin settings, migrates the database, drops privileges and supervises API plus worker.

1. Review a Blueprint plan from this repository and branch. The web service, disk and database are paid resources. Applying the reviewed plan requires owner approval; planning alone does not deploy.
2. Supply the existing App ID, private key, webhook secret, OAuth client ID/secret and Gemini key as Render secret environment values. A strong session secret is generated. Never place values in `render.yaml`, source, screenshots or the submission.
3. After the service is healthy, configure the GitHub App callback to `https://<service>/v1/auth/github/callback`, homepage to the service, webhook to `https://<service>/v1/webhooks/github`, and the Actions variable `IMPACTTRACE_API_URL` to `https://<service>`.
4. Sign in on the hosted instance. Link only the authorized installation/repository, register the reviewed reusable workflow SHA in reporting mode, and approve the reference rules and fixture in the new workspace database.
5. Run a new connected proof against the hosted instance. Verify webhook receipt, pinned Actions execution, deterministic verdict and Check publication. Retain the existing local proof records separately; they are not automatically present in the hosted database.
6. Verify startup after a restart and the evidence disk's retained artifacts. Keep the local tunnel until the hosted proof succeeds, then remove it from the production configuration.

The disk constrains this submission topology to one backend instance. For multiple instances, use separate API/workers and the existing S3-compatible artifact backend. Configure backups and verify restoration before production use.

Render reads the Blueprint from the remote branch. Review its current plan and requirements in the dashboard. [Blueprint reference](https://render.com/docs/blueprint-spec)

## Local inspection

For a clean controlled reference demonstration, use the normal Compose configuration with no production secrets and `EXECUTION_MODE=controlled_local`:

```sh
docker compose up --build -d --wait
python ops/verify_runtime.py
```

Use isolated ports if local services already occupy 8000/5174. The live connected stack in this workspace uses 18000/15174 and has demo privileges disabled. Do not enable anonymous write/demo routes on a public connected deployment.

## Judge access

The source repository is private. Grant judge access or approve an appropriate source distribution before final submission. A public deployment does not automatically grant access to private workspace findings. Supply the walkthrough and redacted proof artifacts, or arrange a scoped review account through the application's supported authentication flow. Never include an owner session token in the Devpost description or video.
