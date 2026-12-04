"""Tests for the case checklist — the workflow as data (D22).

Two layers. The rules (which step gates which, and what `PARTIAL` means) are
tested on hand-built :class:`Facts`, so they need no database and no terminal. One
end-to-end test then checks that :meth:`App.workflow` reads the store correctly.
"""
from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import date, datetime, timezone
from decimal import Decimal

from guardianship_fiduciary_accounting.app import App
from guardianship_fiduciary_accounting.compute import RESIDUAL_TOLERANCE
from guardianship_fiduciary_accounting.domain import (Account, AccountKind,
                                                      Liability, LiabilityKind,
                                                      Period, Transaction,
                                                      Valuation)
from guardianship_fiduciary_accounting.workflow import (Facts, ORDER, State,
                                                        checklist, next_step,
                                                        progress, value_for)


# --------------------------------------------------------------------------- #
# builders
# --------------------------------------------------------------------------- #
def period(case: str = "C-00-FM-00-000000") -> Period:
    return Period(id=str(uuid.uuid4()), case_number=case, court="Example County",
                  subject_name="Jordan Example", filer_name="Alex Example",
                  start_date=date(2025, 9, 16), end_date=date(2026, 9, 16))


def account(label: str, *, last4: str | None = None,
            name: str | None = None) -> Account:
    return Account(id=str(uuid.uuid4()), label=label, kind=AccountKind.CHECKING,
                   number_last4=last4, name=name)


def valuation(category: str, *, account_id: str | None = None) -> Valuation:
    return Valuation(id=str(uuid.uuid4()), period_id="p", category=category,
                     beginning=Decimal("1"), ending=Decimal("2"),
                     account_id=account_id)


def transaction(account_id: str, description: str = "Interest Paid",
                amount: str = "0.29") -> Transaction:
    return Transaction(id=str(uuid.uuid4()), account_id=account_id,
                       date=date(2026, 1, 6), amount=Decimal(amount),
                       description=description, source="statement")


def by_key(steps) -> dict:
    return {step.key: step for step in steps}


def fully_done() -> Facts:
    """Facts for a case that has finished every step."""
    owned = account("Ally Checking", last4="0101")
    tx = transaction(owned.id)
    return Facts(
        periods=(period(),), accounts=(owned,),
        valuations=(valuation("Ally x0101", account_id=owned.id),),
        transactions=(tx,), unlabeled=(), changes=2, filed=True,
        reconciled=True, residual=Decimal("24.45"), rendered=True,
        liabilities_reviewed_at=datetime(2026, 10, 1, tzinfo=timezone.utc))


# --------------------------------------------------------------------------- #
# the rules
# --------------------------------------------------------------------------- #
def test_empty_case_offers_only_the_period() -> None:
    steps = checklist(Facts())
    assert tuple(step.key for step in steps) == ORDER
    state = by_key(steps)[ORDER[0]].state
    assert state is State.TODO
    # everything downstream is blocked, and each says what it is waiting on
    for key in ORDER[1:]:
        assert by_key(steps)[key].state is State.BLOCKED
        assert by_key(steps)[key].blocked_by is not None


def test_everything_blocked_points_at_its_predecessor() -> None:
    steps = by_key(checklist(Facts()))
    assert steps["accounts"].blocked_by == "period"
    assert steps["assets"].blocked_by == "accounts"
    # Part II needs only a case: its debts are stated, not derived from the estate.
    assert steps["liabilities"].blocked_by == "period"
    assert steps["statements"].blocked_by == "assets"
    assert steps["records"].blocked_by == "statements"
    assert steps["labels"].blocked_by == "records"
    assert steps["changes"].blocked_by == "labels"
    assert steps["reconcile"].blocked_by == "labels"
    assert steps["report"].blocked_by == "reconcile"
    assert steps["render"].blocked_by == "report"


def test_a_case_and_nothing_else() -> None:
    steps = by_key(checklist(Facts(periods=(period(),))))
    assert steps["period"].state is State.DONE
    assert steps["accounts"].state is State.TODO


def test_accounts_are_done_once_one_is_registered() -> None:
    facts = Facts(periods=(period(),), accounts=(account("Ally Checking"),))
    assert by_key(checklist(facts))["accounts"].state is State.DONE


def test_the_accounts_step_names_destinations_nobody_claims() -> None:
    # The registry is the estate, so a destination it does not claim is money
    # leaving — which is worth showing where the accounts are. It is said, not
    # enforced: not registering somebody else's account is a legitimate answer,
    # and a destination you *forgot* shows up as a residual the wrong size.
    held = account("Ally Checking", last4="0101")
    facts = Facts(periods=(period(),), accounts=(held,),
                  transactions=(transaction(
                      held.id,
                      "Internet transfer to Savings account XXXXXX0505"),))
    step = by_key(checklist(facts))["accounts"]
    assert step.state is State.DONE
    assert "0505" in step.detail and "not registered" in step.detail


def test_a_destination_the_estate_holds_is_not_named() -> None:
    held = account("Ally Checking", last4="0101")
    savings = account("Ally Savings", last4="0202")
    facts = Facts(periods=(period(),), accounts=(held, savings),
                  transactions=(transaction(
                      held.id,
                      "Internet transfer to Savings account XXXXXX0202"),))
    assert "not registered" not in by_key(checklist(facts))["accounts"].detail


def test_every_registered_account_needs_a_value() -> None:
    first = account("Ally Checking", last4="0101")
    second = account("Vanguard", last4="0404")
    facts = Facts(periods=(period(),), accounts=(first, second),
                  valuations=(valuation("Cash", account_id=first.id),))
    step = by_key(checklist(facts))["assets"]
    assert step.state is State.PARTIAL
    assert (step.done, step.total) == (1, 2)


def test_all_accounts_valued_is_done() -> None:
    owned = account("Ally Checking", last4="0101")
    facts = Facts(periods=(period(),), accounts=(owned,),
                  valuations=(valuation("Cash", account_id=owned.id),))
    assert by_key(checklist(facts))["assets"].state is State.DONE


def test_the_assets_line_counts_accounts_and_names_other_assets() -> None:
    # The mark is the registry (every account valued); a house entered with no
    # account is an optional extra, and the line says so without the count
    # disagreeing with the mark.
    first = account("Ally Checking", last4="0101")
    second = account("Vanguard", last4="0404")
    house = valuation("A. Real estate — 662 Example St")      # no account
    facts = Facts(periods=(period(),), accounts=(first, second),
                  valuations=(valuation("Cash", account_id=first.id),
                              valuation("Funds", account_id=second.id), house))
    step = by_key(checklist(facts))["assets"]
    assert step.state is State.DONE
    assert step.detail == "2 of 2 accounts valued · 1 other asset (optional)"


def test_the_assets_partial_line_still_names_the_other_assets() -> None:
    first = account("Ally Checking", last4="0101")
    second = account("Vanguard", last4="0404")
    facts = Facts(periods=(period(),), accounts=(first, second),
                  valuations=(valuation("Cash", account_id=first.id),
                              valuation("A. Real estate — 662 Example St")))
    step = by_key(checklist(facts))["assets"]
    assert step.state is State.PARTIAL
    assert (step.done, step.total) == (1, 2)
    assert step.detail == "1 of 2 accounts valued · 1 other asset (optional)"


def test_a_value_links_by_account_id_label_or_last_four() -> None:
    held = account("Fidelity Retirement", last4="0909", name="Rollover IRA")
    assert value_for(held, [valuation("x", account_id=held.id)]) is not None
    assert value_for(held, [valuation("D. Cash — x0909")]) is not None
    assert value_for(held, [valuation("Fidelity Retirement (IRA)")]) is not None
    assert value_for(held, [valuation("Rollover IRA")]) is not None


def test_a_value_that_merely_looks_similar_does_not_link() -> None:
    # No fuzzy matching: a guess here files a value under the wrong asset.
    held = account("Fidelity Retirement", last4="0909")
    assert value_for(held, [valuation("Fidelity Investments, other account")]) is None
    assert value_for(held, [valuation("Cash")]) is None


# --------------------------------------------------------------------------- #
# Part II — a section that has to be answered
# --------------------------------------------------------------------------- #
def test_part_ii_is_a_question_until_it_is_answered() -> None:
    facts = Facts(periods=(period(),), accounts=(account("Ally"),))
    step = by_key(checklist(facts))["liabilities"]
    assert step.state is State.TODO
    assert "confirm there are none" in step.detail


def test_a_stated_debt_finishes_the_part_ii_step() -> None:
    facts = Facts(periods=(period(),), liabilities=(
        Liability(id="l1", period_id="p", kind=LiabilityKind.LOANS,
                  description="Wells Fargo auto", balance=Decimal("4500")),))
    step = by_key(checklist(facts))["liabilities"]
    assert step.state is State.DONE
    assert step.detail == "1 liability · total 4,500.00"


def test_a_confirmed_none_finishes_the_part_ii_step_with_its_date() -> None:
    facts = Facts(periods=(period(),),
                  liabilities_reviewed_at=datetime(2026, 10, 20,
                                                   tzinfo=timezone.utc))
    step = by_key(checklist(facts))["liabilities"]
    assert step.state is State.DONE
    assert step.detail == "none reported — confirmed 2026-10-20"


def test_part_ii_never_blocks_the_pipeline() -> None:
    """An unanswered section is a filing problem, not a reason to stop working."""
    owned = account("Ally Checking")
    facts = Facts(periods=(period(),), accounts=(owned,),
                  valuations=(valuation("Ally Checking"),),
                  transactions=(transaction(owned.id),))
    steps = by_key(checklist(facts))
    assert steps["liabilities"].state is State.TODO
    assert steps["statements"].state is State.DONE


def test_statements_names_the_accounts_with_no_rows() -> None:
    owned = account("Ally Checking")
    quiet = account("Vanguard")
    facts = Facts(periods=(period(),), accounts=(owned, quiet),
                  valuations=(valuation("Ally Checking"),
                              valuation("Vanguard")),
                  transactions=(transaction(owned.id),))
    step = by_key(checklist(facts))["statements"]
    assert step.state is State.DONE          # not an error — just said
    assert "Vanguard" in step.detail


def test_the_records_step_is_ready_once_there_are_rows() -> None:
    # A *place*, not a task: nothing to complete, so it is ready as soon as there is
    # something to look at — and it says how much. Before the statements, it waits on
    # them like any other step.
    held = account("Ally Checking", last4="0101")
    empty = Facts(periods=(period(),), accounts=(held,),
                  valuations=(valuation("Ally Checking"),))
    assert by_key(checklist(empty))["records"].state is State.BLOCKED
    assert by_key(checklist(empty))["records"].blocked_by == "statements"

    with_rows = replace(empty, transactions=(transaction(held.id),
                                             transaction(held.id, "KOHLS")))
    step = by_key(checklist(with_rows))["records"]
    assert step.state is State.DONE
    assert step.detail == "2 rows in 1 account"


def test_labels_partial_counts_decided_rows() -> None:
    owned = account("Ally Checking")
    rows = (transaction(owned.id), transaction(owned.id, "KOHLS"))
    facts = Facts(periods=(period(),), accounts=(owned,),
                  valuations=(valuation("Ally Checking"),),
                  transactions=rows, unlabeled=rows[:1],)
    step = by_key(checklist(facts))["labels"]
    assert step.state is State.PARTIAL
    assert (step.done, step.total) == (1, 2)
    # two rows here make two shapes, and the line carries both numbers: the review
    # list's size and how much of the ledger stands behind it
    assert step.detail == "2 labels · 1 of 2 rows decided"


def test_rows_of_one_shape_are_one_label_to_review() -> None:
    """The step reviews shapes: three identical rows are one decision, not three."""
    owned = account("Ally Checking")
    rows = tuple(transaction(owned.id, "KOHLS #1043") for _ in range(3))
    facts = Facts(periods=(period(),), accounts=(owned,),
                  valuations=(valuation("Ally Checking"),),
                  transactions=rows, unlabeled=rows)
    step = by_key(checklist(facts))["labels"]
    assert step.detail == "1 label · 0 of 3 rows decided"
    # the progress the sidebar shows still counts rows: that is what the report needs
    assert (step.done, step.total) == (0, 3)


def test_a_row_on_an_account_that_is_not_registered_makes_no_shape() -> None:
    """No account, no *kind*, so the row cannot have a shape — and is not counted."""
    owned = account("Ally Checking")
    orphan = transaction("an-account-nobody-registered")
    facts = Facts(periods=(period(),), accounts=(owned,),
                  valuations=(valuation("Ally Checking"),),
                  transactions=(transaction(owned.id), orphan), unlabeled=())
    step = by_key(checklist(facts))["labels"]
    assert step.detail == "1 label · 2 of 2 rows decided"


def test_changes_is_done_without_lines_when_the_residual_is_small() -> None:
    owned = account("Ally Checking")
    facts = Facts(periods=(period(),), accounts=(owned,),
                  valuations=(valuation("Ally Checking"),),
                  transactions=(transaction(owned.id),),
                  changes=0, filed=True, reconciled=True,
                  residual=RESIDUAL_TOLERANCE / 4)
    assert by_key(checklist(facts))["changes"].state is State.DONE


def test_changes_stays_open_when_the_residual_is_large() -> None:
    """A place to fix the residual, not a gate: the Summary step is the gate."""
    owned = account("Ally Checking")
    facts = Facts(periods=(period(),), accounts=(owned,),
                  valuations=(valuation("Ally Checking"),),
                  transactions=(transaction(owned.id),),
                  changes=0, filed=False, residual=Decimal("1500"))
    step = by_key(checklist(facts))["changes"]
    assert step.state is State.PARTIAL
    assert "needs explaining" in step.detail


def test_the_summary_reconciliation_is_done_when_the_residual_is_within_tolerance() -> None:
    step = by_key(checklist(fully_done()))["reconcile"]
    assert step.state is State.DONE
    assert step.title == "Summary reconciliation"
    assert "residual 24.45" in step.detail


def test_the_summary_reconciliation_is_open_when_it_does_not_tie() -> None:
    facts = replace(fully_done(), reconciled=False, residual=Decimal("1500"))
    step = by_key(checklist(facts))["reconcile"]
    assert step.state is State.PARTIAL
    assert "does not tie" in step.detail
    assert "1500" in step.detail


def test_the_report_waits_for_the_summary_to_tie() -> None:
    """Filing requires it, so the step is blocked rather than merely unfinished."""
    facts = replace(fully_done(), reconciled=False, residual=Decimal("1500"))
    step = by_key(checklist(facts))["report"]
    assert step.state is State.BLOCKED
    assert step.blocked_by == "reconcile"


def test_a_report_that_does_not_reconcile_is_partial() -> None:
    step = by_key(checklist(replace(fully_done(), reconciled=False)))["report"]
    assert step.state is State.PARTIAL
    assert "does not reconcile" in step.detail


def test_the_report_line_names_the_snapshot_on_file() -> None:
    filed = replace(fully_done(), filed_at=datetime(2026, 10, 16, 14, 3))
    step = by_key(checklist(filed))["report"]
    assert step.state is State.DONE
    assert step.detail == "filed 2026-10-16 · reconciles"


def test_a_filed_report_with_no_moment_still_reads_plainly() -> None:
    # ``fully_done`` files without a moment; the line must not print "None".
    assert by_key(checklist(fully_done()))["report"].detail == "filed and reconciles"


def test_a_finished_case_has_every_step_done() -> None:
    steps = checklist(fully_done())
    assert all(step.state is State.DONE for step in steps), [
        (step.key, step.state) for step in steps]
    assert progress(steps) == (len(ORDER), len(ORDER))
    assert next_step(steps) is None


def test_next_step_is_the_first_open_one() -> None:
    # one account registered makes Accounts done, so the assets are next
    facts = Facts(periods=(period(),), accounts=(account("Ally"),))
    step = next_step(checklist(facts))
    assert step is not None and step.key == "assets"


def test_the_residual_is_shown_to_the_cent() -> None:
    # The reference workbook stores floats, so 24.45 can arrive as
    # 24.45000000001; the checklist must not print that.
    facts = replace(fully_done(), residual=Decimal("24.45000000001"))
    step = by_key(checklist(facts))["changes"]
    assert "residual 24.45" in step.detail


# --------------------------------------------------------------------------- #
# reading the store
# --------------------------------------------------------------------------- #
def test_app_workflow_reflects_the_store(any_store) -> None:
    provider, settings = any_store
    with App(settings) as app:
        reporting = app.add_period(
            case_number="C-1", court="Example County", subject_name="Jordan",
            filer_name="Alex", start_date=date(2025, 9, 16),
            end_date=date(2026, 9, 16))
        held = app.add_account(reporting.id, "Ally Checking",
                               kind=AccountKind.CHECKING, number_last4="0101")
        app.add_asset_value(reporting.id, category="B. Cash — Ally x0101",
                            beginning=Decimal("14280"), ending=Decimal("2565.61"))
        with provider.unit_of_work() as uow:
            uow.transactions.add_many([transaction(held.id)])
            uow.commit()

        before = by_key(app.workflow(reporting.id))
        assert before["period"].state is State.DONE
        assert before["accounts"].state is State.DONE
        assert before["assets"].state is State.DONE
        assert before["statements"].state is State.DONE
        assert before["labels"].state is State.PARTIAL      # nothing decided yet
        # the case does not tie yet (14280 -> 2565.61 with nothing explaining it),
        # so the Summary is open and filing waits on it
        assert before["reconcile"].state is State.PARTIAL
        assert before["report"].state is State.BLOCKED

        app.categorize(reporting.id)
        after = by_key(app.workflow(reporting.id))
        assert after["labels"].state is State.DONE
        assert after["labels"].detail == "1 label · 1 of 1 row decided"
        assert after["report"].state is State.BLOCKED
        assert after["render"].state is State.BLOCKED
