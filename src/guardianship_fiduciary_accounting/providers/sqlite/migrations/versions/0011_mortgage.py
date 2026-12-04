"""Part I.A can state a **mortgage**, without deducting it from the estate

The court's form has, for every real-estate row, ``NAME OF LENDER`` and a
``BEGINNING BALANCE OF MORTGAGE`` / ``ENDING BALANCE OF MORTGAGE`` beside the fair
market values. Its instruction is explicit: state the indebtedness, "but do not
deduct when determining estimated fair market value".

Nothing in the product modelled it: a `Valuation` was a category and two fair market
values, so an encumbered house could only be reported as if it were owned outright.
This revision adds the three columns to ``valuations`` (nullable — a cash account has
no lender), and nothing else: no total moves, because the mortgage is *stated*, not
subtracted.

A mortgage is not a Part II liability. Part II lists "debts owed, other than mortgage
or liens"; the mortgage belongs beside the property it is secured on (D38).

Revision ID: 0011_mortgage
Revises: 0010_liabilities
Create Date: 2026-10-20

"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0011_mortgage"
down_revision = "0010_liabilities"
branch_labels = None
depends_on = None

_TABLE = "valuations"
# Column name -> the type it is added with. Money is exact text (SQLite has no
# native decimal), matching the Money type in the SQLAlchemy mapping.
_COLUMNS = {
    "lender": sa.String(256),
    "mortgage_beginning": sa.String(32),
    "mortgage_ending": sa.String(32),
}


def upgrade() -> None:
    if _TABLE not in _tables():
        return
    present = _columns(_TABLE)
    for name, column_type in _COLUMNS.items():
        if name not in present:
            op.add_column(_TABLE, sa.Column(name, column_type))


def downgrade() -> None:
    if _TABLE not in _tables():
        return
    present = _columns(_TABLE)
    for name in _COLUMNS:
        if name in present:
            op.drop_column(_TABLE, name)


def _inspect():
    return sa.inspect(op.get_bind())


def _tables() -> set[str]:
    return set(_inspect().get_table_names())


def _columns(table: str) -> set[str]:
    return {column["name"] for column in _inspect().get_columns(table)}
