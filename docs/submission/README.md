# ImpactTrace AI submission package

ImpactTrace finds API changes whose response shape remains valid while the business outcome changes. It runs a fixed consumer against both provider revisions and evaluates independent observations against approved business rules.

## Inspect the working proof

- [Provider regression PR #2](https://github.com/JaiAakash21/impacttrace-ai/pull/2) changes one real provider source line from a standard to an express default. This deliberate regression must remain unmerged.
- [GitHub Actions execution](https://github.com/JaiAakash21/impacttrace-ai/actions/runs/52907889965) completed prepare, replay and trusted handoff.
- [Published semantic check](https://github.com/JaiAakash21/impacttrace-ai/runs/163798603527) reports Blocked. The server independently confirmed four unwaived findings.
- Coordinator parent run: `run_a9319284a12d46f68885e275cf958efd`.
- Reviewed consumer repair: `a59a75ce498bab9059b8f3e37b27080342d5ba6c`.
- Linked verification: `run_281bf8209ded41319822c3dc4bd01a74`; [Actions run](https://github.com/JaiAakash21/impacttrace-ai/actions/runs/52910136725). The separate repair result is No violation found with all clearance checks satisfied. The original failing report remains Blocked.

The commerce inputs are controlled fixtures. The source checkouts, HTTP execution, SQLite business effects, GitHub delivery and GitHub Check publication are real. Payments are simulated test charges. This example does not contain production customer data.

## Package contents

- [Devpost story](devpost-story.md)
- [Technical walkthrough script](walkthrough.md)
- [Architecture and failure handling](architecture.md)
- [Deployment and judge setup](deployment.md)
- [Release checklist](release-checklist.md)
- [Third-party and AI assistance disclosure](../../THIRD_PARTY.md)

## Verified engineering checks

Submission revision c096664 passed 50 backend tests with one opt-in Gemini test skipped, Ruff, migrations, the public evaluator benchmark, the frontend build, and a PostgreSQL regression/linked-repair runtime proof in [GitHub CI](https://github.com/JaiAakash21/impacttrace-ai/actions/runs/52909925594). This includes deployment routing and configuration checks. Use current CI for the final revision's totals.

Live model inference must be verified after configuring the local Gemini key. The user's earlier Antigravity report is separate from these independently reproduced checks. Do not reuse its token, latency or cost figures as measurements of the final deployment.

The event asks for a running or inspectable build, repository/architecture access, an end-to-end video, and architecture/setup notes. These files prepare those deliverables; the final live URL, recorded video and judge access must be verified before submission. [Official requirements](https://zyrelyx-global-ai-hackathon.devpost.com/)

The repair Check uses a separate name, ImpactTrace AI — Repair Verification. Its successful result applies to the reviewed fixed consumer and preserves the original blocked semantic Check. Promote the consumer fix before relying on it for a provider release.
