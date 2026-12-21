"""Add orange and combine the two blue workspace accent choices."""

from __future__ import annotations

from alembic import op

revision = "0077_accent_reference_palette"
down_revision = "0076_workspace_accent"
branch_labels = None
depends_on = None

CHECK = "ck_workspaces_accent_valid"
OTHER_PRESETS = "'indigo', 'teal', 'berry', 'coral', 'amber', 'leaf', 'sky', 'slate'"


def _replace_constraint(options: str) -> None:
    with op.batch_alter_table("workspaces") as batch:
        batch.drop_constraint(op.f(CHECK), type_="check")
        batch.create_check_constraint(op.f(CHECK), f"accent IN ({options})")


def upgrade() -> None:
    op.execute("UPDATE workspaces SET accent = 'default' WHERE accent = 'blue'")
    _replace_constraint(f"'default', {OTHER_PRESETS}, 'orange'")


def downgrade() -> None:
    op.execute("UPDATE workspaces SET accent = 'amber' WHERE accent = 'orange'")
    _replace_constraint(f"'default', 'blue', {OTHER_PRESETS}")
