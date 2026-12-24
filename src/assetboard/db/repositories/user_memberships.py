"""The signed-in user's own memberships, across workspaces.

This reader is scoped by user, not by workspace: it is what the Context and the workspace switcher
need before a workspace is known. It returns only rows whose ``user_id`` is the reader's user.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import Select, select
from sqlalchemy.orm import Session, aliased

from assetboard.db.models.identity import Membership, User, Workspace
from assetboard.domain.workspace_appearance import WorkspaceAccent


@dataclass(frozen=True, slots=True)
class MembershipView:
    membership_id: UUID
    workspace_id: UUID
    workspace_name: str
    base_currency: str
    workspace_locale: str
    timezone: str
    country_code: str | None
    role: str
    created_at: datetime
    require_two_factor: bool = False
    taxes_enabled: bool = False
    upcoming_days: int | None = None
    is_demo: bool = False
    accent: WorkspaceAccent = WorkspaceAccent.DEFAULT


class UserMembershipReader:
    def __init__(self, session: Session, user_id: UUID) -> None:
        self._session = session
        self._user_id = user_id

    def _select(self) -> Select[Membership, Workspace]:
        return (
            select(Membership, Workspace)
            .join(Workspace, Workspace.id == Membership.workspace_id)
            .where(Membership.user_id == self._user_id)
        )

    def memberships(self) -> list[MembershipView]:
        """All of the user's memberships, oldest first (``created_at``, then ``id``)."""
        statement = self._select().order_by(Membership.created_at, Membership.id)
        return [_view(m, w) for m, w in self._session.execute(statement)]

    def sole_active_owner_workspaces(self) -> list[MembershipView]:
        other = aliased(Membership)
        another_active_owner = (
            select(other.id)
            .join(User, User.id == other.user_id)
            .where(
                other.workspace_id == Workspace.id,
                other.user_id != self._user_id,
                other.role == "owner",
                User.is_active.is_(True),
            )
            .correlate(Workspace)
            .exists()
        )
        statement = (
            self._select()
            .join(User, User.id == Membership.user_id)
            .where(Membership.role == "owner", User.is_active.is_(True), ~another_active_owner)
            .order_by(Workspace.name, Workspace.id)
        )
        return [_view(m, w) for m, w in self._session.execute(statement)]

    def membership_in(self, workspace_id: UUID) -> MembershipView | None:
        statement = self._select().where(Membership.workspace_id == workspace_id)
        row = self._session.execute(statement).one_or_none()
        return _view(row[0], row[1]) if row else None

    def authorization_in(self, workspace_id: UUID) -> tuple[str, bool] | None:
        row = self._session.execute(
            select(Membership.role, Workspace.require_two_factor)
            .join(Workspace, Workspace.id == Membership.workspace_id)
            .where(Membership.user_id == self._user_id, Membership.workspace_id == workspace_id)
        ).one_or_none()
        return (row[0], row[1]) if row is not None else None


def _view(membership: Membership, workspace: Workspace) -> MembershipView:
    return MembershipView(
        membership_id=membership.id,
        workspace_id=workspace.id,
        workspace_name=workspace.name,
        base_currency=workspace.base_currency,
        workspace_locale=workspace.locale,
        timezone=workspace.timezone,
        country_code=workspace.country_code,
        role=membership.role,
        created_at=membership.created_at,
        require_two_factor=workspace.require_two_factor,
        taxes_enabled=workspace.taxes_enabled,
        upcoming_days=workspace.upcoming_days,
        is_demo=workspace.is_demo,
        accent=WorkspaceAccent(workspace.accent),
    )
