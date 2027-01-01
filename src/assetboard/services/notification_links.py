"""Resolve an emailed instrument link within the recipient's memberships."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.orm import Session, sessionmaker

from assetboard.clock import Clock
from assetboard.db.engine import run_immediate
from assetboard.db.repositories import NotFound
from assetboard.db.repositories.investments import InstrumentRepository
from assetboard.db.repositories.user_memberships import UserMembershipReader
from assetboard.services.auth import WebSession
from assetboard.services.context import (
    Role,
    TwoFactorRequired,
    UserRef,
    WorkspaceNotAvailable,
    context_from_membership,
    require_role,
    select_workspace,
)


@dataclass(frozen=True, slots=True)
class InstrumentLinkTarget:
    workspace_name: str
    instrument_name: str


def instrument_link_target(
    factory: sessionmaker[Session],
    actor: WebSession,
    clock: Clock,
    workspace_id: UUID,
    instrument_id: UUID,
    *,
    switch: bool = False,
) -> InstrumentLinkTarget:
    """Check the target against a live membership, and optionally select it for this session."""

    def resolve(session: Session) -> InstrumentLinkTarget:
        membership = UserMembershipReader(session, actor.user_id).membership_in(workspace_id)
        if membership is None:
            raise NotFound
        ctx = context_from_membership(
            UserRef(
                actor.user_id,
                actor.email,
                actor.display_name,
                actor.locale,
                actor.is_instance_admin,
                actor.is_demo,
            ),
            membership,
            clock=clock,
            auth_method=actor.auth_method,
            second_factor_verified=actor.second_factor_verified,
        )
        try:
            require_role(ctx, Role.VIEWER)
        except TwoFactorRequired:
            raise NotFound from None
        instrument = InstrumentRepository(session, ctx).get(instrument_id)
        if instrument is None:
            raise NotFound
        if switch:
            try:
                select_workspace(
                    session,
                    session_hash=actor.session_hash,
                    user_id=actor.user_id,
                    workspace_id=workspace_id,
                )
            except WorkspaceNotAvailable:
                raise NotFound from None
        return InstrumentLinkTarget(ctx.workspace.name, instrument.name)

    if switch:
        return run_immediate(factory, resolve)
    with factory() as session:
        return resolve(session)
