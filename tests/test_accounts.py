"""Tests for the account use cases — a label is the identity, within its case."""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest

from guardianship_fiduciary_accounting.app import AccountEdit, App
from guardianship_fiduciary_accounting.domain import (AccountKind, Transaction)


def _case(app) -> str:
    """Every account belongs to a case now (D30), so the tests open one first."""
    period = app.add_period(case_number="C-1", court="Example County",
                            subject_name="Jordan", filer_name="Alex",
                            start_date=date(2025, 9, 16), end_date=date(2026, 9, 16))
    return period.id


def test_add_list_show_roundtrip(any_store) -> None:
    provider, settings = any_store
    with App(settings) as app:
        pid = _case(app)
        account = app.add_account(
            pid, "Chase Checking", kind=AccountKind.CHECKING,
            institution="Chase", number_last4="4321", name="Total Checking")

        assert account.label == "Chase Checking"
        assert [a.id for a in app.list_accounts(pid)] == [account.id]
        assert app.get_account(pid, "Chase Checking") == account
        assert app.get_account(pid, "nope") is None


def test_a_label_is_unique_within_the_case(any_store) -> None:
    provider, settings = any_store
    with App(settings) as app:
        pid = _case(app)
        app.add_account(pid, "Checking")
        with pytest.raises(ValueError) as excinfo:
            app.add_account(pid, "Checking")
        assert "already exists" in str(excinfo.value)


def test_two_cases_may_reuse_a_label(any_store) -> None:
    provider, settings = any_store
    with App(settings) as app:
        first = _case(app)
        second = _case(app)
        app.add_account(first, "Ally Checking", kind=AccountKind.CHECKING)
        second_account = app.add_account(second, "Ally Checking",
                                         kind=AccountKind.CHECKING)
        assert [a.label for a in app.list_accounts(first)] == ["Ally Checking"]
        assert [a.label for a in app.list_accounts(second)] == ["Ally Checking"]
        assert app.get_account(second, "Ally Checking") == second_account


def test_only_a_label_is_required(any_store) -> None:
    """A user who knows nothing but the name can still register an account."""
    provider, settings = any_store
    with App(settings) as app:
        pid = _case(app)
        account = app.add_account(pid, "My Checking")
        assert account.institution is None
        assert account.number_last4 is None
        assert account.name is None
        assert account.kind is AccountKind.OTHER
        assert account.display_name == "My Checking"


def test_add_validates_the_label(any_store) -> None:
    provider, settings = any_store
    with App(settings) as app:
        pid = _case(app)
        with pytest.raises(ValueError):
            app.add_account(pid, "   ")


def test_edit_renames_and_updates_but_leaves_the_rest(any_store) -> None:
    provider, settings = any_store
    with App(settings) as app:
        pid = _case(app)
        app.add_account(pid, "Checking", institution="Ally Bank")
        account = app.edit_account(pid, "Checking", AccountEdit(
            label="Ally Checking", kind=AccountKind.SAVINGS))
        assert account.label == "Ally Checking"
        assert account.kind is AccountKind.SAVINGS
        assert account.institution == "Ally Bank"     # left alone
        assert app.get_account(pid, "Checking") is None    # renamed


def test_edit_rejects_clashes_and_empty_edits(any_store) -> None:
    provider, settings = any_store
    with App(settings) as app:
        pid = _case(app)
        app.add_account(pid, "One")
        app.add_account(pid, "Two")
        with pytest.raises(ValueError):
            app.edit_account(pid, "Two", AccountEdit(label="One"))
        with pytest.raises(ValueError):
            app.edit_account(pid, "Two", AccountEdit())
        with pytest.raises(ValueError):
            app.edit_account(pid, "missing", AccountEdit(label="x"))


def test_remove_refuses_while_transactions_remain(any_store) -> None:
    provider, settings = any_store
    with App(settings) as app:
        pid = _case(app)
        account = app.add_account(pid, "Checking")
        with app.backend.unit_of_work() as uow:
            uow.transactions.add_many([Transaction(
                id=str(uuid.uuid4()), account_id=account.id, date=date(2026, 1, 1),
                amount=Decimal("-1.00"), description="X", source="test")])
            uow.commit()

        with pytest.raises(ValueError) as excinfo:
            app.remove_account(pid, "Checking")
        assert "still holds" in str(excinfo.value)
        assert app.get_account(pid, "Checking") is not None

        app.remove_account(pid, "Checking", force=True)
        assert app.get_account(pid, "Checking") is None
        with app.backend.unit_of_work() as uow:
            assert uow.transactions.count() == 0
