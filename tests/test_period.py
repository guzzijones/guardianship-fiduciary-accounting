"""Managing reporting periods and their Part I asset values.

Part I's values live on the **period** (D21): an asset the report lists is not
always an account, and an account is not always an asset. The round trip here is
the whole arithmetic — values in, category, compute, verify.
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest

from guardianship_fiduciary_accounting.app import App
from guardianship_fiduciary_accounting.domain import (Account, AccountKind,
                                                      Transaction)

PERIOD_START = date(2025, 9, 16)
PERIOD_END = date(2026, 9, 16)
CASE = dict(case_number="C-00-FM-00-000000", court="Example County, MD",
            subject_name="Jordan Example", filer_name="Alex Example",
            start_date=PERIOD_START, end_date=PERIOD_END)


def test_period_and_asset_values_round_trip(any_store) -> None:
    _provider, settings = any_store
    with App(settings) as app:
        period = app.add_period(**CASE)
        assert app.get_period(period.id) == period
        assert [p.id for p in app.list_periods()] == [period.id]

        value = app.add_asset_value(
            period.id, category="B. Cash — Ally x0101 (checking)",
            beginning=Decimal("14280"), ending=Decimal("2565.61"))
        assert [v.id for v in app.list_asset_values(period.id)] == [value.id]

        with pytest.raises(ValueError):
            app.add_asset_value("missing", category="x",
                                beginning=Decimal("0"), ending=Decimal("0"))


def test_the_documented_flow_reconciles(any_store) -> None:
    provider, settings = any_store
    with App(settings) as app:
        period = app.add_period(**CASE)
        checking = Account(id=str(uuid.uuid4()), label="Ally Checking",
                           institution="Ally Bank", number_last4="0101",
                           kind=AccountKind.CHECKING, name="Example",
                           period_id=period.id)
        with provider.unit_of_work() as uow:
            uow.accounts.add(checking)
            uow.transactions.add_many([
                Transaction(id=str(uuid.uuid4()), account_id=checking.id,
                            date=date(2026, 1, 2), amount=Decimal("1000"),
                            description="FIDELITY AND GUA", source="statement"),
                Transaction(id=str(uuid.uuid4()), account_id=checking.id,
                            date=date(2026, 1, 6), amount=Decimal("-200"),
                            description="KOHLS #1043", source="statement"),
            ])
            uow.commit()

        app.add_asset_value(period.id, category="B. Cash — Ally x0101 (checking)",
                            beginning=Decimal("1000"), ending=Decimal("1800"))
        app.categorize(period.id, actor="tester")
        app.confirm_no_liabilities(period.id)
        app.report(period.id)
        verification = app.verify(period.id)

    assert verification.ok is True

