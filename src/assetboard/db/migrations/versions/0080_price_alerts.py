"""Add personal price alerts and latest-quote snapshots."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from assetboard.db.types import DecimalType

revision = "0080_price_alerts"
down_revision = "0079_email_notifications"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "latest_alert_quotes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("price", DecimalType(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["workspace_id", "id"],
            ["instruments.workspace_id", "instruments.id"],
            name="fk_latest_alert_quotes_workspace_instrument",
            ondelete="CASCADE",
        ),
    )
    op.create_index("ix_latest_alert_quotes_workspace_id", "latest_alert_quotes", ["workspace_id"])
    op.create_table(
        "price_alerts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("instrument_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("direction", sa.String(5), nullable=False),
        sa.Column("mode", sa.String(6), nullable=False),
        sa.Column("status", sa.String(9), nullable=False),
        sa.Column("threshold", DecimalType(), nullable=False),
        sa.Column("last_quote_date", sa.Date()),
        sa.Column("last_price", DecimalType()),
        sa.Column("pending_delivery_id", sa.Uuid()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["workspace_id", "user_id"],
            ["memberships.workspace_id", "memberships.user_id"],
            name="fk_price_alerts_workspace_member",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "instrument_id"],
            ["instruments.workspace_id", "instruments.id"],
            name="fk_price_alerts_workspace_instrument",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "direction IN ('above', 'below')", name=op.f("ck_price_alerts_direction_valid")
        ),
        sa.CheckConstraint("mode IN ('once', 'repeat')", name=op.f("ck_price_alerts_mode_valid")),
        sa.CheckConstraint(
            "status IN ('enabled', 'paused', 'review', 'completed')",
            name=op.f("ck_price_alerts_status_valid"),
        ),
        sa.CheckConstraint(
            "(last_quote_date IS NULL AND last_price IS NULL) OR "
            "(last_quote_date IS NOT NULL AND last_price IS NOT NULL)",
            name=op.f("ck_price_alerts_baseline_complete"),
        ),
    )
    op.create_index("ix_price_alerts_workspace_id", "price_alerts", ["workspace_id"])
    op.create_index(
        "ix_price_alerts_workspace_instrument", "price_alerts", ["workspace_id", "instrument_id"]
    )
    op.create_index("ix_price_alerts_workspace_user", "price_alerts", ["workspace_id", "user_id"])


def downgrade() -> None:
    op.drop_table("price_alerts")
    op.drop_table("latest_alert_quotes")
