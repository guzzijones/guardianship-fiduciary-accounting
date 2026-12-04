"""Phase 5 — the verifier must catch an unlabeled ledger, a missing snapshot,
and a mis-stated report."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

from guardianship_fiduciary_accounting.app import App
from guardianship_fiduciary_accounting.compute import (report_digest,
                                                       report_payload)
from guardianship_fiduciary_accounting.domain import (Account, AccountKind,
                                                      Period,
                                                      ReportSnapshot, Transaction,
                                                      Valuation)
from guardianship_fiduciary_accounting.settings import Settings

PERIOD_START = date(2025, 9, 16)
PERIOD_END = date(2026, 9, 16)


def _settings(database_url: str) -> Settings:
    return Settings(database_url=database_url, providers=("rules",))


def _seed(provider) -> str:
    period = Period(id=str(uuid.uuid4()), case_number="C-00-FM-00-000000",
                    court="Example County, MD", subject_name="Jordan Example",
                    filer_name="Alex Example", start_date=PERIOD_START,
                    end_date=PERIOD_END)
    checking = Account(id=str(uuid.uuid4()), label="Ally Checking",
                       institution="Ally Bank", number_last4="0101",
                       kind=AccountKind.CHECKING, name="Example",
                       period_id=period.id)
    transactions = [
        Transaction(id=str(uuid.uuid4()), account_id=checking.id,
                    date=date(2026, 1, 2), amount=Decimal("1000"),
                    description="FIDELITY AND GUA", source="statement"),
        Transaction(id=str(uuid.uuid4()), account_id=checking.id,
                    date=date(2026, 1, 6), amount=Decimal("-200"),
                    description="KOHLS #1043", source="statement"),
    ]
    valuations = [Valuation(id=str(uuid.uuid4()), period_id=period.id,
                            category="Cash x0101", beginning=Decimal("1000"),
                            ending=Decimal("1800"))]
    with provider.unit_of_work() as uow:
        uow.periods.add(period)
        uow.accounts.add(checking)
        uow.valuations.add_many(valuations)
        uow.transactions.add_many(transactions)
        uow.commit()
    return period.id


def test_verify_passes_on_a_filed_reconciled_report(provider, database_url) -> None:
    period_id = _seed(provider)
    with App(_settings(database_url)) as app:
        app.categorize(period_id, actor="tester")
        app.confirm_no_liabilities(period_id)
        app.report(period_id)
        result = app.verify(period_id)

    assert result.ok is True
    assert result.failures == ()
    assert any(check.name == "Summary difference == 0" for check in result.checks)


def test_verify_fails_when_a_transaction_is_unlabeled(provider, database_url) -> None:
    period_id = _seed(provider)
    with App(_settings(database_url)) as app:
        app.categorize(period_id, actor="tester")
        app.confirm_no_liabilities(period_id)
        app.report(period_id)
        # a new, unlabeled transaction arrives after the report was filed
        with provider.unit_of_work() as uow:
            uow.transactions.add_many([Transaction(
                id=str(uuid.uuid4()), account_id=uow.accounts.list_by_period(
                    period_id)[0].id,
                date=date(2026, 3, 1), amount=Decimal("-5"),
                description="UNSEEN MERCHANT", source="statement")])
            uow.commit()
        result = app.verify(period_id)

    assert result.ok is False
    assert any("labeled" in check.name for check in result.failures)


def test_verify_fails_when_no_snapshot_is_filed(provider, database_url) -> None:
    period_id = _seed(provider)
    with App(_settings(database_url)) as app:
        app.categorize(period_id, actor="tester")
        result = app.verify(period_id)

    assert result.ok is False
    assert any("snapshot" in check.name for check in result.failures)


def test_verify_detects_a_misstated_snapshot(provider, database_url) -> None:
    period_id = _seed(provider)
    with App(_settings(database_url)) as app:
        app.categorize(period_id, actor="tester")
        payload = report_payload(app.build_report(period_id=period_id))
    payload["part_iii"]["income_total"] = "999999.99"      # corrupt the figure
    bad = ReportSnapshot(id=str(uuid.uuid4()), period_id=period_id,
                         created_at=datetime(2030, 1, 1, tzinfo=timezone.utc),
                         payload=payload, digest=report_digest(payload))
    with provider.unit_of_work() as uow:
        uow.snapshots.add(bad)
        uow.commit()

    with App(_settings(database_url)) as app:
        result = app.verify(period_id)

    assert result.ok is False
    assert any("income equals the ledger recompute" in check.name
               for check in result.failures)

