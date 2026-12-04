"""The reusable pieces of the terminal surface: the pure translators.

Form values → a :class:`LabelEdit` or a :class:`LabelFilter`, and how a filter
reads on the status line. Pure, so no terminal is needed; the screens themselves
are driven in ``test_application``.
"""
from __future__ import annotations

import asyncio
import uuid
from datetime import date
from decimal import Decimal

import pytest

from guardianship_fiduciary_accounting.app import App, LabelFilter
from guardianship_fiduciary_accounting.categorize import (SORT_MOST_ROWS,
                                                          SORT_SHAKIEST)
from guardianship_fiduciary_accounting.domain import (Account, AccountKind,
                                                      Categorization, Decision,
                                                      Provenance,
                                                      Transaction, TxType)
from guardianship_fiduciary_accounting.tui import (ANY, NO_INCOME_CLASS,
                                                   describe_filter,
                                                   describe_record_filter,
                                                   edit_from, filter_from,
                                                   record_edit_from,
                                                   record_filter_from)

EXPENSE = Categorization(tx_type=TxType.EXPENSE, provenance=Provenance.RULE,
                         confidence=0.5)


# --------------------------------------------------------------------------- #
# form values -> what the app is asked to do
# --------------------------------------------------------------------------- #
def _form(**overrides):
    values = {"type": "expense", "income_class": NO_INCOME_CLASS, "payee": "",
              "purpose": "", "transfer_expense": False}
    values.update(overrides)
    return values


def test_saving_a_label_unchanged_records_nothing() -> None:
    assert edit_from(EXPENSE, _form()).is_empty


def test_only_the_fields_that_changed_are_sent() -> None:
    edit = edit_from(EXPENSE, _form(type="transfer"))
    assert not edit.is_empty
    assert edit.overrides() == {"type": "transfer", "income_class": None,
                                "payee": None, "purpose": None,
                                "transfer_expense": None}


def test_a_payee_is_added_and_whitespace_is_trimmed() -> None:
    assert edit_from(EXPENSE, _form(payee="  Kohl's  ")).payee == "Kohl's"


def test_clearing_a_field_uses_the_empty_string_the_cli_uses() -> None:
    current = Categorization(tx_type=TxType.EXPENSE, provenance=Provenance.RULE,
                             payee="Kohl's", purpose="clothes",
                             income_class=None, confidence=0.5)
    edit = edit_from(current, _form(payee="", purpose=""))
    assert edit.payee == "" and edit.purpose == ""


def test_an_income_class_can_be_set_and_cleared() -> None:
    income = Categorization(tx_type=TxType.INCOME, provenance=Provenance.RULE)
    assert edit_from(income, _form(type="income",
                                   income_class="pension")).income_class == "pension"
    assert edit_from(income, _form(type="income",
                                   income_class=NO_INCOME_CLASS
                                   )).income_class is None            # unchanged


def test_switching_a_type_away_from_income_clears_the_class() -> None:
    income = Categorization(tx_type=TxType.INCOME, provenance=Provenance.RULE,
                            income_class=None, confidence=0.9)
    with_class = Categorization(tx_type=TxType.INCOME, provenance=Provenance.RULE,
                                income_class=None, confidence=0.9)
    edit = edit_from(with_class, _form(type="expense", income_class=NO_INCOME_CLASS))
    assert edit.overrides()["type"] == "expense"
    assert edit.income_class is None                     # nothing to clear
    assert not edit_from(income, _form(type="expense")).is_empty


def test_the_transfer_expense_switch_is_tri_state() -> None:
    assert edit_from(EXPENSE, _form()).transfer_expense is None
    assert edit_from(EXPENSE, _form(transfer_expense=True)).transfer_expense is True
    already = Categorization(tx_type=TxType.EXPENSE, provenance=Provenance.RULE,
                             transfer_expense=True, confidence=0.5)
    assert edit_from(already, _form(transfer_expense=True)).transfer_expense is None
    assert edit_from(already, _form()).transfer_expense is False


def test_a_blank_filter_form_filters_nothing() -> None:
    assert filter_from({}) == LabelFilter()
    assert filter_from({"tx_type": ANY, "income_class": ANY}) == LabelFilter()


def test_the_filter_form_maps_every_field() -> None:
    assert filter_from({"tx_type": "income", "income_class": "pension",
                        "max_confidence": "0.80", "search": " Kohl ",
                        "edited": True}) == LabelFilter(
        tx_type="income", income_class="pension", max_confidence=0.8,
        search="Kohl", edited=True)


def test_the_filter_form_maps_the_shape_fields() -> None:
    """The kind a shape is keyed by, the rows it covers, and how it is ordered."""
    assert filter_from({"account_kind": "checking", "min_rows": "3",
                        "sort": SORT_MOST_ROWS}) == LabelFilter(
        account_kind="checking", min_rows=3, sort=SORT_MOST_ROWS)


def test_choosing_the_default_order_leaves_the_filter_canonical() -> None:
    """So a form left on the default is the same filter as no filter at all."""
    assert filter_from({"sort": SORT_SHAKIEST}) == LabelFilter()
    assert filter_from({"sort": ""}) == LabelFilter()


def test_a_row_count_below_one_is_refused_by_name() -> None:
    with pytest.raises(ValueError) as excinfo:
        filter_from({"min_rows": "0"})
    assert "less than one row" in str(excinfo.value)
    with pytest.raises(ValueError) as excinfo:
        filter_from({"min_rows": "several"})
    assert "not a whole number" in str(excinfo.value)


def test_a_nonsense_confidence_is_rejected() -> None:
    with pytest.raises(ValueError) as excinfo:
        filter_from({"max_confidence": "lots"})
    assert "not a number" in str(excinfo.value)


def test_the_status_line_describes_the_filters() -> None:
    assert describe_filter(LabelFilter()) == "all labels"
    described = describe_filter(LabelFilter(tx_type="transfer",
                                            max_confidence=0.8, edited=True))
    assert "type=transfer" in described
    assert "confidence<=0.80" in described
    assert "edited only" in described


def test_the_status_line_names_the_kind_the_rows_and_the_order() -> None:
    described = describe_filter(LabelFilter(account_kind="checking", min_rows=3,
                                            sort=SORT_MOST_ROWS))
    assert "kind=checking" in described
    assert "at least 3 rows" in described
    assert "ordered by most rows first" in described



# --------------------------------------------------------------------------- #
# the record translators: one field per column, blank meaning "do not constrain"
# --------------------------------------------------------------------------- #
def _record(date_=date(2026, 1, 6), amount="-88.10", description="KOHLS #1043",
            account="Ally Checking", source="model"):
    from guardianship_fiduciary_accounting.listing import record_row  # noqa: F401

    from guardianship_fiduciary_accounting.app import RecordItem
    from guardianship_fiduciary_accounting.domain import (Categorization,
                                                          Provenance, TxType)

    held = Account(id="a", label=account, kind=AccountKind.CHECKING)
    transaction = Transaction(id="t", account_id="a", date=date_, amount=Decimal(amount),
                              description=description, source=source)
    return RecordItem(
        transaction=transaction, account=held, fingerprint="fp",
        categorization=Categorization(tx_type=TxType.EXPENSE,
                                      payee="Kohl's", provenance=Provenance.RULE))


def test_a_blank_record_filter_form_constrains_nothing() -> None:
    picked = record_filter_from({})
    assert picked.is_empty
    assert describe_record_filter(picked) == "every record"


def test_the_record_filter_form_fills_every_column() -> None:
    picked = record_filter_from({
        "account": "Ally Savings", "date_from": "2026-01-01",
        "date_to": "3/31/2026", "amount_from": "-100", "amount_to": "(1.00)",
        "description": "kohls", "tx_type": "expense",
        "income_class": "interest", "payee": "Kohl", "source": "model",
        "shape": "abc123"})
    assert picked.account == "Ally Savings"
    assert (picked.date_from, picked.date_to) == (date(2026, 1, 1), date(2026, 3, 31))
    assert (picked.amount_from, picked.amount_to) == (Decimal("-100"),
                                                      Decimal("-1.00"))
    assert picked.tx_type == "expense" and picked.source == "model"
    assert picked.shape == "abc123"
    described = describe_record_filter(picked)
    assert "account=Ally Savings" in described and "description=kohls" in described
    assert "one shape" in described


def test_a_nonsense_record_filter_is_refused_by_field() -> None:
    with pytest.raises(ValueError) as exc:
        record_filter_from({"date_from": "sometime"})
    assert "date from" in str(exc.value)
    with pytest.raises(ValueError):
        record_filter_from({"amount_to": "lots"})


def _resolved(**written) -> dict:
    """What the record form dismisses: the values, already resolved.

    The same contract as the account form's — the form parses, so the diff is a
    plain comparison and cannot be fooled by ``"2026-01-06"`` versus a date.
    """
    from guardianship_fiduciary_accounting.tui import day, money

    return {
        "account": written.get("account", "Ally Checking"),
        "date": day(written.get("date", "2026-01-06")),
        "amount": money(written.get("amount", "-88.10")),
        "description": written.get("description", "KOHLS #1043"),
    }


def test_a_record_edit_sends_only_what_changed() -> None:
    current = _record()
    assert record_edit_from(current, _resolved()).is_empty

    moved = record_edit_from(current, _resolved(account="Ally Savings"))
    assert moved.overrides() == {"date": None, "amount": None, "description": None,
                                 "account": "Ally Savings"}

    recategorized = record_edit_from(current, _resolved(amount="-9.99",
                                                        description="COFFEE"))
    assert recategorized.overrides()["amount"] == Decimal("-9.99")
    assert recategorized.overrides()["description"] == "COFFEE"
    assert recategorized.overrides()["date"] is None


def test_a_record_needs_a_description() -> None:
    with pytest.raises(ValueError) as exc:
        record_edit_from(_record(), _resolved(description="  "))
    assert "description" in str(exc.value)
