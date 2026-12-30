"""Register the planned R1–R3 commerce reference for an owned connected test project.

Run as an administrator with an explicit approval flag. It does not alter code,
GitHub permissions, existing approved revisions or arbitrary customer policies.
"""
import argparse
from datetime import UTC, datetime

from sqlalchemy import select

from db import create_db_engine, create_session_factory
from db.models import (
    AuditLog,
    BusinessRule,
    Fixture,
    Policy,
    PolicyRevision,
    Project,
    User,
    WorkspaceMembership,
)
from examples.commerce.adapter import load_fixture_snapshot, load_policy
from packages.contracts.models import Policy as PolicyContract


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True)
    parser.add_argument("--github-login", required=True)
    parser.add_argument("--approve-reference-rules", action="store_true", required=True)
    args = parser.parse_args()
    factory = create_session_factory(create_db_engine())
    with factory() as session:
        owner = session.scalar(select(User).where(User.github_login == args.github_login, User.is_active.is_(True)))
        if owner is None:
            raise ValueError("Sign in through GitHub first")
        projects = session.scalars(select(Project).join(WorkspaceMembership,
            WorkspaceMembership.workspace_id == Project.workspace_id).where(
                Project.slug == args.project, WorkspaceMembership.user_id == owner.id,
                WorkspaceMembership.role == "owner", WorkspaceMembership.active.is_(True)
            )).all()
        if len(projects) != 1:
            raise ValueError("Project must resolve to exactly one workspace owned by this GitHub user")
        project = projects[0]
        if project.repository_name != f"{args.github_login}/impacttrace-ai":
            raise ValueError("This bootstrap is limited to the owned ImpactTrace example repository")
        sample = load_policy()
        rules = [r.model_copy(update={"approved_by": args.github_login}) for r in sample.rules]
        digest = PolicyContract.compute_digest(sample.version, rules)
        policy = session.scalar(select(Policy).where(Policy.project_id == project.id, Policy.slug == "connected-commerce-reference"))
        if policy is None:
            policy = Policy(workspace_id=project.workspace_id, project_id=project.id,
                slug="connected-commerce-reference", name="Approved commerce reference", current_version=sample.version)
            session.add(policy)
            session.flush()
        revision = session.scalar(select(PolicyRevision).where(
            PolicyRevision.policy_id == policy.id, PolicyRevision.version == sample.version))
        if revision is not None and revision.content_digest != digest:
            raise ValueError("Existing policy differs. Create a reviewed new revision.")
        if revision is None:
            revision = PolicyRevision(workspace_id=project.workspace_id, policy_id=policy.id,
                version=sample.version, status="approved",
                rules_json=[r.model_dump(mode="json") for r in rules],
                content_digest=digest, approved_by=args.github_login, approved_at=datetime.now(UTC))
            session.add(revision)
            session.flush()
            for rule in rules:
                session.add(BusinessRule(workspace_id=project.workspace_id,
                    policy_revision_id=revision.id, rule_id=rule.id, revision=rule.revision,
                    title=rule.title, description=rule.description, evaluator_kind=rule.evaluator_kind,
                    approval_status="approved", approved_by=args.github_login,
                    mandatory=rule.mandatory, config_json=rule.config,
                    applies_to_workflows=rule.applies_to_workflows))
        sample_fixture = load_fixture_snapshot()
        fixture = session.scalar(select(Fixture).where(Fixture.project_id == project.id,
            Fixture.slug == "commerce-reference", Fixture.version == sample_fixture.version))
        if fixture and fixture.content_digest != sample_fixture.content_digest:
            raise ValueError("Existing frozen fixture differs")
        if fixture is None:
            session.add(Fixture(workspace_id=project.workspace_id, project_id=project.id,
                slug="commerce-reference", version=sample_fixture.version,
                frozen_clock=sample_fixture.frozen_clock, random_seed=sample_fixture.random_seed,
                currency=sample_fixture.currency, data_json=sample_fixture.data,
                content_digest=sample_fixture.content_digest))
        session.add(AuditLog(workspace_id=project.workspace_id, project_id=project.id,
            actor=args.github_login, action="reference_policy_approved", target_type="policy_revision",
            target_id=revision.id, after_ref=digest))
        session.commit()
        print("Registered the approved reference policy and independent fixture for", project.slug)


if __name__ == "__main__":
    main()
