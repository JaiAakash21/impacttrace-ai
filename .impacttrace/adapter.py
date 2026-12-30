"""Adapter for the registered commerce example on actual Git checkouts.

This repository-owned adapter supports this example only. Other applications
provide their own adapter under the documented typed runner contract.
"""
import argparse
import json
import subprocess
from pathlib import Path

from apps.worker.orchestrator import _build_extra_commerce_scenarios
from examples.commerce.adapter import CommerceReplayAdapter, execute_commerce_run
from packages.contracts.models import FixtureSnapshot, Policy, RevisionRef, Side


def main():
    parser = argparse.ArgumentParser()
    for arg in ["base-dir", "head-dir", "consumer-dir", "base-sha", "head-sha",
                "consumer-revision", "run-id", "context", "output"]:
        parser.add_argument("--" + arg, required=True)
    parser.add_argument("--repeats", type=int, default=2)
    args = parser.parse_args()
    context = json.loads(Path(args.context).read_text())
    roots = {Side.BASELINE: Path(args.base_dir).resolve(), Side.CANDIDATE: Path(args.head_dir).resolve()}
    consumer = Path(args.consumer_dir).resolve()
    def verify(root, expected):
        actual = subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()
        if actual != expected:
            raise ValueError("Checkout does not match approved revision")
    verify(roots[Side.BASELINE], args.base_sha)
    verify(roots[Side.CANDIDATE], args.head_sha)
    verify(consumer, args.consumer_revision)
    pins = context.get("consumer_revisions") or {}
    if set(pins) != {"checkout-a", "checkout-b"} or set(pins.values()) != {args.consumer_revision}:
        raise ValueError("Consumer checkout differs from the server-approved consumer pins")
    if context["run_id"] != args.run_id or context["base_sha"] != args.base_sha or context["head_sha"] != args.head_sha:
        raise ValueError("Run context does not match supplied revisions")
    if context["required_repeats"] != args.repeats:
        raise ValueError("Repeat count differs from frozen run")
    adapter = CommerceReplayAdapter(provider_roots=roots, consumer_root=consumer, provider_version="v1")
    revisions = tuple(RevisionRef(kind="git_sha", value=sha) for sha in [args.base_sha, args.head_sha])
    consumers = {
        name: RevisionRef(kind="git_sha", value=args.consumer_revision, label=variant)
        for name, variant in [("checkout-a", "checkout_a"), ("checkout-b", "checkout_b")]
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    _, bundle = execute_commerce_run(
        output_dir=output.parent / "raw", run_id=args.run_id, required_repeats=args.repeats,
        adapter_override=adapter, provider_revisions=revisions,
        policy_override=Policy.model_validate(context["policy"]),
        fixture_override=FixtureSnapshot.model_validate(context["fixture"]),
        consumer_revision_overrides=consumers,
        extra_scenarios=_build_extra_commerce_scenarios(context.get("extra_probes", []), max_pairs=6),
    )
    if bundle.policy.content_digest != context["policy_digest"] or bundle.fixture.content_digest != context["fixture_digest"]:
        raise ValueError("Example policy or fixture differs from server-approved run")
    output.write_text(bundle.model_dump_json(indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
