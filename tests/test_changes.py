"""Part IV changes are rows now (D29) — the case's store, not a file.

The movements a ledger cannot show (a sale, funds in from outside the estate, a
market-value move) used to be a YAML file beside the case; they are a table, so they
travel with the case and the report reads them the way it reads the Part I values.
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest

from guardianship_fiduciary_accounting.app import App
from guardianship_fiduciary_accounting.domain import AccountKind, Provenance


def _case(app) -> str:
    period = app.add_period(case_number="C-1", court="Example County",
                            subject_name="Jordan", filer_name="Alex",
                            start_date=date(2025, 9, 16), end_date=date(2026, 9, 16))
    # Part II answered up front: these tests are about Parts I/III/IV, and filing
    # refuses a section nobody answered.
    app.confirm_no_liabilities(period.id)
    return period.id


def test_add_list_and_remove_a_change(any_store) -> None:
    _provider, settings = any_store
    with App(settings) as app:
        period_id = _case(app)
        app.add_change(period_id, label="Real estate sold", amount=Decimal("-15000"))
        changes = app.list_changes(period_id)
        assert [(c.label, c.amount, c.provenance) for c in changes] == \
            [("Real estate sold", Decimal("-15000"), Provenance.HUMAN)]

        assert app.remove_change(changes[0].id) == "Real estate sold"
        assert app.list_changes(period_id) == []


def test_changes_are_kept_per_period(any_store) -> None:
    _provider, settings = any_store
    with App(settings) as app:
        first = _case(app)
        second = _case(app)
        app.add_change(first, label="Sale", amount=Decimal("-1"))
        assert app.list_changes(second) == []


def test_removing_an_unknown_change_is_refused(any_store) -> None:
    _provider, settings = any_store
    with App(settings) as app:
        _case(app)
        with pytest.raises(KeyError):
            app.remove_change(str(uuid.uuid4()))


def test_the_report_reads_the_changes_from_the_store(any_store) -> None:
    _provider, settings = any_store
    with App(settings) as app:
        period_id = _case(app)
        held = app.add_account(period_id, "Ally Checking",
                               kind=AccountKind.CHECKING)
        app.add_asset_value(period_id, category="Cash", beginning=Decimal("15000"),
                            ending=Decimal("0"), account_id=held.id)
        app.add_change(period_id, label="Real estate sold", amount=Decimal("-15000"))
        report = app.build_report(period_id=period_id)

    labels = [line.label for line in report.part_iv.lines if not line.is_residual]
    assert labels == ["Real estate sold"]
    assert report.part_iv.total == Decimal("-15000")     # required == explained
    assert report.residual == Decimal("0")
    assert report.reconciled


def test_out_dir_defaults_then_round_trips(any_store) -> None:
    _provider, settings = any_store
    with App(settings) as app:
        period_id = _case(app)
        assert app.out_dir_for(period_id) == "out"       # the built-in default
        app.set_out_dir(period_id, "/tmp/reports")
        assert app.out_dir_for(period_id) == "/tmp/reports"
        assert app.get_period(period_id).out_dir == "/tmp/reports"


def test_an_investment_gets_a_calculated_line_without_being_entered(any_store) -> None:
    """Its Part I movement is not income and not a disbursement, so Part IV is the
    only place it can show — and it shows without anybody typing it."""
    _provider, settings = any_store
    with App(settings) as app:
        period_id = _case(app)
        held = app.add_account(period_id, "Vanguard Brokerage",
                               kind=AccountKind.BROKERAGE)
        app.add_asset_value(period_id, category="Vanguard x0404",
                            beginning=Decimal("5000"), ending=Decimal("5500"),
                            account_id=held.id)
        report = app.build_report(period_id=period_id)

    line = report.part_iv.lines[0]
    assert (line.label, line.amount, line.kind) == ("Vanguard x0404",
                                                    Decimal("500"), "asset")
    assert report.part_iv.total == Decimal("500")
    assert report.residual == Decimal("0")


def test_a_linked_change_stands_in_for_the_calculated_one(any_store) -> None:
    _provider, settings = any_store
    with App(settings) as app:
        period_id = _case(app)
        held = app.add_account(period_id, "Vanguard Brokerage",
                               kind=AccountKind.BROKERAGE)
        app.add_asset_value(period_id, category="Vanguard x0404",
                            beginning=Decimal("5000"), ending=Decimal("5500"),
                            account_id=held.id)
        app.add_change(period_id, label="Funds transferred in",
                       amount=Decimal("500"), account_id=held.id)
        stored = app.list_changes(period_id)
        report = app.build_report(period_id=period_id)

    assert stored[0].account_id == held.id                  # the link round-trips
    labels = [line.label for line in report.part_iv.lines]
    assert labels == ["Funds transferred in",
                      "Residual — statement-date / rounding"]     # not twice
    assert report.residual == Decimal("0")


def test_a_disposal_records_its_net_sale_price(any_store) -> None:
    """Part IV prints the sale price less selling costs beside the increase/(decrease)."""
    _provider, settings = any_store
    with App(settings) as app:
        period_id = _case(app)
        app.add_asset_value(period_id, category="105 Sample St, Anytown WI",
                            beginning=Decimal("15000"), ending=Decimal("0"))
        app.add_change(period_id, label="105 Sample St, Anytown WI — sold",
                       amount=Decimal("-15000"), sale_price=Decimal("15000"))
        stored = app.list_changes(period_id)[0]
        assert stored.sale_price == Decimal("15000")        # round-trips the store
        assert app.report(period_id).payload["part_iv"]["lines"][0]["sale_price"] \
            == "15000"


def test_a_change_that_is_not_a_sale_has_no_sale_price(any_store) -> None:
    _provider, settings = any_store
    with App(settings) as app:
        period_id = _case(app)
        app.add_change(period_id, label="Funds in", amount=Decimal("100"))
        assert app.list_changes(period_id)[0].sale_price is None


def test_filing_needs_the_summary_to_tie(any_store) -> None:
    """A snapshot whose residual is out of tolerance is a draft, not a filing."""
    _provider, settings = any_store
    with App(settings) as app:
        period_id = _case(app)
        held = app.add_account(period_id, "Ally Checking",
                               kind=AccountKind.CHECKING)
        # 15000 -> 0 with nothing explaining it: the residual absorbs all 15000
        app.add_asset_value(period_id, category="Cash", beginning=Decimal("15000"),
                            ending=Decimal("0"), account_id=held.id)
        assert app.build_report(period_id=period_id).reconciled is False
        with pytest.raises(ValueError) as excinfo:
            app.report(period_id)
        assert "does not tie" in str(excinfo.value)

        # explain it, and it files
        app.add_change(period_id, label="Money left the estate",
                       amount=Decimal("-15000"))
        assert app.report(period_id).payload["reconciled"] is True
