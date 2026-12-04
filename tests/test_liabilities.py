"""Part II — the debts the filer states, and the "none" that has to be answered.

The section used to be a hard-coded zero (``Report.liabilities = ZERO``): a figure
the court reads, with no input behind it and nowhere to put a case that owed
something. These tests pin the replacement — stated rows, a *dated* confirmation
when there are none, a filing that refuses an unanswered section, and a Summary
that Part II never touches.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from guardianship_fiduciary_accounting.app import App
from guardianship_fiduciary_accounting.compute import (build_part_ii,
                                                       compute_report,
                                                       report_digest,
                                                       report_payload)
from guardianship_fiduciary_accounting.compute import ReportInputs
from guardianship_fiduciary_accounting.domain import (Liability, LiabilityKind,
                                                      ReportSnapshot)

MOMENT = datetime(2026, 10, 20, tzinfo=timezone.utc)


def _case(app: App) -> str:
    """A case that reconciles with nothing owed: one asset, unchanged.

    The Summary ties (100 → 100, no income, no disbursements, no changes), so the
    only thing standing between it and a filing is Part II.
    """
    period = app.add_period(
        case_number="C-00-FM-00-000000", court="Example County, MD",
        subject_name="Jordan Example", filer_name="Alex Example",
        start_date=date(2025, 9, 16), end_date=date(2026, 9, 16))
    app.add_asset_value(period.id, category="Cash — x0101",
                        beginning=Decimal("100"), ending=Decimal("100"))
    return period.id


# --------------------------------------------------------------------------- #
# compute: the section, without a store
# --------------------------------------------------------------------------- #
def test_no_liabilities_is_zero_and_unanswered() -> None:
    part_ii = build_part_ii(())
    assert part_ii.total == Decimal("0")
    assert part_ii.answered is False          # nobody has said "none" yet


def test_a_confirmed_none_is_an_answer() -> None:
    part_ii = build_part_ii((), reviewed_at=MOMENT)
    assert part_ii.total == Decimal("0")
    assert part_ii.answered is True


def test_stated_debts_group_into_the_forms_four_sections() -> None:
    part_ii = build_part_ii((
        Liability(id="c", period_id="p", kind=LiabilityKind.OTHER,
                  description="Child support", balance=Decimal("100")),
        Liability(id="b", period_id="p", kind=LiabilityKind.LOANS,
                  description="Wells Fargo auto", balance=Decimal("4500")),
        Liability(id="a", period_id="p", kind=LiabilityKind.CREDIT_CARDS,
                  description="Chase Sapphire", balance=Decimal("1200"))))

    assert part_ii.total == Decimal("5800")
    sections = {section.title: section for section in part_ii.sections()}
    assert list(sections) == ["A. Loans", "B. Credit Cards",
                              "C. Judgments/Liens", "D. Other"]
    assert sections["A. Loans"].total == Decimal("4500")
    assert [line.description for line in sections["A. Loans"].lines] == \
        ["Wells Fargo auto"]
    assert sections["C. Judgments/Liens"].total == Decimal("0")
    assert sections["D. Other"].total == Decimal("100")


def test_liabilities_never_enter_the_summary_or_the_residual() -> None:
    """The form states debts without deducting them — Part II is not in the identity."""
    before = compute_report([], ReportInputs())
    after = compute_report([], ReportInputs(
        liabilities=(Liability(id="l", period_id="p", kind=LiabilityKind.LOANS,
                               description="Auto loan",
                               balance=Decimal("4500.00")),)))

    assert after.part_ii.total == Decimal("4500.00")
    assert after.summary == before.summary
    assert after.residual == before.residual
    assert after.reconciled is True


# --------------------------------------------------------------------------- #
# App: entering, removing, and answering
# --------------------------------------------------------------------------- #
def test_a_debt_is_stored_and_reported(any_store) -> None:
    _provider, settings = any_store
    with App(settings) as app:
        period_id = _case(app)
        app.add_liability(period_id, kind=LiabilityKind.CREDIT_CARDS,
                          description="Chase Sapphire 4321",
                          balance=Decimal("1200.00"))

        stored = app.list_liabilities(period_id)
        assert [(item.kind, item.description, item.balance) for item in stored] == \
            [(LiabilityKind.CREDIT_CARDS, "Chase Sapphire 4321",
              Decimal("1200.00"))]

        part_ii = app.build_report(period_id=period_id).part_ii
        assert part_ii.total == Decimal("1200.00")
        assert part_ii.answered is True


def test_a_liability_must_say_what_is_owed_and_whom_to(any_store) -> None:
    _provider, settings = any_store
    with App(settings) as app:
        period_id = _case(app)
        with pytest.raises(ValueError, match="needs a description"):
            app.add_liability(period_id, kind=LiabilityKind.LOANS,
                              description="   ", balance=Decimal("1"))
        with pytest.raises(ValueError, match="cannot be negative"):
            app.add_liability(period_id, kind=LiabilityKind.LOANS,
                              description="Auto loan", balance=Decimal("-1"))
        with pytest.raises(ValueError, match="unknown liability kind"):
            app.add_liability(period_id, kind="mortgage",
                              description="House", balance=Decimal("1"))


def test_the_same_debt_cannot_be_stated_twice(any_store) -> None:
    _provider, settings = any_store
    with App(settings) as app:
        period_id = _case(app)
        app.add_liability(period_id, kind=LiabilityKind.LOANS,
                          description="Auto loan", balance=Decimal("4500"))
        with pytest.raises(ValueError, match="already states"):
            app.add_liability(period_id, kind=LiabilityKind.LOANS,
                              description="Auto loan", balance=Decimal("4500"))
        # the same wording under a different section is a different row
        app.add_liability(period_id, kind=LiabilityKind.OTHER,
                          description="Auto loan", balance=Decimal("4500"))
        assert len(app.list_liabilities(period_id)) == 2


def test_confirming_none_while_a_debt_is_stated_is_refused(any_store) -> None:
    _provider, settings = any_store
    with App(settings) as app:
        period_id = _case(app)
        app.add_liability(period_id, kind=LiabilityKind.LOANS,
                          description="Auto loan", balance=Decimal("4500"))
        with pytest.raises(ValueError, match="remove them"):
            app.confirm_no_liabilities(period_id)


def test_confirming_none_stamps_the_period(any_store) -> None:
    _provider, settings = any_store
    with App(settings) as app:
        period_id = _case(app)
        period = app.confirm_no_liabilities(period_id, now=MOMENT)
        assert period.liabilities_reviewed_at == MOMENT

        payload = report_payload(app.build_report(period_id=period_id))
        part_ii = payload["part_ii"]
        assert part_ii["total"] == "0" and part_ii["answered"] is True
        assert part_ii["lines"] == []
        # SQLite hands a timestamp back without its offset, so the *date* is what
        # the report keeps — which is all a confirmation needs.
        assert part_ii["reviewed_at"].startswith(MOMENT.date().isoformat())


def test_adding_a_debt_reopens_a_confirmed_none(any_store) -> None:
    """The answer changed from "none" to "some"; the date that said otherwise goes."""
    _provider, settings = any_store
    with App(settings) as app:
        period_id = _case(app)
        app.confirm_no_liabilities(period_id, now=MOMENT)
        app.add_liability(period_id, kind=LiabilityKind.LOANS,
                          description="Auto loan", balance=Decimal("4500"))

        assert app.get_period(period_id).liabilities_reviewed_at is None
        assert app.build_report(period_id=period_id).part_ii.answered is True


def test_removing_the_last_debt_returns_the_section_to_unanswered(any_store) -> None:
    _provider, settings = any_store
    with App(settings) as app:
        period_id = _case(app)
        held = app.add_liability(period_id, kind=LiabilityKind.LOANS,
                                 description="Auto loan", balance=Decimal("4500"))
        app.remove_liability(period_id, held.id)

        assert app.list_liabilities(period_id) == []
        assert app.build_report(period_id=period_id).part_ii.answered is False


# --------------------------------------------------------------------------- #
# filing: an unanswered Part II is not a filed report
# --------------------------------------------------------------------------- #
def test_filing_refuses_a_part_ii_nobody_answered(any_store) -> None:
    _provider, settings = any_store
    with App(settings) as app:
        period_id = _case(app)
        with pytest.raises(ValueError, match="Part II has no answer"):
            app.report(period_id)
        assert app.list_snapshots(period_id) == []

        app.confirm_no_liabilities(period_id, now=MOMENT)
        snapshot = app.report(period_id, now=MOMENT)
        assert snapshot.payload["part_ii"]["answered"] is True


# --------------------------------------------------------------------------- #
# verify: the section is checked too
# --------------------------------------------------------------------------- #
def _filed(any_store, *, liabilities=(), reviewed_at=MOMENT) -> str:
    """A filed report for this store: returns its period id."""
    _provider, settings = any_store
    with App(settings) as app:
        period_id = _case(app)
        for item in liabilities:
            app.add_liability(period_id, kind=item.kind,
                              description=item.description, balance=item.balance)
        if reviewed_at is not None:
            app.confirm_no_liabilities(period_id, now=reviewed_at)
        app.report(period_id, now=MOMENT)
    return period_id


def _store_payload(provider, period_id: str, payload: dict) -> None:
    bad = ReportSnapshot(id=str(uuid.uuid4()), period_id=period_id,
                         created_at=datetime(2030, 1, 1, tzinfo=timezone.utc),
                         payload=payload, digest=report_digest(payload))
    with provider.unit_of_work() as uow:
        uow.snapshots.add(bad)
        uow.commit()


def test_verify_passes_a_answered_part_ii(any_store) -> None:
    provider, settings = any_store
    period_id = _filed(any_store)
    with App(settings) as app:
        result = app.verify(period_id)

    assert result.ok is True, result.failures


def test_verify_fails_a_report_whose_part_ii_was_never_answered(any_store) -> None:
    provider, settings = any_store
    period_id = _filed(any_store)
    payload = report_payload(App(settings).build_report(period_id=period_id))
    payload["part_ii"] = {"total": "0", "answered": False,
                          "reviewed_at": None, "lines": []}
    _store_payload(provider, period_id, payload)

    with App(settings) as app:
        result = app.verify(period_id)

    assert result.ok is False
    assert any("Part II was answered" in check.name for check in result.failures)


def test_verify_fails_a_part_ii_total_that_is_not_the_sum(any_store) -> None:
    provider, settings = any_store
    period_id = _filed(any_store)
    payload = report_payload(App(settings).build_report(period_id=period_id))
    payload["part_ii"]["lines"] = [{"kind": "loans", "description": "Auto loan",
                                    "balance": "4500.00"}]
    payload["part_ii"]["total"] = "1.00"          # corrupt the total
    _store_payload(provider, period_id, payload)

    with App(settings) as app:
        result = app.verify(period_id)

    assert result.ok is False
    assert any("Part II lines sum to the total" in check.name
               for check in result.failures)


def test_verify_fails_a_negative_debt(any_store) -> None:
    provider, settings = any_store
    period_id = _filed(any_store)
    payload = report_payload(App(settings).build_report(period_id=period_id))
    payload["part_ii"]["lines"] = [{"kind": "loans", "description": "Auto loan",
                                    "balance": "-4500.00"}]
    payload["part_ii"]["total"] = "-4500.00"
    _store_payload(provider, period_id, payload)

    with App(settings) as app:
        result = app.verify(period_id)

    assert result.ok is False
    assert any("not negative" in check.name for check in result.failures)


def test_a_snapshot_filed_before_part_two_existed_is_reported_not_crashed(
        any_store) -> None:
    """An immutable old snapshot still verifies; it fails the answer it never had.

    Snapshots are facts on record, so the verifier reads an older payload with the
    defaults the absent section means — a KeyError here would take the whole verify
    down instead of naming what is missing.
    """
    provider, settings = any_store
    period_id = _filed(any_store)
    payload = report_payload(App(settings).build_report(period_id=period_id))
    payload.pop("part_ii")
    for key in ("mortgage_beginning", "mortgage_ending"):
        payload["part_i"].pop(key)
    for line in payload["part_i"]["lines"]:
        for key in ("lender", "mortgage_beginning", "mortgage_ending"):
            line.pop(key)
    _store_payload(provider, period_id, payload)

    with App(settings) as app:
        result = app.verify(period_id)

    assert result.ok is False
    assert any("Part II was answered" in check.name for check in result.failures)


def test_the_store_forgets_nothing(any_store) -> None:
    """A round trip through the file keeps the kind, the wording and the cents."""
    provider, settings = any_store
    with App(settings) as app:
        period_id = _case(app)
        app.add_liability(period_id, kind=LiabilityKind.JUDGMENTS,
                          description="Judgment — Example Bank",
                          balance=Decimal("1234.56"), source="court order")
    with App(settings) as app:
        stored = app.list_liabilities(period_id)[0]
    assert stored.kind is LiabilityKind.JUDGMENTS
    assert stored.balance == Decimal("1234.56")
    assert stored.source == "court order"
