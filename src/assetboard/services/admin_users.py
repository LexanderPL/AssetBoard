"""Instance administration of user accounts (F1.5 part B).

Every mutation runs inside the acting administrator's confirmation (``web.confirm.
run_confirmed``), in that same ``BEGIN IMMEDIATE`` transaction, and checks there that the actor
is still an active instance administrator. Self-protection (no deactivating, deleting or
demoting yourself) and last-administrator protection are decided in that transaction too, so
two administrators acting on each other at the same moment cannot remove every administrator.

Audit actions (instance-level, ``workspace_id`` NULL, ``entity_id`` = the target user) and the
only ``data`` keys each one carries:

* ``admin.user_created``: ``temporary_password`` (always ``true``; never the password itself)
* ``admin.user_activated``: none
* ``admin.user_deactivated``: ``sessions_revoked`` (how many sessions ended)
* ``admin.admin_granted``: none
* ``admin.admin_revoked``: none
* ``admin.totp_reset``: ``sessions_revoked`` (how many sessions ended)
* ``admin.user_deleted``: ``memberships_removed`` (how many memberships were removed)
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from assetboard.clock import Clock
from assetboard.db.models.identity import ExternalIdentity, Membership, User, Workspace
from assetboard.db.models.totp import TotpFactor
from assetboard.db.repositories.membership import MembershipRepository
from assetboard.db.repositories.totp import TotpRepository
from assetboard.db.repositories.user_memberships import UserMembershipReader
from assetboard.services.auth import (
    PasswordPolicyError,
    invalidate_reset_tokens,
    record_auth_event,
    revoke_all_sessions,
    validate_password,
)
from assetboard.services.external_identity import PROXY_PROVIDER

# The allowlist the audit view (part C) renders ``data`` through; nothing else is shown.
AUDIT_DATA_KEYS: dict[str, tuple[str, ...]] = {
    "admin.user_created": ("temporary_password",),
    "admin.user_activated": (),
    "admin.user_deactivated": ("sessions_revoked",),
    "admin.admin_granted": (),
    "admin.admin_revoked": (),
    "admin.totp_reset": ("sessions_revoked",),
    "admin.password_reset": ("temporary_password", "sessions_revoked"),
    "admin.user_deleted": ("memberships_removed",),
}

AdminAction = Literal["activate", "deactivate", "promote", "demote", "reset_totp", "delete"]
ADMIN_ACTIONS: tuple[AdminAction, ...] = (
    "activate",
    "deactivate",
    "promote",
    "demote",
    "reset_totp",
    "delete",
)
ActionStatus = Literal[
    "done",
    "unchanged",
    "self",
    "self_totp_reset",
    "last_admin",
    "active_user",
    "not_found",
]
TEMPORARY_PASSWORD_BYTES = 12  # token_urlsafe(12): 16 characters, 96 bits
TEMPORARY_PASSWORD_ATTEMPTS = 20


class NotInstanceAdmin(Exception):
    """The acting user is not an active instance administrator."""


def _checkpoint(_name: str) -> None:
    """Test seam: called inside the action transaction after the actor was checked."""


def require_instance_admin(session: Session, actor_id: UUID) -> User:
    actor = session.get(User, actor_id)
    if actor is None or not actor.is_active or not actor.is_instance_admin:
        raise NotInstanceAdmin
    return actor


@dataclass(frozen=True, slots=True)
class UserRow:
    """What the users list shows: sign-in methods as labels, never subjects."""

    id: UUID
    email: str
    display_name: str
    is_active: bool
    is_instance_admin: bool
    must_change_password: bool
    last_login_at: datetime | None
    created_at: datetime
    methods: tuple[Literal["password", "oidc", "proxy"], ...]
    has_two_factor: bool


@dataclass(frozen=True, slots=True)
class BlockingWorkspace:
    """A workspace the target is the only owner of, so deleting them would strand it."""

    id: UUID
    name: str


@dataclass(frozen=True, slots=True)
class OwnershipBlocked:
    """Deletion refused: these workspaces would have no owner left."""

    workspaces: tuple[BlockingWorkspace, ...]


@dataclass(frozen=True, slots=True)
class _WorkspaceId:
    id: UUID


@dataclass(frozen=True, slots=True)
class _WorkspaceScope:
    workspace: _WorkspaceId


def _two_factor_users(session: Session, user_ids: list[UUID] | None = None) -> set[UUID]:
    """Users with an enabled factor, in one query (``None``: every user)."""
    statement = select(TotpFactor.user_id).where(TotpFactor.enabled_at.is_not(None))
    if user_ids is not None:
        statement = statement.where(TotpFactor.user_id.in_(user_ids))
    return set(session.scalars(statement))


def _providers_by_user(
    session: Session, user_ids: list[UUID] | None = None
) -> dict[UUID, set[str]]:
    """Linked identity providers per user, in one query (``None``: every user)."""
    statement = select(ExternalIdentity.user_id, ExternalIdentity.provider)
    if user_ids is not None:
        statement = statement.where(ExternalIdentity.user_id.in_(user_ids))
    providers: dict[UUID, set[str]] = {}
    for user_id, provider in session.execute(statement):
        providers.setdefault(user_id, set()).add(provider)
    return providers


def _row(user: User, *, providers: set[str], has_two_factor: bool) -> UserRow:
    methods: list[Literal["password", "oidc", "proxy"]] = []
    if user.password_hash is not None:
        methods.append("password")
    if providers - {PROXY_PROVIDER}:
        methods.append("oidc")
    if PROXY_PROVIDER in providers:
        methods.append("proxy")
    return UserRow(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        is_active=user.is_active,
        is_instance_admin=user.is_instance_admin,
        must_change_password=user.must_change_password,
        last_login_at=user.last_login_at,
        created_at=user.created_at,
        methods=tuple(methods),
        has_two_factor=has_two_factor,
    )


def list_users(factory: sessionmaker[Session], *, actor_id: UUID) -> list[UserRow]:
    with factory() as session:
        require_instance_admin(session, actor_id)
        # The public demo account is shown in the demo panel, never in the account list.
        users = session.scalars(
            select(User).where(User.is_demo.is_(False)).order_by(User.email)
        ).all()
        two_factor = _two_factor_users(session)
        providers = _providers_by_user(session)
        return [
            _row(
                user,
                providers=providers.get(user.id, set()),
                has_two_factor=user.id in two_factor,
            )
            for user in users
        ]


def get_user(factory: sessionmaker[Session], *, actor_id: UUID, user_id: UUID) -> UserRow | None:
    with factory() as session:
        require_instance_admin(session, actor_id)
        user = session.get(User, user_id)
        if user is None or user.is_demo:
            return None
        return _row(
            user,
            providers=_providers_by_user(session, [user.id]).get(user.id, set()),
            has_two_factor=bool(_two_factor_users(session, [user.id])),
        )


def deactivation_warning(
    factory: sessionmaker[Session], *, actor_id: UUID, user_id: UUID
) -> tuple[BlockingWorkspace, ...]:
    with factory() as session:
        require_instance_admin(session, actor_id)
        memberships = UserMembershipReader(session, user_id).sole_active_owner_workspaces()
        return tuple(
            BlockingWorkspace(item.workspace_id, item.workspace_name) for item in memberships
        )


def _other_active_admins(session: Session, user_id: UUID) -> int:
    return (
        session.scalar(
            select(func.count())
            .select_from(User)
            .where(
                User.is_instance_admin.is_(True),
                User.is_active.is_(True),
                User.is_demo.is_(False),
                User.id != user_id,
            )
        )
        or 0
    )


def _protection(
    session: Session, actor: User, target: User, action: AdminAction
) -> ActionStatus | None:
    """Self and last-administrator protection, decided in the action's transaction.

    With the actor checked first, the actor is itself another active administrator, so the
    last-administrator rule cannot trigger through ``apply_admin_action``; it stays as a second
    line of defence (and is tested on its own).
    """
    if target.id == actor.id and action in {"deactivate", "demote", "delete"}:
        return "self"
    removes_admin = target.is_instance_admin and target.is_active
    if (
        action in {"deactivate", "demote"}
        and removes_admin
        and not _other_active_admins(session, target.id)
    ):
        return "last_admin"
    return None


def _memberships_to_remove(
    session: Session, target: User
) -> tuple[tuple[BlockingWorkspace, ...], list[tuple[MembershipRepository, Membership]]]:
    """The target's memberships, split into sole-owner blockers and removable rows.

    Every lookup goes through a repository scoped to the workspace being examined, so the
    instance-level action never reads or writes a membership outside an explicit workspace
    scope. A target who is the only owner of any workspace blocks the whole deletion; nothing
    is removed in that case.
    """
    blocking: list[BlockingWorkspace] = []
    removable: list[tuple[MembershipRepository, Membership]] = []
    workspaces = session.scalars(select(Workspace).order_by(Workspace.name, Workspace.id)).all()
    for workspace in workspaces:
        repository = MembershipRepository(session, _WorkspaceScope(_WorkspaceId(workspace.id)))
        membership = repository.for_user(target.id)
        if membership is None:
            continue
        if membership.role == "owner" and repository.count_owners() <= 1:
            blocking.append(BlockingWorkspace(workspace.id, workspace.name))
        else:
            removable.append((repository, membership))
    return tuple(blocking), removable


def apply_admin_action(
    session: Session,
    actor: User,
    target_id: UUID,
    action: AdminAction,
    *,
    clock: Clock,
    host: str | None,
    user_agent: str | None,
) -> ActionStatus | OwnershipBlocked:
    """One administrator action, inside the confirming transaction (``actor`` confirmed)."""
    if not actor.is_active or not actor.is_instance_admin:
        raise NotInstanceAdmin
    target = session.get(User, target_id)
    if target is None or target.is_demo:
        # The public demo account is managed by the demo panel, never by account actions.
        return "not_found"
    _checkpoint("admin_action")
    refusal = _protection(session, actor, target, action)
    if refusal is not None:
        return refusal
    data: dict[str, str | int | bool] = {}
    if action == "delete":
        if target.is_active:
            return "active_user"
        blocking, removable = _memberships_to_remove(session, target)
        if blocking:
            return OwnershipBlocked(blocking)
        for repository, membership in removable:
            repository.delete(membership)
        data["memberships_removed"] = len(removable)
        # Sessions, identities, tokens, two-factor rows, dashboard preferences and notification
        # channels cascade from the user row. Audit events keep their ids and lose the actor
        # reference where the deleted account was the actor.
        session.delete(target)
        session.flush()
        audit = "admin.user_deleted"
    elif action == "reset_totp":
        if target.id == actor.id:
            return "self_totp_reset"
        repository = TotpRepository(session, target.id)
        factor = repository.factor(lock=True)
        if factor is None or factor.enabled_at is None:
            return "unchanged"
        repository.clear()
        data["sessions_revoked"] = revoke_all_sessions(session, target.id)
        audit = "admin.totp_reset"
    elif action == "activate":
        if target.is_active:
            return "unchanged"
        target.is_active = True
        audit = "admin.user_activated"
    elif action == "deactivate":
        if not target.is_active:
            return "unchanged"
        target.is_active = False
        # Every session ends, password, OIDC and proxy alike; sign-in already refuses
        # inactive accounts on every path.
        data["sessions_revoked"] = revoke_all_sessions(session, target.id)
        invalidate_reset_tokens(session, target.id)
        audit = "admin.user_deactivated"
    elif action == "promote":
        if target.is_instance_admin:
            return "unchanged"
        target.is_instance_admin = True
        # A role change spends reset links sent earlier (ADR-0017).
        invalidate_reset_tokens(session, target.id)
        audit = "admin.admin_granted"
    else:
        if not target.is_instance_admin:
            return "unchanged"
        target.is_instance_admin = False
        invalidate_reset_tokens(session, target.id)
        audit = "admin.admin_revoked"
    record_auth_event(
        session,
        clock,
        action=audit,
        entity_id=str(target.id),
        actor_user_id=actor.id,
        host=host,
        user_agent=user_agent,
        data=data,
    )
    return "done"


def reset_password_as_admin(
    session: Session,
    actor: User,
    target_id: UUID,
    *,
    password: str,
    password_hash: str,
    oidc_only: bool,
    clock: Clock,
    host: str | None,
    user_agent: str | None,
) -> Literal["done", "not_found", "target_changed"]:
    """Install a temporary password in the administrator's confirming transaction."""
    if not actor.is_active or not actor.is_instance_admin:
        raise NotInstanceAdmin
    target = session.get(User, target_id, with_for_update=True)
    if (
        target is None
        or target.is_demo
        or target.id == actor.id
        or (oidc_only and target.password_hash is None)
    ):
        return "not_found"
    try:
        validate_password(password, target.email, target.display_name)
    except PasswordPolicyError:
        # The account can change between reading the list row and running Argon2.
        return "target_changed"
    target.password_hash = password_hash
    target.must_change_password = True
    invalidate_reset_tokens(session, target.id)
    revoked = revoke_all_sessions(session, target.id)
    record_auth_event(
        session,
        clock,
        action="admin.password_reset",
        entity_id=str(target.id),
        actor_user_id=actor.id,
        host=host,
        user_agent=user_agent,
        data={"temporary_password": True, "sessions_revoked": revoked},
    )
    return "done"


def generate_temporary_password(email: str, display_name: str) -> str:
    """16 random URL-safe characters that pass the password policy (shown once, never kept).

    A random 16-character string practically always passes; after ``TEMPORARY_PASSWORD_ATTEMPTS``
    failures something else is wrong, so this raises instead of looping.
    """
    for _attempt in range(TEMPORARY_PASSWORD_ATTEMPTS):
        password = secrets.token_urlsafe(TEMPORARY_PASSWORD_BYTES)
        try:
            validate_password(password, email, display_name)
        except PasswordPolicyError:
            continue
        return password
    raise RuntimeError("could not generate a temporary password that passes the policy")


def record_user_created(
    session: Session,
    actor: User,
    user: User,
    *,
    clock: Clock,
    host: str | None,
    user_agent: str | None,
) -> None:
    record_auth_event(
        session,
        clock,
        action="admin.user_created",
        entity_id=str(user.id),
        actor_user_id=actor.id,
        host=host,
        user_agent=user_agent,
        data={"temporary_password": True},
    )
