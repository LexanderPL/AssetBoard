from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import select

from assetboard.db.models.api import ApiToken, ApiTransactionKey
from assetboard.db.models.identity import Membership, User
from assetboard.db.repositories.base import ScopedRepository


class ApiTokenRepository(ScopedRepository[ApiToken]):
    model = ApiToken

    def create(
        self,
        *,
        name: str,
        scope: str,
        token_hash: str,
        membership_id: UUID,
        mfa_verified: bool,
        expires_at: datetime | None,
    ) -> ApiToken:
        return self.add(
            ApiToken(
                name=name,
                scope=scope,
                token_hash=token_hash,
                membership_id=membership_id,
                mfa_verified=mfa_verified,
                expires_at=expires_at,
            )
        )

    def for_membership(self, membership_id: UUID) -> list[ApiToken]:
        statement = (
            self._scoped_select()
            .where(ApiToken.membership_id == membership_id)
            .order_by(ApiToken.created_at.desc(), ApiToken.id)
        )
        return list(self._session.scalars(statement))

    def authenticate(self, token_hash: str) -> tuple[ApiToken, User] | None:
        statement = (
            select(ApiToken, User)
            .join(Membership, Membership.id == ApiToken.membership_id)
            .join(User, User.id == Membership.user_id)
            .where(
                ApiToken.workspace_id == self._workspace_id,
                Membership.workspace_id == self._workspace_id,
                ApiToken.token_hash == token_hash,
                ApiToken.revoked_at.is_(None),
                User.is_active.is_(True),
                User.is_demo.is_(False),
                User.must_change_password.is_(False),
            )
            .with_for_update(of=ApiToken)
        )
        row = self._session.execute(statement).one_or_none()
        return (row[0], row[1]) if row is not None else None

    def lock(self, token_id: UUID) -> ApiToken | None:
        statement = self._scoped_select().where(ApiToken.id == token_id).with_for_update()
        return self._session.scalars(statement).one_or_none()


class ApiTransactionKeyRepository(ScopedRepository[ApiTransactionKey]):
    model = ApiTransactionKey

    def remember(
        self, *, token_id: UUID, key: str, request_hash: str, transaction_id: UUID
    ) -> None:
        self.add(
            ApiTransactionKey(
                token_id=token_id,
                key=key,
                request_hash=request_hash,
                transaction_id=transaction_id,
            )
        )

    def find(self, token_id: UUID, key: str) -> ApiTransactionKey | None:
        statement = self._scoped_select().where(
            ApiTransactionKey.token_id == token_id, ApiTransactionKey.key == key
        )
        return self._session.scalars(statement).one_or_none()
