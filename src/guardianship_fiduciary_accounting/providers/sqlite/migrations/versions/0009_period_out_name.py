"""a case may **name** the files its render writes, not only their folder

0005 stored the folder (``periods.out_dir``); the *names* stayed fixed by the backend
(``all_data.ods`` / ``report.docx``). That is a foot-gun: pointing a case's output
folder at the legacy ``guardianship2026/`` — which holds the reference ``all_data.ods``
— overwrote the reference with this app's workbook of the same name (2026-10-17).

So a case may name its report: ``periods.out_name`` is a base name (no extension), and
the render writes ``<name>.ods`` and ``<name>.docx``. Combined with the render's
existence check (:class:`..render.backend.OutputExistsError`), a name that would land
on an existing file is refused rather than silently replacing it.

Nullable: an unnamed case keeps the backend's own names.

Revision ID: 0009_period_out_name
Revises: 0008_change_sale_price
Create Date: 2026-10-17

"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0009_period_out_name"
down_revision = "0008_change_sale_price"
branch_labels = None
depends_on = None

_TABLE = "periods"
_COLUMN = "out_name"


def upgrade() -> None:
    if _TABLE in _tables() and _COLUMN not in _columns(_TABLE):
        op.add_column(_TABLE, sa.Column(_COLUMN, sa.String(128)))


def downgrade() -> None:
    if _TABLE in _tables() and _COLUMN in _columns(_TABLE):
        op.drop_column(_TABLE, _COLUMN)


def _inspect():
    return sa.inspect(op.get_bind())


def _tables() -> set[str]:
    return set(_inspect().get_table_names())


def _columns(table: str) -> set[str]:
    return {column["name"] for column in _inspect().get_columns(table)}
