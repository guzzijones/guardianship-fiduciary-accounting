"""SQLAlchemy mappings for the SQLite provider.

This provider belongs to the embedded/desktop target: no database server, a
single file. It uses dialect-portable types (``JSON`` rather than ``JSONB``,
``String`` ids rather than ``UUID``) and stores money as exact text, because
SQLite has no native decimal and its ``Numeric`` round-trips through a float.

The schema is created with ``Base.metadata.create_all`` by the provider (SQLite
is file-local, so an Alembic history buys little); the Postgres provider keeps
Alembic. Portability is guaranteed by the conformance suite, not a shared schema.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (BigInteger, Boolean, Date, DateTime, Float, ForeignKey,
                        Index, Integer, JSON, String, Text, UniqueConstraint, func)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeDecorator


class Base(DeclarativeBase):
    pass


class Money(TypeDecorator):
    """Exact money: a ``Decimal`` stored as a fixed string and parsed back."""

    impl = String(32)
    cache_ok = True

    def process_bind_param(self, value: Decimal | None,
                           dialect: Any) -> str | None:
        return None if value is None else str(value)

    def process_result_value(self, value: str | None,
                             dialect: Any) -> Decimal | None:
        return None if value is None else Decimal(value)


class AccountRow(Base):
    __tablename__ = "accounts"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    # The case this account belongs to: the registry is the case's estate (D30).
    period_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("periods.id", ondelete="CASCADE"), nullable=False)
    # The user's name for the account — the identity, unique **within its case**.
    label: Mapped[str] = mapped_column(String(256), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    institution: Mapped[str | None] = mapped_column(String(128))
    number_last4: Mapped[str | None] = mapped_column(String(8))
    name: Mapped[str | None] = mapped_column(String(256))

    __table_args__ = (UniqueConstraint("period_id", "label",
                                       name="uq_accounts_period_label"),
                      Index("ix_accounts_period", "period_id"),
                      Index("ix_accounts_last4", "number_last4"))


class TransactionRow(Base):
    __tablename__ = "transactions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False)
    date: Mapped[date] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    raw: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    external_id: Mapped[str | None] = mapped_column(String(128))
    # Which statement read produced this row; `None` for a row entered by hand.
    import_id: Mapped[str | None] = mapped_column(String(64))

    __table_args__ = (Index("ix_transactions_account", "account_id"),
                      Index("ix_transactions_date", "date"),
                      Index("ix_transactions_import", "import_id"))


class DecisionRow(Base):
    __tablename__ = "decisions"

    # A decision is keyed by the case and the shape: two cases never share a label.
    period_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("periods.id", ondelete="CASCADE"),
        primary_key=True, autoincrement=False)
    fingerprint: Mapped[str] = mapped_column(String(64), primary_key=True,
                                             autoincrement=False)
    tx_type: Mapped[str] = mapped_column(String(16), nullable=False)
    income_class: Mapped[str | None] = mapped_column(String(32))
    transfer_expense: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False)
    payee: Mapped[str | None] = mapped_column(String(256))
    purpose: Mapped[str | None] = mapped_column(Text)
    provenance: Mapped[str] = mapped_column(String(16), nullable=False)
    confidence: Mapped[float | None] = mapped_column(Float)
    rationale: Mapped[str | None] = mapped_column(Text)
    edited_by: Mapped[str | None] = mapped_column(String(128))
    edited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (Index("ix_decisions_provenance", "provenance"),)


class ProviderRunRow(Base):
    __tablename__ = "provider_runs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),
                                                 nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    proposed: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    accepted: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    notes: Mapped[str | None] = mapped_column(Text)


class PeriodRow(Base):
    __tablename__ = "periods"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    case_number: Mapped[str] = mapped_column(String(64), nullable=False)
    court: Mapped[str] = mapped_column(String(256), nullable=False)
    subject_name: Mapped[str] = mapped_column(String(256), nullable=False)
    filer_name: Mapped[str] = mapped_column(String(256), nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    label: Mapped[str | None] = mapped_column(String(128))
    # Where this case's artifacts are written; machine-local, so nullable.
    out_dir: Mapped[str | None] = mapped_column(Text)
    # What those artifacts are named (a base name, no extension); nullable likewise.
    out_name: Mapped[str | None] = mapped_column(String(128))
    # When the filer confirmed Part II holds no liabilities; ``None`` while open.
    liabilities_reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True))


class ChangeRow(Base):
    """A Part IV change in assets — the inputs a ledger cannot show (D29)."""

    __tablename__ = "changes"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    period_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("periods.id", ondelete="CASCADE"), nullable=False)
    label: Mapped[str] = mapped_column(String(256), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False)
    provenance: Mapped[str] = mapped_column(String(16), nullable=False)
    source: Mapped[str | None] = mapped_column(String(256))
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The account this line explains in place of its calculated change; ``None``
    # for a free amount (the account may go, so the link goes with it).
    account_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("accounts.id", ondelete="SET NULL"))
    # A disposal's net proceeds (sale price less selling costs); ``None`` otherwise.
    sale_price: Mapped[Decimal | None] = mapped_column(Money)

    __table_args__ = (Index("ix_changes_period", "period_id"),)


class ValuationRow(Base):
    __tablename__ = "valuations"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    period_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("periods.id", ondelete="CASCADE"), nullable=False)
    category: Mapped[str] = mapped_column(String(256), nullable=False)
    beginning: Mapped[Decimal] = mapped_column(Money, nullable=False)
    ending: Mapped[Decimal] = mapped_column(Money, nullable=False)
    source: Mapped[str | None] = mapped_column(String(256))
    account_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("accounts.id", ondelete="SET NULL"))
    # Part I.A's mortgage columns: a real-estate row may state what it owes, and the
    # report prints it beside the fair market value without deducting it.
    lender: Mapped[str | None] = mapped_column(String(256))
    mortgage_beginning: Mapped[Decimal | None] = mapped_column(Money)
    mortgage_ending: Mapped[Decimal | None] = mapped_column(Money)

    __table_args__ = (Index("ix_valuations_period", "period_id"),)


class LiabilityRow(Base):
    """One Part II debt — an entered balance the ledger cannot sum."""

    __tablename__ = "liabilities"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    period_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("periods.id", ondelete="CASCADE"), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    description: Mapped[str] = mapped_column(String(256), nullable=False)
    balance: Mapped[Decimal] = mapped_column(Money, nullable=False)
    source: Mapped[str | None] = mapped_column(String(256))

    __table_args__ = (Index("ix_liabilities_period", "period_id"),)


class ReportSnapshotRow(Base):
    __tablename__ = "report_snapshots"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    period_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("periods.id", ondelete="CASCADE"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now())
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    digest: Mapped[str] = mapped_column(String(64), nullable=False)

    __table_args__ = (Index("ix_snapshots_period", "period_id"),)


class AuditRow(Base):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False,
                                         server_default=func.now())
    actor: Mapped[str | None] = mapped_column(String(128))
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    entity: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[str | None] = mapped_column(String(64))
    detail: Mapped[dict[str, Any] | None] = mapped_column(JSON)
