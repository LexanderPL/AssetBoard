"""Link recorded overpayments to the planned one-off they fulfil."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0074_loan_overpayment_link"
down_revision = "0073_income_click_units"
branch_labels = None
depends_on = None

LINK_COLUMNS = ["workspace_id", "loan_id", "planned_overpayment_id"]
PLAN_COLUMNS = ["workspace_id", "loan_id", "id"]
PLAN_UNIQUE = "uq_loan_overpayments_workspace_loan_id"
PAYMENT_FK = "fk_loan_payments_planned_overpayment"
PAYMENT_CHECK = "ck_loan_payments_planned_overpayment_kind"
PAYMENT_INDEX = "ix_loan_payments_planned_overpayment"


def upgrade() -> None:
    with op.batch_alter_table("loan_overpayments") as batch:
        batch.create_unique_constraint(PLAN_UNIQUE, PLAN_COLUMNS)
    with op.batch_alter_table("loan_payments") as batch:
        batch.add_column(sa.Column("planned_overpayment_id", sa.Uuid(), nullable=True))
        batch.create_foreign_key(PAYMENT_FK, "loan_overpayments", LINK_COLUMNS, PLAN_COLUMNS)
        batch.create_check_constraint(
            op.f(PAYMENT_CHECK), "planned_overpayment_id IS NULL OR kind = 'overpayment'"
        )
        batch.create_index(PAYMENT_INDEX, LINK_COLUMNS)


def downgrade() -> None:
    with op.batch_alter_table("loan_payments") as batch:
        batch.drop_index(PAYMENT_INDEX)
        batch.drop_constraint(PAYMENT_FK, type_="foreignkey")
        batch.drop_constraint(op.f(PAYMENT_CHECK), type_="check")
        batch.drop_column("planned_overpayment_id")
    with op.batch_alter_table("loan_overpayments") as batch:
        batch.drop_constraint(PLAN_UNIQUE, type_="unique")
