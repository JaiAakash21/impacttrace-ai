"""Compile embedded Python before publishing pinned reusable workflow code."""
from pathlib import Path

import yaml


def test_workflow_python_compiles_and_replay_cannot_request_oidc():
    workflow = yaml.safe_load(Path(".github/workflows/impacttrace-replay.yml").read_text())
    assert workflow["jobs"]["replay"]["permissions"] == {"contents": "read"}
    found = 0
    for job in workflow["jobs"].values():
        for step in job["steps"]:
            source = step.get("run", "")
            if "<<'PY'" in source:
                code = source.split("<<'PY'", 1)[1].rsplit(chr(10) + "PY", 1)[0].strip()
                compile(code, "workflow-script", "exec")
                found += 1
    assert found
