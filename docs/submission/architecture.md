# Architecture and project scope

The problem is semantic API compatibility: a structurally valid provider change can break an existing consumer's approved business outcome. ImpactTrace turns that concern into a paired execution and evidence review workflow.

```mermaid
flowchart TD
    PR[GitHub pull request] --> WH[Signed webhook and durable investigation]
    WH --> AI[Bounded typed agent stages]
    AI --> CTX[Canonical context and frozen approvals]
    CTX --> PREP[Actions prepare with verified OIDC]
    PREP --> REPLAY[Secretless replay of pinned source trees]
    REPLAY --> OBS[Independent HTTP and ledger observations]
    OBS --> HANDOFF[Separate OIDC evidence handoff]
    HANDOFF --> RULES[Server-owned deterministic evaluator]
    RULES --> REPORT[Immutable evidence report]
    REPORT --> CHECK[Durable outbox and GitHub Check]
    REPORT --> UI[Finding, Fix check, Live run, Runs, Rules, Start]
    UI --> REVIEW[Human-reviewed repair commit]
    REVIEW --> VERIFY[Linked rerun with frozen context]
    VERIFY --> RULES
```

## Components

- **Console:** React, TypeScript and Tailwind. One typed API data layer. Findings lead with verdict and old/new/fixed evidence. Live run exposes real stage state, time and cost. Rules require accountable approval and scoped, expiring waivers.
- **API:** FastAPI authenticates users, scopes records to workspaces, manages run lineage and validates signed GitHub deliveries. Slow diff enrichment runs in the worker; webhook processing runs outside the event loop.
- **State:** PostgreSQL holds investigations, versioned approvals, jobs, evidence references, evaluations, findings and audit records. Fenced claims prevent a stale worker completing a reclaimed stage. Event sequences are allocated atomically.
- **Agents:** Change Analyst, Impact Mapper, Probe Designer, Skeptic and Repair Agent. Roles emit bounded structured proposals. Registered actions, budgets and validation constrain execution. Mandatory checks remain available during model outages.
- **Runner:** The caller references an immutable reusable workflow. Prepare resolves its own signed workflow identity. Replay checks out baseline, candidate, consumer and harness separately. Handoff uses a fresh OIDC identity. No App or model secret is supplied to replay.
- **Evaluator:** Pure deterministic R1–R8 operators evaluate frozen policies over observations. The server ignores runner-proposed verdicts. Two clean paired repeats support confirmation; missing or conflicting evidence holds.
- **Publication:** A durable outbox publishes the tested commit's Check. Superseded heads and revoked installations suppress publication. Fork paths remain advisory.
- **Repair:** Consumer repairs preserve both providers and change the fixed consumer checkout for both sides. Provider repairs preserve the consumer. Policy, fixture, mandatory cases, controls and alternate selection remain bound to the parent. Repair results are separately stored.

## Deployment

The submission container serves built frontend assets and API routes on one HTTPS origin. Two supervised processes run API and worker with an unprivileged user, sharing a persistent evidence disk and managed PostgreSQL. If either process exits, the supervisor stops the other so the platform can restart the instance. This configuration uses one instance. The existing separate-service Compose topology and object-store backend support a future larger deployment.

## Limits

The commerce and inventory examples execute real HTTP/SQLite effects over controlled fixtures. They do not contact a payment processor. The commerce GitHub adapter is specific to that reference application. Candidate code and observer processes share a disposable runner OS; containment against deliberately malicious code has not been established. Keep reporting mode and do not advertise general-purpose automatic merge safety or independent discovery benchmark accuracy.
