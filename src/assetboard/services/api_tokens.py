from __future__ import annotations

import hashlib
import math
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID

from sqlalchemy.orm import Session, sessionmaker

from assetboard.clock import Clock
from assetboard.db.engine import run_immediate
from assetboard.db.models.api import ApiToken
from assetboard.db.repositories import ApiTokenRepository, MembershipRepository, NotFound
from assetboard.db.repositories.user_memberships import UserMembershipReader
from assetboard.services.context import (
    Context,
    Role,
    UserRef,
    context_from_membership,
    require_not_demo,
    require_role,
    require_role_now,
)

TokenScope = Literal["read", "write"]
REQUESTS_PER_MINUTE = 120
RATE_WINDOW = timedelta(minutes=1)


class InvalidApiToken(Exception):
    pass


class InvalidTokenSettings(Exception):
    pass


class ApiWriteDenied(Exception):
    pass


class ApiRateLimited(Exception):
    def __init__(self, retry_after: int) -> None:
        self.retry_after = retry_after


@dataclass(frozen=True, slots=True)
class _Workspace:
    id: UUID


@dataclass(frozen=True, slots=True)
class _TokenLookup:
    workspace: _Workspace


@dataclass(frozen=True, slots=True)
class ApiAccess:
    context: Context
    token_id: UUID
    scope: str

    def require_write(self) -> None:
        if self.scope != "write":
            raise ApiWriteDenied
        require_role(self.context, Role.EDITOR)


@dataclass(frozen=True, slots=True)
class TokenView:
    id: UUID
    name: str
    scope: str
    expires_at: datetime | None
    last_used_at: datetime | None
    revoked_at: datetime | None


@dataclass(frozen=True, slots=True)
class CreatedToken:
    value: str = field(repr=False)


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("ascii")).hexdigest()


def _membership_id(session: Session, ctx: Context) -> UUID:
    membership = MembershipRepository(session, ctx).for_user(ctx.user.id)
    if membership is None:
        raise NotFound
    return membership.id


def list_tokens(factory: sessionmaker[Session], ctx: Context) -> list[TokenView]:
    require_role(ctx, Role.VIEWER)
    require_not_demo(ctx)
    with factory() as session:
        tokens = ApiTokenRepository(session, ctx).for_membership(_membership_id(session, ctx))
        return [
            TokenView(t.id, t.name, t.scope, t.expires_at, t.last_used_at, t.revoked_at)
            for t in tokens
        ]


def create_token(
    factory: sessionmaker[Session],
    ctx: Context,
    *,
    name: str,
    scope: TokenScope,
    expires_in_days: int | None,
) -> CreatedToken:
    minimum = Role.EDITOR if scope == "write" else Role.VIEWER
    require_role(ctx, minimum)
    require_not_demo(ctx)
    name = name.strip()
    if (
        not 1 <= len(name) <= 80
        or scope not in ("read", "write")
        or expires_in_days is not None
        and not 1 <= expires_in_days <= 365
    ):
        raise InvalidTokenSettings
    value = f"{ctx.workspace.id}.{secrets.token_urlsafe(32)}"

    def write(session: Session) -> None:
        require_role_now(session, ctx, minimum)
        ApiTokenRepository(session, ctx).add(
            ApiToken(
                name=name,
                scope=scope,
                token_hash=_digest(value),
                membership_id=_membership_id(session, ctx),
                mfa_verified=ctx.auth_method in ("oidc", "proxy") or ctx.second_factor_verified,
                expires_at=ctx.clock.now() + timedelta(days=expires_in_days)
                if expires_in_days is not None
                else None,
            )
        )

    run_immediate(factory, write)
    return CreatedToken(value)


def revoke_token(factory: sessionmaker[Session], ctx: Context, token_id: UUID) -> None:
    require_role(ctx, Role.VIEWER)
    require_not_demo(ctx)

    def write(session: Session) -> None:
        require_role_now(session, ctx, Role.VIEWER)
        token = ApiTokenRepository(session, ctx).lock(token_id)
        if token is None or token.membership_id != _membership_id(session, ctx):
            raise NotFound
        if token.revoked_at is None:
            token.revoked_at = ctx.clock.now()

    run_immediate(factory, write)


def authenticate_token(factory: sessionmaker[Session], clock: Clock, value: str) -> ApiAccess:
    workspace_text, separator, secret = value.partition(".")
    if not separator or len(workspace_text) != 36 or len(secret) != 43 or not value.isascii():
        raise InvalidApiToken
    try:
        workspace_id = UUID(workspace_text)
    except ValueError:
        raise InvalidApiToken from None

    def authenticate(session: Session) -> ApiAccess:
        lookup = _TokenLookup(_Workspace(workspace_id))
        found = ApiTokenRepository(session, lookup).authenticate(_digest(value))
        if found is None:
            raise InvalidApiToken
        token, user = found
        now = clock.now()
        if token.expires_at is not None and token.expires_at <= now:
            raise InvalidApiToken
        membership = UserMembershipReader(session, user.id).membership_in(workspace_id)
        if membership is None or membership.is_demo:
            raise InvalidApiToken
        ctx = context_from_membership(
            UserRef(user.id, user.email, user.display_name, user.locale, user.is_instance_admin),
            membership,
            clock=clock,
            auth_method="password",
            second_factor_verified=token.mfa_verified,
        )
        require_role(ctx, Role.VIEWER)
        started = token.window_started_at
        if started is None or started + RATE_WINDOW <= now:
            token.window_started_at = now
            token.window_requests = 0
        elif token.window_requests >= REQUESTS_PER_MINUTE:
            raise ApiRateLimited(math.ceil((started + RATE_WINDOW - now).total_seconds()))
        token.window_requests += 1
        token.last_used_at = now
        return ApiAccess(ctx, token.id, token.scope)

    return run_immediate(factory, authenticate)
