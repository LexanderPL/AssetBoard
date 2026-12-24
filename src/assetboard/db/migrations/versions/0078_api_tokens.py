"""Add workspace API credentials and transaction idempotency records."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0078_api_tokens"
down_revision = "0077_accent_reference_palette"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "uq_memberships_workspace_id_id", "memberships", ["workspace_id", "id"], unique=True
    )
    op.create_table(
        "api_tokens",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("membership_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["workspace_id", "membership_id"],
            ["memberships.workspace_id", "memberships.id"],
            name="fk_api_tokens_workspace_membership",
            ondelete="CASCADE",
        ),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("scope", sa.String(5), nullable=False),
        sa.Column("mfa_verified", sa.Boolean(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("last_used_at", sa.DateTime(timezone=True)),
        sa.Column("window_started_at", sa.DateTime(timezone=True)),
        sa.Column("window_requests", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("scope IN ('read', 'write')", name=op.f("ck_api_tokens_scope_valid")),
        sa.UniqueConstraint("workspace_id", "token_hash", name="uq_api_tokens_workspace_hash"),
        sa.UniqueConstraint("workspace_id", "id", name="uq_api_tokens_workspace_id_id"),
    )
    op.create_index("ix_api_tokens_membership_id", "api_tokens", ["membership_id"])
    op.create_index("ix_api_tokens_workspace_id", "api_tokens", ["workspace_id"])
    op.create_table(
        "api_transaction_keys",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("token_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["workspace_id", "token_id"],
            ["api_tokens.workspace_id", "api_tokens.id"],
            name="fk_api_transaction_keys_workspace_token",
            ondelete="CASCADE",
        ),
        sa.Column("key", sa.String(128), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("transaction_id", sa.Uuid(), nullable=False),
        sa.UniqueConstraint("token_id", "key", name="uq_api_transaction_keys_token_key"),
    )
    op.create_index(
        "ix_api_transaction_keys_workspace_id", "api_transaction_keys", ["workspace_id"]
    )


def downgrade() -> None:
    op.drop_table("api_transaction_keys")
    op.drop_table("api_tokens")
    op.drop_index("uq_memberships_workspace_id_id", table_name="memberships")
