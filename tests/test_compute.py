"""Phase 3 — the report computation must derive every figure and reconcile."""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from guardianship_fiduciary_accounting.compute import (ChangeLine, LedgerEntry,
                                                       ReportInputs, build_part_i,
                                                       build_part_iii,
                                                       build_part_iv,
                                                       candidate_changes,
                                                       compute_report,
                                                       investment_moves,
                                                       required_changes,
                                                       within_tolerance)
from guardianship_fiduciary_accounting.domain import (Account, AccountKind,
                                                      Categorization, IncomeClass,
                                                      Transaction, TxType,
                                                      Valuation)

DAY = date(2026, 1, 6)


def _account(name: str, kind: AccountKind = AccountKind.CHECKING) -> Account:
    return Account(id=str(uuid.uuid4()), label="Ally x0101", institution="Ally Bank",
                   number_last4="0101", kind=kind, name=name)


def _entry(account: Account, amount: str, tx_type: TxType,
           income_class: IncomeClass | None = None) -> LedgerEntry:
    transaction = Transaction(id=str(uuid.uuid4()), account_id=account.id,
                              date=DAY, amount=Decimal(amount),
                              description="test", source="statement")
    categorization = Categorization(tx_type=tx_type, income_class=income_class)
    return LedgerEntry(account=account, transaction=transaction,
                       categorization=categorization)


def _valuation(category: str, beginning: str, ending: str) -> Valuation:
    return Valuation(id=str(uuid.uuid4()), period_id="p", category=category,
                     beginning=Decimal(beginning), ending=Decimal(ending))


def test_part_i_totals_are_the_sum_of_the_asset_lines() -> None:
    part_i = build_part_i([_valuation("Cash x0101", "1000", "1100"),
                           _valuation("Vanguard x0404", "5000", "5500")])
    assert part_i.beginning == Decimal("6000")
    assert part_i.ending == Decimal("6600")


def test_part_iii_sums_income_by_class_and_disbursements_by_account() -> None:
    checking = _account("Example")
    savings = _account("Jordan Example", AccountKind.SAVINGS)
    brokerage = _account("Example", AccountKind.BROKERAGE)

    ledger = [
        _entry(checking, "1000", TxType.INCOME, IncomeClass.PENSION),
        _entry(checking, "5", TxType.INCOME, IncomeClass.INTEREST),
        _entry(checking, "-200", TxType.EXPENSE),
        _entry(savings, "-30", TxType.EXPENSE),
        _entry(brokerage, "50", TxType.INCOME, IncomeClass.DIVIDEND),
    ]

    part_iii = build_part_iii(ledger)

    assert part_iii.income_total == Decimal("1055")
    assert [(line.income_class, line.amount) for line in part_iii.income] == [
        (IncomeClass.INTEREST, Decimal("5")),
        (IncomeClass.PENSION, Decimal("1000")),
        (IncomeClass.DIVIDEND, Decimal("50")),
    ]
    # expenses are stored negative but presented positive, one line per account
    assert [(line.name, line.amount) for line in part_iii.disbursements] == [
        ("Example", Decimal("200")),
        ("Jordan Example", Decimal("30")),
    ]
    assert part_iii.disbursement_total == Decimal("230")


def test_report_ties_and_residual_is_within_tolerance() -> None:
    checking = _account("Example")
    brokerage = _account("Example", AccountKind.BROKERAGE)
    ledger = [
        _entry(checking, "200", TxType.INCOME, IncomeClass.PENSION),
        _entry(checking, "-150", TxType.EXPENSE),
        _entry(brokerage, "50", TxType.INCOME, IncomeClass.DIVIDEND),
    ]
    inputs = ReportInputs(
        valuations=(_valuation("Cash x0101", "1000", "1100"),
                    _valuation("Vanguard x0404", "5000", "5500")),
        changes=(ChangeLine("Brokerage inflows", Decimal("480")),))

    report = compute_report(ledger, inputs)

    # beginning 6000 + income 250 - disb 150 + changes 500 == ending 6600
    assert report.summary.difference == Decimal("0")
    assert report.part_iv.total == Decimal("500")
    assert report.residual == Decimal("20")
    assert report.reconciled is True
    assert report.part_iv.lines[-1].is_residual is True


def test_report_is_not_reconciled_when_the_residual_is_too_large() -> None:
    checking = _account("Example")
    ledger = [_entry(checking, "200", TxType.INCOME, IncomeClass.PENSION)]
    inputs = ReportInputs(
        valuations=(_valuation("Cash x0101", "1000", "1500"),),
        changes=())                      # nothing explained -> residual absorbs it all

    report = compute_report(ledger, inputs)

    assert report.summary.difference == Decimal("0")     # identity still holds
    assert report.residual == Decimal("300")             # 1500 - 1000 - 200
    assert report.reconciled is False


def test_required_changes_and_tolerance() -> None:
    assert required_changes(beginning=Decimal("6000"), ending=Decimal("6600"),
                            income=Decimal("250"),
                            disbursements=Decimal("150")) == Decimal("500")
    assert within_tolerance(Decimal("100")) is True
    assert within_tolerance(Decimal("-100")) is True
    assert within_tolerance(Decimal("100.01")) is False


# --------------------------------------------------------------------------- #
# Part IV's calculated lines (an investment going up or down)
# --------------------------------------------------------------------------- #
def _linked(account: Account, category: str, beginning: str,
            ending: str) -> Valuation:
    return Valuation(id=str(uuid.uuid4()), period_id="p", category=category,
                     beginning=Decimal(beginning), ending=Decimal(ending),
                     account_id=account.id)


def test_only_investment_accounts_get_a_calculated_change() -> None:
    """Cash movement is already income and disbursements; a line for one would
    count it twice. A brokerage or retirement account's movement is not, so it is
    the one Part IV has to show — and shows without being typed."""
    checking = _account("Example")
    brokerage = _account("Example", AccountKind.BROKERAGE)
    retirement = _account("Example", AccountKind.RETIREMENT)

    moves = investment_moves(
        [checking, brokerage, retirement],
        [_linked(checking, "Cash x0101", "1000", "1100"),
         _linked(brokerage, "Vanguard x0404", "5000", "5500"),
         _linked(retirement, "Fidelity", "9000", "9400")])

    assert [(move.label, move.change) for move in moves] == [
        ("Vanguard x0404", Decimal("500")), ("Fidelity", Decimal("400"))]


def test_a_calculated_line_is_derived_and_untouched_by_hand_entry() -> None:
    brokerage = _account("Example", AccountKind.BROKERAGE)
    moves = investment_moves([brokerage], [_linked(brokerage, "Vanguard", "5000",
                                                   "5500")])
    part_iv = build_part_iv(grand_beginning=Decimal("5000"),
                            grand_ending=Decimal("5500"), income_total=Decimal("0"),
                            disbursement_total=Decimal("0"), investments=moves)
    assert [(line.label, line.amount, line.kind) for line in part_iv.lines] == [
        ("Vanguard", Decimal("500"), "asset"),
        ("Residual — statement-date / rounding", Decimal("0"), "residual")]
    assert part_iv.residual == Decimal("0")
    assert part_iv.total == Decimal("500")


def test_a_line_naming_an_account_replaces_its_calculated_change() -> None:
    """The filer explaining an account their own way must not have the same
    movement listed — and counted — twice."""
    brokerage = _account("Example", AccountKind.BROKERAGE)
    moves = investment_moves([brokerage], [_linked(brokerage, "Vanguard", "5000",
                                                   "5500")])
    part_iv = build_part_iv(
        grand_beginning=Decimal("5000"), grand_ending=Decimal("5500"),
        income_total=Decimal("0"), disbursement_total=Decimal("0"),
        explained=(ChangeLine("Funds transferred in", Decimal("500"),
                              account_id=brokerage.id),),
        investments=moves)
    assert [line.label for line in part_iv.lines] == [
        "Funds transferred in", "Residual — statement-date / rounding"]
    assert part_iv.total == Decimal("500")


# --------------------------------------------------------------------------- #
# candidate Part IV lines — the engine's half of reconciling
# --------------------------------------------------------------------------- #
def test_candidate_changes_are_the_accountless_assets_movement() -> None:
    """An asset with no account gets no calculated line, so the engine offers it.

    The reconciler confirms a figure the engine derived instead of inventing one.
    """
    checking = _account("Example")
    valuations = (
        _valuation("Real estate", "15000", "0"),                 # no account
        _linked(checking, "Cash x0101", "1000", "1100"),         # has an account
    )
    assert [(c.label, c.amount) for c in candidate_changes(valuations=valuations)] \
        == [("Real estate", Decimal("-15000"))]


def test_a_candidate_already_explained_is_left_out() -> None:
    valuations = (_valuation("Real estate", "15000", "0"),)
    assert candidate_changes(valuations=valuations) != ()
    assert candidate_changes(valuations=valuations,
                             explained=["Real estate sold"]) == ()
