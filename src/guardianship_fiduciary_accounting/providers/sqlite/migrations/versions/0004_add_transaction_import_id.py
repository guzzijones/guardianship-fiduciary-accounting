"""which import a transaction row came from

Reading a statement into the wrong account is one button away, and until now there
was no way back: nothing in the application removes rows. Stamping every imported row
with the id of the run that produced it makes the run undoable — and answers "show me
everything that came from this file", which is worth being able to ask.

Nullable, because a row entered by hand has no import behind it.

Revision ID: 0004_add_transaction_import_id
Revises: 0003_drop_account_owner
Create Date: 2026-10-15

"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0004_add_transaction_import_id"
down_revision = "0003_drop_account_owner"
branch_labels = None
depends_on = None

_TABLE = "transactions"
_COLUMN = "import_id"
_INDEX = "ix_transactions_import"


def upgrade() -> None:
    # Guarded, like 0002 and 0003: a file that already has the shape — one written
    # after this change, or adopted from a schema built by hand — must be a no-op, or
    # bringing it forward would fail on what it already has.
    if _COLUMN not in _columns():
        op.add_column(_TABLE, sa.Column(_COLUMN, sa.String(length=64)))
    if _INDEX not in _indexes():
        op.create_index(_INDEX, _TABLE, [_COLUMN])


def downgrade() -> None:
    if _INDEX in _indexes():
        op.drop_index(_INDEX, table_name=_TABLE)
    if _COLUMN in _columns():
        op.drop_column(_TABLE, _COLUMN)


def _inspect():
    return sa.inspect(op.get_bind())


def _columns() -> set[str]:
    return {column["name"] for column in _inspect().get_columns(_TABLE)}


def _indexes() -> set[str]:
    return {index["name"] for index in _inspect().get_indexes(_TABLE)}
