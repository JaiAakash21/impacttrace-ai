"""Workspace-scoped authentication, session hashing, and RBAC helpers."""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from db.models import User, UserSession, WorkspaceMembership
from db.repositories.seed import DEMO_USER_ID, DEMO_WORKSPACE_ID

ROLE_RANK: dict[str, int] = {
    "viewer": 1,
    "reviewer": 2,
    "operator": 3,
    "maintainer": 4,
    "owner": 5,
}


@dataclass(frozen=True)
class AuthContext:
    user_id: str
    email: str
    name: str
    workspace_id: str
    role: str
    is_demo_guest: bool = False


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_session_token(
    session: Session,
    *,
    user_id: str,
    workspace_id: str,
    ttl_hours: int = 24,
) -> tuple[str, UserSession]:
    raw_token = f"it_{secrets.token_urlsafe(32)}"
    row = UserSession(
        token_hash=hash_token(raw_token),
        user_id=user_id,
        workspace_id=workspace_id,
        expires_at=datetime.now(UTC) + timedelta(hours=ttl_hours),
    )
    session.add(row)
    session.flush()
    return raw_token, row


def resolve_auth_context(
    session: Session,
    authorization: str | None,
    *,
    enable_demo_mode: bool,
) -> AuthContext:
    if authorization and authorization.lower().startswith("bearer "):
        raw_token = authorization.split(" ", 1)[1].strip()
        ses = session.scalar(
            select(UserSession).where(UserSession.token_hash == hash_token(raw_token))
        )
        now = datetime.now(UTC)
        if ses is None or ses.revoked_at is not None:
            raise HTTPException(status_code=401, detail="Invalid or revoked session token.")
        exp = ses.expires_at if ses.expires_at.tzinfo else ses.expires_at.replace(tzinfo=UTC)
        if exp <= now:
            raise HTTPException(status_code=401, detail="Session expired.")
        user = session.get(User, ses.user_id)
        mem = session.scalar(
            select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == ses.workspace_id,
                WorkspaceMembership.user_id == ses.user_id,
                WorkspaceMembership.active.is_(True),
            )
        )
        if user is None or not user.is_active or mem is None:
            raise HTTPException(status_code=403, detail="Workspace membership inactive or denied.")
        return AuthContext(
            user_id=user.id,
            email=user.email,
            name=user.name,
            workspace_id=ses.workspace_id,
            role=mem.role,
            is_demo_guest=False,
        )

    if enable_demo_mode:
        # Unauthenticated demo access is strictly scoped to the isolated controlled demo workspace.
        return AuthContext(
            user_id=DEMO_USER_ID,
            email="demo@impacttrace.local",
            name="Demo Reviewer",
            workspace_id=DEMO_WORKSPACE_ID,
            role="owner",
            is_demo_guest=True,
        )

    raise HTTPException(status_code=401, detail="Authentication required.")


def require_role(ctx: AuthContext, minimum_role: str) -> None:
    if ROLE_RANK.get(ctx.role, 0) < ROLE_RANK.get(minimum_role, 99):
        raise HTTPException(
            status_code=403,
            detail=f"Role '{ctx.role}' lacks required permission '{minimum_role}'.",
        )
