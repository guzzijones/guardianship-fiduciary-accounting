"""Unit tests for the deterministic rule provider (no database)."""
from __future__ import annotations

from decimal import Decimal

import pytest

from guardianship_fiduciary_accounting.categorize import Rule, RulesProvider, TxContext
from guardianship_fiduciary_accounting.categorize.rules import load_rules
from guardianship_fiduciary_accounting.domain import IncomeClass, Provenance, TxType

PROVIDER = RulesProvider()


def ctx(desc: str, amount: str, kind: str = "checking",
        registered: bool = False) -> TxContext:
    """A context; ``registered`` says whether the counterparty is one of ours."""
    return TxContext(description=desc, amount=Decimal(amount),
                     account_kind=kind, counterparty_registered=registered)


# (description, amount, account kind, counterparty registered, expected type,
#  expected income_class, expected transfer_expense)
CASES = [
    ("Interest Paid", "0.29", "checking", False, TxType.INCOME, IncomeClass.INTEREST, False),
    ("SSA  TREAS 310 XXSOC SEC N1*GD*ALEX EXAMPLE", "2892.50", "checking", None,
     TxType.INCOME, IncomeClass.SOCIAL_SECURITY, False),
    ("FIDELITY AND GUA 12345", "1000.00", "checking", None,
     TxType.INCOME, IncomeClass.PENSION, False),
    # a destination nobody registered is money leaving the estate
    ("Internet transfer to Savings account XXXXXX0505", "-3500.00", "checking",
     False, TxType.EXPENSE, None, True),
    # ...and one that is registered is the estate moving its own money
    ("Internet transfer to Money Market Savings account XXXXXX0303", "-1000.00",
     "savings", True, TxType.TRANSFER, None, False),
    ("VANGUARD SELL INVESTMENT", "5000.00", "checking", None,
     TxType.TRANSFER, None, False),
    ("Internet transfer from Savings account XXXXXX0505", "3000.00", "savings",
     False, TxType.TRANSFER, None, False),
    ("BlackBear Sports TV 10755 SAN DIEGO, CA", "-26.99", "checking", None,
     TxType.EXPENSE, None, False),
    ("Some Unknown Merchant Credit", "12.00", "checking", None,
     TxType.INCOME, IncomeClass.REFUND, False),
    ("EXAMPLE FAMILY LIMITED PARTNERS", "2000.00", "savings", None,
     TxType.INCOME, IncomeClass.FLP, False),
    ("ECHECK DEPOSIT 1234", "100.00", "checking", None,
     TxType.INCOME, IncomeClass.CHECK, False),
    ("ATM FEE REIMBURSEMENT", "5.00", "checking", None,
     TxType.INCOME, IncomeClass.REIMBURSEMENT, False),
    ("Reinvestment", "-258.50", "brokerage", False, TxType.NONE, None, False),
    ("Dividend", "258.50", "brokerage", None,
     TxType.INCOME, IncomeClass.DIVIDEND, False),
    ("Withdrawal", "-1000.00", "brokerage", False, TxType.TRANSFER, None, False),
    ("Transfer (incoming)", "36000.00", "brokerage", False, TxType.TRANSFER, None, False),
]


@pytest.mark.parametrize(
    "desc,amount,kind,registered,exp_type,exp_income,exp_transfer", CASES)
def test_rule_classification(desc, amount, kind, registered, exp_type,
                             exp_income, exp_transfer) -> None:
    result = PROVIDER.propose(ctx(desc, amount, kind, registered))
    assert result.tx_type is exp_type
    assert result.income_class is exp_income
    assert result.transfer_expense is exp_transfer
    assert result.provenance is Provenance.RULE


def test_unknown_tail_is_low_confidence() -> None:
    expense = PROVIDER.propose(ctx("BlackBear Sports TV SAN DIEGO, CA", "-26.99"))
    deposit = PROVIDER.propose(ctx("Some Unknown Merchant Credit", "12.00"))
    assert expense.confidence == 0.5 and "review" in (expense.rationale or "")
    assert deposit.confidence == 0.3 and "review" in (deposit.rationale or "")


def test_provider_is_deterministic() -> None:
    sample = ctx("Internet transfer to Savings account XXXXXX0505", "-3500.00", "checking", "dependent")
    assert PROVIDER.propose(sample) == PROVIDER.propose(sample)


def test_load_rules_from_yaml_overrides_defaults(tmp_path) -> None:
    path = tmp_path / "rules.yaml"
    path.write_text(
        "rules:\n"
        "  - name: costco\n"
        "    contains: [COSTCO]\n"
        "    type: expense\n"
        "    payee: Costco Wholesale\n")
    provider = RulesProvider(load_rules(path))
    result = provider.propose(ctx("COSTCO WHSE #1234", "-150.00"))
    assert result.tx_type is TxType.EXPENSE
    assert result.payee == "Costco Wholesale"


def test_load_rules_returns_rule_objects(tmp_path) -> None:
    path = tmp_path / "rules.yaml"
    path.write_text("rules: []\n")
    assert load_rules(path) == ()
