"""a Part IV change may record a disposal's net sale price

The annual report's Part IV table has a *"SALES PRICE LESS SELLING COSTS"* column
beside each disposal, distinct from the line's increase/(decrease) (for the 2026
estate, the house sold for 15,000 and the line is ``(15,000.00)``). The store kept
only the increase/(decrease), so the net proceeds — a figure the court reads — had
nowhere to live. This adds it.

Nullable: most changes (funds arriving from outside, a market move) are not sales.

Guardable like the earlier revisions: adding the column a second time must be a
no-op, so a file adopted from a shape that already has it is brought forward
without failing.

Revision ID: 0008_change_sale_price
Revises: 0007_change_account
Create Date: 2026-10-16

"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0008_change_sale_price"
down_revision = "0007_change_account"
branch_labels = None
depends_on = None

_TABLE = "changes"
_COLUMN = "sale_price"
# The ORM's ``Money`` type: a Decimal as exact text.
_MONEY = sa.String(32)


def upgrade() -> None:
    if _TABLE in _tables() and _COLUMN not in _columns(_TABLE):
        op.add_column(_TABLE, sa.Column(_COLUMN, _MONEY))


def downgrade() -> None:
    if _TABLE in _tables() and _COLUMN in _columns(_TABLE):
        op.drop_column(_TABLE, _COLUMN)


def _inspect():
    return sa.inspect(op.get_bind())


def _tables() -> set[str]:
    return set(_inspect().get_table_names())


def _columns(table: str) -> set[str]:
    return {column["name"] for column in _inspect().get_columns(table)}
