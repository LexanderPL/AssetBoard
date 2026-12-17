"""Income source default units per work-calendar click (F3.9)

Revision ID: 0073_income_click_units
Revises: 0072_f1111_session_prune
Create Date: 2026-12-06

A calendar click used to add one unit, which meant one hour for an hourly source. The new
optional value is the number of units a click adds. Existing rows stay NULL: that means the unit
default, eight for ``hour`` and one otherwise, so existing data keeps a sensible default without
a backfill.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from assetboard.db.types import DecimalType

revision = "0073_income_click_units"
down_revision = "0072_f1111_session_prune"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("income_sources", schema=None) as batch_op:
        batch_op.add_column(sa.Column("default_units_per_click", DecimalType(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("income_sources", schema=None) as batch_op:
        batch_op.drop_column("default_units_per_click")
