"""drop the account owner

An account's owner decided whether a transfer *into* it was a disbursement, and it did
that by asking the user to classify each account in words that read backwards. The user
registers only the ward's accounts, so the registry *is* the estate and the question is
answered by nothing at all: a transfer to an account in the registry is internal, a
transfer anywhere else is money leaving.

Guarded like 0002, so adopting a file that already postdates this change works.

Revision ID: 0003_drop_account_owner
Revises: 0002_drop_account_adapter
Create Date: 2026-10-15

"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003_drop_account_owner"
down_revision = "0002_drop_account_adapter"
branch_labels = None
depends_on = None

_TABLE = "accounts"
_COLUMN = "owner"
_LENGTH = 32
# Every account is the ward's, so putting the column back has one honest value.
_OWNER = "self"


def upgrade() -> None:
    if _COLUMN in _columns():
        op.drop_column(_TABLE, _COLUMN)


def downgrade() -> None:
    if _COLUMN not in _columns():
        op.add_column(_TABLE,
                      sa.Column(_COLUMN, sa.String(length=_LENGTH), nullable=True))
        op.execute("UPDATE %s SET %s = '%s' WHERE %s IS NULL"
                   % (_TABLE, _COLUMN, _OWNER, _COLUMN))


def _columns() -> set[str]:
    return {column["name"]
            for column in sa.inspect(op.get_bind()).get_columns(_TABLE)}
