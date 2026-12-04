"""Part I.A's mortgage columns — stated beside the property, never deducted.

The form asks, for every real-estate row, who holds the mortgage and what was owed
at each end, and its instruction says to state the indebtedness "but do not deduct
when determining estimated fair market value". So a mortgage is *reported*, and the
estate stays gross — which is the identity these tests pin.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from guardianship_fiduciary_accounting.app import App
from guardianship_fiduciary_accounting.application import asset_values
from guardianship_fiduciary_accounting.compute import (ReportInputs,
                                                       compute_report,
                                                       report_digest,
                                                       report_payload)
from guardianship_fiduciary_accounting.domain import (ReportSnapshot, Valuation)
from guardianship_fiduciary_accounting.render import (PythonRenderBackend,
                                                      load_template,
                                                      read_document_figures)

MOMENT = datetime(2026, 10, 20, tzinfo=timezone.utc)


def _house(**overrides) -> Valuation:
    values = dict(id="v1", period_id="p", category="105 Maple St",
                  beginning=Decimal("15000"), ending=Decimal("15000"),
                  lender="Wells Fargo", mortgage_beginning=Decimal("12000"),
                  mortgage_ending=Decimal("11400"))
    values.update(overrides)
    return Valuation(**values)


def _case(app: App) -> str:
    period = app.add_period(
        case_number="C-00-FM-00-000000", court="Example County, MD",
        subject_name="Jordan Example", filer_name="Alex Example",
        start_date=date(2025, 9, 16), end_date=date(2026, 9, 16))
    return period.id


# --------------------------------------------------------------------------- #
# the form's values, without a store
# --------------------------------------------------------------------------- #
def test_asset_values_carries_the_mortgage_columns() -> None:
    values = asset_values({
        "category": "105 Maple St", "beginning": "15,000", "ending": "15,000",
        "lender": " Wells Fargo ", "mortgage_beginning": "12,000",
        "mortgage_ending": "11,400"})
    assert values["lender"] == "Wells Fargo"
    assert values["mortgage_beginning"] == Decimal("12000")
    assert values["mortgage_ending"] == Decimal("11400")


def test_a_blank_mortgage_is_absent_not_zero() -> None:
    """No mortgage is `None`, so the report can print a blank rather than 0.00."""
    values = asset_values({"category": "Cash", "beginning": "1", "ending": "2",
                           "lender": "", "mortgage_beginning": "",
                           "mortgage_ending": ""})
    assert values["lender"] is None
    assert values["mortgage_beginning"] is None
    assert values["mortgage_ending"] is None


# --------------------------------------------------------------------------- #
# the store and the app
# --------------------------------------------------------------------------- #
def test_a_mortgage_is_stored_with_the_property(any_store) -> None:
    _provider, settings = any_store
    with App(settings) as app:
        period_id = _case(app)
        app.add_asset_value(period_id, category="105 Maple St",
                            beginning=Decimal("15000"), ending=Decimal("15000"),
                            lender="Wells Fargo",
                            mortgage_beginning=Decimal("12000"),
                            mortgage_ending=Decimal("11400"))
    with App(settings) as app:
        stored = app.list_asset_values(period_id)[0]

    assert stored.lender == "Wells Fargo"
    assert stored.mortgage_beginning == Decimal("12000")
    assert stored.mortgage_ending == Decimal("11400")


def test_a_mortgage_must_name_its_lender(any_store) -> None:
    _provider, settings = any_store
    with App(settings) as app:
        period_id = _case(app)
        with pytest.raises(ValueError, match="name the lender"):
            app.add_asset_value(period_id, category="105 Maple St",
                                beginning=Decimal("1"), ending=Decimal("1"),
                                mortgage_beginning=Decimal("12000"))


def test_a_lender_with_no_balance_is_refused(any_store) -> None:
    """A name with no figure is not a mortgage the report can show."""
    _provider, settings = any_store
    with App(settings) as app:
        period_id = _case(app)
        with pytest.raises(ValueError, match="say what the mortgage owed"):
            app.add_asset_value(period_id, category="105 Maple St",
                                beginning=Decimal("1"), ending=Decimal("1"),
                                lender="Wells Fargo")


def test_a_negative_mortgage_is_refused(any_store) -> None:
    _provider, settings = any_store
    with App(settings) as app:
        period_id = _case(app)
        with pytest.raises(ValueError, match="cannot be negative"):
            app.add_asset_value(period_id, category="105 Maple St",
                                beginning=Decimal("1"), ending=Decimal("1"),
                                lender="Wells Fargo",
                                mortgage_ending=Decimal("-1"))


# --------------------------------------------------------------------------- #
# the report: stated, never deducted
# --------------------------------------------------------------------------- #
def test_the_mortgage_is_reported_beside_a_gross_estate() -> None:
    report = compute_report([], ReportInputs(valuations=(_house(),)))

    assert report.part_i.beginning == Decimal("15000")
    assert report.part_i.ending == Decimal("15000")
    assert report.part_i.mortgage_beginning == Decimal("12000")
    assert report.part_i.mortgage_ending == Decimal("11400")
    assert report.part_i.mortgaged is True
    # the identity is built on the gross value: the mortgage is not subtracted
    assert report.summary.beginning == Decimal("15000")
    assert report.summary.total == Decimal("15000")
    assert report.summary.ending == Decimal("15000")


def test_a_property_without_a_mortgage_leaves_the_columns_blank() -> None:
    report = compute_report([], ReportInputs(valuations=(
        Valuation(id="v", period_id="p", category="Cash",
                  beginning=Decimal("100"), ending=Decimal("100")),)))
    assert report.part_i.mortgage_beginning == Decimal("0")
    assert report.part_i.mortgage_ending == Decimal("0")
    assert report.part_i.mortgaged is False


# --------------------------------------------------------------------------- #
# verify
# --------------------------------------------------------------------------- #
def _filed(any_store) -> str:
    _provider, settings = any_store
    with App(settings) as app:
        period_id = _case(app)
        app.add_asset_value(period_id, category="105 Maple St",
                            beginning=Decimal("15000"), ending=Decimal("15000"),
                            lender="Wells Fargo",
                            mortgage_beginning=Decimal("12000"),
                            mortgage_ending=Decimal("11400"))
        app.confirm_no_liabilities(period_id, now=MOMENT)
        app.report(period_id, now=MOMENT)
    return period_id


def _store_payload(provider, period_id: str, payload: dict) -> None:
    bad = ReportSnapshot(id=str(uuid.uuid4()), period_id=period_id,
                         created_at=datetime(2030, 1, 1, tzinfo=timezone.utc),
                         payload=payload, digest=report_digest(payload))
    with provider.unit_of_work() as uow:
        uow.snapshots.add(bad)
        uow.commit()


def test_verify_passes_a_stated_mortgage(any_store) -> None:
    _provider, settings = any_store
    period_id = _filed(any_store)
    with App(settings) as app:
        result = app.verify(period_id)
    assert result.ok is True, result.failures


def test_verify_fails_a_mortgage_total_that_is_not_the_sum(any_store) -> None:
    provider, settings = any_store
    period_id = _filed(any_store)
    payload = report_payload(App(settings).build_report(period_id=period_id))
    payload["part_i"]["mortgage_beginning"] = "1.00"      # corrupt the total
    _store_payload(provider, period_id, payload)

    with App(settings) as app:
        result = app.verify(period_id)
    assert result.ok is False
    assert any("mortgages sum to the beginning total" in check.name
               for check in result.failures)


def test_verify_fails_a_mortgage_with_no_lender(any_store) -> None:
    provider, settings = any_store
    period_id = _filed(any_store)
    payload = report_payload(App(settings).build_report(period_id=period_id))
    payload["part_i"]["lines"][0]["lender"] = None
    _store_payload(provider, period_id, payload)

    with App(settings) as app:
        result = app.verify(period_id)
    assert result.ok is False
    assert any("names its lender" in check.name for check in result.failures)


def test_verify_fails_a_negative_mortgage(any_store) -> None:
    provider, settings = any_store
    period_id = _filed(any_store)
    payload = report_payload(App(settings).build_report(period_id=period_id))
    payload["part_i"]["lines"][0]["mortgage_ending"] = "-11400"
    payload["part_i"]["mortgage_ending"] = "-11400"
    _store_payload(provider, period_id, payload)

    with App(settings) as app:
        result = app.verify(period_id)
    assert result.ok is False
    assert any("mortgages are not negative" in check.name
               for check in result.failures)


# --------------------------------------------------------------------------- #
# the document
# --------------------------------------------------------------------------- #
def test_the_document_prints_the_mortgage_beside_the_value(tmp_path) -> None:
    payload = report_payload(compute_report([], ReportInputs(valuations=(_house(),))))
    snapshot = ReportSnapshot(id=str(uuid.uuid4()), period_id="p",
                              created_at=MOMENT, payload=payload,
                              digest=report_digest(payload))
    result = PythonRenderBackend().render(
        snapshot, template=load_template(), out_dir=tmp_path)

    figures = read_document_figures(result.document)
    assert figures["105 Maple St — mortgage, beginning — Wells Fargo"] == \
        Decimal("12000")
    assert figures["105 Maple St — mortgage, ending — Wells Fargo"] == \
        Decimal("11400")
    assert figures["Part I — total mortgages, beginning"] == Decimal("12000")
    # and the estate is still gross
    assert figures["Part I — grand total, beginning"] == Decimal("15000")
