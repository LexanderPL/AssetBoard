"""Workspace settings and members (F1.2 part B1), and creating a workspace (pre-release A).

Settings, members and invitations are for owners only. ``create_own_workspace`` is for any
signed-in account while ``instance_settings.allow_workspace_creation`` is on (instance
administrators always): it needs no Context, since the user may have no workspace yet.

A ``Context`` is built at the start of a request and can be stale by the time a write runs (the
actor may have been demoted or removed meanwhile). So every write runs in one
``BEGIN IMMEDIATE`` transaction that re-reads the actor's membership, requires ``owner`` there,
and checks the last-owner rule in the same transaction. Concurrent writes queue at BEGIN and
each sees the previous one's result.

**Base currency.** Stored amounts are in the base currency and are never converted, so the
currency is locked once any amount exists (soft-deleted rows included). Each feature that stores
amounts adds a check to ``BASE_CURRENCY_LOCKS``: F2.2 transactions (soft-deleted ones included)
and F2.3 budget lines (the lines that exist now: a removed planned value holds no amount).
The settings write takes the exclusive workspace lock first, so on PostgreSQL a currency change
and a concurrent first transaction (which takes the shared lock) cannot both pass.

**Deleting a workspace** (owners, ADR-0020) is permanent: the workspace and every row that
belongs to it, its audit log included, are removed in one transaction, after the owner typed the
workspace's exact name. One instance-level ``workspace.delete`` event (``workspace_id`` NULL)
keeps the name and id. Sessions that had it selected fall back to another membership, or to
the "No workspace" page.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy.orm import Session, sessionmaker

from assetboard.clock import Clock
from assetboard.config import (
    DEFAULT_RECURRENCE_HORIZON_MONTHS,
    MAX_UPCOMING_DAYS,
    MIN_UPCOMING_DAYS,
)
from assetboard.db.engine import run_immediate
from assetboard.db.models.identity import Membership, User
from assetboard.db.repositories import (
    AuditEventRepository,
    CurrentWorkspaceRepository,
    DashboardPreferenceRepository,
    InvitationRepository,
    MembershipRepository,
    NotificationChannelRepository,
    WorkspaceMember,
    create_owned_workspace,
)
from assetboard.domain.identity import InvalidEmail, normalize_email
from assetboard.domain.workspace_appearance import WorkspaceAccent
from assetboard.services import categories, investment_transactions, investments, loans, networth
from assetboard.services.auth import record_auth_event
from assetboard.services.budget import workspace_has_budget_lines
from assetboard.services.context import (
    Context,
    DemoRestricted,
    PermissionDenied,
    Role,
    require_not_demo,
    require_role,
    require_role_now,
    select_workspace,
)
from assetboard.services.income import (
    has_working_day_income_sources,
    regenerate_working_day_income,
    workspace_has_income_amounts,
)
from assetboard.services.instance_settings import read_settings
from assetboard.services.invitations import new_token
from assetboard.services.scheduled import (
    has_working_day_items,
    holidays_supported,
    regenerate_working_day_items,
    workspace_has_scheduled_amounts,
)
from assetboard.services.taxes import workspace_has_fixed_tax_amounts
from assetboard.services.transactions import workspace_has_transactions
from assetboard.services.workspace_options import (
    WorkspaceOptionError,
    country_default_currency,
    validate_workspace_options,
)

MAX_WORKSPACE_NAME_LENGTH = 120
INVITATION_EXPIRY_DAYS = (1, 7, 30)
DEFAULT_INVITATION_EXPIRY_DAYS = 7
MAX_PENDING_INVITATIONS = 50

# Checks that lock the base currency: each returns True while amounts exist in the workspace.
BASE_CURRENCY_LOCKS: list[Callable[[Session, Context], bool]] = [
    workspace_has_transactions,
    workspace_has_budget_lines,
    workspace_has_scheduled_amounts,
    workspace_has_income_amounts,
    workspace_has_fixed_tax_amounts,
    investment_transactions.workspace_has_investment_transactions,
    loans.workspace_has_loans,
]


class WorkspaceError(Exception):
    code = "invalid"


class LastOwnerError(WorkspaceError):
    """The change would leave the workspace without an owner."""

    code = "last_owner"


class SelfRemovalError(WorkspaceError):
    """Owners leave through the dedicated self-service action."""

    code = "self_removal"


class InvalidOwnershipRecipient(WorkspaceError):
    code = "invalid_ownership_recipient"


class InvalidWorkspaceSettings(WorkspaceError):
    def __init__(self, field: str, code: str) -> None:
        super().__init__(code)
        self.field = field
        self.code = code


class WorkspaceCreationDisabled(WorkspaceError):
    """Self-service workspace creation is off for this account (or the account is inactive)."""

    code = "creation_disabled"


class WorkspaceNameMismatch(WorkspaceError):
    """The confirmation did not repeat the workspace's exact name."""

    code = "name_mismatch"


class WorkspaceChanged(WorkspaceError):
    """The confirmation was for another workspace than the request's current one (a stale tab
    after a switch, or a repeated submit after the first one deleted it)."""

    code = "workspace_changed"


class InvalidInvitation(WorkspaceError):
    def __init__(self, field: str, code: str) -> None:
        super().__init__(code)
        self.field = field
        self.code = code


class TooManyInvitations(WorkspaceError):
    """The workspace already has ``MAX_PENDING_INVITATIONS`` pending invitations."""

    code = "too_many_invitations"


@dataclass(frozen=True, slots=True)
class CreatedInvitation:
    """Returned once: the token is not stored and cannot be shown again."""

    id: UUID
    token: str
    role: str
    email: str
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class PendingInvitation:
    id: UUID
    role: str
    email: str | None  # None only for invitations created before the lock became mandatory
    expires_at: datetime
    created_at: datetime


@dataclass(frozen=True, slots=True)
class MembersSummary:
    """The counts the owner's Workspace settings summary panel shows."""

    member_count: int
    pending_invitation_count: int


@dataclass(frozen=True, slots=True)
class WorkspaceSettings:
    name: str
    base_currency: str
    country_code: str | None
    timezone: str
    locale: str
    # F2.3: copy the previous month's plan when a month is first opened.
    auto_copy_plan: bool = False
    # True once amounts are stored in the base currency (it can no longer change).
    base_currency_locked: bool = False
    require_two_factor: bool = False
    # ADR-0022: the Menu section's Taxes switch (changed by services.taxes.set_taxes_enabled).
    taxes_enabled: bool = False
    # Days ahead for Upcoming payments and Home; None: the instance setting applies.
    upcoming_days: int | None = None
    # F6.2: average or FIFO cost basis; holdings are recomputed on read.
    investment_cost_basis: str = "average"
    # F6.8: keep a linked net-worth item per active asset class with a value.
    auto_link_portfolio: bool = False
    accent: str = WorkspaceAccent.DEFAULT


def _checkpoint(_name: str) -> None:
    """Test seam: called inside write transactions after the actor's role was re-read."""


def _require_owner_now(session: Session, ctx: Context) -> None:
    """Re-read the actor's membership inside the write transaction; it must still be owner."""
    require_role_now(session, ctx, Role.OWNER)


def _base_currency_locked(session: Session, ctx: Context) -> bool:
    return any(check(session, ctx) for check in BASE_CURRENCY_LOCKS)


class BaseCurrencyLocked(InvalidWorkspaceSettings):
    """Amounts exist in the current base currency, so it cannot change."""

    def __init__(self) -> None:
        super().__init__("base_currency", "base_currency_locked")


def workspace_settings(factory: sessionmaker[Session], ctx: Context) -> WorkspaceSettings:
    require_role(ctx, Role.OWNER)
    with factory() as session:
        workspace = CurrentWorkspaceRepository(session, ctx).get()
        return WorkspaceSettings(
            name=workspace.name,
            base_currency=workspace.base_currency,
            country_code=workspace.country_code,
            timezone=workspace.timezone,
            locale=workspace.locale,
            auto_copy_plan=workspace.auto_copy_plan,
            require_two_factor=workspace.require_two_factor,
            base_currency_locked=_base_currency_locked(session, ctx),
            taxes_enabled=workspace.taxes_enabled,
            upcoming_days=workspace.upcoming_days,
            investment_cost_basis=workspace.investment_cost_basis,
            auto_link_portfolio=workspace.auto_link_portfolio,
            accent=workspace.accent,
        )


def members_summary(factory: sessionmaker[Session], ctx: Context) -> MembersSummary:
    """Member and pending-invitation counts for the Workspace settings panel.

    "Pending" is the same set the Members page lists and invitation creation counts against
    ``MAX_PENDING_INVITATIONS``: not used, not revoked and not expired.
    """
    require_role(ctx, Role.OWNER)
    with factory() as session:
        return MembersSummary(
            member_count=len(MembershipRepository(session, ctx).members()),
            pending_invitation_count=InvitationRepository(session, ctx).count_pending(
                ctx.clock.now()
            ),
        )


def update_settings(
    factory: sessionmaker[Session],
    ctx: Context,
    *,
    name: str,
    base_currency: str,
    country_code: str | None,
    timezone: str,
    locale: str,
    auto_copy_plan: bool,
    require_two_factor: bool = False,
    recurrence_horizon_months: int = DEFAULT_RECURRENCE_HORIZON_MONTHS,
    upcoming_days: int | None = None,
    investment_cost_basis: str = "average",
    auto_link_portfolio: bool = False,
    accent: str | None = None,
) -> WorkspaceSettings:
    """Change the workspace's settings; the audit event lists changed fields, not values.

    A country change regenerates working-day recurring items (F3.1) in the same transaction.
    It is refused for a country without holiday data while such items exist (those items could
    no longer be computed); other workspaces keep any listed country.
    """
    require_role(ctx, Role.OWNER)
    require_not_demo(ctx)
    clean_name = name.strip()
    if not clean_name or len(clean_name) > MAX_WORKSPACE_NAME_LENGTH:
        raise InvalidWorkspaceSettings("name", "invalid_workspace_name")
    if upcoming_days is not None and not MIN_UPCOMING_DAYS <= upcoming_days <= MAX_UPCOMING_DAYS:
        raise InvalidWorkspaceSettings("upcoming_days", "invalid_upcoming_days")
    if investment_cost_basis not in {"average", "fifo"}:
        raise InvalidWorkspaceSettings("investment_cost_basis", "invalid_cost_basis")
    if accent is not None and accent not in WorkspaceAccent:
        raise InvalidWorkspaceSettings("accent", "invalid_workspace_accent")
    try:
        options = validate_workspace_options(
            base_currency=base_currency,
            country_code=country_code,
            timezone=timezone,
            locale=locale,
        )
    except WorkspaceOptionError as exc:
        raise InvalidWorkspaceSettings(exc.field, f"invalid_{exc.field}") from exc
    if require_two_factor and ctx.auth_method == "password" and not ctx.second_factor_verified:
        # The owner enabling the policy is subject to it: without a verified second factor in
        # this password session, saving would lock them out of their own workspace. External
        # (OIDC/proxy) sessions are exempt from the policy, so they may enable it.
        raise InvalidWorkspaceSettings("require_two_factor", "own_two_factor_required")
    wanted = WorkspaceSettings(
        name=clean_name,
        base_currency=options.base_currency,
        country_code=options.country_code,
        timezone=options.timezone,
        locale=options.locale,
        auto_copy_plan=auto_copy_plan,
        require_two_factor=require_two_factor,
        upcoming_days=upcoming_days,
        investment_cost_basis=investment_cost_basis,
        auto_link_portfolio=auto_link_portfolio,
    )

    def write(session: Session) -> WorkspaceSettings:
        _require_owner_now(session, ctx)
        _checkpoint("update_settings")
        repository = CurrentWorkspaceRepository(session, ctx)
        repository.lock(exclusive=True)  # before any read: orders against amount writes
        workspace = repository.get()
        changes = {
            field: value
            for field, value in (
                ("name", wanted.name),
                ("base_currency", wanted.base_currency),
                ("country_code", wanted.country_code),
                ("timezone", wanted.timezone),
                ("locale", wanted.locale),
                ("auto_copy_plan", wanted.auto_copy_plan),
                ("require_two_factor", wanted.require_two_factor),
                ("upcoming_days", wanted.upcoming_days),
                ("investment_cost_basis", wanted.investment_cost_basis),
                ("auto_link_portfolio", wanted.auto_link_portfolio),
                ("accent", workspace.accent if accent is None else accent),
            )
            if getattr(workspace, field) != value
        }
        if "base_currency" in changes and _base_currency_locked(session, ctx):
            raise BaseCurrencyLocked
        country_changed = "country_code" in changes
        if (
            country_changed
            and not holidays_supported(wanted.country_code)
            and (
                has_working_day_items(session, ctx) or has_working_day_income_sources(session, ctx)
            )
        ):
            raise InvalidWorkspaceSettings("country_code", "country_without_holidays")
        if changes:
            repository.update(**changes)
            if country_changed:
                regenerate_working_day_items(session, ctx, ctx.clock, recurrence_horizon_months)
                regenerate_working_day_income(session, ctx, ctx.clock, recurrence_horizon_months)
            AuditEventRepository(session, ctx).record(
                actor_user_id=ctx.user.id,
                action="workspace.settings_updated",
                entity_type="workspace",
                entity_id=str(ctx.workspace.id),
                ts=ctx.clock.now(),
                data={"fields": ",".join(sorted(changes))},
            )
        return replace(
            wanted,
            accent=workspace.accent,
            base_currency_locked=_base_currency_locked(session, ctx),
        )

    return run_immediate(factory, write)


def list_members(factory: sessionmaker[Session], ctx: Context) -> list[WorkspaceMember]:
    require_role(ctx, Role.OWNER)
    with factory() as session:
        return MembershipRepository(session, ctx).members()


def change_role(
    factory: sessionmaker[Session], ctx: Context, *, membership_id: UUID, role: Role | str
) -> None:
    """Set a member's role. The last owner cannot be demoted, not even by themselves."""
    require_role(ctx, Role.OWNER)
    require_not_demo(ctx)
    new_role = Role(role)

    def write(session: Session) -> None:
        _require_owner_now(session, ctx)
        _checkpoint("change_role")
        memberships = MembershipRepository(session, ctx)
        target = memberships.get_or_raise(membership_id)
        old_role = Role(target.role)
        if old_role is new_role:
            return
        if old_role is Role.OWNER and memberships.count_owners() <= 1:
            raise LastOwnerError
        _set_role(session, ctx, memberships, target, new_role)

    run_immediate(factory, write)


def remove_member(factory: sessionmaker[Session], ctx: Context, *, membership_id: UUID) -> None:
    """Remove a member. Owners cannot remove themselves, and the last owner stays."""
    require_role(ctx, Role.OWNER)
    require_not_demo(ctx)

    def write(session: Session) -> None:
        _require_owner_now(session, ctx)
        _checkpoint("remove_member")
        memberships = MembershipRepository(session, ctx)
        target = memberships.get_or_raise(membership_id)
        if target.user_id == ctx.user.id:
            raise SelfRemovalError
        if Role(target.role) is Role.OWNER and memberships.count_owners() <= 1:
            raise LastOwnerError
        _remove_membership(session, ctx, memberships, target)

    run_immediate(factory, write)


def _set_role(
    session: Session,
    ctx: Context,
    memberships: MembershipRepository,
    target: Membership,
    new_role: Role,
) -> None:
    old_role = Role(target.role)
    memberships.update(target.id, role=new_role.value)
    AuditEventRepository(session, ctx).record(
        actor_user_id=ctx.user.id,
        action="member.role_changed",
        entity_type="membership",
        entity_id=str(target.id),
        ts=ctx.clock.now(),
        data={
            "user_id": str(target.user_id),
            "from": old_role.value,
            "to": new_role.value,
        },
    )


def _remove_membership(
    session: Session, ctx: Context, memberships: MembershipRepository, target: Membership
) -> None:
    removed_role = target.role
    memberships.delete(target)
    # Their reminder channels hold secrets for this workspace only (ADR-0021).
    NotificationChannelRepository(session, ctx).delete_for_user(target.user_id)
    DashboardPreferenceRepository(session, ctx).delete_for_user(target.user_id)
    AuditEventRepository(session, ctx).record(
        actor_user_id=ctx.user.id,
        action="member.removed",
        entity_type="membership",
        entity_id=str(target.id),
        ts=ctx.clock.now(),
        data={"user_id": str(target.user_id), "role": removed_role},
    )


def transfer_ownership(
    factory: sessionmaker[Session], ctx: Context, *, membership_id: UUID
) -> None:
    """Promote an active teammate and make the acting owner an editor."""
    require_role(ctx, Role.OWNER)
    require_not_demo(ctx)

    def write(session: Session) -> None:
        CurrentWorkspaceRepository(session, ctx).lock(exclusive=True)
        _require_owner_now(session, ctx)
        memberships = MembershipRepository(session, ctx)
        target = memberships.get_or_raise(membership_id)
        actor = memberships.for_user(ctx.user.id)
        if actor is None or actor.id == target.id or not memberships.is_active(target.id):
            raise InvalidOwnershipRecipient
        if Role(target.role) is not Role.OWNER:
            _set_role(session, ctx, memberships, target, Role.OWNER)
        _set_role(session, ctx, memberships, actor, Role.EDITOR)

    run_immediate(factory, write)


def leave_workspace(
    factory: sessionmaker[Session], ctx: Context, *, expected_workspace_id: UUID | None
) -> None:
    """Remove the actor's membership, keeping an active owner when the actor is an owner."""
    require_role(ctx, Role.VIEWER)
    require_not_demo(ctx)
    if expected_workspace_id != ctx.workspace.id:
        raise WorkspaceChanged

    def write(session: Session) -> None:
        CurrentWorkspaceRepository(session, ctx).lock(exclusive=True)
        require_role_now(session, ctx, Role.VIEWER)
        memberships = MembershipRepository(session, ctx)
        actor = memberships.for_user(ctx.user.id)
        if actor is None:
            raise PermissionDenied(Role.VIEWER, Role.VIEWER)
        if Role(actor.role) is Role.OWNER and memberships.count_active_owners() <= 1:
            raise LastOwnerError
        _remove_membership(session, ctx, memberships, actor)

    run_immediate(factory, write)


# Invitations (owners); the invitee's side is services/invitations.py


def list_invitations(factory: sessionmaker[Session], ctx: Context) -> list[PendingInvitation]:
    require_role(ctx, Role.OWNER)
    with factory() as session:
        return [
            PendingInvitation(
                id=invitation.id,
                role=invitation.role,
                email=invitation.email,
                expires_at=invitation.expires_at,
                created_at=invitation.created_at,
            )
            for invitation in InvitationRepository(session, ctx).list_pending(ctx.clock.now())
        ]


def create_invitation(
    factory: sessionmaker[Session],
    ctx: Context,
    *,
    role: Role | str,
    email: str,
    expires_in_days: int,
) -> CreatedInvitation:
    """Create a single-use invitation link, locked to an email address (every role).

    Invitations created before the lock became mandatory may have no email; they stay usable
    until they expire, are used or are revoked (``services.invitations`` accepts them). No
    account is looked up here, so creating an invitation reveals nothing about which addresses
    are registered.
    """
    require_role(ctx, Role.OWNER)
    require_not_demo(ctx)
    invited_role = Role(role)
    if expires_in_days not in INVITATION_EXPIRY_DAYS:
        raise InvalidInvitation("expires_in_days", "invalid_expiry")
    if not email.strip():
        raise InvalidInvitation("email", "email_required")
    try:
        locked_email = normalize_email(email)
    except InvalidEmail as exc:
        raise InvalidInvitation("email", "invalid_email") from exc
    token, token_hash = new_token()
    now = ctx.clock.now()
    expires_at = now + timedelta(days=expires_in_days)

    def write(session: Session) -> CreatedInvitation:
        _require_owner_now(session, ctx)
        _checkpoint("create_invitation")
        invitations = InvitationRepository(session, ctx)
        if invitations.count_pending(now) >= MAX_PENDING_INVITATIONS:
            raise TooManyInvitations
        invitation = invitations.create(
            token_hash=token_hash,
            role=invited_role.value,
            email=locked_email,
            expires_at=expires_at,
            created_by_user_id=ctx.user.id,
        )
        AuditEventRepository(session, ctx).record(
            actor_user_id=ctx.user.id,
            action="invitation.created",
            entity_type="invitation",
            entity_id=str(invitation.id),
            ts=now,
            data={
                "role": invited_role.value,
                "email_locked": True,  # always, since pre-release A
                "expires_in_days": expires_in_days,
            },
        )
        return CreatedInvitation(
            invitation.id, token, invited_role.value, locked_email, invitation.expires_at
        )

    return run_immediate(factory, write)


def revoke_invitation(factory: sessionmaker[Session], ctx: Context, *, invitation_id: UUID) -> None:
    require_role(ctx, Role.OWNER)
    require_not_demo(ctx)

    def write(session: Session) -> None:
        _require_owner_now(session, ctx)
        _checkpoint("revoke_invitation")
        now = ctx.clock.now()
        invitation = InvitationRepository(session, ctx).revoke(invitation_id, now)
        AuditEventRepository(session, ctx).record(
            actor_user_id=ctx.user.id,
            action="invitation.revoked",
            entity_type="invitation",
            entity_id=str(invitation.id),
            ts=now,
            data={"reason": "owner"},
        )

    run_immediate(factory, write)


# Deleting a workspace (ADR-0020)


@dataclass(frozen=True, slots=True)
class DeletionPreview:
    """What the confirmation page shows: the name to type, and who else loses access."""

    name: str
    other_members: int


def deletion_preview(factory: sessionmaker[Session], ctx: Context) -> DeletionPreview:
    require_role(ctx, Role.OWNER)
    require_not_demo(ctx)
    with factory() as session:
        workspace = CurrentWorkspaceRepository(session, ctx).get()
        members = MembershipRepository(session, ctx).members()
        others = sum(1 for member in members if member.user_id != ctx.user.id)
        return DeletionPreview(name=workspace.name, other_members=others)


def delete_workspace(
    factory: sessionmaker[Session],
    ctx: Context,
    *,
    confirm_name: str,
    expected_workspace_id: UUID | None,
) -> None:
    """Delete the current workspace and all its data, permanently.

    ``expected_workspace_id`` is the workspace the confirmation page was shown for; unless it is
    the Context's workspace, nothing is written (``WorkspaceChanged``). Two workspaces may share
    a name, so the typed name alone cannot tell them apart. The deleted id is always the
    Context's.
    ``confirm_name`` must be the workspace's exact name (surrounding spaces ignored, case
    sensitive), compared with the stored name inside the transaction, after the actor's role
    was re-read there and the exclusive workspace lock taken. The only trace left is the
    instance-level ``workspace.delete`` event with the name; no amounts.
    """
    require_role(ctx, Role.OWNER)
    require_not_demo(ctx)
    if expected_workspace_id != ctx.workspace.id:
        raise WorkspaceChanged

    def write(session: Session) -> None:
        _require_owner_now(session, ctx)
        _checkpoint("delete_workspace")
        repository = CurrentWorkspaceRepository(session, ctx)
        repository.lock(exclusive=True)
        name = repository.get().name
        if confirm_name.strip() != name:
            raise WorkspaceNameMismatch
        now = ctx.clock.now()
        repository.delete_with_all_data(now=now)
        record_auth_event(
            session,
            ctx.clock,
            action="workspace.delete",
            entity_type="workspace",
            entity_id=str(ctx.workspace.id),
            actor_user_id=ctx.user.id,
            data={"name": name},
        )

    run_immediate(factory, write)


# Creating a workspace (pre-release A)


def _workspace_name(name: str) -> str | None:
    """The cleaned name; ``None`` when blank (the account's display name is used then)."""
    clean = name.strip()
    if not clean:
        return None
    if len(clean) > MAX_WORKSPACE_NAME_LENGTH:
        raise InvalidWorkspaceSettings("name", "invalid_workspace_name")
    return clean


def create_own_workspace(
    factory: sessionmaker[Session],
    *,
    user_id: UUID,
    session_hash: str,
    name: str,
    base_currency: str,
    country_code: str | None,
    timezone: str,
    locale: str,
    seed_locale: str,
    clock: Clock,
) -> UUID:
    """Create a workspace the user owns, with the suggested sets, and switch to it.

    One ``BEGIN IMMEDIATE`` transaction re-reads the account (active?) and the instance setting
    (instance administrators may always create), creates the workspace and the owner
    membership, seeds the ledger and net-worth categories and the asset classes in
    ``seed_locale``, records ``workspace.created`` in the new workspace and selects it in the
    session ``session_hash``. A blank name becomes the account's display name, as at first-run
    setup.
    """
    clean_name = _workspace_name(name)
    try:
        options = validate_workspace_options(
            base_currency=(base_currency or "").strip()
            or country_default_currency(country_code)
            or "",
            country_code=country_code,
            timezone=(timezone or "").strip() or "UTC",
            locale=locale,
        )
    except WorkspaceOptionError as exc:
        raise InvalidWorkspaceSettings(exc.field, f"invalid_{exc.field}") from exc

    def write(session: Session) -> UUID:
        user = session.get(User, user_id)
        if user is None or not user.is_active:
            raise WorkspaceCreationDisabled
        if user.is_demo:
            raise DemoRestricted
        allowed = read_settings(session, lock=True).allow_workspace_creation
        if not (allowed or user.is_instance_admin):
            raise WorkspaceCreationDisabled
        _checkpoint("create_own_workspace")
        now = clock.now()
        workspace, scope = create_owned_workspace(
            session,
            name=clean_name or user.display_name,
            base_currency=options.base_currency,
            country_code=options.country_code,
            timezone=options.timezone,
            locale=options.locale,
            owner_user_id=user.id,
        )
        categories.seed_into(
            session,
            scope,
            locale=seed_locale,
            actor_user_id=user.id,
            actor_type="user",
            now=now,
            automatic=True,
        )
        networth.seed_into(
            session,
            scope,
            locale=seed_locale,
            actor_user_id=user.id,
            actor_type="user",
            now=now,
            automatic=True,
        )
        investments.seed_into(
            session,
            scope,
            locale=seed_locale,
            actor_user_id=user.id,
            actor_type="user",
            now=now,
            automatic=True,
        )
        AuditEventRepository(session, scope).record(
            actor_user_id=user.id,
            action="workspace.created",
            entity_type="workspace",
            entity_id=str(workspace.id),
            ts=now,
        )
        select_workspace(
            session, session_hash=session_hash, user_id=user.id, workspace_id=workspace.id
        )
        return workspace.id

    return run_immediate(factory, write)
