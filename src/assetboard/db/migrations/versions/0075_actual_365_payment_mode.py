"""Preserve existing schedules and store the Actual/365 annuity payment mode."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0075_actual_365_payment_mode"
down_revision = "0074_loan_overpayment_link"
branch_labels = None
depends_on = None

CHECK = "ck_loans_actual_365_payment_mode_valid"


def upgrade() -> None:
    with op.batch_alter_table("loans") as batch:
        batch.add_column(
            sa.Column(
                "actual_365_payment_mode", sa.String(16), nullable=False, server_default="fixed"
            )
        )
        batch.create_check_constraint(
            op.f(CHECK), "actual_365_payment_mode IN ('fixed', 'variable', 'legacy')"
        )
    loans = sa.table("loans", sa.column("actual_365_payment_mode", sa.String(16)))
    op.execute(loans.update().values(actual_365_payment_mode="legacy"))


def downgrade() -> None:
    with op.batch_alter_table("loans") as batch:
        batch.drop_constraint(op.f(CHECK), type_="check")
        batch.drop_column("actual_365_payment_mode")
