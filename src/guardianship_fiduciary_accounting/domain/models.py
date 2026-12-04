"""Provider-agnostic domain dataclasses.

These are the types the library API speaks. Storage providers map them onto
their own ORM/driver types; nothing here imports SQLAlchemy.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from .enums import AccountKind, IncomeClass, LiabilityKind, Provenance, TxType


@dataclass(frozen=True)
class Account:
    """A financial account **of the estate the report accounts for**.

    ``label`` is the identity: the name *the user* gives this account, unique
    within a case. Everything else is optional metadata — a user who only knows
    "my checking account" can leave the institution and last four blank.

    Every registered account is the ward's, so there is no ownership field: the
    registry *is* the case's estate (D30). A transfer to an account in it is an
    internal movement; a transfer anywhere else is money leaving the case, which is
    decided by whether the destination is registered **in that case** (see
    :mod:`..categorize.service`), not by anything stored here.
    """

    id: str
    label: str
    kind: AccountKind = AccountKind.OTHER
    institution: str | None = None
    number_last4: str | None = None
    name: str | None = None
    # The **case** this account belongs to. Every account is the case's, so the
    # registry is the case's estate (D30): a transfer to an account registered in
    # another case is money leaving *this* one.
    period_id: str | None = None

    @property
    def display_name(self) -> str:
        """What a report should print for this account: its name, else the label."""
        return self.name or self.label


@dataclass
class Transaction:
    """One ledger row.

    ``import_id`` names the statement read that produced it, when one did — which is
    what makes that read undoable, and what distinguishes a row that came off a
    statement from one entered by hand (``source="manual"``).
    """

    id: str
    account_id: str
    date: date
    amount: Decimal
    description: str
    source: str
    raw: dict[str, Any] | None = None
    external_id: str | None = None
    import_id: str | None = None


@dataclass(frozen=True)
class Categorization:
    """A classification for one transaction shape (income/expense/...)."""

    tx_type: TxType
    income_class: IncomeClass | None = None
    transfer_expense: bool = False
    payee: str | None = None
    purpose: str | None = None
    provenance: Provenance = Provenance.RULE
    confidence: float | None = None
    rationale: str | None = None


@dataclass(frozen=True)
class Decision:
    """The persisted categorization for a fingerprint **within a case** — the system
    of record.

    Labels are live immediately; ``edited_by``/``edited_at`` record a manual
    touch-up (there is no approval gate). A decision is keyed by ``(period_id,
    fingerprint)``: two cases never share a label (D30), even for an identical shape.
    """

    fingerprint: str
    categorization: Categorization
    edited_by: str | None = None
    edited_at: datetime | None = None
    period_id: str | None = None

    @property
    def edited(self) -> bool:
        return self.edited_by is not None and self.edited_at is not None


@dataclass(frozen=True)
class ProviderRun:
    id: str
    provider: str
    started_at: datetime
    proposed: int = 0
    accepted: int = 0
    finished_at: datetime | None = None
    notes: str | None = None


@dataclass(frozen=True)
class Period:
    id: str
    case_number: str
    court: str
    subject_name: str
    filer_name: str
    start_date: date
    end_date: date
    label: str | None = None
    # Where this case's *artifacts* are written (the workbook and document, Step 9).
    # A filesystem path, stored per case like the case's accounts are; ``None``
    # means the built-in default. It is the one machine-local value in the store.
    out_dir: str | None = None
    # What those artifacts are **named** (a base name, no extension): the render
    # writes ``<out_name>.ods`` and ``<out_name>.docx``. ``None`` keeps the backend's
    # own names. Machine-local, like ``out_dir``.
    out_name: str | None = None
    # When the filer answered Part II: "there are no liabilities". A zero that was
    # *assumed* is not the same report as a zero that was *confirmed*, and the
    # checklist can only tell them apart by this. ``None`` means the question is
    # still open; adding a liability row clears it again (the answer is now "some").
    liabilities_reviewed_at: datetime | None = None


@dataclass(frozen=True)
class Valuation:
    """A hand-entered Part I asset value from a statement.

    A real-estate row also carries its **mortgage**: the form's Part I.A has
    ``NAME OF LENDER`` and a beginning/ending ``BALANCE OF MORTGAGE`` beside the fair
    market values, and its instruction says to state indebtedness "but do not deduct
    when determining estimated fair market value". So the balances are reported on
    the asset's own row and never subtracted from ``beginning``/``ending`` — the
    estate is listed gross (D38).

    The three fields are ``None`` for every other asset: cash, brokerage and
    retirement accounts have no lender and no mortgage balance.
    """

    id: str
    period_id: str
    category: str
    beginning: Decimal
    ending: Decimal
    source: str | None = None
    account_id: str | None = None
    # Part I.A only: who lent against the property, and what was owed at each end.
    lender: str | None = None
    mortgage_beginning: Decimal | None = None
    mortgage_ending: Decimal | None = None


@dataclass(frozen=True)
class Liability:
    """One debt the report lists in Part II — entered, never derived.

    A liability is a **stated balance**, like a ``Valuation``: the ledger cannot
    sum it (a credit-card balance is not the net of the rows this engine imported),
    so it is an input the filer states and the report prints. ``description`` is the
    text the form asks for — the lender and loan, the card, the lien, or who is owed.

    Part II is informational: the form says to state indebtedness "but do not deduct
    when determining estimated fair market value", and its Summary has no liabilities
    line. So a liability never touches the Summary or the residual.
    """

    id: str
    period_id: str
    kind: LiabilityKind
    description: str
    balance: Decimal
    # Where the figure came from — a statement, a proposal, a person. Free text, as
    # on a valuation; it is provenance for a human reader, not a decision.
    source: str | None = None


@dataclass(frozen=True)
class Change:
    """One Part IV change in assets — entered, or proposed by the reconciler.

    The movements the ledger cannot show: a house sold, funds arriving from outside
    the estate, a market-value move. They were a YAML file beside the case (D16);
    they are rows now (D29), because the case's store is the database and the lines
    are captured in the filed snapshot anyway.
    """

    id: str
    period_id: str
    label: str
    amount: Decimal
    provenance: Provenance = Provenance.HUMAN
    # The endpoint that proposed it, when a model did; ``None`` when a person typed it.
    source: str | None = None
    created_at: datetime | None = None
    # The account this line explains **instead of** the calculated ``ending -
    # beginning`` line the engine would otherwise add for it. ``None`` for a free
    # amount (a sale, funds from outside the estate).
    account_id: str | None = None
    # A disposal's **sale price less selling costs** — the net proceeds. Part IV
    # prints it beside the line (the report's "SALES PRICE LESS SELLING COSTS"
    # column); the line's ``amount`` stays the increase/(decrease). ``None`` when the
    # line is not a sale.
    sale_price: Decimal | None = None


@dataclass(frozen=True)
class ReportSnapshot:
    """An immutable, filed computation of the report for a period."""

    id: str
    period_id: str
    created_at: datetime
    payload: dict[str, Any]
    digest: str


@dataclass(frozen=True)
class AuditEntry:
    at: datetime
    action: str
    entity: str
    id: int | None = None
    actor: str | None = None
    entity_id: str | None = None
    detail: dict[str, Any] | None = None
