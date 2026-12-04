"""per-case isolation: accounts and labels belong to a case

Two cases must share nothing (D30). So ``accounts`` gains ``period_id`` (its label
unique **within the case**, so "Ally Checking" may be reused next year) and
``decisions`` is keyed by ``(period_id, fingerprint)`` rather than by the shape
alone.

Both changes need a table **rebuilt**, because SQLite cannot alter a ``UNIQUE``
constraint or a primary key in place. This revision therefore **empties the store**
first: the rows on hand predate the notion of a case — two periods shared one date
range, so there was no honest way to say which case an account or a label belonged
to — and the engine is single-user and local, so a clean slate is cheaper and safer
than a wrong guess. Emptying before rebuilding also makes the rebuild safe with
foreign keys on (an empty parent cascades nothing). The case comes back by
re-importing the statements; the 2026 golden regression proves a re-import
reproduces the reference figures to the cent.

Revision ID: 0006_case_isolation
Revises: 0005_part_iv_changes
Create Date: 2026-10-16

"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0006_case_isolation"
down_revision = "0005_part_iv_changes"
branch_labels = None
depends_on = None

# Children before parents, so clearing never trips a foreign key.
_CLEARED = ("changes", "report_snapshots", "valuations", "transactions",
            "decisions", "accounts", "provider_runs", "audit_log", "periods")


def upgrade() -> None:
    # Guarded, in case a file is damaged (a table dropped behind the store's back):
    # the shape check that runs after the migrations is what names that, so this must
    # not fail first on a table it cannot see.
    present = set(sa.inspect(op.get_bind()).get_table_names())
    for table in _CLEARED:
        if table in present:
            op.execute("DELETE FROM %s" % table)

    op.drop_table("accounts")
    op.create_table(
        "accounts",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("period_id", sa.String(64),
                  sa.ForeignKey("periods.id", ondelete="CASCADE"), nullable=False),
        sa.Column("label", sa.String(256), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("institution", sa.String(128)),
        sa.Column("number_last4", sa.String(8)),
        sa.Column("name", sa.String(256)),
        sa.UniqueConstraint("period_id", "label", name="uq_accounts_period_label"),
    )
    op.create_index("ix_accounts_period", "accounts", ["period_id"])
    op.create_index("ix_accounts_last4", "accounts", ["number_last4"])

    op.drop_table("decisions")
    op.create_table(
        "decisions",
        sa.Column("period_id", sa.String(64),
                  sa.ForeignKey("periods.id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("fingerprint", sa.String(64), primary_key=True),
        sa.Column("tx_type", sa.String(16), nullable=False),
        sa.Column("income_class", sa.String(32)),
        sa.Column("transfer_expense", sa.Boolean(), nullable=False),
        sa.Column("payee", sa.String(256)),
        sa.Column("purpose", sa.Text()),
        sa.Column("provenance", sa.String(16), nullable=False),
        sa.Column("confidence", sa.Float()),
        sa.Column("rationale", sa.Text()),
        sa.Column("edited_by", sa.String(128)),
        sa.Column("edited_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_decisions_provenance", "decisions", ["provenance"])


def downgrade() -> None:
    # The rows are gone, so going back is the old shape, empty.
    op.drop_table("decisions")
    op.create_table(
        "decisions",
        sa.Column("fingerprint", sa.String(64), primary_key=True),
        sa.Column("tx_type", sa.String(16), nullable=False),
        sa.Column("income_class", sa.String(32)),
        sa.Column("transfer_expense", sa.Boolean(), nullable=False),
        sa.Column("payee", sa.String(256)),
        sa.Column("purpose", sa.Text()),
        sa.Column("provenance", sa.String(16), nullable=False),
        sa.Column("confidence", sa.Float()),
        sa.Column("rationale", sa.Text()),
        sa.Column("edited_by", sa.String(128)),
        sa.Column("edited_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_decisions_provenance", "decisions", ["provenance"])

    op.drop_table("accounts")
    op.create_table(
        "accounts",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("label", sa.String(256), nullable=False, unique=True),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("institution", sa.String(128)),
        sa.Column("number_last4", sa.String(8)),
        sa.Column("name", sa.String(256)),
    )
    op.create_index("ix_accounts_last4", "accounts", ["number_last4"])
