"""A dialect-agnostic SQLAlchemy implementation of the repository Protocols.

Both SQLAlchemy providers build their repositories from :func:`build`, passing
their own ``orm`` module — the table mappings differ per dialect (Postgres uses
``JSONB``/``UUID``, SQLite uses ``JSON``/``String``), but the storage semantics
are identical and live here once. A provider that is not SQLAlchemy-backed simply
implements the Protocols directly.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import date
from types import SimpleNamespace
from typing import Any, Callable, Sequence

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from ..domain import (Account, AccountKind, AuditEntry, Categorization, Change,
                      Decision, IncomeClass, Liability, LiabilityKind, Period,
                      ProviderRun, Provenance, ReportSnapshot, Transaction, TxType,
                      Valuation)


def build(orm: Any, *, name: str,
          engine_kwargs: dict[str, Any] | None = None,
          configure: Callable[[Any], None] | None = None,
          initialize: Callable[[Any], None] | None = None) -> SimpleNamespace:
    """Return the repository classes and provider for one ``orm`` module.

    ``configure`` runs against the engine on creation (e.g. a SQLite PRAGMA);
    ``initialize`` prepares the schema (SQLite uses ``create_all``; Postgres is
    migrated by Alembic, out of band).
    """

    # -- row <-> domain mapping -------------------------------------------------
    def _account(row: orm.AccountRow) -> Account:
        return Account(
            id=row.id, label=row.label,
            kind=AccountKind(row.kind), institution=row.institution,
            number_last4=row.number_last4, name=row.name,
            period_id=row.period_id)

    def _transaction(row: orm.TransactionRow) -> Transaction:
        return Transaction(
            id=row.id, account_id=row.account_id, date=row.date, amount=row.amount,
            description=row.description, source=row.source, raw=row.raw,
            external_id=row.external_id, import_id=row.import_id)

    def _decision(row: orm.DecisionRow) -> Decision:
        categorization = Categorization(
            tx_type=TxType(row.tx_type),
            income_class=IncomeClass(row.income_class) if row.income_class else None,
            transfer_expense=row.transfer_expense, payee=row.payee,
            purpose=row.purpose, provenance=Provenance(row.provenance),
            confidence=row.confidence, rationale=row.rationale)
        return Decision(fingerprint=row.fingerprint, categorization=categorization,
                        edited_by=row.edited_by, edited_at=row.edited_at,
                        period_id=row.period_id)

    def _period(row: orm.PeriodRow) -> Period:
        return Period(
            id=row.id, case_number=row.case_number, court=row.court,
            subject_name=row.subject_name, filer_name=row.filer_name,
            start_date=row.start_date, end_date=row.end_date, label=row.label,
            out_dir=row.out_dir, out_name=row.out_name,
            liabilities_reviewed_at=row.liabilities_reviewed_at)

    def _valuation(row: orm.ValuationRow) -> Valuation:
        return Valuation(
            id=row.id, period_id=row.period_id, category=row.category,
            beginning=row.beginning, ending=row.ending, source=row.source,
            account_id=row.account_id, lender=row.lender,
            mortgage_beginning=row.mortgage_beginning,
            mortgage_ending=row.mortgage_ending)

    def _liability(row: orm.LiabilityRow) -> Liability:
        return Liability(
            id=row.id, period_id=row.period_id, kind=LiabilityKind(row.kind),
            description=row.description, balance=row.balance, source=row.source)

    def _change(row: orm.ChangeRow) -> Change:
        return Change(
            id=row.id, period_id=row.period_id, label=row.label, amount=row.amount,
            provenance=Provenance(row.provenance), source=row.source,
            created_at=row.created_at, account_id=row.account_id,
            sale_price=row.sale_price)

    def _snapshot(row: orm.ReportSnapshotRow) -> ReportSnapshot:
        return ReportSnapshot(id=row.id, period_id=row.period_id,
                              created_at=row.created_at, payload=row.payload,
                              digest=row.digest)

    def _audit(row: orm.AuditRow) -> AuditEntry:
        return AuditEntry(id=row.id, at=row.at, actor=row.actor, action=row.action,
                          entity=row.entity, entity_id=row.entity_id,
                          detail=row.detail)

    # -- repositories -----------------------------------------------------------
    class Accounts:
        def __init__(self, session: Session) -> None:
            self._s = session

        def add(self, account: Account) -> None:
            # An account points at its case; flush anything pending (a period added in
            # the same transaction) first — "accounts" sorts before "periods".
            self._s.flush()
            self._s.add(orm.AccountRow(
                id=account.id, period_id=account.period_id, label=account.label,
                kind=account.kind.value, institution=account.institution,
                number_last4=account.number_last4, name=account.name))

        def get(self, account_id: str) -> Account | None:
            row = self._s.get(orm.AccountRow, account_id)
            return _account(row) if row else None

        def find_by_label(self, period_id: str, label: str) -> Account | None:
            row = self._s.scalars(select(orm.AccountRow).where(
                orm.AccountRow.period_id == period_id,
                orm.AccountRow.label == label)).first()
            return _account(row) if row else None

        def list_by_period(self, period_id: str) -> Sequence[Account]:
            rows = self._s.scalars(select(orm.AccountRow).where(
                orm.AccountRow.period_id == period_id).order_by(
                orm.AccountRow.label))
            return [_account(r) for r in rows]

        def update(self, account: Account) -> None:
            row = self._s.get(orm.AccountRow, account.id)
            if row is None:
                raise KeyError(account.id)
            row.period_id = account.period_id
            row.label = account.label
            row.kind = account.kind.value
            row.institution = account.institution
            row.number_last4 = account.number_last4
            row.name = account.name

        def delete(self, account_id: str) -> None:
            row = self._s.get(orm.AccountRow, account_id)
            if row is not None:
                self._s.delete(row)

        def find_by_last4(self, period_id: str, last4: str) -> Sequence[Account]:
            rows = self._s.scalars(select(orm.AccountRow).where(
                orm.AccountRow.period_id == period_id,
                orm.AccountRow.number_last4 == last4).order_by(
                orm.AccountRow.institution))
            return [_account(r) for r in rows]

    class Transactions:
        def __init__(self, session: Session) -> None:
            self._s = session

        @staticmethod
        def _fill(row: orm.TransactionRow, t: Transaction) -> None:
            row.account_id = t.account_id
            row.date = t.date
            row.amount = t.amount
            row.description = t.description
            row.source = t.source
            row.raw = t.raw
            row.external_id = t.external_id
            row.import_id = t.import_id

        def add_many(self, transactions: Sequence[Transaction]) -> int:
            rows = []
            for transaction in transactions:
                row = orm.TransactionRow(id=transaction.id)
                self._fill(row, transaction)
                rows.append(row)
            self._s.add_all(rows)
            return len(transactions)

        def update(self, transaction: Transaction) -> None:
            row = self._s.get(orm.TransactionRow, transaction.id)
            if row is None:
                raise KeyError("no transaction %r" % transaction.id)
            self._fill(row, transaction)

        def delete(self, transaction_id: str) -> None:
            row = self._s.get(orm.TransactionRow, transaction_id)
            if row is not None:
                self._s.delete(row)

        def list_by_import(self, import_id: str) -> Sequence[Transaction]:
            rows = self._s.scalars(select(orm.TransactionRow).where(
                orm.TransactionRow.import_id == import_id).order_by(
                orm.TransactionRow.date, orm.TransactionRow.id))
            return [_transaction(r) for r in rows]

        def get(self, transaction_id: str) -> Transaction | None:
            row = self._s.get(orm.TransactionRow, transaction_id)
            return _transaction(row) if row else None

        def list_by_account(self, account_id: str) -> Sequence[Transaction]:
            rows = self._s.scalars(select(orm.TransactionRow).where(
                orm.TransactionRow.account_id == account_id).order_by(
                orm.TransactionRow.date, orm.TransactionRow.id))
            return [_transaction(r) for r in rows]

        def list_by_period(self, start: date, end: date) -> Sequence[Transaction]:
            rows = self._s.scalars(select(orm.TransactionRow).where(
                orm.TransactionRow.date.between(start, end)).order_by(
                orm.TransactionRow.date, orm.TransactionRow.id))
            return [_transaction(r) for r in rows]

        def list_all(self) -> Sequence[Transaction]:
            rows = self._s.scalars(select(orm.TransactionRow).order_by(
                orm.TransactionRow.date, orm.TransactionRow.id))
            return [_transaction(r) for r in rows]

        def count(self) -> int:
            return int(self._s.scalar(
                select(func.count()).select_from(orm.TransactionRow)) or 0)

    class Decisions:
        def __init__(self, session: Session) -> None:
            self._s = session

        def upsert(self, decision: Decision) -> None:
            categorization = decision.categorization
            values: dict[str, Any] = dict(
                tx_type=categorization.tx_type.value,
                income_class=(categorization.income_class.value
                              if categorization.income_class else None),
                transfer_expense=categorization.transfer_expense,
                payee=categorization.payee, purpose=categorization.purpose,
                provenance=categorization.provenance.value,
                confidence=categorization.confidence,
                rationale=categorization.rationale,
                edited_by=decision.edited_by, edited_at=decision.edited_at)
            key = (decision.period_id, decision.fingerprint)
            row = self._s.get(orm.DecisionRow, key)
            if row is None:
                # Flush a pending period first: "decisions" sorts before "periods".
                self._s.flush()
                self._s.add(orm.DecisionRow(period_id=decision.period_id,
                                            fingerprint=decision.fingerprint,
                                            **values))
            else:
                for name, value in values.items():
                    setattr(row, name, value)

        def get(self, period_id: str, fingerprint: str) -> Decision | None:
            row = self._s.get(orm.DecisionRow, (period_id, fingerprint))
            return _decision(row) if row else None

        def exists(self, period_id: str, fingerprint: str) -> bool:
            return self._s.get(orm.DecisionRow, (period_id, fingerprint)) is not None

        def list_by_period(self, period_id: str) -> Sequence[Decision]:
            rows = self._s.scalars(select(orm.DecisionRow).where(
                orm.DecisionRow.period_id == period_id).order_by(
                orm.DecisionRow.fingerprint))
            return [_decision(r) for r in rows]

    class ProviderRuns:
        def __init__(self, session: Session) -> None:
            self._s = session

        def add(self, run: ProviderRun) -> None:
            self._s.add(orm.ProviderRunRow(
                id=run.id, provider=run.provider, started_at=run.started_at,
                finished_at=run.finished_at, proposed=run.proposed,
                accepted=run.accepted, notes=run.notes))

        def list(self) -> Sequence[ProviderRun]:
            rows = self._s.scalars(select(orm.ProviderRunRow).order_by(
                orm.ProviderRunRow.started_at))
            return [ProviderRun(id=r.id, provider=r.provider,
                                started_at=r.started_at, finished_at=r.finished_at,
                                proposed=r.proposed, accepted=r.accepted,
                                notes=r.notes) for r in rows]

    class Periods:
        def __init__(self, session: Session) -> None:
            self._s = session

        def add(self, period: Period) -> None:
            self._s.add(orm.PeriodRow(
                id=period.id, case_number=period.case_number, court=period.court,
                subject_name=period.subject_name, filer_name=period.filer_name,
                start_date=period.start_date, end_date=period.end_date,
                label=period.label, out_dir=period.out_dir,
                out_name=period.out_name,
                liabilities_reviewed_at=period.liabilities_reviewed_at))

        def get(self, period_id: str) -> Period | None:
            row = self._s.get(orm.PeriodRow, period_id)
            return _period(row) if row else None

        def update(self, period: Period) -> None:
            row = self._s.get(orm.PeriodRow, period.id)
            if row is None:
                raise KeyError(period.id)
            row.case_number = period.case_number
            row.court = period.court
            row.subject_name = period.subject_name
            row.filer_name = period.filer_name
            row.start_date = period.start_date
            row.end_date = period.end_date
            row.label = period.label
            row.out_dir = period.out_dir
            row.out_name = period.out_name
            row.liabilities_reviewed_at = period.liabilities_reviewed_at

        def list(self) -> Sequence[Period]:
            rows = self._s.scalars(select(orm.PeriodRow).order_by(
                orm.PeriodRow.start_date))
            return [_period(r) for r in rows]

    class Valuations:
        def __init__(self, session: Session) -> None:
            self._s = session

        def add_many(self, valuations: Sequence[Valuation]) -> int:
            self._s.add_all([orm.ValuationRow(
                id=v.id, period_id=v.period_id, category=v.category,
                beginning=v.beginning, ending=v.ending, source=v.source,
                account_id=v.account_id, lender=v.lender,
                mortgage_beginning=v.mortgage_beginning,
                mortgage_ending=v.mortgage_ending) for v in valuations])
            return len(valuations)

        def delete(self, valuation_id: str) -> None:
            row = self._s.get(orm.ValuationRow, valuation_id)
            if row is not None:
                self._s.delete(row)

        def list_by_period(self, period_id: str) -> Sequence[Valuation]:
            rows = self._s.scalars(select(orm.ValuationRow).where(
                orm.ValuationRow.period_id == period_id).order_by(
                orm.ValuationRow.category))
            return [_valuation(r) for r in rows]

    class Liabilities:
        def __init__(self, session: Session) -> None:
            self._s = session

        def add_many(self, liabilities: Sequence[Liability]) -> int:
            # A liability points at its period; flush a period added in the same
            # transaction first ("liabilities" sorts before "periods").
            self._s.flush()
            self._s.add_all([orm.LiabilityRow(
                id=item.id, period_id=item.period_id, kind=item.kind.value,
                description=item.description, balance=item.balance,
                source=item.source) for item in liabilities])
            return len(liabilities)

        def delete(self, liability_id: str) -> None:
            row = self._s.get(orm.LiabilityRow, liability_id)
            if row is not None:
                self._s.delete(row)

        def list_by_period(self, period_id: str) -> Sequence[Liability]:
            rows = self._s.scalars(select(orm.LiabilityRow).where(
                orm.LiabilityRow.period_id == period_id).order_by(
                orm.LiabilityRow.description))
            return [_liability(r) for r in rows]

    class Changes:
        def __init__(self, session: Session) -> None:
            self._s = session

        def add_many(self, changes: Sequence[Change]) -> int:
            # A change points at its period. Flush anything already pending — a
            # period added in the same transaction — so the row it references exists
            # first: SQLAlchemy orders *unrelated* mappers by table name, and
            # "changes" sorts before "periods" (its own parent).
            self._s.flush()
            self._s.add_all([orm.ChangeRow(
                id=c.id, period_id=c.period_id, label=c.label, amount=c.amount,
                provenance=c.provenance.value, source=c.source,
                created_at=c.created_at, account_id=c.account_id,
                sale_price=c.sale_price)
                for c in changes])
            return len(changes)

        def delete(self, change_id: str) -> None:
            row = self._s.get(orm.ChangeRow, change_id)
            if row is not None:
                self._s.delete(row)

        def get(self, change_id: str) -> Change | None:
            row = self._s.get(orm.ChangeRow, change_id)
            return _change(row) if row else None

        def list_by_period(self, period_id: str) -> Sequence[Change]:
            rows = self._s.scalars(select(orm.ChangeRow).where(
                orm.ChangeRow.period_id == period_id).order_by(orm.ChangeRow.label))
            return [_change(r) for r in rows]

    class Snapshots:
        def __init__(self, session: Session) -> None:
            self._s = session

        def add(self, snapshot: ReportSnapshot) -> None:
            self._s.add(orm.ReportSnapshotRow(
                id=snapshot.id, period_id=snapshot.period_id,
                created_at=snapshot.created_at, payload=snapshot.payload,
                digest=snapshot.digest))

        def get(self, snapshot_id: str) -> ReportSnapshot | None:
            row = self._s.get(orm.ReportSnapshotRow, snapshot_id)
            return _snapshot(row) if row else None

        def list_by_period(self, period_id: str) -> Sequence[ReportSnapshot]:
            rows = self._s.scalars(select(orm.ReportSnapshotRow).where(
                orm.ReportSnapshotRow.period_id == period_id).order_by(
                orm.ReportSnapshotRow.created_at))
            return [_snapshot(r) for r in rows]

    class Audit:
        def __init__(self, session: Session) -> None:
            self._s = session

        def append(self, entry: AuditEntry) -> AuditEntry:
            row = orm.AuditRow(at=entry.at, actor=entry.actor,
                               action=entry.action, entity=entry.entity,
                               entity_id=entry.entity_id, detail=entry.detail)
            self._s.add(row)
            self._s.flush()
            return replace(entry, id=row.id)

        def list(self) -> Sequence[AuditEntry]:
            rows = self._s.scalars(select(orm.AuditRow).order_by(orm.AuditRow.id))
            return [_audit(r) for r in rows]

    # -- unit of work + provider ------------------------------------------------
    class UnitOfWork:
        def __init__(self, session: Session) -> None:
            self._session = session
            self.accounts = Accounts(session)
            self.transactions = Transactions(session)
            self.decisions = Decisions(session)
            self.provider_runs = ProviderRuns(session)
            self.periods = Periods(session)
            self.valuations = Valuations(session)
            self.liabilities = Liabilities(session)
            self.changes = Changes(session)
            self.snapshots = Snapshots(session)
            self.audit = Audit(session)

        def __enter__(self) -> "UnitOfWork":
            return self

        def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
            if exc_type is not None:
                self._session.rollback()
            self._session.close()

        def commit(self) -> None:
            self._session.commit()

        def rollback(self) -> None:
            self._session.rollback()

    class Provider:
        """Storage provider backed by a SQLAlchemy engine."""

        def __init__(self, url: str) -> None:
            self.name = name
            self.url = url
            self.engine = create_engine(url, future=True, **(engine_kwargs or {}))
            if configure is not None:
                configure(self.engine)
            if initialize is not None:
                initialize(self.engine)
            self._sessionmaker = sessionmaker(
                bind=self.engine, expire_on_commit=False, future=True)

        def unit_of_work(self) -> UnitOfWork:
            return UnitOfWork(self._sessionmaker())

        def dispose(self) -> None:
            self.engine.dispose()

    return SimpleNamespace(Provider=Provider, UnitOfWork=UnitOfWork, Accounts=Accounts,
                            Transactions=Transactions, Decisions=Decisions,
                            ProviderRuns=ProviderRuns, Periods=Periods,
                            Valuations=Valuations, Liabilities=Liabilities,
                            Changes=Changes, Snapshots=Snapshots, Audit=Audit)
