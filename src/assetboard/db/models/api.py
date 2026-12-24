from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKeyConstraint,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from assetboard.db.base import Base, IdMixin, TimestampMixin, WorkspaceScopedMixin
from assetboard.db.types import UtcDateTime


class ApiToken(IdMixin, TimestampMixin, WorkspaceScopedMixin, Base):
    __tablename__ = "api_tokens"
    __table_args__ = (
        UniqueConstraint("workspace_id", "token_hash", name="uq_api_tokens_workspace_hash"),
        UniqueConstraint("workspace_id", "id", name="uq_api_tokens_workspace_id_id"),
        ForeignKeyConstraint(
            ["workspace_id", "membership_id"],
            ["memberships.workspace_id", "memberships.id"],
            name="fk_api_tokens_workspace_membership",
            ondelete="CASCADE",
        ),
        CheckConstraint("scope IN ('read', 'write')", name="scope_valid"),
    )

    membership_id: Mapped[UUID] = mapped_column(Uuid, index=True)
    name: Mapped[str] = mapped_column(String(80))
    token_hash: Mapped[str] = mapped_column(String(64))
    scope: Mapped[str] = mapped_column(String(5))
    mfa_verified: Mapped[bool] = mapped_column(Boolean)
    expires_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    revoked_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    last_used_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    window_started_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    window_requests: Mapped[int] = mapped_column(Integer, default=0)


class ApiTransactionKey(IdMixin, WorkspaceScopedMixin, Base):
    __tablename__ = "api_transaction_keys"
    __table_args__ = (
        UniqueConstraint("token_id", "key", name="uq_api_transaction_keys_token_key"),
        ForeignKeyConstraint(
            ["workspace_id", "token_id"],
            ["api_tokens.workspace_id", "api_tokens.id"],
            name="fk_api_transaction_keys_workspace_token",
            ondelete="CASCADE",
        ),
    )

    token_id: Mapped[UUID] = mapped_column(Uuid)
    key: Mapped[str] = mapped_column(String(128))
    request_hash: Mapped[str] = mapped_column(String(64))
    # Retain the response ID even when the transaction is later deleted.
    transaction_id: Mapped[UUID] = mapped_column(Uuid)
