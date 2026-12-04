"""The application: the case's checklist, and a screen for every step.

This *is* the product (D19). There is no command line: a person preparing a report
is shown what the case needs next rather than handed twenty subcommands, because
the steps have **dependencies** — a period needs accounts, an account needs Part I
values, values need statements — and a checklist can say "not yet, because X" where
a command line can only fail afterwards.

The left pane is the workflow ([[workflow]], D22) rendered: one line per step, its
state as a mark, and the step that is next. The right pane is that step's screen.
Adding an account drops you onto its values; adding a period drops you onto
accounts; entering values asks for the statements.

Everything that decides anything lives outside this module — in ``workflow.py``
(what is done) and ``App`` (what to do) — so the rules are unit-tested without a
terminal and what is left here is translation: form values into the arguments the
app takes, and results back onto the screen. The translators (:func:`money`,
:func:`day`, :func:`account_values`, …) are pure and tested on their own.

``textual`` is the ``tui`` extra.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Mapping, Sequence

from textual.app import App as TextualApp
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import (Button, Checkbox, DataTable, Footer, Header, Input,
                             Label, ListItem, ListView, Select, Static)
from textual_fspicker import FileOpen, SelectDirectory
from textual_fspicker import Filters as PathFilters

from .app import (AccountEdit, App, ImportOutcome, ImportRecord,
                  LabelFilter, RecordEdit, RecordFilter, RecordItem)
from .compute import (ASSET, LIABILITY_SECTIONS, RESIDUAL_TOLERANCE, ChangeLine,
                      ProposedChange, ReconciliationProposal,
                      ReconciliationUnavailable, change_lines)
from .domain import Account, AccountKind, LiabilityKind, Period, Provenance
from .ingest import (ExtractionRefused, ReaderUnavailable,
                     RemoteEndpointRefused, parse_amount, parse_date)
from .listing import (FINGERPRINT_WIDTH, LABEL_COLUMNS, RECORD_COLUMNS, label_row,
                      record_row)
from .tui import (ANY, EditLabel, Filters, day, describe_filter,
                  edit_from, money, optional_money, record_edit_from,
                  record_filter_from, describe_record_filter)
from .settings import LOW_CONFIDENCE
from .render import (DEFAULT_DOCUMENT_NAME, DEFAULT_WORKBOOK_NAME, DOCUMENT_SUFFIX,
                     OutputExistsError, RenderedArtifact, WORKBOOK_SUFFIX)
from .userconfig import resolve_endpoint
from .workflow import (ORDER, STEP_ACCOUNTS, STEP_ASSETS, STEP_CHANGES,
                       STEP_LABELS, STEP_LIABILITIES, STEP_PERIOD,
                       STEP_RECONCILE, STEP_RECORDS, STEP_RENDER, STEP_REPORT,
                       STEP_STATEMENTS, State, Step, next_step, progress)

# How a step's state reads on the left. A tick for done, and something honest for
# everything else — "not yet", "started", "waiting on X".
MARKS = {
    State.DONE: "✔",
    State.PARTIAL: "◐",
    State.TODO: "○",
    State.BLOCKED: "·",
}
# The colour a state is shown in, so the eye finds the unfinished ones.
STATE_STYLES = {
    State.DONE: "green",
    State.PARTIAL: "yellow",
    State.TODO: "",
    State.BLOCKED: "dim",
}

# What a Select shows when a value is not the account's — a real sentinel string
# rather than a blank, because a blank select value is awkward to round-trip.
NO_ACCOUNT = "(no account — property, vehicles, valuables)"
# The ChangeForm's answer for a line that is not tied to an account: its own amount,
# the way a sale or funds from outside the estate is.
FREE_AMOUNT = "(a free amount — a sale, funds from outside)"
# Nothing is ever preselected. A Select hands back its **first option** when no value
# was given, so a picker that offers a real choice must start on a placeholder — that
# is how a statement gets read into the wrong account by pressing one button.
PLACEHOLDER = "(choose…)"

# The formats the reader can turn into text; the reader names the missing extra if
# one is not installed. Used to filter the file chooser for a statement.
STATEMENT_SUFFIXES = frozenset({".csv", ".xlsx", ".pdf"})
# The label on the statement filter in the file chooser.
STATEMENT_FILTER_NAME = "Statements (*.csv, *.xlsx, *.pdf)"


# --------------------------------------------------------------------------- #
# pure: what the screen shows, and what a form means
# --------------------------------------------------------------------------- #
def mark_for(state: State) -> str:
    """The mark for a step's state."""
    return MARKS[state]


def step_rows(steps: Sequence[Step]) -> list[tuple[str, str]]:
    """The checklist as ``(key, one line of text)``, in order.

    The line carries the mark, the title, and the reason — the reason is the part
    that makes a checklist useful, because "waiting on accounts" tells you what to
    do next and a greyed-out row does not.
    """
    return [(step.key, "%s  %s" % (mark_for(step.state), step.title))
            for step in steps]


def progress_line(steps: Sequence[Step]) -> str:
    """The headline above the checklist: how far along, and what is next."""
    done, total = progress(steps)
    upcoming = next_step(steps)
    if upcoming is None:
        return "Every step is done — %d of %d" % (done, total)
    return "%d of %d done — next: %s" % (done, total, upcoming.title)


def picked(value: Any, accounts: Sequence[Account], *, what: str) -> Account | None:
    """Which account an asset lives in, or ``None`` for an asset that is not one.

    The same rule as :func:`chosen` — nothing is accepted until one of the offered
    answers was actually picked — with "nowhere" as one of the answers.
    """
    label = chosen(value, [NO_ACCOUNT] + [a.label for a in accounts], what=what)
    return None if label == NO_ACCOUNT else next(
        a for a in accounts if a.label == label)


def chosen(value: Any, allowed: Any, *, what: str) -> str:
    """The chosen value, or a ValueError saying what to pick.

    ``Select`` offers its first option when nothing has been chosen, and hands back a
    null sentinel when the selection was cleared — neither is a choice, and both would
    be silently accepted. So a value is only a value if it is **one of the options**,
    and anything else is refused by name.
    """
    if not isinstance(value, str) or value not in set(allowed):
        raise ValueError(what)
    return value


def period_values(values: Mapping[str, Any]) -> dict[str, Any]:
    """The arguments ``add_period`` takes, from a period form's values."""
    def required(key: str, label: str) -> str:
        text = str(values.get(key) or "").strip()
        if not text:
            raise ValueError("%s is required" % label)
        return text

    start = day(values.get("start"), field="start date")
    end = day(values.get("end"), field="end date")
    if end < start:
        raise ValueError("the period ends (%s) before it starts (%s)" % (end, start))
    return {
        "case_number": required("case", "case number"),
        "court": required("court", "court"),
        "subject_name": required("subject", "the ward"),
        "filer_name": required("filer", "the fiduciary"),
        "start_date": start,
        "end_date": end,
    }


def account_values(values: Mapping[str, Any], *, meta: Mapping[str, Any],
                   ) -> dict[str, Any]:
    """The arguments ``add_account`` takes, from an account form's values.

    The kind is checked against the vocabulary the engine reports (``App.meta``),
    so the screen never hard-codes a domain value. There is no owner: every
    registered account is the ward's, so the registry is the estate.
    """
    label = str(values.get("label") or "").strip()
    if not label:
        raise ValueError("an account label is required")
    kind = str(values.get("kind") or AccountKind.OTHER.value)
    if kind not in meta.get("account_kinds", ()):
        raise ValueError("%r is not an account kind this engine knows" % kind)

    def optional(key: str) -> str | None:
        text = str(values.get(key) or "").strip()
        return text or None

    return {
        "label": label,
        "kind": AccountKind(kind),
        "institution": optional("institution"),
        "number_last4": optional("last4"),
        "name": optional("name"),
    }


def account_edit_from(current: Account, wanted: Mapping[str, Any]) -> AccountEdit:
    """The *changes* an account form makes, relative to ``current``.

    ``wanted`` is what the form already resolved through :func:`account_values`,
    so this is a plain diff — only the fields that actually differ are sent, which
    is what makes saving an account unchanged record nothing. A changed label is a
    rename: the label is the identity, so that is how a typo is fixed.
    """
    edits: dict[str, Any] = {}
    if wanted["label"] != current.label:
        edits["label"] = wanted["label"]
    for field, had in (("kind", current.kind), ("institution", current.institution),
                       ("number_last4", current.number_last4),
                       ("name", current.name)):
        if field == "kind":
            if wanted[field] != had:
                edits[field] = wanted[field].value
        elif wanted[field] != had:
            edits[field] = wanted[field]
    return AccountEdit(**edits)


def asset_values(values: Mapping[str, Any]) -> dict[str, Any]:
    """The arguments ``set_asset_value`` takes, from a value form's values."""
    category = str(values.get("category") or "").strip()
    if not category:
        raise ValueError("the asset needs a name — it is what the report lists")
    return {
        "category": category,
        "beginning": money(values.get("beginning"), field="beginning value"),
        "ending": money(values.get("ending"), field="ending value"),
        # Part I.A's mortgage columns: blank for everything but an encumbered
        # property, which is why they are optional rather than zero.
        "lender": str(values.get("lender") or "").strip() or None,
        "mortgage_beginning": optional_money(
            values.get("mortgage_beginning"), field="mortgage owed at the beginning"),
        "mortgage_ending": optional_money(
            values.get("mortgage_ending"), field="mortgage owed at the end"),
    }


def liability_values(values: Mapping[str, Any]) -> dict[str, Any]:
    """The arguments ``add_liability`` takes, from a value form's values."""
    kind = str(values.get("kind") or "").strip()
    if not kind or kind == PLACEHOLDER:
        raise ValueError("choose the section of Part II this debt belongs to")
    description = str(values.get("description") or "").strip()
    if not description:
        raise ValueError("the liability needs a description — what is owed, and to whom")
    return {
        "kind": kind,
        "description": description,
        "balance": money(values.get("balance"), field="balance due"),
    }


def change_line(values: Mapping[str, Any],
                accounts: Sequence[Account] = ()) -> ChangeLine:
    """One Part IV line from a form's values.

    A line may name an **account** it explains instead of that account's calculated
    change; the free-amount answer (or no account field at all) leaves it a line in
    its own right. Anything else is refused by name — a link to no account is not a
    link.
    """
    label = str(values.get("label") or "").strip()
    if not label:
        raise ValueError("a change needs a label — it is what the report prints")
    amount = money(values.get("amount"), field="amount")
    # A disposal may also carry its net proceeds (sale price less selling costs);
    # the report prints them beside the increase/(decrease).
    sale_price = optional_money(values.get("sale_price"), field="sale price")
    named = str(values.get("account") or "").strip()
    account_id = None
    if named and named != FREE_AMOUNT:
        matches = [account for account in accounts if account.label == named]
        if not matches:
            raise ValueError("%r is not one of this case's accounts" % named)
        account_id = matches[0].id
    return ChangeLine(label, amount, account_id=account_id, sale_price=sale_price)


def remote_notice(endpoint: Any) -> str:
    """How to say where a statement is about to be sent, and whether that is
    somewhere else. Silence here would be the wrong default."""
    if endpoint.is_local:
        return "Reading with %s, on this machine." % endpoint.name
    return ("Reading with %s — NOT on this machine. The statement's contents "
            "will be sent there." % endpoint.name)


def statement_filters() -> PathFilters:
    """The file-chooser filter for a statement: what the reader can turn into text."""
    return PathFilters((STATEMENT_FILTER_NAME,
                        lambda path: path.suffix.lower() in STATEMENT_SUFFIXES))


def start_dir(value: Any) -> Path:
    """Where a file chooser should open: the typed path's folder, else home.

    Typing a path stays possible, so the chooser opens where the typist was looking;
    with nothing typed it opens at the home directory rather than the process's cwd,
    which is invisible on the screen.
    """
    text = str(value or "").strip()
    candidate = Path(text).expanduser() if text else Path.home()
    parent = candidate if candidate.is_dir() else candidate.parent
    return parent if parent.is_dir() else Path.home()


# --------------------------------------------------------------------------- #
# forms
# --------------------------------------------------------------------------- #
class _Form(ModalScreen):
    """Shared shape: a column of fields, then a line of buttons."""

    BINDINGS = [Binding("escape", "dismiss_form", "cancel")]

    def compose(self):
        with Vertical(id="form"):
            yield from self.fields()
            with Horizontal(classes="buttons"):
                yield from self.buttons()

    def fields(self):
        raise NotImplementedError

    def buttons(self):
        yield Button("Cancel", id="cancel")

    def action_dismiss_form(self) -> None:
        self.dismiss(None)


class Confirm(_Form):
    """A yes/no question about something that cannot be quietly undone.

    Deleting rows changes the report, so it is worth one deliberate press — and the
    question says what will happen, in the engine's own numbers, rather than asking
    "are you sure?" about nothing in particular.
    """

    def __init__(self, question: str, *, detail: str = "",
                 yes: str = "Yes") -> None:
        super().__init__()
        self._question = question
        self._detail = detail
        self._yes = yes

    def fields(self):
        yield Label(self._question, classes="heading")
        if self._detail:
            yield Label(self._detail, classes="notice")

    def buttons(self):
        yield Button(self._yes, variant="primary", id="yes")
        yield Button("Cancel", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "yes")


class PeriodForm(_Form):
    """Create a reporting period. Dismisses with the ``add_period`` arguments."""

    def __init__(self, meta: Mapping[str, Any]) -> None:
        super().__init__()
        self._meta = meta

    def fields(self):
        yield Label("The case", classes="heading")
        yield Label("case number", classes="field")
        yield Input(id="case")
        yield Label("court", classes="field")
        yield Input(id="court")
        yield Label("the ward (the person the report is about)", classes="field")
        yield Input(id="subject")
        yield Label("the fiduciary (who prepares it)", classes="field")
        yield Input(id="filer")
        yield Label("period starts", classes="field")
        yield Input(placeholder="2025-09-16", id="start")
        yield Label("period ends", classes="field")
        yield Input(placeholder="2026-09-16", id="end")

    def buttons(self):
        yield Button("Create", variant="primary", id="save")
        yield Button("Cancel", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id != "save":
            self.dismiss(None)
            return
        try:
            values = period_values({name: self.query_one("#%s" % name, Input).value
                                    for name in ("case", "court", "subject",
                                                 "filer", "start", "end")})
        except ValueError as exc:
            self.query_one("#form", Vertical).mount(Label(str(exc), classes="error"))
            return
        self.dismiss(values)


class AccountForm(_Form):
    """Register an account, or change one. Dismisses with the arguments."""

    def __init__(self, meta: Mapping[str, Any], *, account: Account | None = None,
                 editing: bool = False) -> None:
        super().__init__()
        self._meta = meta
        self._account = account
        self._editing = editing

    def fields(self):
        account = self._account
        yield Label("The account", classes="heading")
        yield Label("your name for it — this is its identity", classes="field")
        yield Input(value=account.label if account else "", id="label")
        yield Label("what kind — it selects which rules apply", classes="field")
        # Prefilled when changing an account (that is the truth about it, not a
        # default); left unchosen when registering one, because `other` matches no
        # rules and an account that silently gets it never labels anything. The
        # `value` argument is *omitted* rather than passed as None: Textual treats
        # None as an illegal value, not as "nothing chosen".
        kind: dict[str, Any] = {"prompt": "choose what kind of account this is",
                                "allow_blank": True, "id": "kind"}
        if account is not None:
            kind["value"] = account.kind.value
        yield Select(tuple((value, value) for value in self._meta["account_kinds"]),
                     **kind)
        yield Label("institution", classes="field")
        yield Input(value=(account.institution or "") if account else "",
                    id="institution")
        yield Label("last four digits", classes="field")
        yield Input(value=(account.number_last4 or "") if account else "", id="last4")
        yield Label("the institution's product name", classes="field")
        yield Input(value=(account.name or "") if account else "", id="name")

    def buttons(self):
        yield Button("Save" if self._editing else "Add", variant="primary",
                     id="save")
        yield Button("Cancel", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id != "save":
            self.dismiss(None)
            return
        try:
            values = account_values(
                {name: self.query_one("#%s" % name, Input).value
                 for name in ("label", "institution", "last4", "name")}
                | {"kind": chosen(
                    self.query_one("#kind", Select).value,
                    self._meta["account_kinds"],
                    what="choose what kind of account this is — it selects which "
                         "rules apply")},
                meta=self._meta)
        except ValueError as exc:
            self.query_one("#form", Vertical).mount(Label(str(exc), classes="error"))
            return
        self.dismiss(values)


class AssetValueForm(_Form):
    """One asset in the report: what it is, and what it was worth at each end.

    An asset does not have to be an account. A house, a vehicle or a valuation has
    no statements and no account number, so leaving the picker alone and naming it
    is the ordinary way to enter one — it goes on Part I all the same.
    """

    def __init__(self, accounts: Sequence[Account],
                 *, valuation: Any = None) -> None:
        super().__init__()
        self._accounts = list(accounts)
        self._valuation = valuation

    def fields(self):
        valuation = self._valuation
        yield Label("One asset (Part I of the report)", classes="heading")
        yield Label("which account holds it — or its own kind, for property, "
                    "vehicles and valuables", classes="field")
        where: dict[str, Any] = {"prompt": "where does this asset live?",
                                 "allow_blank": True, "id": "account"}
        if self._selected() is not None:
            where["value"] = self._selected()
        yield Select(self._choices(), **where)
        yield Label("what the report should call it", classes="field")
        yield Input(value=valuation.category if valuation else "", id="category")
        yield Label("beginning value", classes="field")
        yield Input(value=str(valuation.beginning) if valuation else "",
                    placeholder="14280.00", id="beginning")
        yield Label("ending value", classes="field")
        yield Input(value=str(valuation.ending) if valuation else "",
                    placeholder="2,565.61", id="ending")
        yield Label("mortgage — only for a property with a loan against it",
                    classes="heading")
        yield Label("who holds it (leave blank when there is no mortgage)",
                    classes="field")
        yield Input(value=(valuation.lender or "") if valuation else "",
                    placeholder="Wells Fargo", id="lender")
        yield Label("owed at the beginning (blank for no mortgage)", classes="field")
        yield Input(
            value=(str(valuation.mortgage_beginning)
                   if valuation and valuation.mortgage_beginning is not None else ""),
            placeholder="12,000.00", id="mortgage_beginning")
        yield Label("owed at the end (blank for no mortgage)", classes="field")
        yield Input(
            value=(str(valuation.mortgage_ending)
                   if valuation and valuation.mortgage_ending is not None else ""),
            placeholder="11,400.00", id="mortgage_ending")

    def _choices(self):
        """Where an asset can live: one of the accounts, or nowhere (property)."""
        return (((PLACEHOLDER, PLACEHOLDER), (NO_ACCOUNT, NO_ACCOUNT))
                + tuple((account.label, account.label) for account in self._accounts))

    def _selected(self) -> str | None:
        """The current link when changing one — otherwise nothing is chosen."""
        if self._valuation is None:
            return None
        linked = getattr(self._valuation, "account_id", None)
        for account in self._accounts:
            if account.id == linked:
                return account.label
        return NO_ACCOUNT

    def buttons(self):
        yield Button("Save", variant="primary", id="save")
        yield Button("Cancel", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id != "save":
            self.dismiss(None)
            return
        try:
            where = picked(self.query_one("#account", Select).value, self._accounts,
                           what="say where this asset lives — an account, or that "
                                "it is not one")
        except ValueError as exc:
            self.query_one("#form", Vertical).mount(Label(str(exc), classes="error"))
            return
        category = self.query_one("#category", Input).value
        account = where
        if not str(category).strip():
            # Naming the asset after the account is the helpful default, and the
            # user can still type something else.
            category = (account.display_name if account else "")
        try:
            values = asset_values({
                "category": category,
                "beginning": self.query_one("#beginning", Input).value,
                "ending": self.query_one("#ending", Input).value,
                "lender": self.query_one("#lender", Input).value,
                "mortgage_beginning":
                    self.query_one("#mortgage_beginning", Input).value,
                "mortgage_ending": self.query_one("#mortgage_ending", Input).value})
        except ValueError as exc:
            self.query_one("#form", Vertical).mount(Label(str(exc), classes="error"))
            return
        values["account"] = account.label if account else None
        self.dismiss(values)


class LiabilityForm(_Form):
    """One debt on Part II: its section, what is owed and to whom, and how much.

    Part II asks for a lender and loan, a card, a lien, or who is owed — so the
    description is the row's substance, not a note. The section starts unchosen: a
    debt filed under the wrong heading is still a debt, just one the court reads in
    the wrong place.
    """

    def fields(self):
        yield Label("One liability (Part II of the report)", classes="heading")
        yield Label("which section the form lists it under", classes="field")
        yield Select(tuple((title, kind.value)
                           for kind, title in LIABILITY_SECTIONS),
                     prompt="choose a section…", id="kind")
        yield Label("what is owed, and to whom", classes="field")
        yield Input(placeholder="Wells Fargo — auto loan 1234", id="description")
        yield Label("balance due", classes="field")
        yield Input(placeholder="4,500.00", id="balance")

    def buttons(self):
        yield Button("Save", variant="primary", id="save")
        yield Button("Cancel", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id != "save":
            self.dismiss(None)
            return
        try:
            values = liability_values({
                "kind": self.query_one("#kind", Select).value,
                "description": self.query_one("#description", Input).value,
                "balance": self.query_one("#balance", Input).value})
        except ValueError as exc:
            self.query_one("#form", Vertical).mount(Label(str(exc), classes="error"))
            return
        self.dismiss(values)


class ImportForm(_Form):
    """Choose the file and the account it belongs to, and say where it will go."""

    def __init__(self, accounts: Sequence[Account], endpoint: Any) -> None:
        super().__init__()
        self._accounts = list(accounts)
        self._endpoint = endpoint

    def fields(self):
        yield Label("Read a statement", classes="heading")
        yield Label(remote_notice(self._endpoint), classes="notice")
        yield Label("the file", classes="field")
        yield Input(placeholder="/path/to/statement.csv", id="path")
        yield Label("the account it belongs to", classes="field")
        # Deliberately unchosen: reading a whole statement into the wrong account is
        # one button away otherwise, and it is not a mistake you can undo by accident.
        yield Select(tuple((a.label, a.label) for a in self._accounts),
                     prompt="choose the account this statement belongs to",
                     allow_blank=True, id="account")

    def buttons(self):
        yield Button("Choose a file…", id="browse")
        yield Button("Read it", variant="primary", id="save")
        yield Button("Cancel", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "browse":
            self.app.push_screen(
                FileOpen(location=start_dir(self.query_one("#path", Input).value),
                         title="Choose a statement",
                         filters=statement_filters()),
                self._chosen)
            return
        if event.button.id != "save":
            self.dismiss(None)
            return
        path = str(self.query_one("#path", Input).value).strip()
        if not path:
            self.query_one("#form", Vertical).mount(
                Label("a file path is required", classes="error"))
            return
        if not Path(path).is_file():
            self.query_one("#form", Vertical).mount(
                Label("no such file: %s" % path, classes="error"))
            return
        try:
            account = chosen(self.query_one("#account", Select).value,
                             [a.label for a in self._accounts],
                             what="choose the account this statement belongs to")
        except ValueError as exc:
            self.query_one("#form", Vertical).mount(Label(str(exc), classes="error"))
            return
        self.dismiss({"path": path, "account": account})

    def _chosen(self, path: object) -> None:
        """A file the chooser returned — dropped into the field, not submitted."""
        if path is not None:
            self.query_one("#path", Input).value = str(path)


class RecordForm(_Form):
    """One ledger row: which account it is in, when, how much, and what it was.

    Adding asks you to choose the account — nothing is preselected. Changing one is
    prefilled with the row as it stands, including the account it is *actually* in,
    because moving a row to another account is the point of this form.
    """

    def __init__(self, accounts: Sequence[Account], *,
                 item: RecordItem | None = None) -> None:
        super().__init__()
        self._accounts = list(accounts)
        self._item = item

    def fields(self):
        item = self._item
        yield Label("One record", classes="heading")
        yield Label("the account it is in", classes="field")
        where: dict[str, Any] = {"prompt": "choose the account this row is in",
                                 "allow_blank": True, "id": "account"}
        if item is not None:
            where["value"] = item.account.label
        yield Select(tuple((a.label, a.label) for a in self._accounts), **where)
        yield Label("date", classes="field")
        yield Input(value=(item.transaction.date.isoformat() if item else ""),
                    placeholder="2026-01-06", id="date")
        yield Label("amount — negative is money out", classes="field")
        yield Input(value=(str(item.transaction.amount) if item else ""),
                    placeholder="-88.10", id="amount")
        yield Label("description — what the row is", classes="field")
        yield Input(value=(item.transaction.description if item else ""),
                    placeholder="KOHLS #1043", id="description")

    def buttons(self):
        yield Button("Save" if self._item else "Add", variant="primary", id="save")
        yield Button("Cancel", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id != "save":
            self.dismiss(None)
            return
        try:
            values = {
                "account": chosen(
                    self.query_one("#account", Select).value,
                    [a.label for a in self._accounts],
                    what="choose the account this row is in"),
                "date": day(self.query_one("#date", Input).value, field="date"),
                "amount": money(self.query_one("#amount", Input).value,
                                field="amount"),
                "description": str(
                    self.query_one("#description", Input).value or "").strip(),
            }
            if not values["description"]:
                raise ValueError("a description is required — it is what the row is")
        except ValueError as exc:
            self.query_one("#form", Vertical).mount(Label(str(exc), classes="error"))
            return
        self.dismiss(values)


class RecordFilters(_Form):
    """One field per column; a blank field means "do not constrain this column"."""

    def __init__(self, current: RecordFilter, accounts: Sequence[Account],
                 *, meta: Mapping[str, Any]) -> None:
        super().__init__()
        self._current = current
        self._accounts = list(accounts)
        self._meta = meta

    def fields(self):
        current = self._current
        for label, name, widget in (
            ("account", "account", Select(
                ((ANY, ANY),) + tuple((a.label, a.label) for a in self._accounts),
                value=current.account or ANY, allow_blank=False, id="account")),
            ("date from", "date_from", Input(
                value=current.date_from.isoformat() if current.date_from else "",
                id="date-from")),
            ("date to", "date_to", Input(
                value=current.date_to.isoformat() if current.date_to else "",
                id="date-to")),
            ("amount from", "amount_from", Input(
                value=str(current.amount_from) if current.amount_from is not None else "",
                id="amount-from")),
            ("amount to", "amount_to", Input(
                value=str(current.amount_to) if current.amount_to is not None else "",
                id="amount-to")),
            ("description contains", "description", Input(
                value=current.description or "", id="description")),
            ("type", "tx_type", Select(
                ((ANY, ANY),) + tuple((t, t) for t in self._meta["types"]),
                value=current.tx_type or ANY, allow_blank=False, id="type")),
            ("income class", "income_class", Select(
                ((ANY, ANY),) + tuple((c, c) for c in self._meta["income_classes"]),
                value=current.income_class or ANY, allow_blank=False,
                id="income-class")),
            ("payee contains", "payee", Input(value=current.payee or "", id="payee")),
            ("source", "source", Input(value=current.source or "", id="source")),
            ("shape (fingerprint or its first few characters)", "shape", Input(
                value=current.shape or "", id="shape")),
        ):
            yield Label(label, classes="field")
            yield widget

    def buttons(self):
        yield Button("Apply", variant="primary", id="apply")
        yield Button("Clear", id="clear")
        yield Button("Cancel", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cancel":
            self.dismiss(None)
            return
        if event.button.id == "clear":
            self.dismiss(RecordFilter())
            return
        try:
            picked_filter = record_filter_from({
                "account": self.query_one("#account", Select).value,
                "date_from": self.query_one("#date-from", Input).value,
                "date_to": self.query_one("#date-to", Input).value,
                "amount_from": self.query_one("#amount-from", Input).value,
                "amount_to": self.query_one("#amount-to", Input).value,
                "description": self.query_one("#description", Input).value,
                "tx_type": self.query_one("#type", Select).value,
                "income_class": self.query_one("#income-class", Select).value,
                "payee": self.query_one("#payee", Input).value,
                "source": self.query_one("#source", Input).value,
                "shape": self.query_one("#shape", Input).value,
            })
        except ValueError as exc:
            self.query_one("#form", Vertical).mount(Label(str(exc), classes="error"))
            return
        self.dismiss(picked_filter)


class ChangeForm(_Form):
    """One Part IV line: something the ledger cannot show.

    It may **name an account**, in which case it explains that account's movement
    its own way and replaces the line the engine would calculate from Part I —
    rather than being listed beside it and counting the same movement twice. An
    investment with no line of its own needs no entry here at all.
    """

    def __init__(self, accounts: Sequence[Account] = ()) -> None:
        super().__init__()
        self._accounts = list(accounts)

    def fields(self):
        yield Label("A change the ledger cannot show", classes="heading")
        yield Label("what it was", classes="field")
        yield Input(placeholder="Real estate sold", id="label")
        yield Label("the amount (negative if money left the estate)", classes="field")
        yield Input(placeholder="-15000", id="amount")
        yield Label("if it is a sale: the sale price less selling costs "
                    "(leave blank otherwise)", classes="field")
        yield Input(placeholder="15000", id="sale_price")
        if self._accounts:
            yield Label("does it explain an account's change? (an investment's "
                        "movement is worked out for you otherwise)", classes="field")
            yield Select(((FREE_AMOUNT, FREE_AMOUNT),)
                         + tuple((a.label, a.label) for a in self._accounts),
                         value=FREE_AMOUNT, allow_blank=False, id="account")

    def buttons(self):
        yield Button("Add", variant="primary", id="save")
        yield Button("Cancel", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id != "save":
            self.dismiss(None)
            return
        try:
            self.dismiss(change_line(
                {"label": self.query_one("#label", Input).value,
                 "amount": self.query_one("#amount", Input).value,
                 "sale_price": self.query_one("#sale_price", Input).value,
                 "account": self._named_account()},
                self._accounts))
        except ValueError as exc:
            self.query_one("#form", Vertical).mount(Label(str(exc), classes="error"))

    def _named_account(self) -> str:
        """The chosen account, or the free-amount answer when there is no picker."""
        if not self._accounts:
            return FREE_AMOUNT
        return self.query_one("#account", Select).value


# --------------------------------------------------------------------------- #
# panels: one screen per step
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class TableRow:
    """One row of a step's table: the key that identifies it, and its cells.

    ``key`` is the identity Textual redraws by (so a highlighted row does not jump
    when the table is refilled); ``cells`` are the display strings, in the same order
    as the panel's ``COLUMNS``. Every ``rows()`` yields these rather than a bare
    ``(key, cells)`` pair, so a row reads as a row and not as a nested tuple.
    """

    key: str
    cells: tuple[str, ...]


class StepPanel(VerticalScroll):
    """The body of one step: a table of what there is, and the buttons that change
    it. Subclasses say what to show and what can be done."""

    COLUMNS: tuple[str, ...] = ()

    def __init__(self, workbench: "Workbench", step: Step) -> None:
        super().__init__(id=step.key or "panel")
        self.workbench = workbench
        self.step = step

    @property
    def engine(self) -> App:
        return self.workbench.engine

    @property
    def period_id(self) -> str | None:
        """The case this panel is showing — ``None`` before a period exists."""
        return self.workbench.period_id

    def accounts(self) -> list[Account]:
        """The case's accounts (empty when no case is open)."""
        return self.engine.list_accounts(self.period_id) if self.period_id else []

    def compose(self):
        yield Label("", classes="heading", id="heading")
        table = DataTable(cursor_type="row", zebra_stripes=True, id="rows")
        table.add_columns(*self.COLUMNS)
        yield table
        with Horizontal(classes="buttons"):
            yield from self.buttons()

    def buttons(self):
        yield from ()

    def reload(self) -> None:
        """Show this step as it now stands: its reason, and its rows."""
        self.query_one("#heading", Label).update(self.heading())
        table = self.query_one(DataTable)
        table.clear()
        for row in self.rows():
            table.add_row(*row.cells, key=row.key)

    def heading(self) -> str:
        return "%s   %s" % (self.step.title, self.step.detail)

    def rows(self):
        raise NotImplementedError

    def note(self, message: str, *, error: bool = False) -> None:
        self.workbench.note(message, error=error)

    def refresh_all(self, message: str = "") -> None:
        """Re-read the case, redraw the checklist, and stay on this step."""
        self.workbench.reload(message)

    def _blocked(self, what: str) -> bool:
        """Refuse to work a step that is not reached — BLOCKED stops work.

        A step that has not been reached has nothing to file, verify or render, and
        doing it anyway is how a snapshot lands on a case that is not ready. So the
        button says what it is waiting on rather than storing one.
        """
        if self.step.state is State.BLOCKED:
            self.note("can't %s yet — %s" % (what, self.step.detail), error=True)
            return True
        return False


class PeriodPanel(StepPanel):
    COLUMNS = ("case", "court", "the ward", "fiduciary", "period")

    def rows(self):
        for period in self.engine.list_periods():
            yield TableRow(period.id, (period.case_number, period.court,
                                       period.subject_name, period.filer_name,
                                       "%s to %s" % (period.start_date, period.end_date)))

    def buttons(self):
        yield Button("New period", variant="primary", id="add")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id != "add":
            return
        self.workbench.push_screen(PeriodForm(self.engine.meta()),
                                   self._created)

    def _created(self, values: dict[str, Any] | None) -> None:
        if values is None:
            return
        try:
            period = self.engine.add_period(actor=self.workbench.actor, **values)
        except (ValueError, KeyError) as exc:
            self.note("could not add the period: %s" % exc, error=True)
            return
        # Stay put: the checklist shows the next step waiting, and it is yours to
        # move to.
        self.workbench.set_period(period.id)
        self.note("period created for %s" % period.subject_name)


class AccountsPanel(StepPanel):
    """The ward's accounts — the registry that *is* the case's estate.

    Every account here belongs to the open case, which is what makes it the thing
    that decides whether a transfer stayed inside that case. Select a row to change
    it: a label is the identity, so a changed label is a rename.
    """

    COLUMNS = ("account", "kind", "institution", "last four", "product name")

    def rows(self):
        for account in self.accounts():
            yield TableRow(account.label, (account.label, account.kind.value,
                                           account.institution or "-",
                                           account.number_last4 or "-",
                                           account.name or "-"))

    def buttons(self):
        yield Button("Add account", variant="primary", id="add")
        yield Button("Change the selected account", id="edit")
        yield Button("Remove the selected account", id="remove")

    def _selected(self) -> Account | None:
        table = self.query_one(DataTable)
        if table.cursor_row < 0:
            return None
        accounts = self.accounts()
        return (accounts[table.cursor_row]
                if table.cursor_row < len(accounts) else None)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "add":
            self.workbench.push_screen(AccountForm(self.engine.meta()),
                                       self._added)
        elif event.button.id == "edit":
            self._edit_selected()
        elif event.button.id == "remove":
            self._remove_selected()

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        self._edit_selected()

    def _edit_selected(self) -> None:
        account = self._selected()
        if account is None:
            self.note("select an account first", error=True)
            return
        self.workbench.push_screen(
            AccountForm(self.engine.meta(), account=account, editing=True),
            lambda values: self._changed(account, values))

    def _changed(self, account: Account, values: dict[str, Any] | None) -> None:
        if values is None:
            return
        try:
            edit = account_edit_from(account, values)
        except (ValueError, KeyError) as exc:
            self.note("could not save the account: %s" % exc, error=True)
            return
        if edit.is_empty:
            self.note("nothing changed")
            return
        try:
            self.engine.edit_account(self.period_id, account.label, edit,
                                     actor=self.workbench.actor)
        except (ValueError, KeyError) as exc:
            self.note("could not save the account: %s" % exc, error=True)
            return
        self.refresh_all("account updated")

    def _remove_selected(self) -> None:
        account = self._selected()
        if account is None:
            self.note("select an account first", error=True)
            return
        try:
            self.engine.remove_account(self.period_id, account.label,
                                       actor=self.workbench.actor)
        except (ValueError, KeyError) as exc:
            # Refused while it still holds rows: an account with transactions is
            # either wrongly named (change it) or worth understanding.
            self.note(str(exc), error=True)
            return
        self.refresh_all("account removed")

    def _added(self, values: dict[str, Any] | None) -> None:
        if values is None:
            return
        try:
            account = self.engine.add_account(self.period_id,
                                              actor=self.workbench.actor, **values)
        except (ValueError, KeyError) as exc:
            self.note("could not add the account: %s" % exc, error=True)
            return
        # Stay put — there are usually more accounts to enter.
        self.refresh_all("%s added" % account.label)


class AssetsPanel(StepPanel):
    """Part I of the report: every asset, valued at both ends of the period.

    Account-backed assets come from the registry; anything else — a house, a
    vehicle — is entered here with its own name and no account.
    """

    COLUMNS = ("asset", "backed by", "beginning", "ending", "mortgage")

    def rows(self):
        period_id = self.workbench.period_id
        if not period_id:
            return
        accounts = self.accounts()
        by_id = {account.id: account for account in accounts}
        for valuation in self.engine.list_asset_values(period_id):
            linked = by_id.get(valuation.account_id or "")
            yield TableRow(valuation.id, (
                valuation.category, linked.label if linked else "no account",
                _cash(valuation.beginning), _cash(valuation.ending),
                _mortgage_cell(valuation)))

    def buttons(self):
        yield Button("Add or change an asset", variant="primary", id="set")
        yield Button("Add an asset that is not an account", id="set-unowned")
        yield Button("Remove the selected asset", id="remove")
        yield Button("Read a balance off a statement", id="import")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id in ("set", "set-unowned"):
            self.workbench.push_screen(
                AssetValueForm(self._assets()), self._set)
        elif event.button.id == "remove":
            self._remove_selected()
        elif event.button.id == "import":
            self.workbench.goto(STEP_STATEMENTS,
                               "pick the statement that states the balance")

    def _assets(self) -> list[Account]:
        return self.accounts()

    def _selected(self) -> Any:
        """The valuation under the cursor, if any."""
        table = self.query_one(DataTable)
        if table.cursor_row < 0:
            return None
        period_id = self.workbench.period_id
        if not period_id:
            return None
        rows = list(self.engine.list_asset_values(period_id))
        return rows[table.cursor_row] if table.cursor_row < len(rows) else None

    def _set(self, values: dict[str, Any] | None) -> None:
        if values is None:
            return
        period_id = self.workbench.period_id
        if not period_id:
            self.note("create the period first", error=True)
            return
        label = values.pop("account")
        account = self.engine.get_account(period_id, label) if label else None
        try:
            self.engine.set_asset_value(
                period_id, account_id=(account.id if account else None),
                actor=self.workbench.actor, **values)
        except (ValueError, KeyError) as exc:
            self.note("could not save the asset: %s" % exc, error=True)
            return
        self.refresh_all("asset saved")

    def _remove_selected(self) -> None:
        valuation = self._selected()
        if valuation is None:
            self.note("select an asset to remove", error=True)
            return
        self.engine.remove_asset_value(self.workbench.period_id, valuation.id,
                                      actor=self.workbench.actor)
        self.refresh_all("asset removed")


class LiabilitiesPanel(StepPanel):
    """Part II — the debts the filer states, or a confirmed "none".

    Neither is derived: a card balance is not the net of the rows imported, so the
    row is entered. The other answer is "there are none", and it carries a date —
    the thing the report's old hard-coded zero could never have.
    """

    COLUMNS = ("section", "debt", "balance due")

    def rows(self):
        period_id = self.period_id
        if not period_id:
            return
        for liability in self.engine.list_liabilities(period_id):
            yield TableRow(liability.id, (
                _liability_title(liability.kind), liability.description,
                _cash(liability.balance)))

    def buttons(self):
        yield Button("Add a liability", variant="primary", id="add")
        yield Button("Remove the selected liability", id="remove")
        yield Button("Confirm there are none", id="none")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "add":
            self.workbench.push_screen(LiabilityForm(), self._added)
        elif event.button.id == "remove":
            self._remove_selected()
        elif event.button.id == "none":
            self._confirm_none()

    def _added(self, values: dict[str, Any] | None) -> None:
        if values is None:
            return
        if not self.workbench.period_id:
            self.note("create the period first", error=True)
            return
        try:
            self.engine.add_liability(self.workbench.period_id,
                                      actor=self.workbench.actor, **values)
        except (ValueError, KeyError) as exc:
            self.note("could not save the liability: %s" % exc, error=True)
            return
        self.refresh_all("liability added")

    def _selected(self) -> Any:
        """The liability under the cursor, if any."""
        table = self.query_one(DataTable)
        if table.cursor_row < 0 or not self.period_id:
            return None
        rows = list(self.engine.list_liabilities(self.period_id))
        return rows[table.cursor_row] if table.cursor_row < len(rows) else None

    def _remove_selected(self) -> None:
        liability = self._selected()
        if liability is None:
            self.note("select a liability to remove", error=True)
            return
        self.workbench.push_screen(
            Confirm("Remove this liability?",
                    detail="%s — %s. Part II goes back to being unanswered."
                           % (_liability_title(liability.kind),
                              liability.description[:40]),
                    yes="Remove it"),
            lambda yes: self._removed(liability, yes))

    def _removed(self, liability: Any, yes: bool | None) -> None:
        if not yes or not self.period_id:
            return
        try:
            self.engine.remove_liability(self.period_id, liability.id,
                                         actor=self.workbench.actor)
        except (ValueError, KeyError) as exc:
            self.note("could not remove the liability: %s" % exc, error=True)
            return
        self.refresh_all("liability removed")

    def _confirm_none(self) -> None:
        """Answer with "none" — asked before it is recorded, and dated when it is."""
        self.workbench.push_screen(
            Confirm("Confirm Part II: no liabilities?",
                    detail="The report will state that there are none, as of today. "
                           "Adding a debt later reopens the section.",
                    yes="There are none"),
            self._confirmed_none)

    def _confirmed_none(self, yes: bool | None) -> None:
        if not yes or not self.period_id:
            return
        try:
            self.engine.confirm_no_liabilities(self.period_id,
                                               actor=self.workbench.actor)
        except (ValueError, KeyError) as exc:
            self.note(str(exc), error=True)
            return
        self.refresh_all("Part II confirmed: no liabilities")


class StatementsPanel(StepPanel):
    COLUMNS = ("account", "rows", "kind")

    def rows(self):
        counts = (self.engine.transaction_counts(self.period_id)
                  if self.period_id else {})
        for account in self.accounts():
            yield TableRow(account.label, (account.label,
                                           str(counts.get(account.label, 0)),
                                           account.kind.value))

    def buttons(self):
        yield Button("Read a statement", variant="primary", id="import")
        yield Button("Undo the last import", id="undo")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "import":
            self._read(event.button)
        elif event.button.id == "undo":
            self._undo()

    def _read(self, button: Button | None = None) -> None:
        accounts = self.accounts()
        if not accounts:
            self.note("register an account first", error=True)
            return
        self.workbench.push_screen(
            ImportForm(accounts, resolve_endpoint()),
            lambda chosen: self._import(chosen, button))

    def _undo(self) -> None:
        """Reverse the last statement read — the way back from a wrong account."""
        record = self.engine.last_import()
        if record is None:
            self.note("there is nothing to undo: no statement has been read since "
                      "the undo was added", error=True)
            return
        self.workbench.push_screen(
            Confirm("Remove the rows that statement added?",
                    detail="%s went into %s — %d rows. Until the report is filed "
                           "again it will not tie out."
                           % (record.file, record.account_label, record.added),
                    yes="Remove them"),
            lambda yes: self._undone(record, yes))

    def _undone(self, record: ImportRecord, yes: bool | None) -> None:
        if not yes:
            return
        removed = self.engine.undo_import(record.import_id,
                                         actor=self.workbench.actor)
        if removed:
            self.refresh_all("removed %d rows that came from %s"
                             % (removed, record.file))
        else:
            self.refresh_all("nothing left to remove — those rows are gone already")

    def _import(self, chosen: dict[str, Any] | None,
                button: Button | None = None) -> None:
        if chosen is None:
            return
        self.workbench.read_statement(chosen["path"], chosen["account"],
                                      button=button)


class RecordsPanel(StepPanel):
    """The ledger rows themselves — where a wrong row is found and fixed.

    This step reviews the **rows**: a wrong account, a wrong date, a duplicate, or a
    row that is not a transaction at all. The step *after* it reviews the **shapes**
    the rows make ("all Kohl's are expenses"), and that is why this one comes first —
    a row's description is part of the shape a label is keyed to, so correcting a row
    here can move its shape. A shape can be asked for its own rows from there, which
    lands back here with the filter already set (``RecordFilter.shape``).
    """

    COLUMNS = RECORD_COLUMNS

    def __init__(self, workbench: "Workbench", step: Step) -> None:
        super().__init__(workbench, step)
        self._items: list[RecordItem] = []

    def heading(self) -> str:
        return "%s   %s   ·   %s" % (
            self.step.title, self.step.detail,
            describe_record_filter(self.workbench.record_filter))

    def rows(self):
        self._items = self.engine.list_records(
            self.workbench.record_filter, period_id=self.workbench.period_id)
        for item in self._items:
            yield TableRow(item.transaction.id, record_row(item))

    def buttons(self):
        yield Button("Add a record", variant="primary", id="add")
        yield Button("Change the selected record", id="edit")
        yield Button("Remove the selected record", id="remove")
        yield Button("Filters", id="filters")
        yield Button("Clear filters", id="clear")

    def _selected(self) -> RecordItem | None:
        table = self.query_one(DataTable)
        if table.cursor_row < 0:
            return None
        return (self._items[table.cursor_row]
                if table.cursor_row < len(self._items) else None)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        accounts = self.accounts()
        if event.button.id == "add":
            if not accounts:
                self.note("register an account first", error=True)
                return
            self.workbench.push_screen(RecordForm(accounts), self._added)
        elif event.button.id == "edit":
            self._edit_selected()
        elif event.button.id == "remove":
            self._remove_selected()
        elif event.button.id == "filters":
            self.workbench.push_screen(
                RecordFilters(self.workbench.record_filter, accounts,
                              meta=self.engine.meta()),
                self._filtered)
        elif event.button.id == "clear":
            self.workbench.set_record_filter(None)

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        self._edit_selected()

    def _filtered(self, picked_filter: RecordFilter | None) -> None:
        if picked_filter is not None:
            self.workbench.set_record_filter(picked_filter)

    def _added(self, values: dict[str, Any] | None) -> None:
        if values is None:
            return
        try:
            record = self.engine.add_record(
                period_id=self.workbench.period_id, actor=self.workbench.actor,
                **values)
        except (ValueError, KeyError) as exc:
            self.note("could not add the record: %s" % exc, error=True)
            return
        self.refresh_all("record added — %s, %s"
                         % (record.transaction.date, record.transaction.amount))

    def _edit_selected(self) -> None:
        item = self._selected()
        if item is None:
            self.note("select a record first", error=True)
            return
        accounts = self.accounts()
        self.workbench.push_screen(
            RecordForm(accounts, item=item),
            lambda values: self._changed(item, values))

    def _changed(self, item: RecordItem, values: dict[str, Any] | None) -> None:
        if values is None:
            return
        try:
            edit = record_edit_from(item, values)
        except ValueError as exc:
            self.note("could not save the record: %s" % exc, error=True)
            return
        if edit.is_empty:
            self.note("nothing changed")
            return
        try:
            self.engine.edit_record(item.transaction.id, edit,
                                    period_id=self.workbench.period_id,
                                    actor=self.workbench.actor)
        except (ValueError, KeyError) as exc:
            self.note("could not save the record: %s" % exc, error=True)
            return
        # A changed description or amount is a changed *shape*, so the label that used
        # to cover this row may not apply to it any more.
        moved = "account" in edit.overrides() and edit.account is not None
        self.refresh_all("record changed%s — label it again if its shape moved"
                         % (" and moved account" if moved else ""))

    def _remove_selected(self) -> None:
        item = self._selected()
        if item is None:
            self.note("select a record first", error=True)
            return
        row = item.transaction
        self.workbench.push_screen(
            Confirm("Remove this record?",
                    detail="%s  %s  %s — the report will not tie out until it is "
                           "filed again."
                           % (row.date, row.amount, row.description[:40]),
                    yes="Remove it"),
            lambda yes: self._removed(item, yes))

    def _removed(self, item: RecordItem, yes: bool | None) -> None:
        if not yes:
            return
        try:
            description = self.engine.remove_record(item.transaction.id,
                                                    actor=self.workbench.actor)
        except (ValueError, KeyError) as exc:
            self.note("could not remove the record: %s" % exc, error=True)
            return
        self.refresh_all("removed %r" % description[:40])


class LabelsPanel(StepPanel):
    """The labels — **one row per shape**, which is what makes this a review.

    A label is keyed to a shape (account kind, sign, normalised description), so one
    row here covers every transaction of its shape: ``ROWS`` says how many, and
    editing the row writes the label for all of them. That is the whole reason to
    review *here* rather than per transaction — one decision, correctly made once,
    applies to the eighty-eight rows that look like it.

    Rows are reviewed next door, in Records, which is why a shape can be asked for
    its own rows (:meth:`_show_selected_rows`) — the loop between the two steps.
    """

    COLUMNS = LABEL_COLUMNS

    def __init__(self, workbench: "Workbench", step: Step) -> None:
        super().__init__(workbench, step)
        self._items: list[Any] = []

    def rows(self):
        self._items = (self.engine.list_labels(self.period_id,
                                               self.workbench.label_filter)
                       if self.period_id else [])
        for item in self._items:
            yield TableRow(item.fingerprint, label_row(item))

    def heading(self) -> str:
        # The filters are named here as well as in the status bar: a filter you
        # cannot see is a filter you have forgotten about, and this step's list can
        # be as short as one shape.
        return "%s   %s   ·   %s" % (
            self.step.title, self.step.detail,
            describe_filter(self.workbench.label_filter))

    def buttons(self):
        yield Button("Categorize", variant="primary", id="categorize")
        yield Button("Filters", id="filters")
        yield Button("Only the shaky ones", id="shaky")
        yield Button("Show these rows", id="show-rows")
        yield Button("Clear filters", id="clear")

    def _selected(self) -> Any | None:
        table = self.query_one(DataTable)
        if table.cursor_row < 0:
            return None
        return (self._items[table.cursor_row]
                if table.cursor_row < len(self._items) else None)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "categorize":
            self.workbench.categorize(event.button)
        elif event.button.id == "filters":
            self.workbench.push_screen(
                Filters(self.workbench.label_filter), self._filtered)
        elif event.button.id == "shaky":
            self.workbench.toggle_shaky()
        elif event.button.id == "show-rows":
            self._show_selected_rows()
        elif event.button.id == "clear":
            self.workbench.set_filter(None)

    def _show_selected_rows(self) -> None:
        """Go to the rows this shape covers, filtered to exactly those.

        The other half of the loop: this step reviews the shape, Records reviews the
        rows, and you need to be able to look at the rows a label is about before
        deciding the label is right — otherwise "88 transactions" is a number you
        have to take on faith.
        """
        item = self._selected()
        if item is None:
            self.note("select a shape first", error=True)
            return
        self.workbench.show_rows_behind(item.fingerprint)

    def _filtered(self, chosen: Any) -> None:
        if chosen is not None:
            self.workbench.set_filter(chosen)

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        item = self._selected()
        if item is None:
            return
        self.workbench.push_screen(EditLabel(item, actor=self.workbench.actor),
                                   lambda edit: self._edited(item, edit))

    def _edited(self, item: Any, edit: Any) -> None:
        if edit is None:
            return
        if edit.is_empty:
            self.note("nothing changed")
            return
        try:
            self.engine.edit_label(self.period_id, item.fingerprint, edit,
                                   actor=self.workbench.actor)
        except (KeyError, ValueError) as exc:
            self.note("could not save: %s" % exc, error=True)
            return
        self.refresh_all("saved %s — %d row%s relabeled"
                         % (item.fingerprint[:FINGERPRINT_WIDTH], item.occurrences,
                            "" if item.occurrences == 1 else "s"))


class ChangesPanel(StepPanel):
    COLUMNS = ("what it was", "amount", "source")

    def rows(self):
        for change in self._changes():
            label = change.label
            if change.sale_price is not None:
                label += "  (sale price less costs %s)" % _cash(change.sale_price)
            yield TableRow(change.id, (label, _cash(change.amount),
                                       _change_source(change)))

    def _changes(self):
        period_id = self.workbench.period_id
        return self.engine.list_changes(period_id) if period_id else []

    def heading(self) -> str:
        # The Part IV inputs are rows now, so there is no file to point at — say so,
        # because "where did it save?" was a real question when there was one — and
        # point at where the calculated lines live, which are not rows.
        return ("%s   %s   ·   stored with the case · an investment's movement is "
                "calculated for you, on *Summary reconciliation*"
                % (self.step.title, self.step.detail))

    def buttons(self):
        yield Button("Add a change", variant="primary", id="add")
        yield Button("Remove the selected change", id="remove")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "add":
            self.workbench.push_screen(ChangeForm(self.accounts()), self._added)
        elif event.button.id == "remove":
            self._remove_selected()

    def _added(self, line: ChangeLine | None) -> None:
        if line is None:
            return
        period_id = self.workbench.period_id
        if not period_id:
            self.note("create the period first", error=True)
            return
        try:
            self.engine.add_change(period_id, label=line.label, amount=line.amount,
                                   account_id=line.account_id,
                                   sale_price=line.sale_price,
                                   actor=self.workbench.actor)
        except (ValueError, KeyError) as exc:
            self.note("could not record the change: %s" % exc, error=True)
            return
        self.refresh_all("change recorded")

    def _remove_selected(self) -> None:
        table = self.query_one(DataTable)
        changes = self._changes()
        if table.cursor_row < 0 or table.cursor_row >= len(changes):
            self.note("select a change to remove", error=True)
            return
        try:
            label = self.engine.remove_change(changes[table.cursor_row].id,
                                              actor=self.workbench.actor)
        except KeyError as exc:
            self.note("could not remove the change: %s" % exc, error=True)
            return
        self.refresh_all("removed %r" % label)


class SummaryPanel(StepPanel):
    """The Summary, on its own — the identity the whole report exists to satisfy.

    ``beginning + income - disbursements + changes`` must reach ``ending``. When it
    does, this step is done and the report may be filed; when it does not, the
    residual is *what is unexplained*, and **Ask the model to reconcile** is the way
    to work it down. The Part IV lines are shown beneath, because the changes total
    is the one figure in the identity nobody can read on its own.
    """

    COLUMNS = ("line", "amount")
    CHANGE_COLUMNS = ("Part IV line", "amount", "how it is known")

    def compose(self):
        yield Label("", classes="heading", id="heading")
        identity = DataTable(cursor_type="row", zebra_stripes=True, id="identity")
        identity.add_columns(*self.COLUMNS)
        yield identity
        yield Label("the changes in assets (Part IV)", classes="field",
                    id="changes-label")
        changes = DataTable(cursor_type="row", zebra_stripes=True, id="changes")
        changes.add_columns(*self.CHANGE_COLUMNS)
        yield changes
        with Horizontal(classes="buttons"):
            yield from self.buttons()

    def reload(self) -> None:
        """Show the identity, then every line that makes up its changes."""
        self.query_one("#heading", Label).update(self.heading())
        identity = self.query_one("#identity", DataTable)
        identity.clear()
        for row in self.rows():
            identity.add_row(*row.cells, key=row.key)
        changes = self.query_one("#changes", DataTable)
        changes.clear()
        for row in self.change_rows():
            changes.add_row(*row.cells, key=row.key)

    def heading(self) -> str:
        return "%s   %s" % (self.step.title, self.step.detail)

    def rows(self):
        report = self._report()
        if report is None:
            return
        summary = report.summary
        yield TableRow("beg", ("Fiduciary estate, beginning (Part I)",
                               _cash(summary.beginning)))
        yield TableRow("inc", ("Add: income (Part III-A)", _cash(summary.income)))
        yield TableRow("disb", ("Deduct: disbursements (Part III-B)",
                                _cash(-summary.disbursements)))
        yield TableRow("chg", ("Add/(Deduct): changes in assets (Part IV)",
                               _cash(summary.changes)))
        yield TableRow("tot", ("Summary total", _cash(summary.total)))
        yield TableRow("end", ("Fiduciary estate, ending (Part I)",
                               _cash(summary.ending)))
        yield TableRow("diff", ("Difference (must be 0)", _cash(summary.difference)))
        yield TableRow("res", ("Residual — statement dates / rounding (tolerance %s)"
                               % RESIDUAL_TOLERANCE, _cash(report.residual)))

    def change_rows(self):
        report = self._report()
        if report is None:
            return
        for index, line in enumerate(report.part_iv.lines):
            yield TableRow("chg-%d" % index,
                           (line.label, _cash(line.amount), _change_origin(line)))

    def buttons(self):
        yield Button("Ask the model to reconcile", variant="primary",
                     id="reconcile-ai")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "reconcile-ai":
            if self._blocked("ask the model to reconcile"):
                return
            self.workbench.propose_reconciliation(event.button)

    def _report(self):
        period_id = self.workbench.period_id
        if not period_id:
            return None
        try:
            return self.engine.build_report(period_id=period_id)
        except (ValueError, KeyError):
            return None


@dataclass(frozen=True)
class _ShowRows:
    """A review result: don't apply — show the rows a flagged problem pointed at."""

    reference: str
class ReconciliationChoice(Checkbox):
    """A checkbox that carries the proposed Part IV line it stands for."""

    def __init__(self, line: ProposedChange, index: int) -> None:
        super().__init__(line.label, value=True, id="pick-%d" % index)
        self.line = line


class ReconciliationReview(ModalScreen):
    """The model's reconciliation, for review — Apply the checked lines, or not.

    Nothing is written until **Apply**. Every box starts checked, so one Apply
    accepts the whole proposal; un-checking a line drops it, and the residual
    recomputes as boxes toggle, so the effect is visible *before* applying.
    """

    BINDINGS = [Binding("escape", "cancel", "cancel")]

    def __init__(self, proposal: ReconciliationProposal) -> None:
        super().__init__()
        self._proposal = proposal

    def compose(self):
        with Vertical(id="form"):
            yield Label("Reconcile with AI — proposal", classes="heading")
            yield Label(
                "required changes %s · already explained %s · residual now %s"
                % (_cash(self._proposal.required), _cash(self._proposal.existing),
                   _cash(self._proposal.residual_after([]))),
                classes="field")
            if self._proposal.explanation:
                yield Label(self._proposal.explanation, classes="notice")
            yield Label("proposed changes to Part IV", classes="field")
            for index, line in enumerate(self._proposal.lines):
                yield ReconciliationChoice(line, index)
                yield Label("%s   %s" % (_cash(line.amount), line.rationale),
                            classes="rationale")
            if self._proposal.problems:
                yield Label("problems the model flagged (nothing here is applied)",
                            classes="field")
                for problem in self._proposal.problems:
                    yield Label("%s: %s" % (problem.kind, problem.detail),
                                classes="notice")
            yield Label("", id="reconcile-result")
            with Horizontal(classes="buttons"):
                if self._proposal.lines:
                    yield Button("Apply", variant="primary", id="apply")
                if self._first_reference():
                    yield Button("Show the flagged rows", id="show-rows")
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        self._refresh_result()

    def on_checkbox_changed(self, event: Checkbox.Changed) -> None:
        self._refresh_result()

    def _accepted(self) -> list[ProposedChange]:
        return [box.line for box in self.query(ReconciliationChoice) if box.value]

    def _first_reference(self) -> str | None:
        for problem in self._proposal.problems:
            if problem.reference:
                return problem.reference
        return None

    def _refresh_result(self) -> None:
        accepted = self._accepted()
        self.query_one("#reconcile-result", Label).update(
            "with the checked lines: residual %s — %s"
            % (_cash(self._proposal.residual_after(accepted)),
               "within tolerance (ties)" if self._proposal.ties(accepted)
               else "NOT within tolerance"))

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cancel":
            self.dismiss(None)
        elif event.button.id == "show-rows":
            reference = self._first_reference()
            self.dismiss(_ShowRows(reference) if reference else None)
        else:
            self.dismiss(self._accepted())

    def action_cancel(self) -> None:
        self.dismiss(None)


class ReportPanel(StepPanel):
    COLUMNS = ("part", "what", "amount")
    SNAPSHOT_COLUMNS = ("filed", "digest", "reconciles", "residual")

    def compose(self):
        # Two tables: the figures, then the snapshots actually on file — because
        # "filed" is a thing that happened, and a thing that happened should be
        # visible, not a word in the status bar.
        yield Label("", classes="heading", id="heading")
        figures = DataTable(cursor_type="row", zebra_stripes=True, id="rows")
        figures.add_columns(*self.COLUMNS)
        yield figures
        yield Label("filed snapshots", classes="field", id="snapshots-label")
        snapshots = DataTable(cursor_type="row", zebra_stripes=True, id="snapshots")
        snapshots.add_columns(*self.SNAPSHOT_COLUMNS)
        yield snapshots
        with Horizontal(classes="buttons"):
            yield from self.buttons()

    def reload(self) -> None:
        """Show the derived figures, then the snapshots that are on file."""
        self.query_one("#heading", Label).update(self.heading())
        figures = self.query_one("#rows", DataTable)
        figures.clear()
        for row in self.rows():
            figures.add_row(*row.cells, key=row.key)
        snapshots = self.query_one("#snapshots", DataTable)
        snapshots.clear()
        for row in self.snapshot_rows():
            snapshots.add_row(*row.cells, key=row.key)

    def rows(self):
        report = self._report()
        if report is None:
            return
        yield TableRow("i", ("I", "assets, beginning", _cash(report.part_i.beginning)))
        yield TableRow("i-end", ("I", "assets, ending", _cash(report.part_i.ending)))
        # Part II is stated, never deducted — but a report that reached this screen
        # with the section unanswered is not filable, so the row says which it is.
        yield TableRow("ii", ("II", ("liabilities" if report.part_ii.answered
                                     else "liabilities (not answered yet)"),
                              _cash(report.part_ii.total)))
        yield TableRow("iii-in", ("III", "income",
                                  _cash(report.part_iii.income_total)))
        yield TableRow("iii-out", ("III", "disbursements",
                                   _cash(report.part_iii.disbursement_total)))
        yield TableRow("iv", ("IV", "changes", _cash(report.part_iv.total)))
        yield TableRow("iv-res", ("IV", "residual (statement dates / rounding)",
                                  _cash(report.residual)))
        yield TableRow("sum", ("Summary", "difference (must be 0)",
                               _cash(report.summary.difference)))

    def snapshot_rows(self):
        for snapshot in self._snapshots():
            yield TableRow(snapshot.id, (
                _moment(snapshot.created_at),
                snapshot.digest[:FINGERPRINT_WIDTH],
                "yes" if snapshot.payload.get("reconciled") else "no",
                _cash(Decimal(str(snapshot.payload.get("residual", "0"))))))

    def _snapshots(self):
        period_id = self.workbench.period_id
        return self.engine.list_snapshots(period_id) if period_id else []

    def heading(self) -> str:
        snapshots = self._snapshots()
        if not snapshots:
            return "%s   not filed yet" % self.step.title
        latest = snapshots[-1]
        return "%s   latest %s · digest %s · %s" % (
            self.step.title, _moment(latest.created_at),
            latest.digest[:FINGERPRINT_WIDTH], _verdict(latest.payload))

    def _report(self):
        period_id = self.workbench.period_id
        if not period_id:
            return None
        try:
            return self.engine.build_report(period_id=period_id)
        except (ValueError, KeyError):
            return None

    def buttons(self):
        yield Button("File the report", variant="primary", id="file")
        yield Button("Verify", id="verify")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "file":
            self._file()
        elif event.button.id == "verify":
            self._verify()

    def _file(self) -> None:
        if self._blocked("file the report"):
            return
        period_id = self.workbench.period_id
        if not period_id:
            self.note("create the period first", error=True)
            return
        try:
            snapshot = self.engine.report(period_id, actor=self.workbench.actor)
        except (ValueError, KeyError) as exc:
            self.note("could not file the report: %s" % exc, error=True)
            return
        self.refresh_all(
            "filed snapshot %s at %s · %s (no file is written here — the workbook "
            "and document come from *Report rendered*)"
            % (snapshot.digest[:FINGERPRINT_WIDTH], _moment(snapshot.created_at),
               _verdict(snapshot.payload)))

    def _verify(self) -> None:
        if self._blocked("verify"):
            return
        period_id = self.workbench.period_id
        if not period_id:
            return
        result = self.engine.verify(period_id)
        if result.ok:
            self.note("verify: OK — every figure recomputed and ties out")
        else:
            first = result.failures[0]
            self.note("verify FAILED: %s — %s" % (first.name, first.detail),
                      error=True)


class NameForm(_Form):
    """Name the case's report — the base name the artifacts are written as."""

    def __init__(self, current: str | None) -> None:
        super().__init__()
        self._current = current or ""

    def fields(self):
        yield Label("Name the report", classes="heading")
        yield Label("the base name: it is written as <name>%s and <name>%s"
                    % (WORKBOOK_SUFFIX, DOCUMENT_SUFFIX), classes="field")
        yield Input(value=self._current, placeholder="guardianship2026", id="name")

    def buttons(self):
        yield Button("Save", variant="primary", id="save")
        yield Button("Cancel", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id != "save":
            self.dismiss(None)
            return
        text = self.query_one("#name", Input).value.strip()
        if not text:
            self.query_one("#form", Vertical).mount(
                Label("a name is required (the folder is set separately)",
                      classes="error"))
            return
        self.dismiss(text)


class ConfirmOverwrite(_Form):
    """Ask before replacing a file the render did not write."""

    def __init__(self, path: Path) -> None:
        super().__init__()
        self._path = Path(path)

    def fields(self):
        yield Label("That file already exists", classes="heading")
        yield Label("%s\n\nReplace it?" % self._path, classes="notice")

    def buttons(self):
        yield Button("Replace it", variant="primary", id="overwrite")
        yield Button("Keep it", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "overwrite")


class RenderPanel(StepPanel):
    COLUMNS = ("artifact", "path")

    def __init__(self, workbench: "Workbench", step: Step) -> None:
        super().__init__(workbench, step)
        # The files the last render wrote, as artifacts — not a nested tuple.
        self.artifacts: list[RenderedArtifact] = []

    def rows(self):
        for artifact in self.artifacts:
            yield TableRow(artifact.kind, (artifact.kind, str(artifact.path)))

    def heading(self) -> str:
        return "%s   %s   ·   writes %s to %s" % (
            self.step.title, self.step.detail, self._written_as(),
            self.workbench.out_dir())

    def _written_as(self) -> str:
        """What the render will write, by name — the case's own, or the default."""
        name = self.workbench.out_name()
        if name:
            return "%s%s and %s%s" % (name, WORKBOOK_SUFFIX, name, DOCUMENT_SUFFIX)
        return "%s and %s" % (DEFAULT_WORKBOOK_NAME, DEFAULT_DOCUMENT_NAME)

    def buttons(self):
        yield Button("Choose the output folder…", id="browse")
        yield Button("Name the report…", id="name")
        yield Button("Render", variant="primary", id="render")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "browse":
            self._browse()
        elif event.button.id == "name":
            self._name_report()
        elif event.button.id == "render":
            self._render_report()

    def _render_report(self, *, overwrite: bool = False) -> None:
        if self._blocked("render"):
            return
        period_id = self.workbench.period_id
        if not period_id:
            self.note("create the period first", error=True)
            return
        try:
            outcome = self.engine.render(
                period_id, out_dir=self.workbench.out_dir(), overwrite=overwrite,
                actor=self.workbench.actor)
        except OutputExistsError as exc:
            # Refused rather than replaced — ask, then write over it if told to.
            self.app.push_screen(ConfirmOverwrite(exc.path), self._confirmed)
            return
        except (ValueError, KeyError) as exc:
            self.note("could not render: %s" % exc, error=True)
            return
        self.artifacts = list(outcome.result.artifacts)
        self.reload()
        if outcome.ok:
            self.note("rendered, and checked against the filed report")
        else:
            self.note("rendered, but the check failed: %s"
                      % outcome.failures[0].detail, error=True)

    def _confirmed(self, replace: bool) -> None:
        if replace:
            self._render_report(overwrite=True)

    def _browse(self) -> None:
        if not self.workbench.period_id:
            self.note("create the period first", error=True)
            return
        location = Path(self.workbench.out_dir()).expanduser()
        self.app.push_screen(
            SelectDirectory(location=location if location.is_dir() else Path.home(),
                            title="Choose the output folder"),
            self._chosen)

    def _chosen(self, path: object) -> None:
        if path is None or not self.workbench.period_id:
            return
        try:
            self.engine.set_out_dir(self.workbench.period_id, str(path),
                                    actor=self.workbench.actor)
        except (ValueError, KeyError) as exc:
            self.note("could not set the folder: %s" % exc, error=True)
            return
        self.refresh_all("output folder: %s" % path)

    def _name_report(self) -> None:
        if not self.workbench.period_id:
            self.note("create the period first", error=True)
            return
        self.app.push_screen(NameForm(self.workbench.out_name()), self._named)

    def _named(self, text: str | None) -> None:
        if text is None or not self.workbench.period_id:
            return
        try:
            period = self.engine.set_out_name(self.workbench.period_id, text,
                                              actor=self.workbench.actor)
        except (ValueError, KeyError) as exc:
            self.note("could not name it: %s" % exc, error=True)
            return
        self.refresh_all("the report will be written as %s%s and %s%s"
                         % (period.out_name, WORKBOOK_SUFFIX, period.out_name,
                            DOCUMENT_SUFFIX))


PANELS = {
    STEP_PERIOD: PeriodPanel,
    STEP_ACCOUNTS: AccountsPanel,
    STEP_ASSETS: AssetsPanel,
    STEP_LIABILITIES: LiabilitiesPanel,
    STEP_STATEMENTS: StatementsPanel,
    STEP_RECORDS: RecordsPanel,
    STEP_LABELS: LabelsPanel,
    STEP_CHANGES: ChangesPanel,
    STEP_RECONCILE: SummaryPanel,
    STEP_REPORT: ReportPanel,
    STEP_RENDER: RenderPanel,
}


def _cash(value: Decimal) -> str:
    """Money for a table: two places, thousands separated, no float tail."""
    return format(value, ",.2f")


def _liability_title(kind: LiabilityKind) -> str:
    """A Part II section as the form names it — letter and heading."""
    return dict(LIABILITY_SECTIONS).get(kind, kind.value)


def _mortgage_cell(valuation: Any) -> str:
    """Part I.A's mortgage in one table cell, or blank when there is none."""
    if (valuation.mortgage_beginning is None
            and valuation.mortgage_ending is None):
        return ""
    return "%s: %s → %s" % (valuation.lender or "(no lender)",
                            _owed(valuation.mortgage_beginning),
                            _owed(valuation.mortgage_ending))


def _owed(amount: Decimal | None) -> str:
    """A mortgage balance — or a dash, when the row does not state that end."""
    return "—" if amount is None else _cash(amount)


def _moment(value: datetime) -> str:
    """A timestamp for the screen — the minute is enough."""
    return value.strftime("%Y-%m-%d %H:%M")


def _verdict(payload: Mapping[str, Any]) -> str:
    """How a filed snapshot reads: reconciles or not, and at what residual."""
    residual = _cash(Decimal(str(payload.get("residual", "0"))))
    if payload.get("reconciled"):
        return "reconciles (residual %s)" % residual
    return "does NOT reconcile (residual %s)" % residual


def _change_source(change: Any) -> str:
    """Where a Part IV change came from: a person, or the model that proposed it."""
    if change.provenance is Provenance.PROVIDER:
        return "proposed by %s" % change.source if change.source else "proposed"
    return "entered"


def _change_origin(line: ChangeLine) -> str:
    """How one Part IV line is known — calculated, entered, or the balance."""
    if line.is_residual:
        return "balances the rest"
    if line.kind == ASSET:
        origin = "calculated — ending less beginning"
    elif line.account_id:
        origin = "entered, in place of that account's change"
    else:
        origin = "entered"
    if line.sale_price is not None:
        origin += " · sale price less costs %s" % _cash(line.sale_price)
    return origin


# --------------------------------------------------------------------------- #
# the application
# --------------------------------------------------------------------------- #
class Workbench(TextualApp):
    """The case's checklist, and a screen for every step."""

    TITLE = "Guardianship — annual fiduciary report"
    CSS = """
    Screen { layout: vertical; }
    #body { height: 1fr; }
    #steps { width: 40; border: round $primary; }
    #steps ListItem { padding: 0 1; }
    #panel { width: 1fr; }
    DataTable { height: 1fr; }
    /* The report step carries two tables: the figures take the room, and the
       snapshots on file get a short, fixed one of their own. */
    #snapshots { height: 6; }
    /* The Summary step's two: the identity is a fixed handful of lines, and the
       Part IV lines behind its changes figure take the rest. */
    #identity { height: 11; }
    #status { height: auto; padding: 0 1; }
    #status.error { color: $error; }
    .heading { margin: 1 0; text-style: bold; }
    .notice { color: $warning; }
    .field { margin-top: 1; }
    .rationale { color: $text-muted; margin-left: 2; }
    .error { color: $error; }
    .buttons { height: auto; margin-top: 1; }
    /* Size each button to its label. Textual's own `min-width: 16` puts the floor at
       16 columns per button, which a row of five (plus margins) cannot fit in a
       normal terminal — and a button that is clipped is a button nobody can press. */
    .buttons Button { margin-right: 2; min-width: 0; }
    ModalScreen { align: center middle; }
    #form {
        width: 85%;
        max-width: 100;
        height: auto;
        max-height: 90%;
        overflow-y: auto;
        border: round $primary;
        background: $surface;
        padding: 1 2;
    }
    """
    BINDINGS = [
        Binding("q", "quit", "quit"),
        Binding("r", "reload", "reload"),
        Binding("right", "next_step", "next step"),
        Binding("left", "previous_step", "previous step"),
    ]

    def __init__(self, engine: App, *, actor: str = "auto",
                 period_id: str | None = None, client: Any = None) -> None:
        super().__init__()
        self.engine = engine
        self.actor = actor
        # The model client a reconciliation talks to; ``None`` means the configured
        # endpoint. A test hands in a scripted one so no network is touched.
        self.client = client
        # The endpoint a reviewed proposal came from, so an applied line records it.
        self._provider: str | None = None
        # Whether a model call is in flight. One at a time: the workers are
        # exclusive, but a thread worker cannot be cancelled mid-request, so a
        # second press would leave two calls running.
        self._in_flight = False
        # Which case is open: the one asked for, else the only one, else none yet.
        periods = engine.list_periods()
        self.period_id = period_id or (periods[-1].id if periods else None)
        self.label_filter = LabelFilter()
        self.record_filter = RecordFilter()
        self._steps: tuple[Step, ...] = ()
        self._panel: StepPanel | None = None
        self._panels: dict[str, StepPanel] = {}

    # -- the shell ----------------------------------------------------------
    def compose(self):
        yield Header(show_clock=False)
        with Horizontal(id="body"):
            yield ListView(id="steps")
            yield VerticalScroll(id="panel")
        yield Static(id="status")
        yield Footer()

    async def on_mount(self) -> None:
        # One panel per step, built once and shown or hidden. Nothing is ever
        # torn down, so a table always exists by the time it is filled.
        body = self.query_one("#panel", VerticalScroll)
        placeholder = Step("", "", State.BLOCKED, "")
        self._panels = {key: PANELS[key](self, replace(placeholder, key=key))
                        for key in ORDER}
        await body.mount_all(self._panels.values())
        self.reload()

    def reload(self, message: str = "") -> None:
        """Re-read the case, redraw the checklist, and show the current step."""
        self._steps = self.engine.workflow(self.period_id)
        self._render_steps()
        self._show_panel(message)

    def out_dir(self) -> str:
        """Where this case's artifacts go — the period's folder, else the default."""
        return self.engine.out_dir_for(self.period_id)

    def out_name(self) -> str | None:
        """What this case's artifacts are called — the period's base name, else None."""
        return self.engine.out_name_for(self.period_id)

    def _render_steps(self) -> None:
        """Put the checklist on screen — updating it in place after the first time.

        Updating rather than rebuilding matters twice over: the rows keep their
        position (so the highlighted step does not jump), and widget ids are not
        re-registered before the old ones have gone, which is a collision.
        """
        listing = self.query_one("#steps", ListView)
        rows = step_rows(self._steps)
        if len(listing.children) == len(rows):
            for item, (_key, text) in zip(listing.children, rows):
                item.query_one(Label).update(text)
            return
        listing.clear()
        for key, text in rows:
            listing.append(ListItem(Label(text), id=key))

    def _show_panel(self, message: str = "") -> None:
        key = self._current_key()
        self.sub_title = progress_line(self._steps)
        self.note(message)
        for panel_key, panel in self._panels.items():
            shown = panel_key == key
            panel.display = shown
            if shown:
                panel.step = next(step for step in self._steps
                                  if step.key == panel_key)
                self._panel = panel
                panel.reload()

    def _current_key(self) -> str:
        """The step to show: the selected one, else the first unfinished one."""
        listing = self.query_one("#steps", ListView)
        selected = listing.index or 0
        if 0 <= selected < len(ORDER):
            return ORDER[selected]
        upcoming = next_step(self._steps)
        return upcoming.key if upcoming else ORDER[0]

    # -- what the panels ask for -------------------------------------------
    def goto(self, key: str, message: str = "") -> None:
        """Show a step — used by a button that *says* it goes there."""
        self.reload(message)
        listing = self.query_one("#steps", ListView)
        listing.index = ORDER.index(key)
        self._show_panel(message)

    def set_period(self, period_id: str) -> None:
        """Open a case without moving off the step you are on.

        Adding something never walks you forward by itself: the account step is
        entered in a batch, and being sent to the next task after every one of them
        means walking back each time. You move when you are done.
        """
        self.period_id = period_id
        self.reload()

    @property
    def current_panel(self) -> StepPanel:
        """The step on screen — what a button press is meant for.

        The other panels are mounted but hidden, and several of them have a button
        called ``add``, so a lookup has to be scoped to the panel in front of the
        user rather than to the whole application.
        """
        return self._panels[self._current_key()]

    def note(self, message: str = "", *, error: bool = False) -> None:
        status = self.query_one("#status", Static)
        status.set_class(error, "error")
        status.update(message)

    def changes(self) -> list[ChangeLine]:
        """The case's Part IV changes, from the store (D29).

        Kept as the compute input the reconciler wants; the rows themselves are read
        on the Changes step and by the report.
        """
        if not self.period_id:
            return []
        return [ChangeLine(change.label, change.amount)
                for change in self.engine.list_changes(self.period_id)]

    def set_record_filter(self, picked_filter: RecordFilter | None) -> None:
        """Narrow the records in view, and stay on the step you are on."""
        self.record_filter = picked_filter or RecordFilter()
        self.reload("filters: %s" % describe_record_filter(self.record_filter))

    def set_filter(self, chosen: Any) -> None:
        self.label_filter = chosen or LabelFilter()
        self.reload("filters: %s" % describe_filter(self.label_filter))

    def show_rows_behind(self, fingerprint: str) -> None:
        """Narrow the records to one shape's rows, and go there.

        The two review steps are one loop: the labels step reviews a **shape**, and
        this is how you look at the rows that shape claims. The filter is a prefix of
        the fingerprint, so the shortened key shown in the labels table works too.
        """
        self.record_filter = RecordFilter(shape=fingerprint)
        self.goto(STEP_RECORDS,
                  "the rows behind shape %s" % fingerprint[:FINGERPRINT_WIDTH])

    def show_rows_matching(self, text: str) -> None:
        """Go to the rows a description mentions — the review's companion.

        A problem the model flags can point at rows by a piece of their description,
        and this is how you go look at exactly those before deciding.
        """
        self.record_filter = RecordFilter(description=text)
        self.goto(STEP_RECORDS, "the rows mentioning %r" % text)

    # -- the model's reconciliation, for review ----------------------------
    def _start_call(self, button: Button | None, message: str) -> bool:
        """Say that a call is going out — and lock the button that asked for it.

        A model call is a network round trip that can take seconds. The button goes
        into its **loading** state (Textual draws a spinner over it) and is
        disabled, because a thread worker cannot be cancelled mid-request: a second
        press would start the call again with the first one still running. A call
        already in flight refuses to start another, and says so.
        """
        if self._in_flight:
            self.note("still waiting on the last call — give it a moment",
                      error=True)
            return False
        self._in_flight = True
        if button is not None:
            button.loading = True
            button.disabled = True
        self.note(message)
        return True

    def _end_call(self, button: Button | None) -> None:
        """The call is over, however it ended: stop the spinner, free the button."""
        self._in_flight = False
        if button is not None:
            button.disabled = False
            button.loading = False

    def propose_reconciliation(self, button: Button | None = None) -> None:
        """Ask the model to reconcile in a worker — it is a network call."""
        period_id = self.period_id
        if not period_id:
            self.note("create the period first", error=True)
            return
        if not self._start_call(button, "asking the model to reconcile …"):
            return

        def work() -> None:
            try:
                proposal = self.engine.propose_reconciliation(
                    period_id, client=self.client, actor=self.actor)
            except (ReconciliationUnavailable, RemoteEndpointRefused,
                    ValueError, KeyError) as exc:
                self.call_from_thread(self._failed, "could not reconcile", exc)
            else:
                self.call_from_thread(self._review, proposal)
            finally:
                self.call_from_thread(self._end_call, button)

        self.run_worker(work, thread=True, exclusive=True, name="reconcile")

    def _review(self, proposal: ReconciliationProposal) -> None:
        self._provider = proposal.provider
        self.push_screen(ReconciliationReview(proposal), self._review_done)

    def _review_done(self, result: Any) -> None:
        if isinstance(result, _ShowRows):
            self.show_rows_matching(result.reference)
        elif result:
            self._apply_reconciliation(result)

    def _apply_reconciliation(self, accepted: list[ProposedChange]) -> None:
        if not self.period_id:
            return
        try:
            recorded = self.engine.apply_reconciliation(
                self.period_id, change_lines(accepted), source=self._provider,
                actor=self.actor)
        except (ValueError, KeyError) as exc:
            self.note("could not apply the proposal: %s" % exc, error=True)
            return
        self.reload("reconciled: %d line%s recorded"
                    % (len(recorded), "" if len(recorded) == 1 else "s"))

    def toggle_shaky(self) -> None:
        
        current = self.label_filter
        if current.max_confidence is not None:
            self.label_filter = LabelFilter(
                tx_type=current.tx_type, income_class=current.income_class,
                search=current.search, edited=current.edited)
            self.reload("showing every label")
        else:
            self.label_filter = LabelFilter(
                tx_type=current.tx_type, income_class=current.income_class,
                max_confidence=LOW_CONFIDENCE, search=current.search,
                edited=current.edited)
            self.reload("showing the ones worth a look")

    # -- the two operations that talk to a model ---------------------------
    def read_statement(self, path: str, account: str,
                       button: Button | None = None) -> None:
        """Read a statement in a worker — it is a network call, and a visible one."""
        if not self._start_call(button, "reading %s …" % Path(path).name):
            return

        def work() -> None:
            try:
                outcome = self.engine.import_statement(
                    path, account=account, period_id=self.period_id,
                    actor=self.actor,
                    on_chunk=lambda done, total: self.call_from_thread(
                        self.note, "reading %s — part %d of %d"
                        % (Path(path).name, done, total)))
            except (ExtractionRefused, ReaderUnavailable,
                    RemoteEndpointRefused, ValueError, KeyError) as exc:
                self.call_from_thread(self._failed, "could not read it", exc)
            else:
                self.call_from_thread(self._imported, outcome)
            finally:
                self.call_from_thread(self._end_call, button)

        self.run_worker(work, thread=True, exclusive=True, name="import")

    def _imported(self, outcome: ImportOutcome) -> None:
        self.reload(outcome.summary)

    def categorize(self, button: Button | None = None) -> None:
        if not self._start_call(button, "labeling …"):
            return

        def work() -> None:
            try:
                summary = self.engine.categorize(self.period_id, actor=self.actor)
            except (ValueError, KeyError) as exc:
                self.call_from_thread(self._failed, "could not label", exc)
            else:
                self.call_from_thread(self._categorized, summary)
            finally:
                self.call_from_thread(self._end_call, button)

        self.run_worker(work, thread=True, exclusive=True, name="categorize")

    def _categorized(self, summary: Any) -> None:
        """Report a labeling run — and count the shaky ones **as they stand**.

        The run's own figure is *rows it just labeled* below the marker, which reads
        as ``0`` on a second press and looks like all-clear while 137 labels are
        still shaky. This reports the standing count instead: the same number the
        *Only the shaky ones* filter shows.
        """
        shaky = (self.engine.counts(self.period_id)["low_confidence"]
                 if self.period_id else 0)
        self.reload("scanned %d, newly labeled %d · %d label%s below %.2f"
                    % (summary.scanned, summary.labeled, shaky,
                       "" if shaky == 1 else "s", LOW_CONFIDENCE))

    def _failed(self, what: str, exc: Exception) -> None:
        """Say what failed **and why**.

        A refusal is often several lines — what failed, then the reason — and showing
        only the first line hides the reason behind a restatement of the failure. The
        engine's own refusals already begin with "could not …", so our words are added
        only when the message does not carry them.
        """
        lines = [" ".join(line.split()).lstrip("-*· ").strip()
                 for line in str(exc).splitlines() if line.strip()]
        message = " ".join(line for line in lines if line)
        if not message:
            message = exc.__class__.__name__
        if not message.lower().startswith("could not"):
            message = "%s: %s" % (what, message)
        self.note(message, error=True)

    # -- keys ---------------------------------------------------------------
    def action_reload(self) -> None:
        self.reload("reloaded")

    def action_next_step(self) -> None:
        self._move(1)

    def action_previous_step(self) -> None:
        self._move(-1)

    def _move(self, delta: int) -> None:
        listing = self.query_one("#steps", ListView)
        index = min(max((listing.index or 0) + delta, 0), len(ORDER) - 1)
        listing.index = index
        self._show_panel()

    def on_list_view_highlighted(self, event: ListView.Highlighted) -> None:
        # Moving through the checklist changes the screen, so the two panes always
        # agree about where you are.
        self._show_panel()

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        self._show_panel()


def run_app(engine: App, *, actor: str = "auto",
            period_id: str | None = None) -> int:
    """Run the application over an already-open :class:`~.app.App`."""
    Workbench(engine, actor=actor, period_id=period_id).run()
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """The ``gfa`` entry point: open the application on the configured case."""
    import argparse

    from .settings import Settings

    parser = argparse.ArgumentParser(
        prog="gfa", description="Annual fiduciary / guardianship accounting.")
    parser.add_argument("--version", action="version",
                        version="%(prog)s " + _version())
    parser.add_argument("--url", default=None,
                        help="database URL (defaults to $DATABASE_URL)")
    parser.add_argument("--env-file", dest="env_file", default=None,
                        help="load KEY=VALUE settings from a file")
    parser.add_argument("--period", default=None, help="the case to open")
    parser.add_argument("--actor", default=None, help="who is doing this")
    args = parser.parse_args(list(argv) if argv is not None else None)

    try:
        from textual.app import App as _  # noqa: F401 - the extra's presence
    except ImportError:
        print("the application needs the 'tui' extra:\n"
              "  pip install 'guardianship-fiduciary-accounting[tui]'")
        return 2

    settings = Settings.from_env(url=args.url, env_file=args.env_file,
                                actor=args.actor)
    with App(settings) as engine:
        return run_app(engine, actor=settings.actor, period_id=args.period)


def _version() -> str:
    from . import __version__

    return __version__

__all__ = [
    "AccountForm", "AssetValueForm", "ChangeForm", "ImportForm", "PANELS",
    "PeriodForm", "ReconciliationChoice", "ReconciliationReview", "TableRow",
    "Workbench",
    "account_values", "change_line", "day", "main", "mark_for", "money",
    "period_values", "progress_line", "remote_notice", "run_app", "step_rows",
]
