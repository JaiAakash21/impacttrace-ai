"""The same provider flag must exercise different source trees."""
import shutil
from pathlib import Path

from examples.commerce.adapter import (
    REPO_ROOT,
    CommerceReplayAdapter,
    build_mandatory_scenarios,
    consumer_source_revision,
    load_fixture_snapshot,
    load_policy,
)
from packages.contracts.models import RevisionRef, Side
from packages.runner.interfaces import ScenarioRunRequest


def test_replay_reads_candidate_code_and_keeps_consumer_fixed(tmp_path: Path):
    roots = {}
    for side in [Side.BASELINE, Side.CANDIDATE]:
        root = tmp_path / side.value
        shutil.copytree(REPO_ROOT / "examples", root / "examples", ignore=shutil.ignore_patterns("__pycache__"))
        roots[side] = root
    candidate = roots[Side.CANDIDATE] / "examples/commerce/provider/server.py"
    source = candidate.read_text()
    assert 'return "standard"' in source
    candidate.write_text(source.replace('return "standard"', 'return "express"', 1))
    adapter = CommerceReplayAdapter(provider_roots=roots, consumer_root=REPO_ROOT, provider_version="v1")
    fixture = load_fixture_snapshot()
    scenario = next(s for s in build_mandatory_scenarios(fixture, load_policy())
                    if s.id == "checkout-a-standard")
    observations = []
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    for side in [Side.BASELINE, Side.CANDIDATE]:
        result = adapter.execute_attempt(ScenarioRunRequest(
            run_id="checkout-tree-proof", execution_id=side.value, scenario=scenario,
            side=side, repeat=1, infra_retry_index=0,
            provider_revision=RevisionRef(kind="git_sha", value=("1" if side == Side.BASELINE else "2") * 40),
            consumer_revision=consumer_source_revision("checkout_a"), fixture=fixture,
            isolation_dir=tmp_path / "isolation", artifact_dir=artifacts,
            frozen_clock=fixture.frozen_clock, seed=fixture.random_seed,
        ))
        observations.append({o.field_path: o.value for o in result.observations})
    assert observations[0]["ledger.fulfillment.method"] == "standard"
    assert observations[1]["ledger.fulfillment.method"] == "express"
    assert observations[0]["ledger.charge.total_minor"] == 105000
    assert observations[1]["ledger.charge.total_minor"] == 115000
