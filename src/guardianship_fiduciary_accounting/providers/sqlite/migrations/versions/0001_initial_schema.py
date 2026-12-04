"""the schema as it first shipped

This is the shape a file had before the store had a migration history: every table
the application uses, **and** the two account columns that later revisions remove —
``owner`` (0003) and ``adapter`` (0002). A fresh file creates them and then drops
them, which is what a history written after the fact looks like; a file that predates
the history is stamped here and runs only the revisions after it.

Money is ``VARCHAR(32)`` because the ORM stores a ``Decimal`` as exact text: SQLite
has no native decimal and its ``Numeric`` round-trips through a float, and a cent lost
in a court filing is a cent lost.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-10-15

"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None

# The ORM's ``Money`` type: a Decimal as exact text.
_MONEY = sa.String(32)


def upgrade() -> None:
    op.create_table(
        "accounts",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("label", sa.String(256), nullable=False, unique=True),
        # dropped again by 0003
        sa.Column("owner", sa.String(32), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("institution", sa.String(128)),
        sa.Column("number_last4", sa.String(8)),
        sa.Column("name", sa.String(256)),
        # dropped again by 0002
        sa.Column("adapter", sa.String(64)),
    )
    op.create_index("ix_accounts_last4", "accounts", ["number_last4"])

    op.create_table(
        "periods",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("case_number", sa.String(64), nullable=False),
        sa.Column("court", sa.String(256), nullable=False),
        sa.Column("subject_name", sa.String(256), nullable=False),
        sa.Column("filer_name", sa.String(256), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("label", sa.String(128)),
    )

    op.create_table(
        "transactions",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("account_id", sa.String(64),
                  sa.ForeignKey("accounts.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("amount", _MONEY, nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("source", sa.String(64), nullable=False),
        sa.Column("raw", sa.JSON()),
        sa.Column("external_id", sa.String(128)),
    )
    op.create_index("ix_transactions_account", "transactions", ["account_id"])
    op.create_index("ix_transactions_date", "transactions", ["date"])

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

    op.create_table(
        "provider_runs",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("provider", sa.String(64), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("proposed", sa.BigInteger(), nullable=False),
        sa.Column("accepted", sa.BigInteger(), nullable=False),
        sa.Column("notes", sa.Text()),
    )

    op.create_table(
        "valuations",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("period_id", sa.String(64),
                  sa.ForeignKey("periods.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("category", sa.String(256), nullable=False),
        sa.Column("beginning", _MONEY, nullable=False),
        sa.Column("ending", _MONEY, nullable=False),
        sa.Column("source", sa.String(256)),
        sa.Column("account_id", sa.String(64),
                  sa.ForeignKey("accounts.id", ondelete="SET NULL")),
    )
    op.create_index("ix_valuations_period", "valuations", ["period_id"])

    op.create_table(
        "report_snapshots",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("period_id", sa.String(64),
                  sa.ForeignKey("periods.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("digest", sa.String(64), nullable=False),
    )
    op.create_index("ix_snapshots_period", "report_snapshots", ["period_id"])

    op.create_table(
        "audit_log",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("actor", sa.String(128)),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("entity", sa.String(64), nullable=False),
        sa.Column("entity_id", sa.String(64)),
        sa.Column("detail", sa.JSON()),
    )


def downgrade() -> None:
    # Reverse dependency order: the tables that point at others go first.
    op.drop_table("audit_log")
    op.drop_table("report_snapshots")
    op.drop_table("valuations")
    op.drop_table("provider_runs")
    op.drop_table("decisions")
    op.drop_table("transactions")
    op.drop_table("periods")
    op.drop_table("accounts")
