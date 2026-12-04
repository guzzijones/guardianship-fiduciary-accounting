"""Part IV changes as rows, and the case's output folder

D16 kept the Part IV *changes* in a YAML file beside the case. They are rows now
(D29): the case's store is the database, and the lines are captured in the filed
snapshot anyway, so a sidecar file with a path to manage bought nothing. The same
revision adds ``periods.out_dir`` — the folder this case's artifacts (the workbook
and document) are written to — stored per case; it is machine-local, hence nullable.

Guardable like the earlier revisions: creating the table or adding the column a
second time must be a no-op, so a file adopted from a shape that already has it is
brought forward without failing.

Revision ID: 0005_part_iv_changes
Revises: 0004_add_transaction_import_id
Create Date: 2026-10-16

"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0005_part_iv_changes"
down_revision = "0004_add_transaction_import_id"
branch_labels = None
depends_on = None

# The ORM's ``Money`` type: a Decimal as exact text.
_MONEY = sa.String(32)
_TABLE = "changes"
_INDEX = "ix_changes_period"
_PERIODS = "periods"
_OUT_DIR = "out_dir"


def upgrade() -> None:
    if _TABLE not in _tables():
        op.create_table(
            _TABLE,
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("period_id", sa.String(64),
                      sa.ForeignKey("periods.id", ondelete="CASCADE"),
                      nullable=False),
            sa.Column("label", sa.String(256), nullable=False),
            sa.Column("amount", _MONEY, nullable=False),
            sa.Column("provenance", sa.String(16), nullable=False),
            sa.Column("source", sa.String(256)),
            sa.Column("created_at", sa.DateTime(timezone=True)),
        )
        op.create_index(_INDEX, _TABLE, ["period_id"])
    if _OUT_DIR not in _columns(_PERIODS):
        op.add_column(_PERIODS, sa.Column(_OUT_DIR, sa.Text()))


def downgrade() -> None:
    if _OUT_DIR in _columns(_PERIODS):
        op.drop_column(_PERIODS, _OUT_DIR)
    if _TABLE in _tables():
        op.drop_index(_INDEX, table_name=_TABLE)
        op.drop_table(_TABLE)


def _inspect():
    return sa.inspect(op.get_bind())


def _tables() -> set[str]:
    return set(_inspect().get_table_names())


def _columns(table: str) -> set[str]:
    return {column["name"] for column in _inspect().get_columns(table)}
