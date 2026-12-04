"""Part II is a section a filer **answers**, not one the engine assumes

Part II of the Annual Fiduciary Report lists the estate's debts. It is not a sum of
the ledger — a credit-card balance is not the net of the rows this engine imported —
so it is entered, like a Part I valuation, and printed as stated.

Until now the product carried it as a hard-coded ``Decimal("0")`` in
``compute/report.py``: a total that was asserted, not derived, with nowhere to put a
case that actually owed something. This revision gives it a home: ``liabilities``
rows (kind / description / balance, per period) and a per-period stamp saying the
filer **answered** the section.

The stamp is the point. "None owed" confirmed on a date is a different filing from a
zero nobody was ever asked about, and only the stamp can tell them apart. Adding a
liability clears it again — the answer is now "some", not "none".

Revision ID: 0010_liabilities
Revises: 0009_period_out_name
Create Date: 2026-10-20

"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0010_liabilities"
down_revision = "0009_period_out_name"
branch_labels = None
depends_on = None

_TABLE = "liabilities"
_PERIOD_TABLE = "periods"
_COLUMN = "liabilities_reviewed_at"


def upgrade() -> None:
    if _TABLE not in _tables():
        op.create_table(
            _TABLE,
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("period_id", sa.String(64),
                      sa.ForeignKey("periods.id", ondelete="CASCADE"),
                      nullable=False),
            sa.Column("kind", sa.String(32), nullable=False),
            sa.Column("description", sa.String(256), nullable=False),
            # Money is stored as exact text: SQLite has no native decimal.
            sa.Column("balance", sa.String(32), nullable=False),
            sa.Column("source", sa.String(256)),
        )
        op.create_index("ix_liabilities_period", _TABLE, ["period_id"])
    if (_PERIOD_TABLE in _tables()
            and _COLUMN not in _columns(_PERIOD_TABLE)):
        op.add_column(_PERIOD_TABLE,
                      sa.Column(_COLUMN, sa.DateTime(timezone=True)))


def downgrade() -> None:
    if _TABLE in _tables():
        op.drop_index("ix_liabilities_period", table_name=_TABLE)
        op.drop_table(_TABLE)
    if (_PERIOD_TABLE in _tables()
            and _COLUMN in _columns(_PERIOD_TABLE)):
        op.drop_column(_PERIOD_TABLE, _COLUMN)


def _inspect():
    return sa.inspect(op.get_bind())


def _tables() -> set[str]:
    return set(_inspect().get_table_names())


def _columns(table: str) -> set[str]:
    return {column["name"] for column in _inspect().get_columns(table)}
