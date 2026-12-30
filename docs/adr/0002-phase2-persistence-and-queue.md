# ADR 0002 — Dual-Engine Persistence, Durable Lease Queue, and Transactional Outbox

- **Status:** Accepted (Phase 2)
- **Date:** 2026-12-30

## Context

ImpactTrace AI requires durable run state, idempotent job execution, crash recovery, strict workspace isolation, ordered event streams, and transactional GitHub check publication. Production targets PostgreSQL, while local Windows development may run without Docker Desktop active.

## Decisions

1. **SQLAlchemy 2.0 + Alembic schema (`db/`):**
   - Portable SQLAlchemy 2.0 types (`String`, `Text`, `Integer`, `Boolean`, `DateTime(timezone=True)`, `JSON`) so identical models and Alembic migrations run on PostgreSQL in production and SQLite locally for zero-dependency verification.
   - All tenant-owned tables store `workspace_id` with foreign keys, composite unique constraints, and UTC timestamps.
2. **Durable job leasing with fencing tokens:**
   - Default 60-second lease, 15-second heartbeat, bounded retries with exponential backoff + jitter.
   - Claiming a job atomically increments `fencing_token` inside a DB transaction (PostgreSQL uses `SELECT ... FOR UPDATE SKIP LOCKED`; SQLite uses conditional `UPDATE ... WHERE id = ? AND status IN ('queued','leased') AND fencing_token = ?` checking `rowcount == 1`).
   - Every stage commit and completion checks `fencing_token == current_token`; expired or late workers receive a stale-lease rejection and cannot overwrite newer results.
3. **Transactional outbox & ordered SSE events:**
   - `run_events` enforces `UNIQUE(run_id, sequence)` so clients resume cleanly via `Last-Event-ID`.
   - `publication_outbox` stores pending GitHub Check updates atomically with run verdicts and tracks `provider_check_id` before retrying uncertain updates.
4. **Private artifact storage (`packages/evidence/`):**
   - Pluggable `LocalArtifactStore` (dev) and `S3ArtifactStore` (private Spaces/S3/R2), enforcing key traversal checks, size caps, secret redaction, and SHA-256 verification on read/write.
