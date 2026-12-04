"""Closed vocabularies used across the engine.

All are ``str`` enums so they serialise transparently to the database and to
JSON without a custom encoder.
"""
from __future__ import annotations

from enum import Enum


class AccountKind(str, Enum):
    """What an account is, which selects the labeling rules that apply.

    Real property, vehicles and valuables are **not** accounts — they have no
    statements and no account numbers. They belong to the report's asset list
    (Part I), which is where a house is entered, so there is deliberately no kind
    for them here.
    """

    CHECKING = "checking"
    SAVINGS = "savings"
    MONEY_MARKET = "money_market"
    BROKERAGE = "brokerage"
    RETIREMENT = "retirement"
    OTHER = "other"


class TxType(str, Enum):
    """The ``type`` column of the categorized sheets."""

    INCOME = "income"
    EXPENSE = "expense"
    TRANSFER = "transfer"
    NONE = "none"


class IncomeClass(str, Enum):
    """The ``income_class`` sub-type (income rows only)."""

    CHECK = "check"
    INTEREST = "interest"
    PENSION = "pension"
    REFUND = "refund"
    REIMBURSEMENT = "reimbursement"
    SOCIAL_SECURITY = "social security"
    DIVIDEND = "dividend"
    CAPITAL_GAIN = "capital gain"
    FLP = "flp"
    OTHER = "other"


class LiabilityKind(str, Enum):
    """Part II's four sections — what kind of debt a liability row is.

    The form's own grouping (A. Loans, B. Credit Cards, C. Judgments/Liens,
    D. Other), and nothing more: a mortgage is **not** here. The form says
    "debts owed, other than mortgage or liens", and a mortgage balance belongs
    beside its property in Part I.A (see ``Valuation``), never in Part II.
    """

    LOANS = "loans"
    CREDIT_CARDS = "credit_cards"
    JUDGMENTS = "judgments"
    OTHER = "other"


class Provenance(str, Enum):
    """Where a categorization came from — the determinism boundary."""

    RULE = "rule"
    PROVIDER = "provider"
    HUMAN = "human"
