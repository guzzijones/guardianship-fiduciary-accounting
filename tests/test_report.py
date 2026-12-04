"""``App.report`` — derive the report from the ledger, then file an immutable
``ReportSnapshot``. Exercises ingest -> categorize -> compute -> snapshot."""
from __future__ import annotations

import uuid
from dataclasses import FrozenInstanceError
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from guardianship_fiduciary_accounting.app import App
from guardianship_fiduciary_accounting.compute import report_digest, report_payload
from guardianship_fiduciary_accounting.domain import (Account, AccountKind,
                                                      Period, Transaction,
                                                      Valuation)
from guardianship_fiduciary_accounting.settings import Settings

PERIOD_START = date(2025, 9, 16)
PERIOD_END = date(2026, 9, 16)


def _seed(provider) -> str:
    """One checking + one savings account, a period, values, and 3 rows.

    Chosen so the report reconciles exactly: income 1000, disbursements 230,
    so a single asset valued beginning 1000 / ending 1770 leaves a 0 residual.
    """
    period = Period(id=str(uuid.uuid4()), case_number="C-00-FM-00-000000",
                    court="Example County, MD", subject_name="Jordan Example",
                    filer_name="Alex Example", start_date=PERIOD_START,
                    end_date=PERIOD_END)
    checking = Account(id=str(uuid.uuid4()), label="Ally Checking",
                       institution="Ally Bank", number_last4="0101",
                       kind=AccountKind.CHECKING, name="Example",
                       period_id=period.id)
    savings = Account(id=str(uuid.uuid4()), label="Ally Savings",
                      institution="Ally Bank", number_last4="0202",
                      kind=AccountKind.SAVINGS,
                      name="Jordan Example", period_id=period.id)
    transactions = [
        Transaction(id=str(uuid.uuid4()), account_id=checking.id,
                    date=date(2026, 1, 2), amount=Decimal("1000"),
                    description="FIDELITY AND GUA", source="statement"),
        Transaction(id=str(uuid.uuid4()), account_id=checking.id,
                    date=date(2026, 1, 6), amount=Decimal("-200"),
                    description="KOHLS #1043", source="statement"),
        Transaction(id=str(uuid.uuid4()), account_id=savings.id,
                    date=date(2026, 2, 1), amount=Decimal("-30"),
                    description="TAX PAYMENT", source="statement"),
    ]
    valuations = [Valuation(id=str(uuid.uuid4()), period_id=period.id,
                            category="Cash x0101", beginning=Decimal("1000"),
                            ending=Decimal("1770"))]
    with provider.unit_of_work() as uow:
        uow.periods.add(period)
        uow.accounts.add(checking)
        uow.accounts.add(savings)
        uow.valuations.add_many(valuations)
        uow.transactions.add_many(transactions)
        uow.commit()
    return period.id


def test_build_report_derives_every_figure_and_reconciles(provider, database_url) -> None:
    period_id = _seed(provider)
    with App(Settings(database_url=database_url, providers=("rules",))) as app:
        app.categorize(period_id, actor="tester")
        report = app.build_report(period_id=period_id)

    assert report.part_i.beginning == Decimal("1000")
    assert report.part_i.ending == Decimal("1770")
    assert report.part_iii.income_total == Decimal("1000")
    assert report.part_iii.disbursement_total == Decimal("230")
    assert report.summary.difference == Decimal("0")
    assert report.residual == Decimal("0")
    assert report.reconciled is True


def test_report_files_an_immutable_snapshot(provider, database_url) -> None:
    period_id = _seed(provider)
    settings = Settings(database_url=database_url, providers=("rules",))
    moment = datetime(2026, 10, 12, tzinfo=timezone.utc)

    with App(settings) as app:
        app.categorize(period_id, actor="tester")
        app.confirm_no_liabilities(period_id)
        snapshot = app.report(period_id, actor="aaron", now=moment)

        assert snapshot.period_id == period_id
        assert snapshot.created_at == moment
        assert snapshot.payload["reconciled"] is True
        assert Decimal(snapshot.payload["summary"]["difference"]) == Decimal("0")
        assert len(snapshot.digest) == 64

        # deterministic: the same ledger yields the same digest
        assert report_digest(report_payload(app.build_report(period_id=period_id))) \
            == snapshot.digest

        with pytest.raises(FrozenInstanceError):
            snapshot.payload = {}          # type: ignore[misc]

    with provider.unit_of_work() as uow:
        stored = uow.snapshots.list_by_period(period_id)
        actions = [entry.action for entry in uow.audit.list()]
    assert len(stored) == 1
    assert stored[0].digest == snapshot.digest
    assert "report" in actions
