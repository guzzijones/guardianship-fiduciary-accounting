"""a Part IV change may name the account it explains

An **investment** account's Part I movement (``ending - beginning``) is a Part IV
line the engine calculates — nobody types it. But the filer may want to explain
that account's movement their own way instead (the 2026 Vanguard row is "funds
transferred in", not its net market change). Such a line therefore carries the
``account_id`` it replaces, so the calculated line can step aside rather than the
same movement being listed — and counted — twice.

Nullable, and ``ON DELETE SET NULL``: the link is an explanation, so losing the
account should lose the link, never the line.

Guardable like the earlier revisions: adding the column a second time must be a
no-op, so a file adopted from a shape that already has it is brought forward
without failing.

Revision ID: 0007_change_account
Revises: 0006_case_isolation
Create Date: 2026-10-16

"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0007_change_account"
down_revision = "0006_case_isolation"
branch_labels = None
depends_on = None

_TABLE = "changes"
_COLUMN = "account_id"


def upgrade() -> None:
    if _TABLE not in _tables() or _COLUMN in _columns(_TABLE):
        return
    # Raw SQL, not ``op.add_column``: SQLite cannot ALTER a *constraint* onto an
    # existing table, and Alembic refuses the attempt — but it can append a nullable
    # column that references one, which is exactly what this is.
    op.execute("ALTER TABLE %s ADD COLUMN %s VARCHAR(64) "
               "REFERENCES accounts(id) ON DELETE SET NULL" % (_TABLE, _COLUMN))


def downgrade() -> None:
    if _TABLE not in _tables() or _COLUMN not in _columns(_TABLE):
        return
    op.execute("ALTER TABLE %s DROP COLUMN %s" % (_TABLE, _COLUMN))


def _inspect():
    return sa.inspect(op.get_bind())


def _tables() -> set[str]:
    return set(_inspect().get_table_names())


def _columns(table: str) -> set[str]:
    return {column["name"] for column in _inspect().get_columns(table)}
