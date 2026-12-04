"""The SQLite provider — the embedded/desktop store — end to end.

Proves the engine runs with no database server: schema creation, exact money,
and the full ingest → categorize → report → verify path.
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import inspect

from guardianship_fiduciary_accounting.app import App
from guardianship_fiduciary_accounting.domain import (Account, AccountKind,
                                                      Period, Transaction, Valuation)
from guardianship_fiduciary_accounting.providers.sqlite import SqliteProvider
from guardianship_fiduciary_accounting.settings import Settings

EXPECTED_TABLES = {"accounts", "transactions", "decisions", "provider_runs",
                   "periods", "valuations", "report_snapshots", "audit_log"}
PERIOD_START = date(2025, 9, 16)
PERIOD_END = date(2026, 9, 16)


def _url(tmp_path) -> str:
    return "sqlite:///%s" % (tmp_path / "gfa.sqlite3")


def test_sqlite_provider_creates_the_schema(tmp_path) -> None:
    provider = SqliteProvider(_url(tmp_path))
    try:
        tables = set(inspect(provider.engine).get_table_names())
    finally:
        provider.dispose()
    assert EXPECTED_TABLES <= tables


def test_sqlite_round_trips_money_exactly(tmp_path) -> None:
    provider = SqliteProvider(_url(tmp_path))
    period = Period(id=str(uuid.uuid4()), case_number="C-1", court="MD",
                    subject_name="S", filer_name="F", start_date=PERIOD_START,
                    end_date=PERIOD_END)
    account = Account(id=str(uuid.uuid4()), label="Ally Checking",
                      institution="Ally Bank", number_last4="0101",
                      kind=AccountKind.CHECKING, name="Example",
                      period_id=period.id)
    amount = Decimal("-2565.61")
    with provider.unit_of_work() as uow:
        uow.periods.add(period)
        uow.accounts.add(account)
        uow.transactions.add_many([Transaction(
            id=str(uuid.uuid4()), account_id=account.id, date=date(2026, 1, 6),
            amount=amount, description="KOHLS", source="statement")])
        uow.commit()
    with provider.unit_of_work() as uow:
        stored = uow.transactions.list_by_account(account.id)[0]
    provider.dispose()
    assert stored.amount == amount


def test_app_runs_end_to_end_on_sqlite(tmp_path) -> None:
    url = _url(tmp_path)
    provider = SqliteProvider(url)
    period = Period(id=str(uuid.uuid4()), case_number="C-00-FM-00-000000",
                    court="Example County, MD", subject_name="Jordan Example",
                    filer_name="Alex Example", start_date=PERIOD_START,
                    end_date=PERIOD_END)
    checking = Account(id=str(uuid.uuid4()), label="Ally Checking",
                       institution="Ally Bank", number_last4="0101",
                       kind=AccountKind.CHECKING, name="Example",
                       period_id=period.id)
    valuations = [Valuation(id=str(uuid.uuid4()), period_id=period.id,
                            category="Cash x0101", beginning=Decimal("1000"),
                            ending=Decimal("1800"))]
    transactions = [
        Transaction(id=str(uuid.uuid4()), account_id=checking.id,
                    date=date(2026, 1, 2), amount=Decimal("1000"),
                    description="FIDELITY AND GUA", source="statement"),
        Transaction(id=str(uuid.uuid4()), account_id=checking.id,
                    date=date(2026, 1, 6), amount=Decimal("-200"),
                    description="KOHLS #1043", source="statement"),
    ]
    with provider.unit_of_work() as uow:
        uow.periods.add(period)
        uow.accounts.add(checking)
        uow.valuations.add_many(valuations)
        uow.transactions.add_many(transactions)
        uow.commit()
    provider.dispose()

    settings = Settings(database_url=url, providers=("rules",))
    with App(settings) as app:
        app.categorize(period.id, actor="tester")
        app.confirm_no_liabilities(period.id)
        snapshot = app.report(period.id)
        verification = app.verify(period.id)

    assert snapshot.payload["reconciled"] is True
    assert Decimal(snapshot.payload["part_iii"]["income_total"]) == Decimal("1000")
    assert verification.ok is True
