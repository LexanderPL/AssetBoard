"""Personal price alert rules and the latest quote observed by the refresh pipeline."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import CheckConstraint, Date, ForeignKeyConstraint, Index, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from assetboard.db.base import Base, IdMixin, TimestampMixin, WorkspaceScopedMixin
from assetboard.db.types import DecimalType


class LatestAlertQuote(IdMixin, TimestampMixin, WorkspaceScopedMixin, Base):
    """The latest valid quote for an instrument, whose ID is also this row's ID."""

    __tablename__ = "latest_alert_quotes"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "id"],
            ["instruments.workspace_id", "instruments.id"],
            name="fk_latest_alert_quotes_workspace_instrument",
            ondelete="CASCADE",
        ),
    )

    date: Mapped[date] = mapped_column(Date(), nullable=False)
    price: Mapped[Decimal] = mapped_column(DecimalType(), nullable=False)


class PriceAlert(IdMixin, TimestampMixin, WorkspaceScopedMixin, Base):
    __tablename__ = "price_alerts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "user_id"],
            ["memberships.workspace_id", "memberships.user_id"],
            name="fk_price_alerts_workspace_member",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "instrument_id"],
            ["instruments.workspace_id", "instruments.id"],
            name="fk_price_alerts_workspace_instrument",
            ondelete="CASCADE",
        ),
        CheckConstraint("direction IN ('above', 'below')", name="direction_valid"),
        CheckConstraint("mode IN ('once', 'repeat')", name="mode_valid"),
        CheckConstraint(
            "status IN ('enabled', 'paused', 'review', 'completed')", name="status_valid"
        ),
        CheckConstraint(
            "(last_quote_date IS NULL AND last_price IS NULL) OR "
            "(last_quote_date IS NOT NULL AND last_price IS NOT NULL)",
            name="baseline_complete",
        ),
        Index("ix_price_alerts_workspace_instrument", "workspace_id", "instrument_id"),
        Index("ix_price_alerts_workspace_user", "workspace_id", "user_id"),
    )

    user_id: Mapped[UUID] = mapped_column(Uuid(), nullable=False)
    instrument_id: Mapped[UUID] = mapped_column(Uuid(), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    direction: Mapped[str] = mapped_column(String(5), nullable=False)
    mode: Mapped[str] = mapped_column(String(6), nullable=False)
    status: Mapped[str] = mapped_column(String(9), nullable=False)
    threshold: Mapped[Decimal] = mapped_column(DecimalType(), nullable=False)
    last_quote_date: Mapped[date | None] = mapped_column(Date(), nullable=True)
    last_price: Mapped[Decimal | None] = mapped_column(DecimalType(), nullable=True)
    pending_delivery_id: Mapped[UUID | None] = mapped_column(Uuid(), nullable=True)
