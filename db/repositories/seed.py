"""Idempotent seeding for the isolated controlled demo workspace."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from db.models import (
    AuditLog,
    BusinessRule,
    Consumer,
    Fixture,
    Policy,
    PolicyRevision,
    Project,
    Provider,
    User,
    Workflow,
    Workspace,
    WorkspaceMembership,
)
from examples.commerce.adapter import load_fixture_snapshot, load_policy

DEMO_WORKSPACE_ID = "ws_demo_controlled"
DEMO_PROJECT_ID = "proj_commerce_demo"
DEMO_USER_ID = "usr_demo_reviewer"


def seed_demo_workspace(session: Session) -> Workspace:
    """Create or verify the isolated demo workspace using Phase 1 commerce fixtures."""
    ws = session.get(Workspace, DEMO_WORKSPACE_ID)
    if ws is None:
        ws = Workspace(
            id=DEMO_WORKSPACE_ID,
            slug="demo-controlled",
            name="Controlled Demo Workspace",
            is_demo=True,
        )
        session.add(ws)
        session.flush()

    user = session.get(User, DEMO_USER_ID)
    if user is None:
        user = User(
            id=DEMO_USER_ID,
            email="demo@impacttrace.local",
            name="Demo Reviewer",
            github_login=None,
            is_active=True,
        )
        session.add(user)
        session.flush()

    mem = session.scalar(
        select(WorkspaceMembership).where(
            WorkspaceMembership.workspace_id == ws.id,
            WorkspaceMembership.user_id == user.id,
        )
    )
    if mem is None:
        session.add(
            WorkspaceMembership(
                workspace_id=ws.id,
                user_id=user.id,
                role="owner",
                active=True,
            )
        )

    project = session.get(Project, DEMO_PROJECT_ID)
    if project is None:
        project = Project(
            id=DEMO_PROJECT_ID,
            workspace_id=ws.id,
            slug="commerce",
            name="Commerce Shipping Proof",
            repository_name="storefront / checkout-api",
            domain="commerce",
            adapter_kind="commerce_controlled",
            is_demo=True,
        )
        session.add(project)
        session.flush()

    provider = session.scalar(
        select(Provider).where(Provider.project_id == project.id, Provider.slug == "shipping-provider")
    )
    if provider is None:
        session.add(
            Provider(
                workspace_id=ws.id,
                project_id=project.id,
                slug="shipping-provider",
                name="Shipping Provider API",
                owner="Platform team",
                manifest_revision="1.0.0",
            )
        )

    consumer_a = session.scalar(
        select(Consumer).where(Consumer.project_id == project.id, Consumer.slug == "checkout-a")
    )
    if consumer_a is None:
        consumer_a = Consumer(
            id="con_checkout_a",
            workspace_id=ws.id,
            project_id=project.id,
            slug="checkout-a",
            name="Checkout A",
            owner="Checkout team",
            repository_name="storefront / checkout-api",
            manifest_revision="1.0.0",
        )
        session.add(consumer_a)
        session.flush()

    consumer_b = session.scalar(
        select(Consumer).where(Consumer.project_id == project.id, Consumer.slug == "checkout-b")
    )
    if consumer_b is None:
        consumer_b = Consumer(
            id="con_checkout_b",
            workspace_id=ws.id,
            project_id=project.id,
            slug="checkout-b",
            name="Checkout B",
            owner="Checkout team",
            repository_name="storefront / checkout-api",
            manifest_revision="1.0.0",
        )
        session.add(consumer_b)
        session.flush()

    for wf_id, con_id, slug, name in (
        ("wf_checkout_a", consumer_a.id, "checkout-a-flow", "Checkout A order flow"),
        ("wf_checkout_b", consumer_b.id, "checkout-b-flow", "Checkout B order flow"),
    ):
        if session.get(Workflow, wf_id) is None:
            session.add(
                Workflow(
                    id=wf_id,
                    workspace_id=ws.id,
                    project_id=project.id,
                    consumer_id=con_id,
                    slug=slug,
                    name=name,
                    registered_actions=["checkout.submit"],
                    critical=True,
                )
            )

    fx_snap = load_fixture_snapshot()
    fx_row = session.scalar(
        select(Fixture).where(
            Fixture.project_id == project.id,
            Fixture.slug == fx_snap.id,
            Fixture.version == fx_snap.version,
        )
    )
    if fx_row is None:
        session.add(
            Fixture(
                id="fix_cart_v1",
                workspace_id=ws.id,
                project_id=project.id,
                slug=fx_snap.id,
                version=fx_snap.version,
                frozen_clock=fx_snap.frozen_clock,
                random_seed=fx_snap.random_seed,
                currency=fx_snap.currency,
                data_json=fx_snap.data,
                content_digest=fx_snap.content_digest,
            )
        )

    pol_snap = load_policy()
    pol_row = session.scalar(
        select(Policy).where(Policy.project_id == project.id, Policy.slug == "commerce-shipping")
    )
    if pol_row is None:
        pol_row = Policy(
            id="pol_commerce_demo",
            workspace_id=ws.id,
            project_id=project.id,
            slug="commerce-shipping",
            name="Commerce Shipping Rules",
            description="Approved R1–R3 rules for the controlled shipping default fixture.",
            current_version=pol_snap.version,
        )
        session.add(pol_row)
        session.flush()

    pol_rev = session.scalar(
        select(PolicyRevision).where(
            PolicyRevision.policy_id == pol_row.id,
            PolicyRevision.version == pol_snap.version,
        )
    )
    if pol_rev is None:
        pol_rev = PolicyRevision(
            id="polrev_commerce_v1",
            workspace_id=ws.id,
            policy_id=pol_row.id,
            version=pol_snap.version,
            status="approved",
            rules_json=[r.model_dump(mode="json") for r in pol_snap.rules],
            content_digest=pol_snap.content_digest,
            approved_by=pol_snap.approved_by,
            approved_at=pol_snap.approved_at or datetime.now(UTC),
        )
        session.add(pol_rev)
        session.flush()
        for rule in pol_snap.rules:
            session.add(
                BusinessRule(
                    workspace_id=ws.id,
                    policy_revision_id=pol_rev.id,
                    rule_id=rule.id,
                    revision=rule.revision,
                    title=rule.title,
                    description=rule.description,
                    evaluator_kind=rule.evaluator_kind,
                    approval_status=rule.approval_status.value,
                    approved_by=rule.approved_by,
                    mandatory=rule.mandatory,
                    config_json=rule.config,
                    applies_to_workflows=rule.applies_to_workflows,
                )
            )
        session.add(
            AuditLog(
                workspace_id=ws.id,
                project_id=project.id,
                actor="system-seed",
                action="demo_workspace_seeded",
                target_type="policy_revision",
                target_id=pol_rev.id,
                after_ref=pol_snap.content_digest,
                metadata_json={"fixture_digest": fx_snap.content_digest},
            )
        )

    session.commit()
    return ws
