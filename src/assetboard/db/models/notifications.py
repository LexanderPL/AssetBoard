"""Private notification preferences, reminder slots and durable SMTP deliveries."""

from __future__ import annotations

from datetime import date, datetime, time
from uuid import UUID

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Time,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from assetboard.db.base import Base, IdMixin, TimestampMixin, WorkspaceScopedMixin
from assetboard.db.types import UtcDateTime
from assetboard.domain.notifications import MAX_LEAD_DAYS


class NotificationPreference(IdMixin, TimestampMixin, WorkspaceScopedMixin, Base):
    __tablename__ = "notification_preferences"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "user_id"],
            ["memberships.workspace_id", "memberships.user_id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("workspace_id", "user_id", name="uq_notification_preferences_member"),
        CheckConstraint("mode IN ('digest', 'per_item')", name="mode_valid"),
        CheckConstraint(
            f"default_lead_days BETWEEN 0 AND {MAX_LEAD_DAYS}", name="default_lead_days_valid"
        ),
    )

    user_id: Mapped[UUID] = mapped_column(Uuid(), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean(), nullable=False)
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    digest_time: Mapped[time] = mapped_column(Time(), nullable=False)
    default_lead_days: Mapped[int] = mapped_column(Integer(), nullable=False)
    notify_due_soon: Mapped[bool] = mapped_column(Boolean(), nullable=False)
    notify_overdue: Mapped[bool] = mapped_column(Boolean(), nullable=False)
    notify_work_logs: Mapped[bool] = mapped_column(Boolean(), nullable=False)
    include_amounts: Mapped[bool] = mapped_column(Boolean(), nullable=False)
    last_run_on: Mapped[date | None] = mapped_column(Date(), nullable=True)
    migration_notice: Mapped[str | None] = mapped_column(String(12), nullable=True)


class EmailDelivery(IdMixin, TimestampMixin, WorkspaceScopedMixin, Base):
    __tablename__ = "email_deliveries"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "user_id"],
            ["memberships.workspace_id", "memberships.user_id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("workspace_id", "id", name="uq_email_deliveries_workspace_id_id"),
        UniqueConstraint("workspace_id", "user_id", "dedupe_key", name="uq_email_deliveries_event"),
        CheckConstraint(
            "kind IN ('price_alert', 'reminder', 'verification', 'backup_failure')",
            name="kind_valid",
        ),
        CheckConstraint(
            "status IN ('pending', 'sending', 'sent', 'failed', 'uncertain', 'cancelled')",
            name="status_valid",
        ),
        Index("ix_email_deliveries_queue", "workspace_id", "status", "available_at"),
        Index("ix_email_deliveries_owner_alert", "workspace_id", "user_id", "alert_id"),
    )

    user_id: Mapped[UUID] = mapped_column(Uuid(), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    dedupe_key: Mapped[str] = mapped_column(String(160), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    alert_id: Mapped[UUID | None] = mapped_column(Uuid(), nullable=True)
    # Bind the job to the same verification, with no email address on delivery rows.
    verification_id: Mapped[UUID] = mapped_column(Uuid(), nullable=False)
    params: Mapped[dict[str, str]] = mapped_column(JSON(), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer(), nullable=False)
    available_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)
    claimed_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    error: Mapped[str | None] = mapped_column(String(32), nullable=True)


class ReminderSlot(IdMixin, TimestampMixin, WorkspaceScopedMixin, Base):
    """Deduplicate each member's reminder slots across digests, retries and upgrades."""

    __tablename__ = "notification_reminder_slots"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "user_id"],
            ["memberships.workspace_id", "memberships.user_id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "delivery_id"],
            ["email_deliveries.workspace_id", "email_deliveries.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "workspace_id",
            "user_id",
            "kind",
            "subject_key",
            "sent_on",
            name="uq_notification_reminder_slots_event",
        ),
        Index("ix_notification_reminder_slots_history", "workspace_id", "user_id", "sent_on"),
    )

    user_id: Mapped[UUID] = mapped_column(Uuid(), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    subject_key: Mapped[str] = mapped_column(String(80), nullable=False)
    sent_on: Mapped[date] = mapped_column(Date(), nullable=False)
    delivery_id: Mapped[UUID | None] = mapped_column(Uuid(), nullable=True)
