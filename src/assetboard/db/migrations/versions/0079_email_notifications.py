"""Replace legacy destinations with account-bound SMTP notifications."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from assetboard.db.types import UtcDateTime

revision = "0079_email_notifications"
down_revision = "0078_api_tokens"
branch_labels = None
depends_on = None

MAX_LEAD_DAYS = 60


def _member_columns() -> list[sa.Column | sa.ForeignKeyConstraint]:
    return [
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", UtcDateTime(), nullable=False),
        sa.Column("updated_at", UtcDateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["workspace_id", "user_id"],
            ["memberships.workspace_id", "memberships.user_id"],
            ondelete="CASCADE",
        ),
    ]


def upgrade() -> None:
    for column in ("email_notifications_enabled", "notification_transport_available"):
        op.add_column(
            "instance_settings",
            sa.Column(column, sa.Boolean(), server_default=sa.false(), nullable=False),
        )
    for name in ("verified_id", "challenge_id"):
        op.add_column("users", sa.Column(f"notification_{name}", sa.Uuid(), nullable=True))
    for name in ("verified_address", "challenge_address"):
        op.add_column("users", sa.Column(f"notification_{name}", sa.String(320), nullable=True))
    op.add_column("users", sa.Column("notification_challenge_hash", sa.String(64), nullable=True))
    op.add_column(
        "users", sa.Column("notification_challenge_expires", UtcDateTime(), nullable=True)
    )
    op.create_table(
        "notification_preferences",
        *_member_columns(),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("mode", sa.String(16), nullable=False),
        sa.Column("digest_time", sa.Time(), nullable=False),
        sa.Column("default_lead_days", sa.Integer(), nullable=False),
        sa.Column("notify_due_soon", sa.Boolean(), nullable=False),
        sa.Column("notify_overdue", sa.Boolean(), nullable=False),
        sa.Column("notify_work_logs", sa.Boolean(), nullable=False),
        sa.Column("include_amounts", sa.Boolean(), nullable=False),
        sa.Column("last_run_on", sa.Date(), nullable=True),
        sa.Column("migration_notice", sa.String(12), nullable=True),
        sa.UniqueConstraint("workspace_id", "user_id", name="uq_notification_preferences_member"),
        sa.CheckConstraint("mode IN ('digest', 'per_item')", name="mode_valid"),
        sa.CheckConstraint("default_lead_days BETWEEN 0 AND 60", name="default_lead_days_valid"),
    )
    op.create_table(
        "email_deliveries",
        *_member_columns(),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("dedupe_key", sa.String(160), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("alert_id", sa.Uuid(), nullable=True),
        sa.Column("verification_id", sa.Uuid(), nullable=False),
        sa.Column("params", sa.JSON(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("available_at", UtcDateTime(), nullable=False),
        sa.Column("claimed_at", UtcDateTime(), nullable=True),
        sa.Column("error", sa.String(32), nullable=True),
        sa.UniqueConstraint("workspace_id", "id", name="uq_email_deliveries_workspace_id_id"),
        sa.UniqueConstraint(
            "workspace_id", "user_id", "dedupe_key", name="uq_email_deliveries_event"
        ),
        sa.CheckConstraint(
            "kind IN ('price_alert', 'reminder', 'verification', 'backup_failure')",
            name="kind_valid",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'sending', 'sent', 'failed', 'uncertain', 'cancelled')",
            name="status_valid",
        ),
    )
    op.create_table(
        "notification_reminder_slots",
        *_member_columns(),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("subject_key", sa.String(80), nullable=False),
        sa.Column("sent_on", sa.Date(), nullable=False),
        sa.Column("delivery_id", sa.Uuid(), nullable=True),
        sa.ForeignKeyConstraint(
            ["workspace_id", "delivery_id"],
            ["email_deliveries.workspace_id", "email_deliveries.id"],
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "workspace_id",
            "user_id",
            "kind",
            "subject_key",
            "sent_on",
            name="uq_notification_reminder_slots_event",
        ),
    )
    for table in ("notification_preferences", "email_deliveries", "notification_reminder_slots"):
        op.create_index(f"ix_{table}_workspace_id", table, ["workspace_id"])
    op.create_index(
        "ix_email_deliveries_queue", "email_deliveries", ["workspace_id", "status", "available_at"]
    )
    op.create_index(
        "ix_email_deliveries_owner_alert",
        "email_deliveries",
        ["workspace_id", "user_id", "alert_id"],
    )
    op.create_index(
        "ix_notification_reminder_slots_history",
        "notification_reminder_slots",
        ["workspace_id", "user_id", "sent_on"],
    )
    _migrate_legacy()
    op.drop_table("notification_log")
    op.drop_table("notification_channels")


def _migrate_legacy() -> None:
    # Channel IDs are used only as random row IDs; destination data never enters the new schema.
    dialect = op.get_bind().dialect.name
    default_time = "CAST('08:00:00' AS TIME)" if dialect == "postgresql" else "'08:00:00'"
    op.execute(f"""
        WITH ranked AS (
            SELECT c.*, COUNT(CASE WHEN c.enabled THEN 1 END) OVER (
                PARTITION BY c.workspace_id, c.user_id
            ) AS enabled_count,
            ROW_NUMBER() OVER (
                PARTITION BY c.workspace_id, c.user_id ORDER BY c.enabled DESC, c.id
            ) AS number
            FROM notification_channels c
            JOIN memberships m ON m.workspace_id = c.workspace_id AND m.user_id = c.user_id
        )
        INSERT INTO notification_preferences (
            id, workspace_id, user_id, created_at, updated_at, enabled, mode, digest_time,
            default_lead_days, notify_due_soon, notify_overdue, notify_work_logs, include_amounts,
            migration_notice
        )
        SELECT id, workspace_id, user_id, created_at, updated_at, FALSE,
            CASE WHEN enabled_count = 1 THEN mode ELSE 'digest' END,
            CASE WHEN enabled_count = 1 THEN digest_time ELSE {default_time} END,
            CASE WHEN enabled_count = 1 THEN default_lead_days ELSE 3 END,
            CASE WHEN enabled_count = 1 THEN notify_due_soon ELSE TRUE END,
            CASE WHEN enabled_count = 1 THEN notify_overdue ELSE TRUE END,
            CASE WHEN enabled_count = 1 THEN notify_work_logs ELSE TRUE END,
            CASE WHEN enabled_count = 1 THEN include_amounts ELSE FALSE END,
            CASE WHEN enabled_count = 1 THEN 'prefilled' ELSE 'defaults' END
        FROM ranked WHERE number = 1
    """)  # noqa: S608 - only a static dialect-specific literal is interpolated
    # A sending legacy slot may already have reached its destination. Keep it deduplicated.
    op.execute("""
        WITH ranked AS (
            SELECT l.*, c.user_id,
            ROW_NUMBER() OVER (
                PARTITION BY l.workspace_id, c.user_id, l.kind, l.subject_key, l.sent_on
                ORDER BY l.id
            ) AS number
            FROM notification_log l
            JOIN notification_channels c ON c.workspace_id = l.workspace_id AND c.id = l.channel_id
            JOIN memberships m ON m.workspace_id = c.workspace_id AND m.user_id = c.user_id
            WHERE l.status IN ('sending', 'sent')
        )
        INSERT INTO notification_reminder_slots (
            id, workspace_id, user_id, created_at, updated_at, kind, subject_key, sent_on
        )
        SELECT id, workspace_id, user_id, created_at, updated_at, kind, subject_key, sent_on
        FROM ranked WHERE number = 1
    """)


def downgrade() -> None:
    op.drop_table("notification_reminder_slots")
    op.drop_table("email_deliveries")
    op.drop_table("notification_preferences")
    for name in (
        "verified_id",
        "verified_address",
        "challenge_id",
        "challenge_address",
        "challenge_hash",
        "challenge_expires",
    ):
        op.drop_column("users", f"notification_{name}")
    op.drop_column("instance_settings", "notification_transport_available")
    op.drop_column("instance_settings", "email_notifications_enabled")
    _restore_empty_legacy_tables()


def _restore_empty_legacy_tables() -> None:
    """Recreate only the schema. Deleted destinations are recoverable from a pre-upgrade backup."""
    op.create_table(
        "notification_channels",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("url_encrypted", sa.Text(), nullable=False),
        sa.Column("scheme", sa.String(length=32), nullable=False),
        sa.Column("service_name", sa.String(length=100), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("mode", sa.String(length=16), nullable=False),
        sa.Column("digest_time", sa.Time(), nullable=False),
        sa.Column("default_lead_days", sa.Integer(), nullable=False),
        sa.Column("notify_due_soon", sa.Boolean(), nullable=False),
        sa.Column("notify_overdue", sa.Boolean(), nullable=False),
        sa.Column("notify_work_logs", sa.Boolean(), nullable=False),
        sa.Column("include_amounts", sa.Boolean(), nullable=False),
        sa.Column("last_run_on", sa.Date(), nullable=True),
        sa.Column("last_error", sa.String(length=32), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", UtcDateTime(), nullable=False),
        sa.Column("updated_at", UtcDateTime(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "mode IN ('digest', 'per_item')", name="ck_notification_channels_mode_valid"
        ),
        sa.CheckConstraint(
            f"default_lead_days BETWEEN 0 AND {MAX_LEAD_DAYS}",
            name="ck_notification_channels_default_lead_days_valid",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_notification_channels_user_id_users",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name="fk_notification_channels_workspace_id_workspaces",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_notification_channels"),
        sa.UniqueConstraint("workspace_id", "id", name="uq_notification_channels_workspace_id_id"),
    )
    op.create_index(
        "ix_notification_channels_workspace_id", "notification_channels", ["workspace_id"]
    )
    op.create_index(
        "ix_notification_channels_workspace_user",
        "notification_channels",
        ["workspace_id", "user_id"],
    )

    op.create_table(
        "notification_log",
        sa.Column("channel_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("subject_key", sa.String(length=80), nullable=False),
        sa.Column("occurrence_id", sa.Uuid(), nullable=True),
        sa.Column("sent_on", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("error", sa.String(length=32), nullable=True),
        sa.Column("attempted_at", UtcDateTime(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", UtcDateTime(), nullable=False),
        sa.Column("updated_at", UtcDateTime(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "kind IN ('due_soon', 'overdue', 'work_log')", name="ck_notification_log_kind_valid"
        ),
        sa.CheckConstraint(
            "status IN ('sending', 'sent', 'failed')", name="ck_notification_log_status_valid"
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "channel_id"],
            ["notification_channels.workspace_id", "notification_channels.id"],
            name="fk_notification_log_workspace_channel",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name="fk_notification_log_workspace_id_workspaces",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_notification_log"),
        sa.UniqueConstraint(
            "channel_id", "kind", "subject_key", "sent_on", name="uq_notification_log_slot"
        ),
    )
    op.create_index("ix_notification_log_workspace_id", "notification_log", ["workspace_id"])
    op.create_index(
        "ix_notification_log_workspace_channel",
        "notification_log",
        ["workspace_id", "channel_id", "sent_on"],
    )
