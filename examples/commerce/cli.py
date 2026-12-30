"""Reproducible CLI for Phase 1 controlled commerce proof and repair verification."""

from __future__ import annotations

import argparse
import shutil
import tempfile
from pathlib import Path

from examples.commerce.adapter import execute_commerce_run
from packages.contracts.schema_export import export_schemas


def main() -> int:
    parser = argparse.ArgumentParser(description="ImpactTrace AI Phase 1 controlled commerce runner")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("export-schemas", help="Export v1 JSON Schemas into packages/contracts/schemas/")

    proof_cmd = sub.add_parser(
        "run-proof",
        help="Run baseline regression proof (checkout_a) and linked repair verification (checkout_a_fixed).",
    )
    proof_cmd.add_argument(
        "--output",
        type=Path,
        default=Path("artifacts/phase1-proof"),
        help="Output directory for reports, summaries, and sanitized trace artifacts.",
    )
    proof_cmd.add_argument(
        "--repeats",
        type=int,
        default=2,
        help="Number of clean isolated repeats per (scenario, side).",
    )
    proof_cmd.add_argument(
        "--keep-isolation-dbs",
        action="store_true",
        help="Retain temporary SQLite ledger directories for manual inspection.",
    )

    args = parser.parse_args()
    if args.command == "export-schemas":
        paths = export_schemas()
        for p in paths:
            print(f"exported {p}")
        return 0

    output_dir: Path = args.output
    output_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir: Path | None = None
    try:
        iso_root = None if args.keep_isolation_dbs else Path(tempfile.mkdtemp(prefix="impacttrace-iso-"))
        if not args.keep_isolation_dbs:
            tmp_dir = iso_root

        print("=== Phase 1 Controlled Proof: Unpatched Checkout A (v1 -> v2) ===")
        parent_report, _ = execute_commerce_run(
            output_dir=output_dir,
            run_id="proof-unpatched",
            checkout_a_variant="checkout_a",
            required_repeats=args.repeats,
            isolation_root=iso_root,
        )
        print(f"Decision: {parent_report.decision_label} ({parent_report.decision.value})")
        print(f"Summary:  {parent_report.summary}")
        print(f"Report:   {(output_dir / 'proof-unpatched' / 'report.v1.json').as_posix()}")

        print("\n=== Phase 1 Linked Repair Verification: Patched Checkout A (v1 -> v2) ===")
        repair_report, _ = execute_commerce_run(
            output_dir=output_dir,
            run_id="proof-repair-verified",
            checkout_a_variant="checkout_a_fixed",
            required_repeats=args.repeats,
            parent_report=parent_report,
            isolation_root=iso_root,
        )
        print(f"Decision: {repair_report.decision_label} ({repair_report.decision.value})")
        print(f"Summary:  {repair_report.summary}")
        if repair_report.repair_check is not None:
            print(f"Cleared:  {repair_report.repair_check.cleared}")
        print(f"Report:   {(output_dir / 'proof-repair-verified' / 'report.v1.json').as_posix()}")
    finally:
        if tmp_dir is not None and tmp_dir.exists():
            shutil.rmtree(tmp_dir, ignore_errors=True)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
