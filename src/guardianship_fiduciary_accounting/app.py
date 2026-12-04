"""The application layer — one place that turns settings into behaviour.

The screen and the HTTP API are thin adapters over :class:`App` (D19): they translate
their own syntax into the shared :class:`LabelFilter` / :class:`LabelEdit` types and
call these use cases. No behaviour lives in either adapter.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, replace
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from .categorize import (CategorizationService, LabelItem, RunSummary,
                         fingerprint_for)
from .categorize.registry import available_providers, load_providers
from .compute import (CENTS, RESIDUAL_TOLERANCE, ChangeLine, LedgerEntry,
                      ReconciliationProposal, Report, ReportInputs,
                      compute_report, investment_moves, report_digest,
                      report_payload)
from .domain import (Account, AccountKind, AuditEntry, Change, Decision, IncomeClass,
                     Liability, LiabilityKind, Period, Provenance, ReportSnapshot,
                     Transaction, TxType, Valuation)
from .ingest import DEFAULT_ATTEMPTS, Fingerprinter, read_statement_with
from .ingest.extract_check import check_extraction
from .llm import ModelClient, model_from_env
from .llm.reconcile import LlmReconciler
from .render import (DEFAULT_BACKEND, PythonRenderBackend, RenderResult,
                     load_template)
from .settings import DEFAULT_SQLITE_URL, LOW_CONFIDENCE, Settings
from .userconfig import resolve_endpoint
from .verify import (Check, VerificationResult, check_coverage, check_render,
                     check_report)
from .workflow import Facts, Step, checklist

# The audit action a render records. The checklist reads it to know artifacts
# were written, without rendering again to find out.
RENDER_ACTION = "render"
# The audit action a statement import records, and the `source` stamped on every
# row it loads: these rows came from a model reading a statement (D20).
IMPORT_ACTION = "import"
# The audit action an undo records, so the trail shows the reversal rather than a
# silent disappearance of rows.
UNDO_ACTION = "import.undo"
IMPORT_SOURCE = "model"
# What a row entered by hand is stamped with, so it is never mistaken for one that
# came off a statement.
MANUAL_SOURCE = "manual"
# The audit action a hand-edit of a ledger row records.
RECORD_ACTION = "record"
# An AI reconciliation records two things: the proposal that was asked for (nothing
# written) and the lines that were accepted into the case's Part IV file.
RECONCILE_PROPOSE_ACTION = "reconcile.propose"
RECONCILE_APPLY_ACTION = "reconcile.apply"
# A hand-entered Part IV change, and its removal.
CHANGE_ACTION = "change"
# A change to where the case's artifacts are written.
OUT_DIR_ACTION = "out_dir"
# A change to what the case's artifacts are named.
OUT_NAME_ACTION = "out_name"
# A Part II liability entered, or removed, and the answer "there are none".
LIABILITY_ACTION = "liability"
# Where render writes when the case has no folder of its own (a case's own folder
# lives on the period; see ``set_out_dir``).
DEFAULT_OUT_DIR = "out"


def _open_backend(settings: Settings):
    """Open the store.

    There is one: a SQLite file, named by ``DATABASE_URL``. A URL of another scheme
    is refused by name rather than ignored, because "I pointed it at Postgres and it
    quietly made a local file instead" is not a mistake anyone should have to debug.
    """
    url = settings.database_url
    if not url:
        raise ValueError(
            "no database URL: set DATABASE_URL (the default is %s)"
            % DEFAULT_SQLITE_URL)
    if not url.startswith("sqlite"):
        raise ValueError(
            "only SQLite is supported: %r is not a sqlite: URL. Set DATABASE_URL to "
            "a file, e.g. sqlite:///guardianship.sqlite3 (an absolute path needs four "
            "slashes)." % url)
    from .providers.sqlite import SqliteProvider

    return SqliteProvider(url)


def _kind(value: str) -> AccountKind:
    try:
        return AccountKind(value)
    except ValueError as exc:
        raise ValueError("unknown account kind %r (choose from: %s)"
                         % (value, ", ".join(k.value for k in AccountKind))) from exc


def _liability_kind(value: LiabilityKind | str) -> LiabilityKind:
    """The form's section a liability belongs to, by its stored name."""
    if isinstance(value, LiabilityKind):
        return value
    try:
        return LiabilityKind(value)
    except ValueError as exc:
        raise ValueError("unknown liability kind %r (choose from: %s)"
                         % (value, ", ".join(k.value for k in LiabilityKind))) from exc


def _mortgage(lender: str | None, beginning: Decimal | None,
              ending: Decimal | None) -> tuple[str | None, Decimal | None,
                                               Decimal | None]:
    """Part I.A's mortgage columns, validated once for both ways of entering them.

    The form asks for the **lender** beside the balance, so each is refused without
    the other: a balance with nobody named leaves the court a figure with no
    counterparty, and a name with no figure is not a mortgage the report can show. A
    negative balance is refused too: a mortgage is what is *owed*, and a case that is
    owed money needs a sentence, not a minus sign.
    """
    name = (lender or "").strip() or None
    for side, amount in (("beginning", beginning), ("ending", ending)):
        if amount is not None and amount < 0:
            raise ValueError(
                "the mortgage's %s balance is what is owed, so it cannot be "
                "negative (%s)" % (side, amount))
    if name is None and (beginning is not None or ending is not None):
        raise ValueError(
            "name the lender — Part I.A asks who holds the mortgage against the "
            "property")
    if name is not None and beginning is None and ending is None:
        raise ValueError(
            "say what the mortgage owed — a lender with no balance is not a "
            "mortgage the report can show")
    return name, beginning, ending


def _bare_name(name: str) -> str:
    """A case's artifact name, as a bare base name the backend appends a suffix to.

    No folder — that is ``out_dir``'s job — and any extension is dropped, so typing
    ``guardianship2026.ods`` names the report ``guardianship2026`` (and the document
    becomes ``guardianship2026.docx``). A path is refused rather than quietly
    flattened, because "where it goes" and "what it is called" are different answers.
    """
    text = str(name or "").strip()
    if not text:
        raise ValueError("a file name is required")
    if text in (".", "..") or Path(text).name != text:
        raise ValueError(
            "the file name must be a bare name, not a path — set the folder "
            "separately: %r" % name)
    stem = Path(text).stem
    if not stem:
        raise ValueError("the file name must not be only an extension: %r" % name)
    return stem


def _render_backend(name: str):
    """The render backend for a name. The UNO backend is planned."""
    if name != DEFAULT_BACKEND:
        raise ValueError("unknown render backend %r (available: %s)"
                         % (name, DEFAULT_BACKEND))
    return PythonRenderBackend()


def _identity_for(period: Period) -> dict[str, str]:
    """The header a rendered document prints, taken from the period itself."""
    return {"CASE": period.case_number, "COURT": period.court,
            "SUBJECT": period.subject_name, "FILER": period.filer_name}


@dataclass(frozen=True)
class LabelFilter:
    """The one filter type a screen and an API query string both map onto."""

    tx_type: str | None = None
    income_class: str | None = None
    max_confidence: float | None = None
    search: str | None = None
    edited: bool | None = None
    # A shape is keyed by the account *kind*, so this narrows to one kind's shapes.
    account_kind: str | None = None
    # Shapes covering at least this many rows — the counterpart of ordering by
    # impact: "show me only what one edit would move".
    min_rows: int | None = None
    # The order to show them in; ``None`` is the default. See ``categorize.SORTS``.
    sort: str | None = None


@dataclass(frozen=True)
class LabelEdit:
    """The one edit type both ``--flags`` and a request body map onto."""

    type: str | None = None
    income_class: str | None = None
    payee: str | None = None
    purpose: str | None = None
    transfer_expense: bool | None = None

    @property
    def is_empty(self) -> bool:
        return all(value is None for value in self.overrides().values())

    def overrides(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "income_class": self.income_class,
            "payee": self.payee,
            "purpose": self.purpose,
            "transfer_expense": self.transfer_expense,
        }


@dataclass(frozen=True)
class AccountEdit:
    """The one edit type an API body or a screen maps onto.

    ``None`` means *leave unchanged*; to set a field that has never had a value,
    pass it when the account is registered.
    """

    label: str | None = None
    kind: str | None = None
    institution: str | None = None
    number_last4: str | None = None
    name: str | None = None

    @property
    def is_empty(self) -> bool:
        return all(value is None for value in self.overrides().values())

    def overrides(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "kind": self.kind,
            "institution": self.institution,
            "number_last4": self.number_last4,
            "name": self.name,
        }


@dataclass(frozen=True)
class RenderOutcome:
    """The artifacts, and the check that they match the snapshot they came from."""

    snapshot: ReportSnapshot
    result: RenderResult
    checks: tuple[Check, ...]

    @property
    def ok(self) -> bool:
        return all(check.ok for check in self.checks)

    @property
    def failures(self) -> tuple[Check, ...]:
        return tuple(check for check in self.checks if not check.ok)


@dataclass(frozen=True)
class ImportOutcome:
    """What one statement import did — the reading, and what came of it.

    ``checks`` is the gate's verdict; an import only reaches the ledger when every
    one of them passed, so an ``ImportOutcome`` is always a successful one. The
    counts are here so the screen can say what happened rather than just "done".
    """

    path: str
    account: Account
    rows: int
    added: int
    skipped: int
    balance: Decimal | None = None
    endpoint: str | None = None
    notes: str | None = None

    @property
    def ok(self) -> bool:
        return True

    @property
    def summary(self) -> str:
        """One line for the status bar — and it **names the account**.

        Which account received the rows is the thing most easily got wrong (a
        statement read against the wrong account), so it is the thing the message
        states rather than something to go and check.
        """
        text = "%d rows read, %d added to %s" % (self.rows, self.added,
                                                 self.account.label)
        if self.skipped:
            text += ", %d already held" % self.skipped
        if self.balance is not None:
            text += ", closing balance %s" % self.balance
        return text


@dataclass(frozen=True)
class RecordItem:
    """One ledger row: the transaction, the account it is in, and its label.

    ``categorization`` is ``None`` until the row's shape has been labeled, which is
    the ordinary state at this step — it comes *before* labeling, precisely so a
    wrong row can be fixed while its label is still nobody's decision.
    """

    transaction: Transaction
    account: Account
    fingerprint: str
    categorization: Categorization | None = None

    @property
    def is_labeled(self) -> bool:
        return self.categorization is not None


@dataclass(frozen=True)
class RecordFilter:
    """Which rows to look at — one constraint per column, ``None`` for "any".

    Deliberately a plain value with a pure :meth:`matches`, so "what a filter means"
    is unit-tested without a database, and the screen's form only has to fill it in.
    """

    account: str | None = None                 # an account label
    date_from: date | None = None
    date_to: date | None = None
    amount_from: Decimal | None = None
    amount_to: Decimal | None = None
    description: str | None = None             # contains, case-insensitive
    tx_type: str | None = None
    income_class: str | None = None
    payee: str | None = None
    source: str | None = None
    # A **shape**: the rows whose fingerprint starts with this. The full fingerprint
    # or the visible prefix both work (see ``listing.FINGERPRINT_WIDTH``), because the
    # table shows the prefix.
    #
    # This is how the labels step asks for "the rows behind this shape" — the other
    # half of the review loop, and the only way to check the rows a label claims
    # without reading the whole ledger.
    shape: str | None = None

    @property
    def is_empty(self) -> bool:
        return all(value is None for value in self.__dict__.values())

    def matches(self, item: RecordItem) -> bool:
        """Whether one row is in view. Every constraint that is set must hold."""
        transaction = item.transaction
        labeling = item.categorization
        checks = (
            self.account is None or item.account.label == self.account,
            self.date_from is None or transaction.date >= self.date_from,
            self.date_to is None or transaction.date <= self.date_to,
            self.amount_from is None or transaction.amount >= self.amount_from,
            self.amount_to is None or transaction.amount <= self.amount_to,
            self.description is None
            or self.description.casefold() in transaction.description.casefold(),
            self.tx_type is None
            or (labeling is not None and labeling.tx_type.value == self.tx_type),
            self.income_class is None
            or (labeling is not None and labeling.income_class is not None
                and labeling.income_class.value == self.income_class),
            self.payee is None
            or (labeling is not None and self.payee.casefold()
                in (labeling.payee or "").casefold()),
            self.source is None or transaction.source == self.source,
            # The item's own fingerprint, which is the same key the labels step
            # files its decisions under.
            self.shape is None or item.fingerprint.startswith(self.shape),
        )
        return all(checks)


@dataclass(frozen=True)
class RecordEdit:
    """The changes a record form makes. ``None`` means *leave it alone*.

    The account is named by its **label**, because that is an account's identity —
    moving a row to another account is the point of this, so it must be the same
    thing the user picked.
    """

    date: date | None = None
    amount: Decimal | None = None
    description: str | None = None
    account: str | None = None

    @property
    def is_empty(self) -> bool:
        return all(value is None for value in self.overrides().values())

    def overrides(self) -> dict[str, Any]:
        return {"date": self.date, "amount": self.amount,
                "description": self.description, "account": self.account}


@dataclass(frozen=True)
class ImportRecord:
    """One statement read, as the audit trail recorded it — enough to undo it.

    Reading a statement is a single button, so a wrong account is one button away.
    This is what the undo needs to name the run and remove exactly its rows.
    """

    import_id: str
    account_label: str
    file: str
    read: int
    added: int
    endpoint: str | None = None
    at: datetime | None = None

    @property
    def summary(self) -> str:
        return "%s → %s (%d rows)" % (self.file, self.account_label, self.added)


class App:
    """Wires a :class:`Settings` to a backend and the categorization service."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.backend = _open_backend(settings)
        self.service = CategorizationService(
            self.backend,
            load_providers(list(settings.providers)),
            escalate_below=settings.escalate_below,
        )

    # -- lifecycle ----------------------------------------------------------
    def close(self) -> None:
        self.backend.dispose()

    def __enter__(self) -> "App":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- use cases ----------------------------------------------------------
    def categorize(self, period_id: str, start: date | None = None,
                   end: date | None = None, *,
                   actor: str | None = None) -> RunSummary:
        return self.service.categorize(period_id, start, end,
                                       actor=actor or self.settings.actor)

    def list_labels(self, period_id: str,
                    filter: LabelFilter | None = None) -> list[LabelItem]:
        f = filter or LabelFilter()
        return self.service.list_labels(
            period_id,
            tx_type=f.tx_type, income_class=f.income_class,
            max_confidence=f.max_confidence, search=f.search, edited=f.edited,
            account_kind=f.account_kind, min_rows=f.min_rows, sort=f.sort)

    def get_label(self, period_id: str, reference: str) -> Decision | None:
        return self.service.get_decision(period_id, reference)

    def edit_label(self, period_id: str, reference: str, edit: LabelEdit,
                   *, actor: str | None = None) -> Decision:
        if edit.is_empty:
            raise ValueError(
                "nothing to change: provide at least one of type, income_class, "
                "payee, purpose, transfer_expense")
        return self.service.edit(
            period_id, reference, actor=actor or self.settings.actor,
            overrides=edit.overrides())

    # -- accounts -----------------------------------------------------------
    def add_account(self, period_id: str, label: str, *,
                    kind: AccountKind = AccountKind.OTHER,
                    institution: str | None = None,
                    number_last4: str | None = None,
                    name: str | None = None,
                    actor: str | None = None,
                    now: datetime | None = None) -> Account:
        """Register an account **of a case**. The label is unique within the case."""
        label = label.strip()
        if not label:
            raise ValueError("an account label is required")
        moment = now or datetime.now(timezone.utc)
        account = Account(id=str(uuid.uuid4()), label=label, kind=kind,
                          institution=institution, number_last4=number_last4,
                          name=name, period_id=period_id)
        with self.backend.unit_of_work() as uow:
            self._require_period(uow, period_id)
            if uow.accounts.find_by_label(period_id, label) is not None:
                raise ValueError("an account named %r already exists" % label)
            uow.accounts.add(account)
            uow.audit.append(AuditEntry(
                at=moment, actor=actor or self.settings.actor, action="account",
                entity="account", entity_id=account.id,
                detail={"op": "add", "period": period_id, "label": label}))
            uow.commit()
        return account

    def list_accounts(self, period_id: str) -> list[Account]:
        """The case's accounts, ordered by label."""
        with self.backend.unit_of_work() as uow:
            return list(uow.accounts.list_by_period(period_id))

    def get_account(self, period_id: str, label: str) -> Account | None:
        with self.backend.unit_of_work() as uow:
            return uow.accounts.find_by_label(period_id, label)

    def edit_account(self, period_id: str, label: str, edit: AccountEdit, *,
                     actor: str | None = None,
                     now: datetime | None = None) -> Account:
        """Change an account's label or metadata. Unset fields are left alone."""
        if edit.is_empty:
            raise ValueError(
                "nothing to change: provide at least one of label, kind, "
                "institution, last4, name")
        moment = now or datetime.now(timezone.utc)
        with self.backend.unit_of_work() as uow:
            account = self._require_account(uow, period_id, label)
            new_label = account.label
            if edit.label is not None:
                new_label = edit.label.strip()
                if not new_label:
                    raise ValueError("an account label is required")
                clash = uow.accounts.find_by_label(period_id, new_label)
                if clash is not None and clash.id != account.id:
                    raise ValueError("an account named %r already exists" % new_label)
            account = replace(
                account, label=new_label,
                kind=_kind(edit.kind) if edit.kind is not None else account.kind,
                institution=(edit.institution if edit.institution is not None
                             else account.institution),
                number_last4=(edit.number_last4 if edit.number_last4 is not None
                              else account.number_last4),
                name=edit.name if edit.name is not None else account.name)
            uow.accounts.update(account)
            uow.audit.append(AuditEntry(
                at=moment, actor=actor or self.settings.actor, action="account",
                entity="account", entity_id=account.id,
                detail={"op": "edit", "label": account.label,
                        "changed": sorted(key for key, value
                                          in edit.overrides().items()
                                          if value is not None)}))
            uow.commit()
        return account

    def remove_account(self, period_id: str, label: str, *, force: bool = False,
                       actor: str | None = None,
                       now: datetime | None = None) -> Account:
        """Forget an account. Refuses while it still holds transactions."""
        moment = now or datetime.now(timezone.utc)
        with self.backend.unit_of_work() as uow:
            account = self._require_account(uow, period_id, label)
            held = len(uow.transactions.list_by_account(account.id))
            if held and not force:
                raise ValueError(
                    "account %r still holds %d transaction(s); re-run with "
                    "--force to delete them too" % (label, held))
            uow.accounts.delete(account.id)
            uow.audit.append(AuditEntry(
                at=moment, actor=actor or self.settings.actor, action="account",
                entity="account", entity_id=account.id,
                detail={"op": "remove", "label": label, "transactions": held}))
            uow.commit()
        return account

    # -- report -------------------------------------------------------------
    def _records(self, uow: Any, period_id: str | None) -> list[RecordItem]:
        """Every row in scope, with its account and the label it carries, if any.

        One place gathers them, so the report and the Records step cannot disagree
        about which rows exist or what they are labeled.
        """
        accounts = ({account.id: account
                     for account in uow.accounts.list_by_period(period_id)}
                    if period_id else {})
        period = uow.periods.get(period_id) if period_id else None
        if period is not None:
            transactions = uow.transactions.list_by_period(
                period.start_date, period.end_date)
        else:
            transactions = uow.transactions.list_all()

        records: list[RecordItem] = []
        for transaction in transactions:
            account = accounts.get(transaction.account_id)
            if account is None:
                continue
            fingerprint = fingerprint_for(account, transaction)
            decision = uow.decisions.get(period_id, fingerprint)
            records.append(RecordItem(
                transaction=transaction, account=account, fingerprint=fingerprint,
                categorization=(decision.categorization if decision else None)))
        return records

    def _gather(self, uow: Any, period_id: str | None,
                ) -> tuple[list[LedgerEntry], list[Transaction]]:
        """The decided ledger plus any transactions still lacking a decision."""
        ledger: list[LedgerEntry] = []
        unlabeled: list[Transaction] = []
        for item in self._records(uow, period_id):
            if item.categorization is None:
                unlabeled.append(item.transaction)
            else:
                ledger.append(LedgerEntry(account=item.account,
                                          transaction=item.transaction,
                                          categorization=item.categorization))
        return ledger, unlabeled

    # -- the rows themselves -------------------------------------------------
    def list_records(self, record_filter: RecordFilter | None = None, *,
                     period_id: str | None = None) -> list[RecordItem]:
        """The ledger rows, filtered by whichever columns were constrained."""
        with self.backend.unit_of_work() as uow:
            records = self._records(uow, period_id)
        if record_filter is not None:
            records = [item for item in records if record_filter.matches(item)]
        return records

    def add_record(self, *, period_id: str, account: str, date: date,
                   amount: Decimal, description: str, actor: str | None = None,
                   now: datetime | None = None) -> RecordItem:
        """Enter one row by hand — something no statement shows.

        Stamped ``source="manual"`` so it is never mistaken for a row that came off a
        statement, and so an undo cannot remove it.
        """
        moment = now or datetime.now(timezone.utc)
        with self.backend.unit_of_work() as uow:
            held = self._require_account(uow, period_id, account)
            transaction = Transaction(
                id=str(uuid.uuid4()), account_id=held.id, date=date,
                amount=amount, description=description, source=MANUAL_SOURCE)
            uow.transactions.add_many([transaction])
            uow.audit.append(AuditEntry(
                at=moment, actor=actor or self.settings.actor, action=RECORD_ACTION,
                entity="transaction", entity_id=transaction.id,
                detail={"op": "add", "account": held.label,
                        "date": date.isoformat(), "amount": str(amount)}))
            uow.commit()
        return RecordItem(transaction=transaction, account=held,
                          fingerprint=fingerprint_for(held, transaction))

    def edit_record(self, record_id: str, edit: RecordEdit, *,
                    period_id: str, actor: str | None = None,
                    now: datetime | None = None) -> RecordItem:
        """Change one row — its date, amount, description, or which account it is in.

        Moving a row to another account is the point of this: a statement read into
        the wrong account is otherwise only fixable by reading it again. Note that a
        changed date, amount or description changes the row's *shape*, so its label
        may no longer apply — a new shape is what gets labeled next.
        """
        if edit.is_empty:
            raise ValueError("nothing to change: give a date, amount, description "
                             "or account")
        moment = now or datetime.now(timezone.utc)
        with self.backend.unit_of_work() as uow:
            row = uow.transactions.get(record_id)
            if row is None:
                raise ValueError("no such record %r" % record_id)
            changes: dict[str, Any] = {}
            for field in ("date", "amount", "description"):
                value = getattr(edit, field)
                if value is not None:
                    changes[field] = value
            moved_to = None
            if edit.account is not None:
                held = self._require_account(uow, period_id, edit.account)
                changes["account_id"] = held.id
                moved_to = held
            updated = replace(row, **changes)
            uow.transactions.update(updated)
            # resolved inside the unit of work: after it closes there is no session
            account = moved_to or uow.accounts.get(updated.account_id)
            uow.audit.append(AuditEntry(
                at=moment, actor=actor or self.settings.actor, action=RECORD_ACTION,
                entity="transaction", entity_id=record_id,
                detail={"op": "edit", "changed": sorted(changes),
                        "account": (moved_to.label if moved_to else None)}))
            uow.commit()
        return RecordItem(transaction=updated, account=account,
                          fingerprint=fingerprint_for(account, updated))

    def remove_record(self, record_id: str, *, actor: str | None = None,
                      now: datetime | None = None) -> str:
        """Delete one row — a duplicate, or something that is not a transaction.

        Returns its description, so the screen can say what went.
        """
        moment = now or datetime.now(timezone.utc)
        with self.backend.unit_of_work() as uow:
            row = uow.transactions.get(record_id)
            if row is None:
                raise ValueError("no such record %r" % record_id)
            uow.transactions.delete(record_id)
            uow.audit.append(AuditEntry(
                at=moment, actor=actor or self.settings.actor, action=RECORD_ACTION,
                entity="transaction", entity_id=record_id,
                detail={"op": "remove", "description": row.description,
                        "amount": str(row.amount), "date": row.date.isoformat()}))
            uow.commit()
        return row.description

    def build_report(self, *, period_id: str | None = None) -> Report:
        """Derive the report from the persisted ledger and the case's inputs.

        Part I values come from the period's ``Valuation`` rows, Part II's debts from
        its ``Liability`` rows (with the period's stamped answer when there are none),
        and the Part IV *changes* from the period's ``Change`` rows (D29) — all inputs
        the ledger cannot supply. Part IV also gains a **calculated** line per
        investment account (its Part I movement), so a market move is never typed. A
        transaction with no decision yet contributes nothing; :meth:`verify` is what
        fails on an unlabeled transaction.
        """
        with self.backend.unit_of_work() as uow:
            ledger, _unlabeled = self._gather(uow, period_id)
            inputs = self._report_inputs(uow, period_id)
        return compute_report(ledger, inputs)

    @staticmethod
    def _report_inputs(uow: Any, period_id: str | None) -> ReportInputs:
        """The case's report inputs: Part I values, Part II debts, Part IV lines, and
        the calculated investment movements derived from the values."""
        accounts = list(uow.accounts.list_by_period(period_id)) if period_id else []
        valuations = (tuple(uow.valuations.list_by_period(period_id))
                      if period_id else ())
        liabilities = (tuple(uow.liabilities.list_by_period(period_id))
                       if period_id else ())
        period = uow.periods.get(period_id) if period_id else None
        changes = (tuple(App._change_lines(uow, period_id)) if period_id else ())
        return ReportInputs(
            valuations=valuations, liabilities=liabilities,
            liabilities_reviewed_at=(period.liabilities_reviewed_at
                                     if period is not None else None),
            changes=changes, investments=investment_moves(accounts, valuations))

    @staticmethod
    def _change_lines(uow: Any, period_id: str) -> list[ChangeLine]:
        """The period's Part IV changes, as the compute input they feed."""
        return [ChangeLine(change.label, change.amount,
                           account_id=change.account_id,
                           sale_price=change.sale_price)
                for change in uow.changes.list_by_period(period_id)]

    def report(self, period_id: str, *, actor: str | None = None,
               now: datetime | None = None) -> ReportSnapshot:
        """Compute the report and file it as an **immutable** snapshot.

        Filing requires the Summary to tie (A6): a snapshot whose residual is out of
        tolerance is a draft, not a filed report, and storing it would put a figure
        the court reads as true on record. Reconcile first — the *Summary
        reconciliation* step is where the residual is driven down.
        """
        report = self.build_report(period_id=period_id)
        if not report.reconciled:
            raise ValueError(
                "the Summary does not tie yet — residual %s is outside %s; "
                "reconcile it before filing"
                % (report.residual.quantize(CENTS), RESIDUAL_TOLERANCE))
        if not report.part_ii.answered:
            raise ValueError(
                "Part II has no answer yet — state the liabilities, or confirm there "
                "are none, before filing")
        payload = report_payload(report)
        moment = now or datetime.now(timezone.utc)
        snapshot = ReportSnapshot(
            id=str(uuid.uuid4()), period_id=period_id, created_at=moment,
            payload=payload, digest=report_digest(payload))
        with self.backend.unit_of_work() as uow:
            uow.snapshots.add(snapshot)
            uow.audit.append(AuditEntry(
                at=moment, actor=actor or self.settings.actor, action="report",
                entity="period", entity_id=period_id,
                detail={"digest": snapshot.digest,
                        "reconciled": report.reconciled,
                        "residual": str(report.residual)}))
            uow.commit()
        return snapshot

    def verify(self, period_id: str) -> VerificationResult:
        """Recompute from the ledger and check the latest filed snapshot."""
        with self.backend.unit_of_work() as uow:
            ledger, unlabeled = self._gather(uow, period_id)
            snapshots = list(uow.snapshots.list_by_period(period_id))

        checks = list(check_coverage(unlabeled))
        if snapshots:
            checks.extend(check_report(snapshots[-1].payload, ledger))
        else:
            checks.append(Check("a report snapshot is filed", False,
                                "no snapshot for period %s" % period_id))
        return VerificationResult(tuple(checks))

    def list_snapshots(self, period_id: str) -> list[ReportSnapshot]:
        """The report's filed snapshots for a period, oldest first.

        A filed report is an immutable snapshot; listing them is how the screen can
        show *which* one is on file, rather than only that one is.
        """
        with self.backend.unit_of_work() as uow:
            return list(uow.snapshots.list_by_period(period_id))

    # -- Part IV changes (D29) ----------------------------------------------
    def list_changes(self, period_id: str) -> list[Change]:
        """The period's Part IV changes — the movements the ledger cannot show."""
        with self.backend.unit_of_work() as uow:
            return list(uow.changes.list_by_period(period_id))

    def add_change(self, period_id: str, *, label: str, amount: Decimal,
                   provenance: Provenance = Provenance.HUMAN,
                   source: str | None = None, account_id: str | None = None,
                   sale_price: Decimal | None = None,
                   actor: str | None = None,
                   now: datetime | None = None) -> Change:
        """Record one Part IV change — entered by hand, or accepted from a proposal.

        ``account_id`` is set when the line explains an account **instead of** its
        calculated change (see :func:`..compute.parts.build_part_iv`).
        ``sale_price`` is a disposal's net proceeds (sale price less selling costs).
        """
        moment = now or datetime.now(timezone.utc)
        change = Change(id=str(uuid.uuid4()), period_id=period_id, label=label,
                        amount=amount, provenance=provenance, source=source,
                        created_at=moment, account_id=account_id,
                        sale_price=sale_price)
        with self.backend.unit_of_work() as uow:
            self._require_period(uow, period_id)
            uow.changes.add_many([change])
            uow.audit.append(AuditEntry(
                at=moment, actor=actor or self.settings.actor, action=CHANGE_ACTION,
                entity="period", entity_id=period_id,
                detail={"op": "add", "label": label, "amount": str(amount),
                        "account_id": account_id, "provenance": provenance.value}))
            uow.commit()
        return change

    def remove_change(self, change_id: str, *, actor: str | None = None,
                      now: datetime | None = None) -> str:
        """Drop one Part IV change. Returns its label, so the screen can say what went."""
        moment = now or datetime.now(timezone.utc)
        with self.backend.unit_of_work() as uow:
            change = uow.changes.get(change_id)
            if change is None:
                raise KeyError(change_id)
            uow.changes.delete(change_id)
            uow.audit.append(AuditEntry(
                at=moment, actor=actor or self.settings.actor, action=CHANGE_ACTION,
                entity="period", entity_id=change.period_id,
                detail={"op": "remove", "label": change.label,
                        "amount": str(change.amount)}))
            uow.commit()
        return change.label

    def out_dir_for(self, period_id: str | None) -> str:
        """Where this case's artifacts go: the period's folder, else the default."""
        if period_id:
            period = self.get_period(period_id)
            if period is not None and period.out_dir:
                return period.out_dir
        return DEFAULT_OUT_DIR

    def set_out_dir(self, period_id: str, out_dir: str | Path, *,
                    actor: str | None = None,
                    now: datetime | None = None) -> Period:
        """Record where this case's artifacts are written.

        The one machine-local value in the store: the workbook and document go to the
        filesystem, so the folder is kept per case rather than typed every render.
        """
        moment = now or datetime.now(timezone.utc)
        with self.backend.unit_of_work() as uow:
            period = self._require_period(uow, period_id)
            updated = replace(period, out_dir=str(out_dir))
            uow.periods.update(updated)
            uow.audit.append(AuditEntry(
                at=moment, actor=actor or self.settings.actor, action=OUT_DIR_ACTION,
                entity="period", entity_id=period_id,
                detail={"out_dir": str(out_dir)}))
            uow.commit()
        return updated

    def out_name_for(self, period_id: str | None) -> str | None:
        """What this case's artifacts are named: the period's base name, else None."""
        if period_id:
            period = self.get_period(period_id)
            if period is not None and period.out_name:
                return period.out_name
        return None

    def set_out_name(self, period_id: str, name: str, *,
                     actor: str | None = None,
                     now: datetime | None = None) -> Period:
        """Record the **base name** the case's artifacts are written as.

        The render writes ``<name>.ods`` and ``<name>.docx``, so a case can name its
        report rather than take the backend's fixed ``all_data.ods`` — which collides
        with the legacy workbook if the folder is the reference one. A name is a bare
        file name (no folder, no extension): the folder is ``out_dir``'s job, and the
        extension the backend's.
        """
        cleaned = _bare_name(name)
        moment = now or datetime.now(timezone.utc)
        with self.backend.unit_of_work() as uow:
            period = self._require_period(uow, period_id)
            updated = replace(period, out_name=cleaned)
            uow.periods.update(updated)
            uow.audit.append(AuditEntry(
                at=moment, actor=actor or self.settings.actor, action=OUT_NAME_ACTION,
                entity="period", entity_id=period_id,
                detail={"out_name": cleaned}))
            uow.commit()
        return updated

    # -- reconciling with a model -------------------------------------------
    def propose_reconciliation(self, period_id: str, *,
                               client: ModelClient | None = None,
                               reconciler: LlmReconciler | None = None,
                               allow_remote: bool | None = None,
                               actor: str | None = None,
                               now: datetime | None = None,
                               ) -> ReconciliationProposal:
        """Ask the model to reconcile the report — a **proposal**, nothing written.

        The model sees the report's aggregates and the (redacted) ledger rows, and
        returns the Part IV lines that would explain the movement plus the problems
        it noticed. Every figure is recomputed here (:mod:`.compute.propose`); the
        proposal is not stored and no change is applied until the caller accepts it.
        """
        with self.backend.unit_of_work() as uow:
            ledger, _unlabeled = self._gather(uow, period_id)
            inputs = self._report_inputs(uow, period_id)
            accounts = list(uow.accounts.list_by_period(period_id))
        report = compute_report(ledger, inputs)
        if reconciler is None:
            endpoint = resolve_endpoint()
            model = client or model_from_env(endpoint)
            permitted = endpoint.allow_remote if allow_remote is None else allow_remote
            reconciler = LlmReconciler(model, allow_remote=permitted)
        proposal = reconciler.propose(report, ledger, accounts)

        moment = now or datetime.now(timezone.utc)
        with self.backend.unit_of_work() as uow:
            uow.audit.append(AuditEntry(
                at=moment, actor=actor or self.settings.actor,
                action=RECONCILE_PROPOSE_ACTION, entity="period", entity_id=period_id,
                detail={"provider": proposal.provider, "lines": len(proposal.lines),
                        "problems": len(proposal.problems),
                        "residual_after": str(proposal.residual_after()),
                        "ties": proposal.ties()}))
            uow.commit()
        return proposal

    def apply_reconciliation(self, period_id: str, lines: Sequence[ChangeLine], *,
                             source: str | None = None, actor: str | None = None,
                             now: datetime | None = None) -> list[Change]:
        """Record the accepted Part IV lines, merged by label.

        An accepted line with the same **label** as one already explained replaces it
        (a correction); a new label is added. The rows are the record, so a re-run is
        stable, and the residual is never stored — it stays derived.
        """
        moment = now or datetime.now(timezone.utc)
        accepted = [line for line in lines if not line.is_residual]
        with self.backend.unit_of_work() as uow:
            self._require_period(uow, period_id)
            existing = {change.label: change
                        for change in uow.changes.list_by_period(period_id)}
            for line in accepted:
                old = existing.get(line.label)
                if old is not None:
                    uow.changes.delete(old.id)
            added = [Change(id=str(uuid.uuid4()), period_id=period_id, label=line.label,
                            amount=line.amount, provenance=Provenance.PROVIDER,
                            source=source, created_at=moment,
                            account_id=line.account_id,
                            sale_price=line.sale_price)
                     for line in accepted]
            if added:
                uow.changes.add_many(added)
            uow.audit.append(AuditEntry(
                at=moment, actor=actor or self.settings.actor,
                action=RECONCILE_APPLY_ACTION, entity="period", entity_id=period_id,
                detail={"provider": source,
                        "lines": [{"label": change.label, "amount": str(change.amount)}
                                  for change in added]}))
            uow.commit()
        return added

    # -- render -------------------------------------------------------------
    def render(self, period_id: str, *, out_dir: str | Path,
               backend: str = DEFAULT_BACKEND,
               identity: Mapping[str, str] | None = None,
               template_dir: str | Path | None = None,
               overwrite: bool = False,
               actor: str | None = None,
               now: datetime | None = None) -> RenderOutcome:
        """Write the latest filed report's artifacts, and check them.

        The artifacts are verified against the snapshot they were rendered from,
        so a workbook or a court document is never handed on unchecked.

        Named by the case's ``out_name`` (``<name>.ods`` / ``<name>.docx``), or the
        backend's own names when unnamed. An existing target is **refused** with
        :class:`~.render.backend.OutputExistsError` unless ``overwrite`` — so a render
        cannot silently replace a file the case did not write.
        """
        with self.backend.unit_of_work() as uow:
            period = self._require_period(uow, period_id)
            snapshots = list(uow.snapshots.list_by_period(period_id))
        if not snapshots:
            raise ValueError(
                "no report is filed for period %s: use *File the report* on the "
                "*Report filed* step first" % period_id)

        snapshot = snapshots[-1]
        renderer = _render_backend(backend)
        result = renderer.render(
            snapshot, template=load_template(template_dir), out_dir=Path(out_dir),
            identity={**_identity_for(period), **(identity or {})},
            stem=period.out_name, overwrite=overwrite)
        checks = tuple(check_render(snapshot, result))

        moment = now or datetime.now(timezone.utc)
        with self.backend.unit_of_work() as uow:
            uow.audit.append(AuditEntry(
                at=moment, actor=actor or self.settings.actor, action=RENDER_ACTION,
                entity="period", entity_id=period_id,
                detail={"backend": result.backend,
                        "workbook": (str(result.workbook) if result.workbook
                                     else None),
                        "document": (str(result.document) if result.document
                                     else None),
                        "ok": all(check.ok for check in checks)}))
            uow.commit()
        return RenderOutcome(snapshot=snapshot, result=result, checks=checks)

    @staticmethod
    def _require_period(uow: Any, period_id: str) -> Period:
        for period in uow.periods.list():
            if period.id == period_id:
                return period
        raise ValueError("no such period %r" % period_id)

    # -- periods ------------------------------------------------------------
    def add_period(self, *, case_number: str, court: str, subject_name: str,
                   filer_name: str, start_date: date, end_date: date,
                   label: str | None = None, actor: str | None = None,
                   now: datetime | None = None) -> Period:
        """Create a reporting period. Its ``id`` is the id used by ``report``."""
        period = Period(id=str(uuid.uuid4()), case_number=case_number, court=court,
                        subject_name=subject_name, filer_name=filer_name,
                        start_date=start_date, end_date=end_date, label=label)
        moment = now or datetime.now(timezone.utc)
        with self.backend.unit_of_work() as uow:
            uow.periods.add(period)
            uow.audit.append(AuditEntry(
                at=moment, actor=actor or self.settings.actor, action="period",
                entity="period", entity_id=period.id,
                detail={"case_number": case_number}))
            uow.commit()
        return period

    def list_periods(self) -> list[Period]:
        with self.backend.unit_of_work() as uow:
            return list(uow.periods.list())

    def get_period(self, period_id: str) -> Period | None:
        with self.backend.unit_of_work() as uow:
            return next((p for p in uow.periods.list() if p.id == period_id), None)

    def add_asset_value(self, period_id: str, *, category: str,
                        beginning: Decimal, ending: Decimal,
                        source: str | None = None, account_id: str | None = None,
                        lender: str | None = None,
                        mortgage_beginning: Decimal | None = None,
                        mortgage_ending: Decimal | None = None,
                        actor: str | None = None,
                        now: datetime | None = None) -> Valuation:
        """Attach one Part I asset value (beginning and ending) to a period.

        ``account_id`` links the value to the account it belongs to when there is
        one, so the checklist can tell which assets are valued without guessing
        from the category text.

        ``lender`` / ``mortgage_beginning`` / ``mortgage_ending`` are Part I.A's
        mortgage columns — for a property with a loan against it. They are reported
        beside the fair market value and **never subtracted from it** (D38).
        """
        moment = now or datetime.now(timezone.utc)
        lender, mortgage_beginning, mortgage_ending = _mortgage(
            lender, mortgage_beginning, mortgage_ending)
        valuation = Valuation(id=str(uuid.uuid4()), period_id=period_id,
                              category=category, beginning=beginning,
                              ending=ending, source=source,
                              account_id=account_id, lender=lender,
                              mortgage_beginning=mortgage_beginning,
                              mortgage_ending=mortgage_ending)
        with self.backend.unit_of_work() as uow:
            self._require_period(uow, period_id)
            uow.valuations.add_many([valuation])
            uow.audit.append(AuditEntry(
                at=moment, actor=actor or self.settings.actor, action="valuation",
                entity="period", entity_id=period_id,
                detail={"category": category}))
            uow.commit()
        return valuation

    def set_asset_value(self, period_id: str, *, category: str,
                        beginning: Decimal, ending: Decimal,
                        account_id: str | None = None, source: str | None = None,
                        lender: str | None = None,
                        mortgage_beginning: Decimal | None = None,
                        mortgage_ending: Decimal | None = None,
                        actor: str | None = None,
                        now: datetime | None = None) -> Valuation:
        """Replace an account's Part I value, if it already has one.

        One transaction, so a case is never left with the old value removed and the
        new one unrecorded. Matching is by ``account_id`` when there is one, and
        otherwise by the exact category — never fuzzily, because a value filed
        under the wrong asset is exactly the failure the engine exists to avoid.
        """
        moment = now or datetime.now(timezone.utc)
        lender, mortgage_beginning, mortgage_ending = _mortgage(
            lender, mortgage_beginning, mortgage_ending)
        valuation = Valuation(id=str(uuid.uuid4()), period_id=period_id,
                              category=category, beginning=beginning,
                              ending=ending, source=source,
                              account_id=account_id, lender=lender,
                              mortgage_beginning=mortgage_beginning,
                              mortgage_ending=mortgage_ending)
        with self.backend.unit_of_work() as uow:
            self._require_period(uow, period_id)
            for existing in uow.valuations.list_by_period(period_id):
                if account_id is not None and existing.account_id == account_id:
                    uow.valuations.delete(existing.id)
                elif account_id is None and existing.category == category:
                    uow.valuations.delete(existing.id)
            uow.valuations.add_many([valuation])
            uow.audit.append(AuditEntry(
                at=moment, actor=actor or self.settings.actor, action="valuation",
                entity="period", entity_id=period_id,
                detail={"category": category, "op": "set"}))
            uow.commit()
        return valuation

    def remove_asset_value(self, period_id: str, valuation_id: str, *,
                           actor: str | None = None,
                           now: datetime | None = None) -> None:
        """Drop one Part I value — for an asset that should not be listed at all."""
        moment = now or datetime.now(timezone.utc)
        with self.backend.unit_of_work() as uow:
            self._require_period(uow, period_id)
            uow.valuations.delete(valuation_id)
            uow.audit.append(AuditEntry(
                at=moment, actor=actor or self.settings.actor, action="valuation",
                entity="period", entity_id=period_id,
                detail={"op": "remove", "valuation": valuation_id}))
            uow.commit()

    def list_asset_values(self, period_id: str) -> list[Valuation]:
        with self.backend.unit_of_work() as uow:
            return list(uow.valuations.list_by_period(period_id))

    # -- Part II: the debts the filer states --------------------------------
    def add_liability(self, period_id: str, *, kind: LiabilityKind | str,
                      description: str, balance: Decimal,
                      source: str | None = None, actor: str | None = None,
                      now: datetime | None = None) -> Liability:
        """State one debt on Part II — an input, like a Part I value.

        A liability is entered, never summed: the ledger cannot produce a card
        balance. Adding one is an **answer** to Part II, so it clears a previous
        confirmed "none" — the section now says "some", and the date that said
        otherwise would be a lie.
        """
        liability_kind = _liability_kind(kind)
        text = description.strip()
        if not text:
            raise ValueError(
                "a liability needs a description — what is owed, and to whom")
        if balance < 0:
            raise ValueError(
                "a liability's balance is what is owed, so it cannot be negative "
                "(%s); enter the amount owed" % balance)
        moment = now or datetime.now(timezone.utc)
        liability = Liability(id=str(uuid.uuid4()), period_id=period_id,
                              kind=liability_kind, description=text,
                              balance=balance, source=source)
        with self.backend.unit_of_work() as uow:
            period = self._require_period(uow, period_id)
            for existing in uow.liabilities.list_by_period(period_id):
                if existing.kind is liability_kind and existing.description == text:
                    raise ValueError(
                        "Part II already states %r under %s — change that row rather "
                        "than adding it twice"
                        % (text, liability_kind.value))
            uow.liabilities.add_many([liability])
            if period.liabilities_reviewed_at is not None:
                uow.periods.update(
                    replace(period, liabilities_reviewed_at=None))
            uow.audit.append(AuditEntry(
                at=moment, actor=actor or self.settings.actor,
                action=LIABILITY_ACTION, entity="period", entity_id=period_id,
                detail={"op": "add", "kind": liability_kind.value,
                        "description": text, "balance": str(balance)}))
            uow.commit()
        return liability

    def remove_liability(self, period_id: str, liability_id: str, *,
                         actor: str | None = None,
                         now: datetime | None = None) -> None:
        """Drop one Part II row — the section goes back to being unanswered."""
        moment = now or datetime.now(timezone.utc)
        with self.backend.unit_of_work() as uow:
            self._require_period(uow, period_id)
            uow.liabilities.delete(liability_id)
            uow.audit.append(AuditEntry(
                at=moment, actor=actor or self.settings.actor,
                action=LIABILITY_ACTION, entity="period", entity_id=period_id,
                detail={"op": "remove", "liability": liability_id}))
            uow.commit()

    def confirm_no_liabilities(self, period_id: str, *, actor: str | None = None,
                               now: datetime | None = None) -> Period:
        """Answer Part II with "none", on a date — the zero the report prints.

        This is the step the engine used to skip: the section was a hard-coded zero,
        so the report asserted "no debts" whether or not anyone had looked. A
        confirmation is refused while rows exist, because then the answer is "some".
        """
        moment = now or datetime.now(timezone.utc)
        with self.backend.unit_of_work() as uow:
            period = self._require_period(uow, period_id)
            held = list(uow.liabilities.list_by_period(period_id))
            if held:
                raise ValueError(
                    "Part II lists %d liabilit%s — remove them before confirming "
                    "there are none"
                    % (len(held), "y" if len(held) == 1 else "ies"))
            stamped = replace(period, liabilities_reviewed_at=moment)
            uow.periods.update(stamped)
            uow.audit.append(AuditEntry(
                at=moment, actor=actor or self.settings.actor,
                action=LIABILITY_ACTION, entity="period", entity_id=period_id,
                detail={"op": "confirm-none"}))
            uow.commit()
        return stamped

    def list_liabilities(self, period_id: str) -> list[Liability]:
        with self.backend.unit_of_work() as uow:
            return list(uow.liabilities.list_by_period(period_id))

    # -- a statement, read by a model ---------------------------------------
    def import_statement(self, path: str | Path, *, account: str,
                         period_id: str,
                         attempts: int = DEFAULT_ATTEMPTS,
                         client: ModelClient | None = None,
                         allow_remote: bool | None = None,
                         on_chunk: Callable[[int, int], None] | None = None,
                         actor: str | None = None,
                         now: datetime | None = None) -> ImportOutcome:
        """Read a statement with the model and load the rows it proposes (D20).

        Nothing is written until the whole proposal has passed the gate in
        :mod:`.ingest.extract_check`, and the amounts are the engine's own parse of
        what the model wrote — never the model's arithmetic.

        A statement is case data, so an endpoint that is not on this machine has to
        be allowed: by ``allow_remote`` here, or by ``model.allow_remote`` in the
        user's configuration (which the application asks about once). ``client``
        exists so a test can hand in a model that answers from a script.
        """
        moment = now or datetime.now(timezone.utc)
        # Every row this run creates carries it, which is what makes the run
        # undoable — and what answers "where did this row come from".
        import_id = str(uuid.uuid4())
        with self.backend.unit_of_work() as uow:
            held = self._require_account(uow, period_id, account)

        endpoint = resolve_endpoint()
        model = client or model_from_env(endpoint)
        permitted = endpoint.allow_remote if allow_remote is None else allow_remote
        proposal = read_statement_with(
            model, str(path), held, attempts=attempts, allow_remote=permitted,
            on_chunk=on_chunk)

        # Row ids are the engine's own hash of what the row says, so reading the
        # same statement twice adds nothing the second time.
        mark = Fingerprinter()
        fresh: list[Transaction] = []
        with self.backend.unit_of_work() as uow:
            existing = {tx.external_id
                        for tx in uow.transactions.list_by_account(held.id)
                        if tx.external_id}
            added = skipped = 0
            for row in proposal.rows:
                external_id = mark.next(held.id, row.date, row.amount,
                                        row.description)
                if external_id in existing:
                    skipped += 1
                    continue
                existing.add(external_id)
                fresh.append(Transaction(
                    id=str(uuid.uuid4()), account_id=held.id, date=row.date,
                    amount=row.amount, description=row.description,
                    source=IMPORT_SOURCE,
                    raw={"line": row.line, **(row.raw or {})},
                    external_id=external_id, import_id=import_id))
                added += 1
            if fresh:
                uow.transactions.add_many(fresh)

            balance = proposal.closing_balance
            if balance is not None:
                # A statement that states its closing figure also gives Part I the
                # account's ending value, linked to the account it belongs to.
                uow.valuations.add_many([Valuation(
                    id=str(uuid.uuid4()), period_id=period_id,
                    category=held.display_name, beginning=Decimal("0"),
                    ending=balance, source=proposal.endpoint,
                    account_id=held.id)])

            uow.audit.append(AuditEntry(
                at=moment, actor=actor or self.settings.actor, action=IMPORT_ACTION,
                entity="account", entity_id=held.id,
                detail={"import_id": import_id, "account": held.label,
                        "file": Path(path).name, "endpoint": proposal.endpoint,
                        "read": len(proposal.rows), "added": added,
                        "skipped": skipped,
                        "failed": [check.name for check in check_extraction(proposal)
                                   if not check.ok]}))
            uow.commit()

        return ImportOutcome(
            path=str(path), account=held, rows=len(proposal.rows), added=added,
            skipped=skipped, balance=balance,
            endpoint=proposal.endpoint, notes=proposal.notes)

    def last_import(self) -> ImportRecord | None:
        """The most recent statement read, or ``None`` if there is nothing to undo.

        Deliberately only the *latest* one: offering an older run because the newest
        cannot be undone would remove rows the user was not thinking about, which is
        worse than saying nothing.
        """
        with self.backend.unit_of_work() as uow:
            entries = [entry for entry in uow.audit.list()
                       if entry.action == IMPORT_ACTION]
        if not entries:
            return None
        entry = entries[-1]                     # the audit log is written in order
        detail = entry.detail or {}
        if not detail.get("import_id"):
            return None                         # read before the undo existed
        return ImportRecord(
            import_id=detail["import_id"],
            account_label=detail.get("account", "(unknown)"),
            file=detail.get("file", "(unknown)"),
            read=int(detail.get("read", 0)), added=int(detail.get("added", 0)),
            endpoint=detail.get("endpoint"), at=entry.at)

    def undo_import(self, import_id: str, *, actor: str | None = None,
                    now: datetime | None = None) -> int:
        """Remove the rows one statement read added. Returns how many went.

        The counterpart of :meth:`import_statement`: a statement read into the wrong
        account used to be unrecoverable, because nothing in the application removes
        rows. This removes exactly that run's rows and records the reversal.

        Labels are keyed to a row's *shape*, not to the row, so they survive an undo —
        a re-import lands on the review you already did.
        """
        moment = now or datetime.now(timezone.utc)
        with self.backend.unit_of_work() as uow:
            rows = list(uow.transactions.list_by_import(import_id))
            for row in rows:
                uow.transactions.delete(row.id)
            uow.audit.append(AuditEntry(
                at=moment, actor=actor or self.settings.actor, action=UNDO_ACTION,
                entity="run", entity_id=import_id,
                detail={"import_id": import_id, "removed": len(rows),
                        "accounts": sorted({uow.accounts.get(row.account_id).label
                                            for row in rows
                                            if uow.accounts.get(row.account_id)})}))
            uow.commit()
        return len(rows)

    @staticmethod
    def _require_account(uow: Any, period_id: str, label: str) -> Account:
        account = uow.accounts.find_by_label(period_id, label)
        if account is None:
            raise ValueError(
                "no account named %r in this case; register it first, under Accounts"
                % (label,))
        return account

    def transaction_counts(self, period_id: str) -> dict[str, int]:
        """How many rows each of the case's accounts holds — the statements loaded."""
        with self.backend.unit_of_work() as uow:
            return {account.label: len(uow.transactions.list_by_account(account.id))
                    for account in uow.accounts.list_by_period(period_id)}

    def counts(self, period_id: str) -> dict[str, int]:
        """A small dashboard summary of the case's labels."""
        labels = self.list_labels(period_id)
        return {
            "labels": len(labels),
            "low_confidence": sum(
                1 for item in labels
                if item.categorization.confidence is None
                or item.categorization.confidence < LOW_CONFIDENCE),
            "edited": sum(1 for item in labels if item.edited_by),
        }

    def facts(self, period_id: str | None = None) -> Facts:
        """What the checklist is derived from (D22) — stored state, as plain data.

        ``residual`` and ``reconciled`` are computed from the **live** report, not
        read off the last snapshot: the Summary reconciliation step has to judge
        *before* anything is filed, and a filed snapshot only ever records an older
        state of the inputs.
        """
        with self.backend.unit_of_work() as uow:
            periods = list(uow.periods.list())
            accounts = (list(uow.accounts.list_by_period(period_id))
                        if period_id else [])
            valuations = (list(uow.valuations.list_by_period(period_id))
                          if period_id else [])
            liabilities = (list(uow.liabilities.list_by_period(period_id))
                           if period_id else [])
            changes = (list(uow.changes.list_by_period(period_id))
                       if period_id else [])
            ledger, unlabeled = self._gather(uow, period_id)
            snapshots = (list(uow.snapshots.list_by_period(period_id))
                         if period_id else [])
            rendered = any(entry.action == RENDER_ACTION
                           and entry.entity_id == period_id
                           for entry in uow.audit.list())
        period = (next((p for p in periods if p.id == period_id), None)
                  if period_id else (periods[-1] if periods else None))
        reviewed_at = period.liabilities_reviewed_at if period else None
        report = compute_report(ledger, ReportInputs(
            valuations=tuple(valuations),
            liabilities=tuple(liabilities), liabilities_reviewed_at=reviewed_at,
            changes=tuple(ChangeLine(change.label, change.amount,
                                     account_id=change.account_id,
                                     sale_price=change.sale_price)
                          for change in changes),
            investments=investment_moves(accounts, valuations)))
        return Facts(
            periods=periods, accounts=accounts, valuations=valuations,
            liabilities=liabilities, liabilities_reviewed_at=reviewed_at,
            transactions=[entry.transaction for entry in ledger] + list(unlabeled),
            unlabeled=unlabeled, changes=len(changes),
            filed=bool(snapshots),
            filed_at=(snapshots[-1].created_at if snapshots else None),
            reconciled=report.reconciled,
            residual=report.residual,
            rendered=rendered)

    def workflow(self, period_id: str | None = None) -> tuple[Step, ...]:
        """The case's checklist, in order — the whole workflow as data."""
        return checklist(self.facts(period_id))

    def meta(self) -> dict[str, Any]:
        """Vocabulary the UI needs so it never hard-codes domain values."""
        return {
            "types": [t.value for t in TxType],
            "income_classes": [c.value for c in IncomeClass],
            "account_kinds": [k.value for k in AccountKind],
            "liability_kinds": [k.value for k in LiabilityKind],
            "provenances": [p.value for p in Provenance],
            "providers": sorted(available_providers()),
        }
