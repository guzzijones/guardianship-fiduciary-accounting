"""drop the account statement format

There is no statement format any more. ``ally_csv`` was a spec for one bank's export,
and a different bank needed a different one, so the file itself is read on its own
terms instead and the account no longer remembers anything about how it is parsed.

Guarded, so a file that was written after this change (and therefore never had the
column) can still be brought forward.

Revision ID: 0002_drop_account_adapter
Revises: 0001_initial_schema
Create Date: 2026-10-15

"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002_drop_account_adapter"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None

_TABLE = "accounts"
_COLUMN = "adapter"
_LENGTH = 64


def upgrade() -> None:
    if _COLUMN in _columns():
        op.drop_column(_TABLE, _COLUMN)


def downgrade() -> None:
    if _COLUMN not in _columns():
        op.add_column(_TABLE, sa.Column(_COLUMN, sa.String(length=_LENGTH)))


def _columns() -> set[str]:
    return {column["name"]
            for column in sa.inspect(op.get_bind()).get_columns(_TABLE)}
