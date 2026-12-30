"""Export versioned JSON Schemas for ImpactTrace AI v1 contracts."""

from __future__ import annotations

import json
from pathlib import Path

from packages.contracts.models import (
    EvidenceBundle,
    Finding,
    FixtureSnapshot,
    Observation,
    Policy,
    RunReport,
    Scenario,
    Waiver,
)

SCHEMAS_DIR = Path(__file__).parent / "schemas"

MODEL_EXPORTS = {
    "report.v1.schema.json": RunReport,
    "evidence_bundle.v1.schema.json": EvidenceBundle,
    "policy.v1.schema.json": Policy,
    "fixture.v1.schema.json": FixtureSnapshot,
    "scenario.v1.schema.json": Scenario,
    "observation.v1.schema.json": Observation,
    "finding.v1.schema.json": Finding,
    "waiver.v1.schema.json": Waiver,
}


def export_schemas(output_dir: Path = SCHEMAS_DIR) -> list[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for filename, model in MODEL_EXPORTS.items():
        schema = model.model_json_schema()
        target = output_dir / filename
        target.write_text(json.dumps(schema, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        written.append(target)
    return written


if __name__ == "__main__":
    for path in export_schemas():
        print(f"wrote {path}")
