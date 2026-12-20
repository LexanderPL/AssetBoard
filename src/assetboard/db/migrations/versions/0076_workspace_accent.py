"""Store the built-in appearance accent for each workspace."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0076_workspace_accent"
down_revision = "0075_actual_365_payment_mode"
branch_labels = None
depends_on = None

CHECK = "ck_workspaces_accent_valid"


def upgrade() -> None:
    with op.batch_alter_table("workspaces") as batch:
        batch.add_column(
            sa.Column("accent", sa.String(8), nullable=False, server_default="default")
        )
        batch.create_check_constraint(
            op.f(CHECK),
            "accent IN ('default', 'blue', 'indigo', 'teal', 'berry', "
            "'coral', 'amber', 'leaf', 'sky', 'slate')",
        )


def downgrade() -> None:
    with op.batch_alter_table("workspaces") as batch:
        batch.drop_constraint(op.f(CHECK), type_="check")
        batch.drop_column("accent")
