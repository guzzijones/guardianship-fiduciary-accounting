"""The reusable pieces of the terminal surface.

The application itself is :mod:`.application`; this module holds the parts of it
that are worth having apart: the **pure translators** (form values → a
:class:`~.app.LabelEdit` or a :class:`~.app.LabelFilter`) and the two small modal
forms that use them. Keeping them pure means they are tested without a terminal at
all, and because they produce the same edit types the HTTP adapter does, the
surfaces cannot drift.

``textual`` is the ``tui`` extra.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Mapping, Sequence

from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Select, Switch

from .app import (LabelEdit, LabelFilter, RecordEdit, RecordFilter, RecordItem)
from .categorize import LabelItem
from .categorize.service import SORT_MOST_ROWS, SORT_SHAKIEST, SORTS
from .domain import AccountKind, Categorization, IncomeClass, TxType
from .ingest import parse_amount, parse_date
from .listing import SAMPLE_WIDTH

# What a Select shows when nothing should be filtered. Not a domain value, so it
# cannot collide with one.
ANY = "(any)"
# The "no income class" option. A blank Select value is awkward to round-trip, so
# the form carries this and edit_from turns it back into the empty string the edit
# path expects.
NO_INCOME_CLASS = "(none)"

_TYPE_CHOICES = tuple((member.value, member.value) for member in TxType)
_INCOME_CHOICES = ((NO_INCOME_CLASS, NO_INCOME_CLASS),) + tuple(
    (member.value, member.value) for member in IncomeClass)
_FILTER_TYPE_CHOICES = ((ANY, ANY),) + _TYPE_CHOICES
_FILTER_INCOME_CHOICES = ((ANY, ANY),) + tuple(
    (member.value, member.value) for member in IncomeClass)
# A shape is keyed by the account *kind*, so this is the filter that narrows the
# list to one kind's shapes.
_FILTER_KIND_CHOICES = ((ANY, ANY),) + tuple(
    (member.value, member.value) for member in AccountKind)
# The orders the list can be shown in: the phrase a person reads, then the
# service's value. The phrases are keyed by the service's constants and the choices
# are built from ``SORTS``, so an order cannot reach the screen unnamed — a new one
# without a phrase fails here by the name of the order that is missing. The first is
# the default — shakiest first — and a filter carries the *default* as ``None``, so a
# filter names an order only when it is not the default.
_ORDER_PHRASE = {
    SORT_SHAKIEST: "shakiest first",
    SORT_MOST_ROWS: "most rows first",
}
_ORDER_CHOICES = tuple((_ORDER_PHRASE[value], value) for value in SORTS)


# --------------------------------------------------------------------------- #
# pure: form values -> what the app is asked to do
# --------------------------------------------------------------------------- #
def money(text: Any, *, field: str = "amount") -> Decimal:
    """A Decimal from what someone typed, or a ValueError naming the field.

    Accepts what a statement prints — ``$1,234.50``, ``(26.99)`` — because that is
    what people copy. The engine's exact parse is reused, so a typed figure and an
    imported figure cannot be read differently.
    """
    value = parse_amount(text)
    if value is None:
        raise ValueError("%s: %r is not an amount" % (field, text))
    return value


def day(text: Any, *, field: str = "date") -> date:
    """A date from what someone typed, in any spelling the reader accepts."""
    if not str(text or "").strip():
        raise ValueError("%s is required" % field)
    try:
        return parse_date(text)
    except ValueError as exc:
        raise ValueError("%s: %s"
                         % (field, str(exc).replace("unreadable date ", ""))) from exc


def optional_money(text: Any, *, field: str) -> Decimal | None:
    """A Decimal, or ``None`` when nothing was typed — a filter that is not set."""
    return None if not str(text or "").strip() else money(text, field=field)


def optional_day(text: Any, *, field: str) -> date | None:
    return None if not str(text or "").strip() else day(text, field=field)


def edit_from(current: Categorization, values: Mapping[str, Any]) -> LabelEdit:
    """The *changes* a form submission makes, relative to ``current``.

    Only what actually differs is sent, so opening a label and saving it unchanged
    records nothing — no false "edited by" in the audit trail. Clearing a field uses
    the CLI's existing convention, the empty string, because ``None`` means "leave
    this one alone".
    """
    edits: dict[str, Any] = {}
    new_type = values.get("type")
    if new_type is not None and new_type != current.tx_type.value:
        edits["type"] = new_type

    new_class = values.get("income_class") or ""
    if new_class == NO_INCOME_CLASS:
        new_class = ""
    if new_class != (current.income_class.value if current.income_class else ""):
        edits["income_class"] = new_class

    for name, had in (("payee", current.payee), ("purpose", current.purpose)):
        want = str(values.get(name) or "").strip()
        if want != (had or ""):
            edits[name] = want

    transfer_expense = bool(values.get("transfer_expense"))
    if transfer_expense != current.transfer_expense:
        edits["transfer_expense"] = transfer_expense
    return LabelEdit(**edits)


def filter_from(values: Mapping[str, Any]) -> LabelFilter:
    """A :class:`LabelFilter` from the filter form's values."""
    tx_type = values.get("tx_type") or ANY
    income_class = values.get("income_class") or ANY
    account_kind = values.get("account_kind") or ANY
    raw_confidence = str(values.get("max_confidence") or "").strip()
    confidence: float | None = None
    if raw_confidence:
        try:
            confidence = float(raw_confidence)
        except ValueError as exc:
            raise ValueError("max confidence %r is not a number"
                             % raw_confidence) from exc
    return LabelFilter(
        tx_type=None if tx_type == ANY else tx_type,
        income_class=None if income_class == ANY else income_class,
        max_confidence=confidence,
        search=str(values.get("search") or "").strip() or None,
        edited=True if values.get("edited") else None,
        account_kind=None if account_kind == ANY else str(account_kind),
        min_rows=optional_rows(values.get("min_rows")),
        # The default order is what a filter without an order means, so choosing it
        # leaves the filter canonical rather than spelling out the default.
        sort=None if values.get("sort") in (None, "", SORT_SHAKIEST)
        else str(values["sort"]))


def optional_rows(text: Any, *, field: str = "at least this many rows") -> int | None:
    """A row count from what someone typed, or ``None`` when nothing was typed.

    A shape covers at least one row, so ``0`` and below is refused rather than
    silently ignored: a filter of "at least 0 rows" is a filter the typist did not
    mean, and quietly widening it back to every shape would hide that.
    """
    written = str(text or "").strip()
    if not written:
        return None
    try:
        rows = int(written)
    except ValueError as exc:
        raise ValueError("%s: %r is not a whole number" % (field, written)) from exc
    if rows < 1:
        raise ValueError("%s: %d is less than one row" % (field, rows))
    return rows


def record_filter_from(values: Mapping[str, Any]) -> RecordFilter:
    """A :class:`RecordFilter` from the record-filter form's values.

    One field per column, and a blank field means "do not constrain this column" —
    so the form is the filter, and clearing a field is how you widen it again.
    """
    def text(key: str) -> str | None:
        written = str(values.get(key) or "").strip()
        return written or None

    tx_type = values.get("tx_type") or ANY
    income_class = values.get("income_class") or ANY
    return RecordFilter(
        account=None if (values.get("account") or ANY) == ANY
        else str(values["account"]),
        date_from=optional_day(values.get("date_from"), field="date from"),
        date_to=optional_day(values.get("date_to"), field="date to"),
        amount_from=optional_money(values.get("amount_from"), field="amount from"),
        amount_to=optional_money(values.get("amount_to"), field="amount to"),
        description=text("description"),
        tx_type=None if tx_type == ANY else str(tx_type),
        income_class=None if income_class == ANY else str(income_class),
        payee=text("payee"),
        source=text("source"),
        shape=text("shape"),
    )


def describe_record_filter(record_filter: RecordFilter) -> str:
    """The constraints in force, as one line, for the status bar."""
    parts: list[str] = []
    for name in ("account", "description", "payee", "source", "tx_type",
                 "income_class"):
        value = getattr(record_filter, name)
        if value is not None:
            parts.append("%s=%s" % (name.replace("_", " "), value))
    if record_filter.shape is not None:
        # Named as the *shape* it is, not by the hash: the hash is what the labels
        # step quotes, and this line is read back against that screen.
        parts.append("one shape")
    for name in ("date_from", "date_to", "amount_from", "amount_to"):
        value = getattr(record_filter, name)
        if value is not None:
            parts.append("%s %s" % (name.replace("_", " "), value))
    return "; ".join(parts) if parts else "every record"


def record_edit_from(current: RecordItem, wanted: Mapping[str, Any]) -> RecordEdit:
    """The *changes* a record form makes, relative to the row as it stands.

    ``wanted`` is what the form has already resolved — a date, a Decimal, a
    description, and the account label — so this is a plain diff, exactly like the
    account form's. Only what differs is sent, so opening a row and saving it
    unchanged records nothing.
    """
    edits: dict[str, Any] = {}
    if wanted.get("date") is not None and wanted["date"] != current.transaction.date:
        edits["date"] = wanted["date"]
    if (wanted.get("amount") is not None
            and wanted["amount"] != current.transaction.amount):
        edits["amount"] = wanted["amount"]
    description = str(wanted.get("description") or "").strip()
    if not description:
        raise ValueError("a description is required — it is what the row is")
    if description != current.transaction.description:
        edits["description"] = description
    account = str(wanted.get("account") or "").strip()
    if account and account != current.account.label:
        edits["account"] = account
    return RecordEdit(**edits)


def describe_filter(label_filter: LabelFilter) -> str:
    """The active filters, as one line, for the status bar and the heading."""
    parts = []
    if label_filter.tx_type:
        parts.append("type=%s" % label_filter.tx_type)
    if label_filter.income_class:
        parts.append("income_class=%s" % label_filter.income_class)
    if label_filter.account_kind:
        parts.append("kind=%s" % label_filter.account_kind)
    if label_filter.max_confidence is not None:
        parts.append("confidence<=%.2f" % label_filter.max_confidence)
    if label_filter.min_rows is not None:
        parts.append("at least %d rows" % label_filter.min_rows)
    if label_filter.search:
        parts.append("search=%r" % label_filter.search)
    if label_filter.edited:
        parts.append("edited only")
    if label_filter.sort:
        parts.append("ordered by %s"
                     % _ORDER_PHRASE.get(label_filter.sort, label_filter.sort))
    return "; ".join(parts) if parts else "all labels"


# --------------------------------------------------------------------------- #
# the screens
# --------------------------------------------------------------------------- #
class _FormScreen(ModalScreen):
    """Shared shape for the two small forms: a column, a line of buttons."""

    def compose(self):
        with Vertical(id="form"):
            yield from self.form_fields()
            with Horizontal(classes="buttons"):
                yield from self.form_buttons()

    def form_fields(self):
        raise NotImplementedError

    def form_buttons(self):
        yield Button("Cancel", id="cancel")


class EditLabel(_FormScreen):
    """The editor for one label. Dismisses with a :class:`LabelEdit` or ``None``."""

    BINDINGS = [Binding("escape", "dismiss_form", "cancel")]

    def __init__(self, item: LabelItem, *, actor: str) -> None:
        super().__init__()
        self._item = item
        self._actor = actor

    def form_fields(self):
        current = self._item.categorization
        yield Label("fingerprint  %s" % self._item.fingerprint)
        yield Label("%d transaction(s), total %s" % (
            self._item.occurrences, format(float(self._item.total_amount), ",.2f")))
        yield Label(self._item.sample_description[:SAMPLE_WIDTH], id="sample")
        yield Label("type", classes="field")
        yield Select(_TYPE_CHOICES, value=current.tx_type.value,
                     allow_blank=False, id="type")
        yield Label("income class", classes="field")
        yield Select(_INCOME_CHOICES,
                     value=(current.income_class.value if current.income_class
                            else NO_INCOME_CLASS),
                     allow_blank=False, id="income-class")
        yield Label("payee", classes="field")
        yield Input(value=current.payee or "", id="payee")
        yield Label("purpose", classes="field")
        yield Input(value=current.purpose or "", id="purpose")
        yield Switch(value=current.transfer_expense, id="transfer-expense")
        yield Label("count a transfer out as a disbursement", classes="field")

    def form_buttons(self):
        yield Button("Save", variant="primary", id="save")
        yield Button("Cancel", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cancel":
            self.dismiss(None)
            return
        self.dismiss(edit_from(self._item.categorization, {
            "type": self.query_one("#type", Select).value,
            "income_class": self.query_one("#income-class", Select).value,
            "payee": self.query_one("#payee", Input).value,
            "purpose": self.query_one("#purpose", Input).value,
            "transfer_expense": self.query_one("#transfer-expense", Switch).value,
        }))

    def action_dismiss_form(self) -> None:
        self.dismiss(None)


class Filters(_FormScreen):
    """The filter form. Dismisses with a :class:`LabelFilter` or ``None``."""

    BINDINGS = [Binding("escape", "dismiss_form", "cancel")]

    def __init__(self, current: LabelFilter) -> None:
        super().__init__()
        self._current = current

    def form_fields(self):
        current = self._current
        yield Label("type", classes="field")
        yield Select(_FILTER_TYPE_CHOICES, value=current.tx_type or ANY,
                     allow_blank=False, id="type")
        yield Label("income class", classes="field")
        yield Select(_FILTER_INCOME_CHOICES, value=current.income_class or ANY,
                     allow_blank=False, id="income-class")
        yield Label("account kind", classes="field")
        yield Select(_FILTER_KIND_CHOICES, value=current.account_kind or ANY,
                     allow_blank=False, id="account-kind")
        yield Label("max confidence", classes="field")
        yield Input(value=("" if current.max_confidence is None
                           else "%.2f" % current.max_confidence), id="max-confidence")
        yield Label("at least this many rows", classes="field")
        yield Input(value=("" if current.min_rows is None else str(current.min_rows)),
                    id="min-rows")
        yield Label("sample description contains", classes="field")
        yield Input(value=current.search or "", id="search")
        yield Label("order", classes="field")
        yield Select(_ORDER_CHOICES, value=current.sort or SORT_SHAKIEST,
                     allow_blank=False, id="sort")
        yield Switch(value=bool(current.edited), id="edited")
        yield Label("only labels you have edited", classes="field")

    def form_buttons(self):
        yield Button("Apply", variant="primary", id="apply")
        yield Button("Clear", id="clear")
        yield Button("Cancel", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cancel":
            self.dismiss(None)
            return
        if event.button.id == "clear":
            self.dismiss(LabelFilter())
            return
        try:
            chosen = filter_from({
                "tx_type": self.query_one("#type", Select).value,
                "income_class": self.query_one("#income-class", Select).value,
                "account_kind": self.query_one("#account-kind", Select).value,
                "max_confidence": self.query_one("#max-confidence", Input).value,
                "min_rows": self.query_one("#min-rows", Input).value,
                "search": self.query_one("#search", Input).value,
                "sort": self.query_one("#sort", Select).value,
                "edited": self.query_one("#edited", Switch).value,
            })
        except ValueError as exc:
            self.query_one("#form").mount(Label("could not apply: %s" % exc))
            return
        self.dismiss(chosen)

    def action_dismiss_form(self) -> None:
        self.dismiss(None)

