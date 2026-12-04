"""Tests for the application: the translators, and a drive of the real screen.

The rules that decide anything live in ``workflow.py`` and ``App``, so what is left
to test here is translation — a form's values into the arguments the app takes —
plus one end-to-end drive that proves the wiring: the checklist, the chain from a
new period to its accounts to their values, and the marks the user actually sees.

``textual`` is the ``tui`` extra, so the screen test skips without it.
"""
from __future__ import annotations

import asyncio
import threading
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from guardianship_fiduciary_accounting.app import App
from guardianship_fiduciary_accounting.application import (MARKS, TableRow,
                                                           Workbench,
                                                           account_values,
                                                           asset_values,
                                                           change_line, day,
                                                           mark_for, money,
                                                           period_values,
                                                           progress_line,
                                                           remote_notice,
                                                           step_rows)
from guardianship_fiduciary_accounting.domain import (Account, AccountKind,
                                                      Categorization, Decision,
                                                      Provenance,
                                                      Transaction, TxType)
from guardianship_fiduciary_accounting.workflow import (Facts, ORDER, State,
                                                        checklist)
from model_stub import StubModel

META = {"account_kinds": [kind.value for kind in AccountKind]}


# --------------------------------------------------------------------------- #
# what the checklist looks like
# --------------------------------------------------------------------------- #
def test_every_state_has_its_own_mark() -> None:
    assert len(set(MARKS.values())) == len(MARKS)
    assert MARKS[State.DONE] == "✔"          # the tick the user asked for
    assert mark_for(State.DONE) == "✔"
    assert mark_for(State.BLOCKED) == "·"


def test_a_step_row_carries_the_mark_and_the_title() -> None:
    steps = checklist(Facts())
    rows = step_rows(steps)
    assert [key for key, _text in rows] == list(ORDER)
    assert rows[0][1].startswith(MARKS[State.TODO])
    assert "Case & period" in rows[0][1]


def test_a_table_row_names_its_key_and_its_cells() -> None:
    """A panel row is an object, not a ``(key, cells)`` nested tuple."""
    row = TableRow("workbook", ("workbook", "/tmp/case.ods"))
    assert row.key == "workbook"
    assert row.cells == ("workbook", "/tmp/case.ods")
    assert TableRow("k", ("a",)) != TableRow("k", ("b",))


def test_the_progress_line_says_what_is_next() -> None:
    line = progress_line(checklist(Facts()))
    assert "0 of %d done" % len(ORDER) in line
    assert "next: Case & period" in line


def test_the_progress_line_of_a_finished_case_is_plain() -> None:
    from dataclasses import replace

    from tests.test_workflow import fully_done         # noqa: PLC0415

    line = progress_line(checklist(replace(fully_done(), changes=2)))
    assert line.startswith("Every step is done")


# --------------------------------------------------------------------------- #
# form values -> the arguments the app takes
# --------------------------------------------------------------------------- #
def test_money_accepts_what_a_statement_prints() -> None:
    assert money("14280") == Decimal("14280")
    assert money("2,565.61") == Decimal("2565.61")
    assert money("$1,234.50") == Decimal("1234.50")
    assert money("(26.99)") == Decimal("-26.99")


def test_money_refuses_what_is_not_a_number() -> None:
    with pytest.raises(ValueError) as exc:
        money("about a thousand", field="beginning value")
    assert "beginning value" in str(exc.value) and "about a thousand" in str(exc.value)


def test_day_accepts_the_spellings_a_statement_uses() -> None:
    assert day("2025-09-16") == date(2025, 9, 16)
    assert day("9/16/2025") == date(2025, 9, 16)


def test_day_needs_a_date() -> None:
    with pytest.raises(ValueError):
        day("  ", field="start date")


def test_a_period_needs_its_five_facts() -> None:
    with pytest.raises(ValueError) as exc:
        period_values({"case": "C-1", "court": "X", "subject": "S", "filer": "F",
                       "start": "", "end": "2026-09-16"})
    assert "start date" in str(exc.value)


def test_a_period_cannot_end_before_it_starts() -> None:
    with pytest.raises(ValueError) as exc:
        period_values({"case": "C-1", "court": "X", "subject": "S", "filer": "F",
                       "start": "2026-09-16", "end": "2025-09-16"})
    assert "before it starts" in str(exc.value)


def test_a_period_is_built_from_the_form() -> None:
    values = period_values({"case": "C-00-FM-00-000000", "court": "Example County",
                            "subject": "Jordan Example", "filer": "Alex Example",
                            "start": "2025-09-16", "end": "2026-09-16"})
    assert values["start_date"] == date(2025, 9, 16)
    assert values["subject_name"] == "Jordan Example"


def test_an_account_needs_only_a_label() -> None:
    values = account_values({"label": "My Checking"}, meta=META)
    assert values == {"label": "My Checking",
                      "kind": AccountKind.OTHER, "institution": None,
                      "number_last4": None, "name": None}


def test_an_account_is_checked_against_the_engines_vocabulary() -> None:
    with pytest.raises(ValueError):
        account_values({"label": "X", "kind": "crypto"}, meta=META)
    with pytest.raises(ValueError):
        account_values({"label": "   "}, meta=META)


def test_an_account_diff_sends_only_what_changed() -> None:
    from guardianship_fiduciary_accounting.application import account_edit_from
    from guardianship_fiduciary_accounting.domain import Account

    current = Account(id="a", label="Ally Chcking", kind=AccountKind.CHECKING,
                      institution="Ally Bank", number_last4="0101")
    wanted = account_values({"label": "Ally Chcking", "kind": "checking",
                             "institution": "Ally Bank", "last4": "0101"},
                            meta=META)
    assert account_edit_from(current, wanted).is_empty

    renamed = account_edit_from(current, account_values(
        {"label": "Ally Checking", "kind": "checking", "institution": "Ally Bank",
         "last4": "0101"}, meta=META))
    assert renamed.overrides()["label"] == "Ally Checking"
    assert renamed.overrides()["institution"] is None      # unchanged, so not sent


def test_a_choice_is_only_a_choice_if_it_is_one_of_the_options() -> None:
    from textual.widgets import Select as TextualSelect

    from guardianship_fiduciary_accounting.application import chosen, picked

    assert chosen("Ally Checking", ["Ally Checking"], what="pick") == "Ally Checking"
    # a Select hands back its first option, or a null sentinel: neither is a choice
    for refused in ("Ally Savings", None, TextualSelect.NULL, "", "(choose…)"):
        with pytest.raises(ValueError) as exc:
            chosen(refused, ["Ally Checking"], what="pick an account")
        assert "pick an account" in str(exc.value)


def test_an_asset_may_choose_that_it_is_not_an_account() -> None:
    from guardianship_fiduciary_accounting.application import picked

    from guardianship_fiduciary_accounting.domain import Account

    accounts = [Account(id="a", label="Ally Checking")]
    assert picked("Ally Checking", accounts, what="pick").label == "Ally Checking"
    assert picked("(no account — property, vehicles, valuables)", accounts,
                  what="pick") is None
    with pytest.raises(ValueError):
        picked("(choose…)", accounts, what="pick")


def test_an_accounts_optional_metadata_is_trimmed_away_when_blank() -> None:
    values = account_values({"label": "Ally Checking", "institution": " Ally Bank ",
                             "last4": "0101", "name": "  "}, meta=META)
    assert values["institution"] == "Ally Bank"
    assert values["number_last4"] == "0101"
    assert values["name"] is None


def test_a_value_needs_a_name_for_the_asset() -> None:
    with pytest.raises(ValueError) as exc:
        asset_values({"category": "", "beginning": "1", "ending": "2"})
    assert "what the report lists" in str(exc.value)


def test_a_value_is_built_from_the_form() -> None:
    values = asset_values({"category": "B. Cash — Ally x0101",
                           "beginning": "14,280", "ending": "2,565.61"})
    assert values["beginning"] == Decimal("14280")
    assert values["ending"] == Decimal("2565.61")


def test_a_change_needs_a_label_and_an_amount() -> None:
    line = change_line({"label": "Real estate sold", "amount": "-15000"})
    assert line.label == "Real estate sold" and line.amount == Decimal("-15000")
    with pytest.raises(ValueError):
        change_line({"label": "", "amount": "1"})
    with pytest.raises(ValueError):
        change_line({"label": "x", "amount": "lots"})


def test_the_notice_says_where_a_statement_would_go() -> None:
    class Endpoint:
        name = "llama3.1@localhost"
        is_local = True

    assert "on this machine" in remote_notice(Endpoint())

    class Remote:
        name = "glm@ollama.com"
        is_local = False

    notice = remote_notice(Remote())
    assert "NOT on this machine" in notice and "will be sent there" in notice


# --------------------------------------------------------------------------- #
# the screen
# --------------------------------------------------------------------------- #
def _open_case(engine: App) -> str:
    """Open a case, since accounts and labels belong to one (D30)."""
    period = engine.add_period(case_number="C-1", court="Example County",
                               subject_name="Jordan", filer_name="Alex",
                               start_date=date(2025, 9, 16),
                               end_date=date(2026, 9, 16))
    return period.id


def _seed(engine: App) -> None:
    """One labeled transaction, so the labels step has something real to show."""
    pid = _open_case(engine)
    account = engine.add_account(pid, "Ally Checking",
                                 kind=AccountKind.CHECKING, number_last4="0101")
    transaction = Transaction(id=str(uuid.uuid4()), account_id=account.id,
                              date=date(2026, 1, 6), amount=Decimal("-88.10"),
                              description="KOHLS #1043", source="model",
                              external_id="row-1")
    with engine.backend.unit_of_work() as uow:
        uow.transactions.add_many([transaction])
        uow.commit()


async def _drive(settings, tmp_path) -> None:
    from textual.widgets import Button, Input, Label, ListView, Select

    with App(settings) as engine:
        workbench = Workbench(engine, actor="tester")
        async with workbench.run_test(size=(120, 48)) as pilot:
            listing = workbench.query_one("#steps", ListView)
            # every step is on the checklist, and the period is what is next
            assert len(listing.children) == len(ORDER)
            assert _text(listing.children[0]).startswith(MARKS[State.TODO])
            assert "next: Case & period" in workbench.sub_title

            # -- the period, through the form ------------------------------
            await _panel(workbench, pilot, "add")
            await _fill(workbench, pilot, case="C-00-FM-00-000000",
                        court="Example County, MD", subject="Jordan Example",
                        filer="Alex Example", start="2025-09-16", end="2026-09-16")
            await _form(workbench, pilot, "save")

            assert [p.case_number for p in engine.list_periods()] == \
                ["C-00-FM-00-000000"]
            assert workbench.period_id is not None          # the case is open
            # the period is ticked and accounts are next — but you move there, on
            # purpose: adding never walks you forward (that is for batches)
            assert workbench._current_key() == "period"
            assert _text(listing.children[0]).startswith(MARKS[State.DONE])
            assert "Accounts" in _text(listing.children[1])
            workbench.goto("accounts", "to the accounts")
            await pilot.pause()

            # -- an account, which leads to its values ---------------------
            await _panel(workbench, pilot, "add")
            await _fill(workbench, pilot, label="Ally Checking")
            workbench.screen.query_one("#kind", Select).value = "checking"
            await pilot.pause()
            await _form(workbench, pilot, "save")

            assert [a.label for a in engine.list_accounts(workbench.period_id)] == \
                ["Ally Checking"]
            # and it does *not* walk you on: the account step is entered in a batch
            assert workbench._current_key() == "accounts"

            # -- the value, taking what a statement prints -----------------
            workbench.goto("assets", "to the assets")
            await pilot.pause()
            await _panel(workbench, pilot, "set")
            await _fill(workbench, pilot,
                        category="B. Cash — Ally x0101", beginning="14,280",
                        ending="2,565.61")
            workbench.screen.query_one("#account", Select).value = "Ally Checking"
            await pilot.pause()
            await _form(workbench, pilot, "save")

            values = engine.list_asset_values(workbench.period_id)
            assert [v.ending for v in values] == [Decimal("2565.61")]

            # -- a property, with the mortgage Part I.A asks for --------------
            from guardianship_fiduciary_accounting.application import NO_ACCOUNT

            await _panel(workbench, pilot, "set-unowned")
            await _fill(workbench, pilot,
                        category="A. Real estate — 105 Maple St",
                        beginning="15,000", ending="15,000",
                        lender="Wells Fargo", mortgage_beginning="12,000",
                        mortgage_ending="11,400")
            workbench.screen.query_one("#account", Select).value = NO_ACCOUNT
            await pilot.pause()
            await _form(workbench, pilot, "save")

            house = [v for v in engine.list_asset_values(workbench.period_id)
                     if v.category.startswith("A. Real estate")][0]
            assert (house.lender, house.mortgage_beginning,
                    house.mortgage_ending) == (
                "Wells Fargo", Decimal("12000"), Decimal("11400"))

            # -- a Part II debt, stated once ---------------------------------
            workbench.goto("liabilities", "to Part II")
            await pilot.pause()
            await _panel(workbench, pilot, "add")
            await _fill(workbench, pilot, description="Wells Fargo auto 1234",
                        balance="4,500")
            workbench.screen.query_one("#kind", Select).value = "loans"
            await pilot.pause()
            await _form(workbench, pilot, "save")

            stated = engine.list_liabilities(workbench.period_id)
            assert [(item.kind.value, item.balance) for item in stated] == \
                [("loans", Decimal("4500"))]

            # -- a Part IV change, stored with the case (D29) ----------------
            workbench.goto("changes", "to the changes")
            await pilot.pause()
            await _panel(workbench, pilot, "add")
            await _fill(workbench, pilot, label="Real estate sold", amount="-15000")
            await _form(workbench, pilot, "save")

            recorded = engine.list_changes(workbench.period_id)
        assert [(change.label, change.amount) for change in recorded] == \
            [("Real estate sold", Decimal("-15000"))]


async def _fill(workbench, pilot, **fields) -> None:
    """Type into the form that is up."""
    from textual.widgets import Input

    for name, value in fields.items():
        workbench.screen.query_one("#%s" % name, Input).value = value
    await pilot.pause()


async def _panel(workbench, pilot, button_id: str) -> None:
    """Press a button on the step in front of us."""
    from textual.widgets import Button

    workbench.current_panel.query_one("#%s" % button_id, Button).press()
    await pilot.pause()


async def _form(workbench, pilot, button_id: str) -> None:
    """Press a button on the modal form that is up."""
    from textual.widgets import Button

    workbench.screen.query_one("#%s" % button_id, Button).press()
    await pilot.pause()


def _text(item) -> str:
    """The text a checklist row is showing."""
    from textual.widgets import Label

    return str(item.query_one(Label).content)


def test_the_application_drives_the_whole_setup(any_store, tmp_path) -> None:
    pytest.importorskip("textual")
    _provider, settings = any_store
    asyncio.run(_drive(settings, tmp_path))


# --------------------------------------------------------------------------- #
# changing an account: a label is the identity, so a typo is fixed by renaming
# --------------------------------------------------------------------------- #
async def _drive_accounts(settings, tmp_path) -> None:
    from textual.widgets import Button, DataTable, Input, Select

    with App(settings) as engine:
        pid = _open_case(engine)
        workbench = Workbench(engine, actor="tester", period_id=pid)
        async with workbench.run_test(size=(120, 48)) as pilot:
            workbench.goto("accounts", "to the accounts")
            await pilot.pause()

            # add it with a typo
            await _panel(workbench, pilot, "add")
            await _fill(workbench, pilot, label="Ally Chcking")
            workbench.screen.query_one("#kind", Select).value = "checking"
            await pilot.pause()
            await _form(workbench, pilot, "save")
            assert [a.label for a in engine.list_accounts(pid)] == ["Ally Chcking"]

            # which is fixed by changing the label — no need to start over, and the
            # form comes prefilled with what the account actually is
            workbench.current_panel.query_one(DataTable).move_cursor(row=0)
            await pilot.pause()
            await _panel(workbench, pilot, "edit")
            await _fill(workbench, pilot, label="Ally Checking")
            await _form(workbench, pilot, "save")
            assert [a.label for a in engine.list_accounts(pid)] == ["Ally Checking"]

            # changing nothing records nothing
            workbench.goto("accounts", "back to the accounts")
            await pilot.pause()
            workbench.current_panel.query_one(DataTable).move_cursor(row=0)
            await pilot.pause()
            await _panel(workbench, pilot, "edit")
            await _form(workbench, pilot, "save")
            assert "nothing changed" in str(workbench.query_one("#status").content)

            # and an account with no rows can be removed
            workbench.goto("accounts", "back to the accounts")
            await pilot.pause()
            workbench.current_panel.query_one(DataTable).move_cursor(row=0)
            await pilot.pause()
            await _panel(workbench, pilot, "remove")
            assert engine.list_accounts(pid) == []


def test_accounts_can_be_changed_and_removed(any_store, tmp_path) -> None:
    pytest.importorskip("textual")
    _provider, settings = any_store
    asyncio.run(_drive_accounts(settings, tmp_path))


async def _drive_refusing_to_remove(settings, tmp_path) -> None:
    from datetime import date

    from textual.widgets import DataTable

    with App(settings) as engine:
        pid = _open_case(engine)
        account = engine.add_account(pid, "Ally Checking",
                                     kind=AccountKind.CHECKING, number_last4="0101")
        transaction = Transaction(id=str(uuid.uuid4()), account_id=account.id,
                                  date=date(2026, 1, 6), amount=Decimal("-88.10"),
                                  description="KOHLS #1043", source="model")
        with engine.backend.unit_of_work() as uow:
            uow.transactions.add_many([transaction])
            uow.commit()

        workbench = Workbench(engine, actor="tester")
        async with workbench.run_test(size=(120, 48)) as pilot:
            workbench.goto("accounts", "to the accounts")
            await pilot.pause()
            workbench.current_panel.query_one(DataTable).move_cursor(row=0)
            await pilot.pause()
            await _panel(workbench, pilot, "remove")

            # refused, with the reason: an account holding rows is either wrongly
            # named (change it) or worth understanding — not silently orphaned
            status = str(workbench.query_one("#status").content)
            assert "holds" in status or "transaction" in status
            assert [a.label for a in engine.list_accounts(pid)] == ["Ally Checking"]


def test_an_account_holding_rows_is_not_removed(any_store, tmp_path) -> None:
    pytest.importorskip("textual")
    _provider, settings = any_store
    asyncio.run(_drive_refusing_to_remove(settings, tmp_path))


# --------------------------------------------------------------------------- #
# no picker preselects an account for you
# --------------------------------------------------------------------------- #
async def _drive_unpicked_import(settings, tmp_path) -> None:
    from textual.widgets import Input, Label, Select

    with App(settings) as engine:
        pid = _open_case(engine)
        for label, last4 in (("Ally Checking", "0101"), ("Ally Savings", "0202")):
            engine.add_account(pid, label, kind=AccountKind.CHECKING,
                               number_last4=last4)
        statement = tmp_path / "statement.csv"
        statement.write_text("Date,Amount\n2026-01-02,10.00\n")

        workbench = Workbench(engine, actor="tester")
        async with workbench.run_test(size=(120, 48)) as pilot:
            workbench.goto("statements", "to the statements")
            await pilot.pause()
            await _panel(workbench, pilot, "import")

            # the bug: the first account was chosen for you, so one button press
            # read the whole statement into the wrong one
            picker = workbench.screen.query_one("#account", Select)
            assert picker.value not in ("Ally Checking", "Ally Savings")

            workbench.screen.query_one("#path", Input).value = str(statement)
            await pilot.pause()
            await _form(workbench, pilot, "save")

            # refused, and nothing was read
            assert "choose the account" in str(workbench.screen.query_one(
                ".error", Label).content)
            assert engine.transaction_counts(pid) == {"Ally Checking": 0,
                                                       "Ally Savings": 0}


def test_an_import_makes_you_choose_the_account(any_store, tmp_path) -> None:
    pytest.importorskip("textual")
    _provider, settings = any_store
    asyncio.run(_drive_unpicked_import(settings, tmp_path))


# --------------------------------------------------------------------------- #
# undoing a mis-aimed read, from the screen
# --------------------------------------------------------------------------- #
READING = {"header_line": 1, "date_column": 0, "amount_column": 1,
           "description_columns": [2], "first_data_line": 2, "last_data_line": 3,
           "date_format": "YYYY-MM-DD"}


async def _drive_undo(settings, tmp_path) -> None:
    from textual.widgets import Button

    with App(settings) as engine:
        pid = _open_case(engine)
        engine.add_account(pid, "Ally Checking", kind=AccountKind.CHECKING,
                           number_last4="0101")
        engine.add_account(pid, "Ally Savings", kind=AccountKind.SAVINGS,
                           number_last4="0202")
        # seeded through the engine: the screen's own read would need a network
        statement = tmp_path / "statement.csv"
        statement.write_text("Date,Amount,Description\n"
                             "2026-01-02,10.00,Interest\n"
                             "2026-01-03,-5.00,Coffee\n")
        engine.import_statement(statement, account="Ally Savings", period_id=pid,
                                client=StubModel(READING))
        assert engine.transaction_counts(pid) == {"Ally Checking": 0,
                                                  "Ally Savings": 2}

        workbench = Workbench(engine, actor="tester")
        async with workbench.run_test(size=(120, 48)) as pilot:
            workbench.goto("statements", "to the statements")
            await pilot.pause()
            await _panel(workbench, pilot, "undo")

            # it asks first, and says what it is about to remove
            question = str(workbench.screen.query_one(".heading").content)
            detail = str(workbench.screen.query_one(".notice").content)
            assert "statement added" in question
            assert "statement.csv" in detail and "Ally Savings" in detail
            assert "2 rows" in detail

            await _form(workbench, pilot, "yes")

            assert engine.transaction_counts(pid) == {"Ally Checking": 0,
                                                       "Ally Savings": 0}
            assert "removed 2 rows" in str(workbench.query_one("#status").content)


def test_the_undo_removes_what_a_bad_read_added(any_store, tmp_path) -> None:
    pytest.importorskip("textual")
    _provider, settings = any_store
    asyncio.run(_drive_undo(settings, tmp_path))


async def _drive_nothing_to_undo(settings, tmp_path) -> None:
    with App(settings) as engine:
        pid = _open_case(engine)
        engine.add_account(pid, "Ally Checking", kind=AccountKind.CHECKING)
        workbench = Workbench(engine, actor="tester")
        async with workbench.run_test(size=(120, 48)) as pilot:
            workbench.goto("statements", "to the statements")
            await pilot.pause()
            await _panel(workbench, pilot, "undo")
            # no modal, and a reason rather than a silent no-op
            assert "nothing to undo" in str(workbench.query_one("#status").content)


def test_undo_says_so_when_there_is_nothing_to_undo(any_store, tmp_path) -> None:
    pytest.importorskip("textual")
    _provider, settings = any_store
    asyncio.run(_drive_nothing_to_undo(settings, tmp_path))


# --------------------------------------------------------------------------- #
# the Records step: find a row, fix it, add one, remove one
# --------------------------------------------------------------------------- #
async def _drive_records(settings, tmp_path) -> None:
    from datetime import date as _date
    from decimal import Decimal as _Decimal

    from textual.widgets import DataTable, Input, Select

    with App(settings) as engine:
        pid = _open_case(engine)
        checking = engine.add_account(pid, "Ally Checking",
                                      kind=AccountKind.CHECKING, number_last4="0101")
        engine.add_account(pid, "Ally Savings", kind=AccountKind.SAVINGS,
                           number_last4="0202")
        with engine.backend.unit_of_work() as uow:
            uow.transactions.add_many([
                Transaction(id="row-1", account_id=checking.id, date=_date(2026, 1, 6),
                            amount=_Decimal("-88.10"), description="KOHLS #1043",
                            source="model"),
                Transaction(id="row-2", account_id=checking.id, date=_date(2026, 1, 7),
                            amount=_Decimal("-24.00"), description="GIANT FOOD",
                            source="model")])
            uow.commit()

        workbench = Workbench(engine, actor="tester")
        async with workbench.run_test(size=(160, 48)) as pilot:
            workbench.goto("records", "to the records")
            await pilot.pause()
            table = workbench.current_panel.query_one(DataTable)
            assert table.row_count == 2
            assert "every record" in workbench.current_panel.heading()

            # filter by a column, and widen again
            await _panel(workbench, pilot, "filters")
            workbench.screen.query_one("#description", Input).value = "giant"
            await pilot.pause()
            await _form(workbench, pilot, "apply")
            assert table.row_count == 1
            assert "description=giant" in workbench.current_panel.heading()
            await _panel(workbench, pilot, "clear")
            assert table.row_count == 2

            # fix a row: the wrong account, and what it says
            table.move_cursor(row=0)
            await pilot.pause()
            await _panel(workbench, pilot, "edit")
            workbench.screen.query_one("#account", Select).value = "Ally Savings"
            workbench.screen.query_one("#amount", Input).value = "-90.00"
            await pilot.pause()
            await _form(workbench, pilot, "save")
            assert {r.account.label: r.transaction.amount
                    for r in engine.list_records(period_id=pid) if r.transaction.id == "row-1"} == {
                        "Ally Savings": _Decimal("-90.00")}

            # and add one by hand — no statement shows it
            await _panel(workbench, pilot, "add")
            workbench.screen.query_one("#account", Select).value = "Ally Checking"
            for field, value in (("date", "2026-02-01"), ("amount", "-12.50"),
                                 ("description", "PARKING METER")):
                workbench.screen.query_one("#%s" % field, Input).value = value
            await pilot.pause()
            await _form(workbench, pilot, "save")
            assert sorted(r.transaction.source for r in engine.list_records(period_id=pid)) == [
                "manual", "model", "model"]

            # remove one, after being asked
            table = workbench.current_panel.query_one(DataTable)
            table.move_cursor(row=0)
            await pilot.pause()
            await _panel(workbench, pilot, "remove")
            assert "Remove this record?" in str(
                workbench.screen.query_one(".heading").content)
            await _form(workbench, pilot, "yes")
            assert len(engine.list_records(period_id=pid)) == 2


def test_records_can_be_reviewed_and_changed(any_store, tmp_path) -> None:
    pytest.importorskip("textual")
    _provider, settings = any_store
    asyncio.run(_drive_records(settings, tmp_path))


def test_the_categorize_status_reports_the_standing_shaky_count(any_store,
                                                                tmp_path) -> None:
    """Not the run's own count of rows it just labeled.

    That figure reads as 0 on a second press — all-clear while labels are still
    shaky — so the message reports what the *Only the shaky ones* filter shows.
    """
    from textual.widgets import Button

    _provider, settings = any_store

    async def drive() -> list[str]:
        with App(settings) as engine:
            pid = _open_case(engine)
            account = engine.add_account(pid, "Ally Checking",
                                         kind=AccountKind.CHECKING)
            with engine.backend.unit_of_work() as uow:
                uow.transactions.add_many([Transaction(
                    id="t1", account_id=account.id, date=date(2026, 1, 6),
                    amount=Decimal("-88.10"), description="KOHLS #1043",
                    source="model")])
                uow.commit()
            workbench = Workbench(engine, actor="tester", period_id=pid)
            async with workbench.run_test(size=(120, 48)) as pilot:
                workbench.goto("labels", "to the labels")
                await pilot.pause()
                seen = []
                for _ in range(2):                      # twice: the second run labels nothing
                    await _panel(workbench, pilot, "categorize")
                    seen.append(str(workbench.query_one("#status").content))
                return seen

    first, second = asyncio.run(drive())
    assert "newly labeled 1 · 1 label below 0.80" in first
    assert "newly labeled 0 · 1 label below 0.80" in second


# --------------------------------------------------------------------------- #
# the Labels step: one row per *shape*, and the loop to the rows behind it
# --------------------------------------------------------------------------- #
def _seed_shapes(engine) -> str:
    """A case far enough along to review labels, with one *big* shape in it.

    Three rows share a description on checking, so they are one shape covering three
    rows: the thing this step exists to review, and the thing one edit here changes
    all of at once. The case is carried through the steps before it — period, both
    accounts valued, rows on a statement — because the labels step is *gated* on
    Records, and a gated step's line reads "waiting on records".
    """
    period = engine.add_period(
        case_number="C-00-FM-00-000000", court="Example County, MD",
        subject_name="Jordan Example", filer_name="Alex Example",
        start_date=date(2025, 9, 16), end_date=date(2026, 9, 16))
    checking = engine.add_account(period.id, "Ally Checking",
                                  kind=AccountKind.CHECKING)
    savings = engine.add_account(period.id, "Ally Savings",
                                 kind=AccountKind.SAVINGS)
    for held, category, ending in (
            (checking, "B. Cash — Ally x0101", "2,565.61"),
            (savings, "B. Cash — Ally x0202", "14,000.00")):
        engine.add_asset_value(period.id, category=category,
                               beginning=Decimal("14,280".replace(",", "")),
                               ending=Decimal(ending.replace(",", "")),
                               account_id=held.id)

    merchant = "GIANT FOOD INC #161"
    rows = [Transaction(id="g%d" % n, account_id=checking.id,
                        date=date(2026, 1, n + 1), amount=Decimal("-24.0%d" % n),
                        description=merchant, source="model")
            for n in range(3)]
    rows.append(Transaction(id="k1", account_id=checking.id, date=date(2026, 1, 9),
                            amount=Decimal("-88.10"), description="KOHLS #1043",
                            source="model"))
    with engine.backend.unit_of_work() as uow:
        uow.transactions.add_many(rows)
        uow.commit()
    return merchant


async def _drive_the_shape_review(settings, tmp_path) -> None:
    from textual.widgets import DataTable, Input, Select

    with App(settings) as engine:
        merchant = _seed_shapes(engine)
        workbench = Workbench(engine, actor="tester")
        async with workbench.run_test(size=(160, 48)) as pilot:
            workbench.goto("labels", "to the labels")
            await pilot.pause()
            await _panel(workbench, pilot, "categorize")

            panel = workbench.current_panel
            table = panel.query_one(DataTable)
            # the list is one row per *shape*: four transactions, two descriptions
            assert table.row_count == 2
            assert "2 labels · 4 of 4 rows decided" in panel.heading()

            # and the rows column says how much one edit here changes
            rows_covered = sorted(table.get_row_at(n)[4]
                                  for n in range(table.row_count))
            assert rows_covered == ["1", "3"]

            # order by impact: the shape covering the most rows comes first
            await _panel(workbench, pilot, "filters")
            workbench.screen.query_one("#sort", Select).value = "most-rows"
            await pilot.pause()
            await _form(workbench, pilot, "apply")
            assert "ordered by most rows first" in panel.heading()
            assert table.get_row_at(0)[4] == "3"            # the ROWS column
            assert panel.heading().startswith("Labels, by shape")

            # narrow to the shapes only that size ("what one edit would move")
            await _panel(workbench, pilot, "filters")
            workbench.screen.query_one("#min-rows", Input).value = "3"
            await pilot.pause()
            await _form(workbench, pilot, "apply")
            assert table.row_count == 1
            assert table.get_row_at(0)[7].startswith(merchant[:8])

            # and by the kind the shape is keyed by — savings has none
            await _panel(workbench, pilot, "filters")
            workbench.screen.query_one("#min-rows", Input).value = ""
            workbench.screen.query_one("#account-kind", Select).value = "savings"
            await pilot.pause()
            await _form(workbench, pilot, "apply")
            assert table.row_count == 0
            await _panel(workbench, pilot, "clear")
            assert table.row_count == 2


def test_the_labels_step_reviews_shapes_and_can_narrow_them(any_store,
                                                            tmp_path) -> None:
    pytest.importorskip("textual")
    _provider, settings = any_store
    asyncio.run(_drive_the_shape_review(settings, tmp_path))


async def _drive_behind_a_shape(settings, tmp_path) -> None:
    from textual.widgets import DataTable, Select

    with App(settings) as engine:
        _seed_shapes(engine)
        workbench = Workbench(engine, actor="tester")
        async with workbench.run_test(size=(160, 48)) as pilot:
            workbench.goto("labels", "to the labels")
            await pilot.pause()
            await _panel(workbench, pilot, "categorize")

            panel = workbench.current_panel
            table = panel.query_one(DataTable)
            biggest = next(n for n in range(table.row_count)
                           if table.get_row_at(n)[4] == "3")
            table.move_cursor(row=biggest)
            await pilot.pause()

            # the rows behind the shape: Records, already filtered to them
            await _panel(workbench, pilot, "show-rows")
            assert workbench.current_panel.step.key == "records"
            assert workbench.record_filter.shape
            assert "one shape" in workbench.current_panel.heading()
            records = workbench.current_panel.query_one(DataTable)
            assert records.row_count == 3                   # exactly the shape's rows

            # and editing the *shape* changes every one of those rows
            workbench.goto("labels", "back to the labels")
            await pilot.pause()
            table = workbench.current_panel.query_one(DataTable)
            biggest = next(n for n in range(table.row_count)
                           if table.get_row_at(n)[4] == "3")
            table.move_cursor(row=biggest)
            await pilot.pause()
            table.focus()                                    # Enter is the row action
            await pilot.press("enter")
            workbench.screen.query_one("#type", Select).value = "expense"
            await pilot.pause()
            await _form(workbench, pilot, "save")
            types = [r.categorization.tx_type.value
                     for r in engine.list_records(period_id=workbench.period_id)
                     if r.transaction.description.startswith("GIANT")]
            assert types == ["expense", "expense", "expense"]


def test_a_shape_can_show_its_rows_and_editing_it_changes_them_all(any_store,
                                                                  tmp_path) -> None:
    pytest.importorskip("textual")
    _provider, settings = any_store
    asyncio.run(_drive_behind_a_shape(settings, tmp_path))


# --------------------------------------------------------------------------- #
# the Report step: filing shows the snapshot it stored, and a blocked step refuses
# --------------------------------------------------------------------------- #
def _reach_the_report(engine):
    """A case whose Report step has been reached (so it is not BLOCKED)."""
    reporting = engine.add_period(
        case_number="C-1", court="Example County", subject_name="Jordan",
        filer_name="Alex", start_date=date(2025, 9, 16), end_date=date(2026, 9, 16))
    held = engine.add_account(reporting.id, "Ally Checking",
                              kind=AccountKind.CHECKING, number_last4="0101")
    engine.add_asset_value(reporting.id, category="B. Cash — Ally x0101",
                           beginning=Decimal("100"), ending=Decimal("100"),
                           account_id=held.id)
    with engine.backend.unit_of_work() as uow:
        uow.transactions.add_many([Transaction(
            id=str(uuid.uuid4()), account_id=held.id, date=date(2026, 1, 6),
            amount=Decimal("-88.10"), description="KOHLS #1043", source="model")])
        uow.commit()
    # Part II is answered, so filing is reachable — these tests are about the steps
    # that file and render, not about the section that must be answered first.
    engine.confirm_no_liabilities(reporting.id)
    return reporting


async def _drive_filing(settings, tmp_path) -> None:
    from textual.widgets import Button, DataTable

    with App(settings) as engine:
        reporting = _reach_the_report(engine)
        workbench = Workbench(engine, actor="tester")
        async with workbench.run_test(size=(120, 48)) as pilot:
            workbench.goto("report", "to the report")
            await pilot.pause()
            panel = workbench.current_panel
            snapshots = panel.query_one("#snapshots", DataTable)
            assert snapshots.row_count == 0
            assert "not filed yet" in panel.heading()

            panel.query_one("#file", Button).press()
            await pilot.pause()

            # the snapshot is shown, not merely mentioned: a row, a heading, and a
            # status line that names it and says no file was written
            assert snapshots.row_count == 1
            assert engine.list_snapshots(reporting.id)           # it really filed
            assert "digest" in panel.heading()
            assert "latest" in panel.heading()
            status = str(workbench.query_one("#status").content)
            assert "filed snapshot" in status
            assert "no file is written here" in status


def test_filing_shows_the_snapshot_it_stored(any_store, tmp_path) -> None:
    pytest.importorskip("textual")
    _provider, settings = any_store
    asyncio.run(_drive_filing(settings, tmp_path))


async def _drive_blocked_filing(settings, tmp_path) -> None:
    from textual.widgets import Button

    with App(settings) as engine:
        reporting = engine.add_period(
            case_number="C-1", court="Example County", subject_name="Jordan",
            filer_name="Alex", start_date=date(2025, 9, 16),
            end_date=date(2026, 9, 16))
        workbench = Workbench(engine, actor="tester")
        async with workbench.run_test(size=(120, 48)) as pilot:
            workbench.goto("report", "to the report")
            await pilot.pause()
            workbench.current_panel.query_one("#file", Button).press()
            await pilot.pause()
            assert "can't file the report yet" in str(
                workbench.query_one("#status").content)
            assert engine.list_snapshots(reporting.id) == []


def test_a_blocked_report_step_refuses_to_file(any_store, tmp_path) -> None:
    pytest.importorskip("textual")
    _provider, settings = any_store
    asyncio.run(_drive_blocked_filing(settings, tmp_path))


# --------------------------------------------------------------------------- #
# the reconciliation step: the model proposes, you pick, you apply
# --------------------------------------------------------------------------- #
def _seed_reconcile(engine):
    reporting = engine.add_period(
        case_number="C-1", court="Example County", subject_name="Jordan",
        filer_name="Alex", start_date=date(2025, 9, 16), end_date=date(2026, 9, 16))
    held = engine.add_account(reporting.id, "Ally Checking",
                              kind=AccountKind.CHECKING, number_last4="0101")
    # the asset went 1000 -> 0, so 1000 of movement needs explaining
    engine.add_asset_value(reporting.id, category="B. Cash — Ally x0101",
                           beginning=Decimal("1000"), ending=Decimal("0"),
                           account_id=held.id)
    with engine.backend.unit_of_work() as uow:
        uow.transactions.add_many([Transaction(
            id=str(uuid.uuid4()), account_id=held.id, date=date(2026, 1, 6),
            amount=Decimal("-88.10"), description="KOHLS #1043", source="model")])
        uow.commit()
    return reporting


async def _drive_reconcile(settings, tmp_path) -> None:
    from textual.widgets import Checkbox, Label

    with App(settings) as engine:
        _seed_reconcile(engine)
        model = StubModel({
            "lines": [{"label": "Real estate sold", "amount": "-800"},
                      {"label": "Fees", "amount": "-200"}],
            "problems": [{"kind": "missing-change",
                          "detail": "the sale is unexplained", "reference": "KOHLS"}]})
        workbench = Workbench(engine, actor="tester", client=model)
        async with workbench.run_test(size=(120, 48)) as pilot:
            workbench.goto("reconcile", "to the reconciliation")
            await pilot.pause()
            await _panel(workbench, pilot, "reconcile-ai")
            await workbench.workers.wait_for_complete()
            await pilot.pause()

            boxes = list(workbench.screen.query(Checkbox))
            assert len(boxes) == 2                              # both on by default
            assert "ties" in str(workbench.screen.query_one(
                "#reconcile-result", Label).content)

            # drop one and watch the residual fail to tie *before* applying
            boxes[0].value = False
            await pilot.pause()
            assert "NOT within tolerance" in str(workbench.screen.query_one(
                "#reconcile-result", Label).content)
            boxes[0].value = True
            await pilot.pause()

            await _form(workbench, pilot, "apply")
            assert "reconciled: 2 lines recorded" in str(
                workbench.query_one("#status").content)

            recorded = engine.list_changes(workbench.period_id)
        assert [(change.label, change.amount) for change in recorded] == \
            [("Fees", Decimal("-200")), ("Real estate sold", Decimal("-800"))]


def test_the_reconciliation_review_applies_the_checked_lines(any_store,
                                                             tmp_path) -> None:
    pytest.importorskip("textual")
    _provider, settings = any_store
    asyncio.run(_drive_reconcile(settings, tmp_path))


async def _drive_reconcile_show_rows(settings, tmp_path) -> None:
    from textual.widgets import Button

    with App(settings) as engine:
        _seed_reconcile(engine)
        model = StubModel({"problems": [
            {"kind": "unregistered-counterparty",
             "detail": "KOHLS is not a registered account", "reference": "KOHLS"}]})
        workbench = Workbench(engine, actor="tester", client=model)
        async with workbench.run_test(size=(120, 48)) as pilot:
            workbench.goto("reconcile", "to the reconciliation")
            await pilot.pause()
            await _panel(workbench, pilot, "reconcile-ai")
            await workbench.workers.wait_for_complete()
            await pilot.pause()

            # a flagged problem can point at its rows: the review offers to show them
            assert workbench.screen.query_one("#show-rows", Button)
            await _form(workbench, pilot, "show-rows")
            assert workbench.current_panel.step.key == "records"
            assert "KOHLS" in workbench.current_panel.heading()


def test_a_flagged_problem_can_show_its_rows(any_store, tmp_path) -> None:
    pytest.importorskip("textual")
    _provider, settings = any_store
    asyncio.run(_drive_reconcile_show_rows(settings, tmp_path))


class _BlockingModel:
    """A model that answers only when released, so a test can see it *waiting*."""

    def __init__(self, reply) -> None:
        self._reply = reply
        self.release = threading.Event()
        self.is_local = True
        self.endpoint = "blocking@localhost"

    def chat_json(self, messages, *, temperature=0.0, max_tokens=None):
        self.release.wait(timeout=10)
        return self._reply


async def _drive_loader(settings, tmp_path) -> None:
    from textual.widgets import Button

    with App(settings) as engine:
        _seed_reconcile(engine)
        model = _BlockingModel({"lines": [{"label": "Real estate sold",
                                           "amount": "-1000"}]})
        workbench = Workbench(engine, actor="tester", client=model)
        async with workbench.run_test(size=(120, 48)) as pilot:
            workbench.goto("reconcile", "to the reconciliation")
            await pilot.pause()
            button = workbench.current_panel.query_one("#reconcile-ai", Button)

            button.press()
            await pilot.pause()
            # the button that asked says so: a spinner over it, and no second press
            assert button.loading is True
            assert button.disabled is True
            # `loading` is only a flag; what the user sees is the indicator Textual
            # covers the button with, so check that is actually there
            from textual.widgets import LoadingIndicator
            assert isinstance(button._cover_widget, LoadingIndicator)
            assert button._cover_widget.is_mounted
            assert "asking the model to reconcile" in str(
                workbench.query_one("#status").content)

            # a call already in flight refuses to start another — a thread worker
            # cannot be cancelled mid-request, so a second one would run alongside
            workbench.propose_reconciliation(button)
            assert "still waiting on the last call" in str(
                workbench.query_one("#status").content)

            model.release.set()
            await workbench.workers.wait_for_complete()
            await pilot.pause()
            assert button.loading is False
            assert button.disabled is False
            assert button._cover_widget is None


def test_a_model_call_spins_the_button_it_started_from_and_locks_it(any_store,
                                                                     tmp_path) -> None:
    pytest.importorskip("textual")
    _provider, settings = any_store
    asyncio.run(_drive_loader(settings, tmp_path))


def test_a_failure_shows_the_reason_not_just_the_refusal(any_store) -> None:
    """A refusal is several lines; the reason is on the second, so show them all.

    Showing only the first line hid "the model could not be reached" behind a
    restatement of "could not read".
    """
    pytest.importorskip("textual")
    _provider, settings = any_store

    async def drive() -> str:
        with App(settings) as engine:
            workbench = Workbench(engine, actor="tester")
            async with workbench.run_test(size=(120, 48)) as pilot:
                workbench._failed("could not read it", ValueError(
                    "could not read /tmp/x.csv:\n"
                    "- the model could not be reached or understood: "
                    "HTTP Error 410: Gone"))
                await pilot.pause()
                return str(workbench.query_one("#status").content)

    status = asyncio.run(drive())
    assert "410" in status and "reached" in status


# --------------------------------------------------------------------------- #
# the file and folder choosers (textual-fspicker)
# --------------------------------------------------------------------------- #
async def _drive_statement_picker(settings, tmp_path) -> None:
    from textual.widgets import Input
    from textual_fspicker import FileOpen

    statement = tmp_path / "checking.csv"
    statement.write_text("Date,Description,Amount\n", encoding="utf-8")

    with App(settings) as engine:
        _reach_the_report(engine)               # a period + an account to import into
        workbench = Workbench(engine, actor="tester")
        async with workbench.run_test(size=(120, 48)) as pilot:
            workbench.goto("statements", "to the statements")
            await pilot.pause()
            await _panel(workbench, pilot, "import")
            await pilot.pause()

            # the chooser opens from the button...
            await _form(workbench, pilot, "browse")
            assert isinstance(workbench.screen, FileOpen)
            # ...and a chosen file lands in the field rather than being submitted
            workbench.screen.dismiss(statement)
            await pilot.pause()
            assert workbench.screen.query_one("#path", Input).value == str(statement)


def test_a_statement_is_chosen_with_a_picker(any_store, tmp_path) -> None:
    pytest.importorskip("textual")
    _provider, settings = any_store
    asyncio.run(_drive_statement_picker(settings, tmp_path))


async def _drive_out_dir_picker(settings, tmp_path) -> None:
    from textual_fspicker import SelectDirectory

    out = tmp_path / "reports"
    out.mkdir()

    with App(settings) as engine:
        reporting = engine.add_period(
            case_number="C-1", court="Example County", subject_name="Jordan",
            filer_name="Alex", start_date=date(2025, 9, 16),
            end_date=date(2026, 9, 16))
        workbench = Workbench(engine, actor="tester")
        async with workbench.run_test(size=(120, 48)) as pilot:
            workbench.goto("render", "to the render")
            await pilot.pause()
            assert "to out" in workbench.current_panel.heading()
            assert "all_data.ods" in workbench.current_panel.heading()

            await _panel(workbench, pilot, "browse")
            assert isinstance(workbench.screen, SelectDirectory)
            workbench.screen.dismiss(out)
            await pilot.pause()

            assert engine.out_dir_for(reporting.id) == str(out)
            assert "to %s" % out in workbench.current_panel.heading()


def test_the_output_folder_is_chosen_with_a_picker(any_store, tmp_path) -> None:
    pytest.importorskip("textual")
    _provider, settings = any_store
    asyncio.run(_drive_out_dir_picker(settings, tmp_path))


async def _drive_render(settings, tmp_path) -> None:
    from textual.widgets import Button, DataTable, Input
    from guardianship_fiduciary_accounting.application import ConfirmOverwrite

    pytest.importorskip("docx")
    pytest.importorskip("odf")
    with App(settings) as engine:
        reporting = _reach_the_report(engine)          # ties within tolerance
        workbench = Workbench(engine, actor="tester")
        async with workbench.run_test(size=(120, 48)) as pilot:
            workbench.goto("report", "to the report")
            await pilot.pause()
            workbench.current_panel.query_one("#file", Button).press()
            await pilot.pause()
            assert engine.list_snapshots(reporting.id)

            engine.set_out_dir(reporting.id, str(tmp_path))
            workbench.goto("render", "to the render")
            await pilot.pause()

            # name the report through the form, then render it by that name
            await _panel(workbench, pilot, "name")
            workbench.screen.query_one("#name", Input).value = "guardianship2026"
            await _form(workbench, pilot, "save")
            await pilot.pause()
            assert engine.out_name_for(reporting.id) == "guardianship2026"
            assert "guardianship2026.ods" in workbench.current_panel.heading()

            await _panel(workbench, pilot, "render")
            panel = workbench.current_panel
            table = panel.query_one("#rows", DataTable)
            rows = list(panel.rows())
            assert [row.key for row in rows] == ["workbook", "document"]
            assert [Path(row.cells[1]).name for row in rows] == [
                "guardianship2026.ods", "guardianship2026.docx"]
            assert table.row_count == 2
            assert all(Path(row.cells[1]).exists() for row in rows)

            # rendering again is refused; the confirm replaces what is there
            await _panel(workbench, pilot, "render")
            assert isinstance(workbench.screen, ConfirmOverwrite)
            await _form(workbench, pilot, "overwrite")
            await pilot.pause()
            assert workbench.current_panel.query_one("#rows", DataTable).row_count == 2


def test_rendering_names_the_files_and_refuses_to_replace_them(any_store,
                                                                tmp_path) -> None:
    pytest.importorskip("textual")
    _provider, settings = any_store
    asyncio.run(_drive_render(settings, tmp_path))
