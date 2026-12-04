"""Report Parts I–IV, derived from the categorized ledger and the entered inputs.

Nothing here is a golden total: each part is summed from its inputs, and the
whole thing is designed so the Summary must reconcile (see :mod:`.reconcile`).
The rendered form is described in ``templates/md-guardianship-annual/``.

Money is a :class:`~decimal.Decimal` throughout. Ledger income is positive and
ledger expenses are negative (the source statement's sign), so disbursement
amounts are presented as ``-sum(expenses)``.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Sequence

from ..domain import (Account, AccountKind, Categorization, IncomeClass,
                      Liability, LiabilityKind, Transaction, TxType, Valuation)
from .reconcile import required_changes, residual

ZERO = Decimal("0")

# Presentation order for income classes (the enum's definition order).
_INCOME_ORDER = {income_class: i for i, income_class in enumerate(IncomeClass)}

# Part II's four sections, in the form's own order, with the headings the report
# prints. One definition, used by the renderer and the document: the letters are
# the form's, not a renderer's invention.
LIABILITY_SECTIONS: tuple[tuple[LiabilityKind, str], ...] = (
    (LiabilityKind.LOANS, "A. Loans"),
    (LiabilityKind.CREDIT_CARDS, "B. Credit Cards"),
    (LiabilityKind.JUDGMENTS, "C. Judgments/Liens"),
    (LiabilityKind.OTHER, "D. Other"),
)
_LIABILITY_ORDER = {kind: i for i, (kind, _title) in enumerate(LIABILITY_SECTIONS)}

RESIDUAL_LABEL = "Residual — statement-date / rounding"


@dataclass(frozen=True)
class LedgerEntry:
    """One categorized transaction — the unit compute consumes."""

    account: Account
    transaction: Transaction
    categorization: Categorization


# ---- Part I — Assets ----------------------------------------------------------
@dataclass(frozen=True)
class AssetLine:
    """One asset row (from a statement value in the ``Valuation`` inputs).

    A real-estate row may also state its **mortgage** — the lender and the balance
    at each end of the period. Those are printed beside the fair market value and
    never subtracted from it (the form says to state indebtedness, not deduct it),
    so ``beginning``/``ending`` stay gross.
    """

    category: str
    beginning: Decimal
    ending: Decimal
    lender: str | None = None
    mortgage_beginning: Decimal | None = None
    mortgage_ending: Decimal | None = None

    @property
    def mortgaged(self) -> bool:
        """Whether this row states a mortgage at all."""
        return (self.lender is not None
                or self.mortgage_beginning is not None
                or self.mortgage_ending is not None)


@dataclass(frozen=True)
class PartI:
    lines: tuple[AssetLine, ...] = ()

    @property
    def beginning(self) -> Decimal:
        return sum((line.beginning for line in self.lines), ZERO)

    @property
    def ending(self) -> Decimal:
        return sum((line.ending for line in self.lines), ZERO)

    @property
    def mortgage_beginning(self) -> Decimal:
        """What the estate owed against its property at the start — **not** deducted."""
        return sum((line.mortgage_beginning for line in self.lines
                    if line.mortgage_beginning is not None), ZERO)

    @property
    def mortgage_ending(self) -> Decimal:
        """What the estate owed against its property at the end — **not** deducted."""
        return sum((line.mortgage_ending for line in self.lines
                    if line.mortgage_ending is not None), ZERO)

    @property
    def mortgaged(self) -> bool:
        """Whether any row states a mortgage (the report then prints the columns)."""
        return any(line.mortgaged for line in self.lines)


def build_part_i(valuations: Sequence[Valuation]) -> PartI:
    """Part I from the statement values (the only hand-entered asset figures)."""
    return PartI(tuple(
        AssetLine(category=v.category, beginning=v.beginning, ending=v.ending,
                  lender=v.lender, mortgage_beginning=v.mortgage_beginning,
                  mortgage_ending=v.mortgage_ending)
        for v in valuations))


# ---- Part II — Liabilities ---------------------------------------------------
@dataclass(frozen=True)
class LiabilityLine:
    """One debt the filer stated, from a Part II input row."""

    kind: LiabilityKind
    description: str
    balance: Decimal


@dataclass(frozen=True)
class LiabilitySection:
    """One of the form's four sections, and the rows that fall under it."""

    kind: LiabilityKind
    title: str
    lines: tuple[LiabilityLine, ...] = ()

    @property
    def total(self) -> Decimal:
        return sum((line.balance for line in self.lines), ZERO)


@dataclass(frozen=True)
class PartII:
    """Part II: debts owed, entered rather than summed from the ledger.

    ``reviewed_at`` is the filer's **answer** when there are no rows: Part II is the
    one section whose "none" has to be said out loud, because a zero nobody was asked
    about is not a finding. It never enters the Summary (the form says not to deduct
    indebtedness from the estate, and its Summary has no such line).
    """

    lines: tuple[LiabilityLine, ...] = ()
    reviewed_at: datetime | None = None

    @property
    def total(self) -> Decimal:
        return sum((line.balance for line in self.lines), ZERO)

    @property
    def answered(self) -> bool:
        """Whether the section has an answer: rows, or a confirmed "none"."""
        return bool(self.lines) or self.reviewed_at is not None

    def sections(self) -> tuple[LiabilitySection, ...]:
        """The four sections in the form's order — all of them, empty or not."""
        return tuple(
            LiabilitySection(kind=kind, title=title,
                             lines=tuple(line for line in self.lines
                                         if line.kind is kind))
            for kind, title in LIABILITY_SECTIONS)


def build_part_ii(liabilities: Sequence[Liability],
                  reviewed_at: datetime | None = None) -> PartII:
    """Part II from the period's stated liabilities.

    Sorted by section and then by description, never by insertion order: the report
    is a document, and two runs over the same rows have to print the same table.
    """
    lines = tuple(sorted(
        (LiabilityLine(kind=item.kind, description=item.description,
                       balance=item.balance)
         for item in liabilities),
        key=lambda line: (_LIABILITY_ORDER.get(line.kind, len(_LIABILITY_ORDER)),
                          line.description)))
    return PartII(lines=lines, reviewed_at=reviewed_at)


# ---- Part III — Income and Disbursements -------------------------------------
@dataclass(frozen=True)
class IncomeLine:
    income_class: IncomeClass
    amount: Decimal


@dataclass(frozen=True)
class DisbursementLine:
    account_id: str
    name: str
    amount: Decimal
    institution: str | None = None
    number_last4: str | None = None


@dataclass(frozen=True)
class PartIII:
    income: tuple[IncomeLine, ...] = ()
    disbursements: tuple[DisbursementLine, ...] = ()

    @property
    def income_total(self) -> Decimal:
        return sum((line.amount for line in self.income), ZERO)

    @property
    def disbursement_total(self) -> Decimal:
        return sum((line.amount for line in self.disbursements), ZERO)


def build_part_iii(ledger: Sequence[LedgerEntry]) -> PartIII:
    """Sum income by income class and expenses by account, from the ledger."""
    income_by_class: dict[IncomeClass, Decimal] = {}
    expense_by_account: dict[str, list] = {}

    for entry in ledger:
        categorization = entry.categorization
        if categorization.tx_type is TxType.INCOME:
            key = categorization.income_class or IncomeClass.OTHER
            income_by_class[key] = income_by_class.get(key, ZERO) + entry.transaction.amount
        elif categorization.tx_type is TxType.EXPENSE:
            account = entry.account
            bucket = expense_by_account.setdefault(account.id, [account, ZERO])
            bucket[1] += entry.transaction.amount

    income = tuple(
        IncomeLine(income_class=income_class, amount=amount)
        for income_class, amount in sorted(
            ((k, v) for k, v in income_by_class.items() if v != ZERO),
            key=lambda item: _INCOME_ORDER.get(item[0], len(_INCOME_ORDER))))

    disbursements = tuple(
        DisbursementLine(account_id=account.id, institution=account.institution,
                         number_last4=account.number_last4, name=account.display_name,
                         amount=-total)
        for account, total in sorted(expense_by_account.values(),
                                     key=lambda pair: pair[0].display_name))

    return PartIII(income=income, disbursements=disbursements)


# ---- Part IV — Changes in Assets ---------------------------------------------
# A Part IV line is one of three things, and the distinction is the point:
# * an **entered** amount, typed by a person or accepted from a proposal — a sale,
#   funds arriving from outside the estate;
# * an **asset** line, *calculated* from Part I as ``ending - beginning``, which is
#   how an investment going up or down is explained without anybody typing it;
# * the **residual**, the balancing figure, always derived.
ENTERED = "entered"
ASSET = "asset"
RESIDUAL = "residual"

# The kinds that hold investments, whose value moves with the market. Cash
# accounts need no calculated line: their movement is already income and
# disbursements, so a line for one would double-count it.
INVESTMENT_KINDS = (AccountKind.BROKERAGE, AccountKind.RETIREMENT)


@dataclass(frozen=True)
class ChangeLine:
    label: str
    amount: Decimal
    is_residual: bool = False
    # ``entered``, ``asset`` or ``residual`` — see the note above.
    kind: str = ENTERED
    # The account an entered line explains *instead of* the calculated one.
    account_id: str | None = None
    # A disposal's net proceeds (sale price less selling costs), when it is a sale.
    sale_price: Decimal | None = None


@dataclass(frozen=True)
class InvestmentMove:
    """An investment account's Part I movement — what its calculated line is made of."""

    account_id: str
    label: str
    beginning: Decimal
    ending: Decimal

    @property
    def change(self) -> Decimal:
        return self.ending - self.beginning


def investment_moves(accounts: Sequence[Account],
                     valuations: Sequence[Valuation]) -> tuple[InvestmentMove, ...]:
    """The calculated Part IV lines: one per **investment** with a Part I value.

    A brokerage or retirement account moves with the market, and that movement is
    not income and not a disbursement — so Part IV is the only place it can be
    shown, and it is shown without being typed. The link is the valuation's own
    ``account_id`` (set when the value was entered or read off a statement), never a
    guess from the category: a value filed under the wrong asset is worse than none.
    """
    kind_of = {account.id: account.kind for account in accounts}
    return tuple(
        InvestmentMove(account_id=valuation.account_id, label=valuation.category,
                       beginning=valuation.beginning, ending=valuation.ending)
        for valuation in valuations
        if valuation.account_id
        and kind_of.get(valuation.account_id) in INVESTMENT_KINDS)


@dataclass(frozen=True)
class PartIV:
    lines: tuple[ChangeLine, ...] = ()
    residual: Decimal = ZERO
    total: Decimal = ZERO


def build_part_iv(*, grand_beginning: Decimal, grand_ending: Decimal,
                  income_total: Decimal, disbursement_total: Decimal,
                  explained: Sequence[ChangeLine] = (),
                  investments: Sequence[InvestmentMove] = ()) -> PartIV:
    """Part IV: the calculated and entered changes, plus the balancing residual.

    The calculated lines come first — one per investment, ``ending - beginning``.
    An entered line that names an account (``account_id``) **replaces** that
    account's calculated line rather than adding to it: the filer is explaining the
    account their own way, and listing both would count the same movement twice.
    """
    explained = tuple(explained)
    claimed = {line.account_id for line in explained if line.account_id}
    calculated = tuple(
        ChangeLine(label=move.label, amount=move.change, kind=ASSET,
                   account_id=move.account_id)
        for move in investments if move.account_id not in claimed)
    all_explained = calculated + explained
    explained_total = sum((line.amount for line in all_explained), ZERO)
    bal = residual(beginning=grand_beginning, ending=grand_ending,
                   income=income_total, disbursements=disbursement_total,
                   explained_changes=explained_total)
    total = required_changes(beginning=grand_beginning, ending=grand_ending,
                             income=income_total, disbursements=disbursement_total)
    lines = all_explained + (ChangeLine(label=RESIDUAL_LABEL, amount=bal,
                                        is_residual=True, kind=RESIDUAL),)
    return PartIV(lines=lines, residual=bal, total=total)


@dataclass(frozen=True)
class ReportInputs:
    """The hand-entered report inputs: asset values, liabilities, changes.

    ``valuations`` are the Part I statement values; ``liabilities`` are the Part II
    debts (with ``liabilities_reviewed_at`` recording a confirmed "none");
    ``changes`` are the Part IV lines that are *not* derivable (external transfers in,
    a sale price); and ``investments`` are the calculated Part IV lines — one per
    investment account with a value — derived by :func:`investment_moves` from the
    first two.
    """

    valuations: tuple[Valuation, ...] = ()
    liabilities: tuple[Liability, ...] = ()
    liabilities_reviewed_at: datetime | None = None
    changes: tuple[ChangeLine, ...] = ()
    investments: tuple[InvestmentMove, ...] = ()

    @staticmethod
    def empty() -> "ReportInputs":
        return ReportInputs()
