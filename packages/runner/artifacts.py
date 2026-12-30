"""Artifact redaction, SHA-256 writing, and Markdown summary generation."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from packages.contracts.digest import sha256_bytes
from packages.contracts.models import ArtifactRef, RunReport

_SENSITIVE_KEY_RE = re.compile(
    r"(token|secret|password|authorization|api[_-]?key|cookie|credential|private[_-]?key)",
    re.IGNORECASE,
)


def redact_payload(value: Any) -> Any:
    """Recursively redact sensitive keys before writing artifacts."""
    if isinstance(value, dict):
        return {
            k: ("[REDACTED]" if _SENSITIVE_KEY_RE.search(str(k)) else redact_payload(v))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [redact_payload(item) for item in value]
    return value


def write_artifact_json(path: Path, payload: Any) -> ArtifactRef:
    """Sanitize, write JSON artifact to disk, and return its SHA-256 ArtifactRef."""
    path.parent.mkdir(parents=True, exist_ok=True)
    sanitized = redact_payload(payload)
    raw_bytes = (json.dumps(sanitized, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
    path.write_bytes(raw_bytes)
    return ArtifactRef(
        key=path.as_posix(),
        media_type="application/json",
        sha256=sha256_bytes(raw_bytes),
        size_bytes=len(raw_bytes),
        redacted=True,
    )


def _format_money(value: Any) -> str:
    if isinstance(value, dict) and "amount_minor" in value and "currency" in value:
        minor = value["amount_minor"]
        curr = value["currency"]
        if isinstance(minor, int):
            major = minor / 100
            symbol = "₹" if curr == "INR" else f"{curr} "
            return f"{symbol}{major:,.2f}" if minor % 100 else f"{symbol}{int(major):,}"
    return json.dumps(value, ensure_ascii=False)


def render_markdown_summary(report: RunReport) -> str:
    lines: list[str] = [
        f"# ImpactTrace AI Run Summary — `{report.run_id}`",
        "",
        f"- **Provenance:** `{report.provenance}`",
        f"- **Phase:** `{report.phase.value}`",
        f"- **Verdict:** **{report.decision_label}** (`{report.decision.value}`)",
        f"- **Summary:** {report.summary}",
        f"- **Provider revision:** `{report.base_revision.label or report.base_revision.value}` → `{report.candidate_revision.label or report.candidate_revision.value}`",
        f"- **Policy:** `{report.policy_id}` v{report.policy_version} (`{report.policy_digest[:19]}…`)",
        f"- **Fixture:** `{report.fixture_id}` (`{report.fixture_digest[:19]}…`)",
        f"- **Mandatory coverage:** {report.coverage.mandatory_scenarios_completed}/{report.coverage.mandatory_scenarios_total} scenarios, {report.coverage.mandatory_rules_evaluated} rule checks evaluated, {report.coverage.mandatory_rules_missing} missing, {report.coverage.infra_errors} infra errors",
        f"- **Elapsed:** {report.elapsed_ms} ms",
        f"- **Evidence digest:** `{report.evidence_bundle_digest}`",
        f"- **Report digest:** `{report.report_digest}`",
        "",
    ]

    if report.verification_link is not None:
        vl = report.verification_link
        lines.extend(
            [
                "## Repair Verification Link",
                "",
                f"- **Parent run:** `{vl.parent_run_id}`",
                f"- **Parent findings:** {', '.join(f'`{fid}`' for fid in vl.parent_finding_ids)}",
                f"- **Fix digest:** `{vl.fix_digest}`",
                f"- **Changed consumers:** {', '.join(vl.changed_consumers) or 'none'}",
            ]
        )
        if report.repair_check is not None:
            rc = report.repair_check
            lines.extend(
                [
                    f"- **Cleared:** `{rc.cleared}`",
                    f"- **Original case passed:** `{rc.original_case_passed}`",
                    f"- **Control passed:** `{rc.control_case_passed}`",
                    f"- **Alternate selection passed:** `{rc.alternate_selection_passed}`",
                    f"- **Mandatory suite passed:** `{rc.mandatory_suite_passed}`",
                    f"- **R3 ledger counts verified:** `{rc.r3_counts_verified}`",
                ]
            )
            if rc.missing_checks:
                lines.append(f"- **Missing checks:** {', '.join(rc.missing_checks)}")
        lines.append("")

    lines.extend(
        [
            "## Findings",
            "",
            "| Scenario | Consumer | Rule | Classification | Raw | Expected | Baseline | Candidate | First Diff |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    if report.findings:
        for f in report.findings:
            diff = f"Step {f.first_divergence.step_index}: {f.first_divergence.title}" if f.first_divergence else "—"
            lines.append(
                f"| `{f.scenario_id}` | `{f.consumer_id}` | `{f.rule_id}` | `{f.classification.value}` | `{f.raw_violation.value}` | "
                f"{_format_money(f.expected_value)} | {_format_money(f.baseline_observed_value)} | {_format_money(f.candidate_observed_value)} | {diff} |"
            )
    else:
        lines.append("| — | — | — | No findings | — | — | — | — | — |")

    lines.extend(
        [
            "",
            "## Rule Evaluations",
            "",
            "| Scenario | Consumer | Rule | Baseline | Candidate | Classification |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
    )
    for ev in report.evaluations:
        b_str = f"{ev.baseline_pass_count}P/{ev.baseline_fail_count}F"
        c_str = f"{ev.candidate_pass_count}P/{ev.candidate_fail_count}F"
        lines.append(
            f"| `{ev.scenario_id}` | `{ev.consumer_id}` | `{ev.rule_id}` | {b_str} | {c_str} | `{ev.classification.value}` |"
        )

    if report.simulated_dependencies or report.limitations:
        lines.extend(["", "## Simulated Dependencies & Limitations", ""])
        for item in report.simulated_dependencies:
            lines.append(f"- **Simulated:** {item}")
        for item in report.limitations:
            lines.append(f"- **Limitation:** {item}")

    return "\n".join(lines) + "\n"


def write_run_outputs(output_dir: Path, report: RunReport) -> tuple[Path, Path]:
    """Write machine-readable report.v1.json and human-readable summary.md."""
    output_dir.mkdir(parents=True, exist_ok=True)
    report_path = output_dir / "report.v1.json"
    summary_path = output_dir / "summary.md"
    report_path.write_text(
        json.dumps(report.model_dump(mode="json"), indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    summary_path.write_text(render_markdown_summary(report), encoding="utf-8")
    return report_path, summary_path
