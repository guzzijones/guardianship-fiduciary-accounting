"""Reading a statement by asking a model — the one import path (D20).

There is no format to name. The statement's text goes to the model with the
account it is being read for, and what comes back is a **proposal**: rows,
the lines it decided were not rows, and the balances it saw. The engine then
parses every amount itself and checks the proposal before a single row reaches
the ledger (:mod:`.extract_check`).

Three deliberate properties:

* **Chunked.** A year of checking is hundreds of rows and one reply would have to
  hold all of them; the text is sent in line-ranges instead, each with the
  column header for context, and the rows are merged.
* **Bounded retries.** A proposal that fails the gate is handed back with the
  engine's own complaint, a fixed number of times, and then refused. The model is
  never the judge of its own output.
* **Nothing is remembered.** How a file was read is not written down anywhere, so
  the next import asks again.
"""
from __future__ import annotations

import json
import urllib.error
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Sequence

from ..domain import Account
from ..llm import ModelClient
from ..verify import Check
from .extract_check import check_extraction, failure_text
from .text import SEPARATOR, StatementText, read_statement

# How many of the statement's lines go in one request. Measured against a
# hosted model: about 40 rows is what fits comfortably inside the default
# request timeout, and a range that *does* time out is split in half rather than
# failing, so this is a starting point and not a hard limit.
DEFAULT_CHUNK_LINES = 40
# How many times a rejected proposal is handed back before the import is refused.
DEFAULT_ATTEMPTS = 3
# A range is never split below this: a handful of lines timing out is a broken
# endpoint, not a range that is too big.
MIN_SPLIT_LINES = 5

# Date spellings we accept from a model, most specific first. Month-first is the
# convention on United States statements, so the ambiguous cases resolve that way.
DATE_FORMATS = ("%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y", "%m/%d/%y", "%m-%d-%Y",
                "%d-%b-%Y", "%b %d, %Y", "%B %d, %Y", "%d %b %Y")

# How many lines of a table go to the model while it decides the columns. A
# mapping is one small request, not one per row, so it can afford to see both ends
# of the file (a closing balance often sits at the bottom) without paying for the
# middle.
SAMPLE_HEAD_LINES = 12
SAMPLE_TAIL_LINES = 6

# The keys a reply must carry, and what each is for. Kept here so the prompt and
# the parser cannot drift apart.
_RESPONSE_SHAPE = (
    '{"transactions":[{"line":<int>,"date":"YYYY-MM-DD","description":"<the payee '
    'or memo>","amount":"<signed, exact, as printed>"}],'
    '"skipped":[{"line":<int>,"reason":"<short>"}],'
    '"opening_balance":"<exact or null>","closing_balance":"<exact or null>",'
    '"notes":"<anything the reviewer should know, or empty>"}'
)

# The reply shape for a table, where the model's whole job is the mapping.
_TABLE_RESPONSE_SHAPE = (
    '{"header_line":<int>,"date_column":<int>,"amount_column":<int>,'
    '"description_columns":[<int>],"first_data_line":<int>,"last_data_line":<int>,'
    '"date_format":"<%m/%d/%Y — strptime, or MM/DD/YYYY>",'
    '"sign_column":<int or null>,"sign_out_values":["<the word that means money '
    'OUT>"],"skip_lines":[{"line":<int>,"reason":"<short>"}],'
    '"opening_balance":"<exact or null>","closing_balance":"<exact or null>",'
    '"notes":"<anything the reviewer should know, or empty>"}'
)

# Columns are counted from zero (the first field is column 0), because the model
# is reading a table, not a spreadsheet.
COLUMN_BASE = 0

# The number of leading lines handed to every chunk as context (the column
# header of a table). They are marked as context so the model does not report
# them as rows.
CONTEXT_LINES = 1


class ExtractionRefused(Exception):
    """The model's proposal did not survive the gate, after every retry.

    Carries the failed :class:`~.extract_check.Check` list so the caller can show
    the model's actual complaint rather than a generic failure.
    """

    def __init__(self, path: str, checks: Sequence[Any]) -> None:
        self.path = path
        self.checks = tuple(checks)
        super().__init__("could not read %s:\n%s" % (path, failure_text(checks)))


class RemoteEndpointRefused(Exception):
    """A statement was about to be sent off this machine without an opt-in.

    The statement's *contents* leave the machine, which is a different thing from
    a redacted shape (D20), so a remote endpoint has to be chosen deliberately.
    """


@dataclass(frozen=True)
class ExtractedRow:
    """One transaction as the model read it — amounts already parsed exactly."""

    line: int | None
    date: date
    description: str
    amount: Decimal
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SkippedLine:
    """A line the model says is not a transaction, and why."""

    line: int | None
    reason: str


@dataclass(frozen=True)
class ExtractionProposal:
    """What the model read, before anything is trusted.

    ``statement`` is carried along because the gate needs the engine's own view of
    the file — how many lines there are, and whether a line is a record.
    """

    path: str
    statement: StatementText
    rows: tuple[ExtractedRow, ...] = ()
    skipped: tuple[SkippedLine, ...] = ()
    opening_balance: Decimal | None = None
    closing_balance: Decimal | None = None
    notes: str | None = None
    # The endpoint that produced this, for the audit trail.
    endpoint: str | None = None
    # Lines withheld from the model as context and never asked about. The gate
    # must not demand they be accounted for — the engine knows they were not sent.
    context_lines: tuple[int, ...] = ()
    # Lines the engine could not read while applying a column mapping. Empty for a
    # prose read, where the engine does not read the rows at all.
    problems: tuple[str, ...] = ()
    # The mapping a table was read with, when there was one (D20).
    reading: "TableReading | None" = None


# --------------------------------------------------------------------------- #
# the prompt
# --------------------------------------------------------------------------- #
def _account_context(account: Account) -> str:
    """The account being read for — it fixes the sign convention and the payees."""
    parts = ["%s (%s)" % (account.label, account.kind.value)]
    if account.institution:
        parts.append("institution: %s" % account.institution)
    if account.number_last4:
        parts.append("account ending: %s" % account.number_last4)
    return "\n".join(parts)


def system_prompt() -> str:
    return (
        "You read a financial statement for an annual fiduciary (guardianship) "
        "accounting report and return the transactions in it as JSON.\n\n"
        "RULES:\n"
        "1. Return every transaction on the lines you are given. Do not summarise, "
        "total, or invent rows.\n"
        "2. Cite the line number each transaction came from.\n"
        "3. Copy each amount EXACTLY as printed — same digits, same decimal "
        "places. Never compute, convert, or round an amount.\n"
        "4. Sign: positive means money INTO the account (deposit, credit, "
        "dividend); negative means money OUT (withdrawal, debit, cheque, fee). If "
        "the statement prints a debit as a positive number beside a separate type "
        "column, make it negative.\n"
        "5. Dates in ISO form, YYYY-MM-DD.\n"
        "6. Every line you were given must appear exactly once — either as a "
        "transaction or in `skipped` with a short reason (a column header, a "
        "totals line, a disclaimer). A line you cannot classify is still reported, "
        "with the reason you could not.\n"
        "7. If the statement states an opening or a closing balance, copy it "
        "exactly. If it does not, use null. Do not derive one from the rows.\n\n"
        "Respond with ONLY this JSON object, nothing else:\n" + _RESPONSE_SHAPE
    )


def user_prompt(statement: StatementText, account: Account, *,
                first: int, last: int, context: Sequence[str],
                feedback: str | None = None) -> str:
    """One chunk: the account, the columns for context, and the numbered lines."""
    lines = ["Read this statement for the account:", _account_context(account), ""]
    if statement.origin:
        lines.append("The file is: %s" % statement.origin)
    if context:
        # The header is shown *without* a line number on purpose: it is not one of
        # the lines the model is asked about, and an unnumbered line cannot be
        # cited — so the gate's line accounting stays exact.
        lines.append("The file's first row, for context (NOT one of the lines "
                     "below, do not report it):")
        lines.extend(context)
    lines.append("")
    lines.append("Statements lines %d to %d follow, each prefixed by its line "
                 "number, separated from the text by one tab:" % (first, last))
    for number in range(first, last + 1):
        lines.append("%d\t%s" % (number, statement.lines[number - 1]))
    if feedback:
        lines.append("")
        lines.append("Your previous reply was rejected. Fix exactly this:")
        lines.append(feedback)
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# the extractor
# --------------------------------------------------------------------------- #
class StatementExtractor:
    """Asks a model to read one statement. Stateless apart from its settings."""

    def __init__(self, client: ModelClient, *, chunk_lines: int = DEFAULT_CHUNK_LINES,
                 allow_remote: bool = False,
                 on_chunk: Callable[[int, int], None] | None = None) -> None:
        self.client = client
        self.chunk_lines = chunk_lines
        self.allow_remote = allow_remote
        # Called with (chunks done, chunks expected) as the reading proceeds, so a
        # screen can show progress. A slow endpoint makes this a long operation.
        self.on_chunk = on_chunk

    def extract(self, statement: StatementText, account: Account, *,
                feedback: str | None = None) -> ExtractionProposal:
        """One full pass over the statement — several model calls, not one."""
        if not self.allow_remote and not self.client.is_local:
            raise RemoteEndpointRefused(
                "%s is not on this machine: reading a statement sends its "
                "contents there" % self.client.endpoint)
        rows: list[ExtractedRow] = []
        skipped: list[SkippedLine] = []
        opening: Decimal | None = None
        closing: Decimal | None = None
        notes: list[str] = []

        # A table's opening row is shown to every chunk as context — and kept
        # *unnumbered*, so the model cannot cite it as a statement line. Prose has
        # no header to carry, so nothing is withheld.
        context = ([statement.lines[0]]
                   if statement.structured and statement.count else [])
        context_lines = list(range(1, len(context) + 1))
        first_line = len(context) + 1
        ranges = _chunks(statement, first_line, self.chunk_lines)

        for done, (first, last) in enumerate(ranges, start=1):
            part = self._read_range(statement, account, first=first, last=last,
                                    context=context, feedback=feedback)
            rows.extend(part["rows"])
            skipped.extend(part["skipped"])
            # Balances may be printed once in a footer; take the first opening and
            # the last closing the statement offers, and never derive one. The
            # `is None` tests matter: a genuine balance of 0 is falsy.
            if opening is None:
                opening = part["opening_balance"]
            if part["closing_balance"] is not None:
                closing = part["closing_balance"]
            if part["notes"]:
                notes.append(part["notes"])
            if self.on_chunk is not None:
                self.on_chunk(done, len(ranges))

        return ExtractionProposal(
            path=statement.path, statement=statement, rows=tuple(rows),
            skipped=tuple(skipped), opening_balance=opening,
            closing_balance=closing, notes="\n".join(notes) or None,
            endpoint=self.client.endpoint, context_lines=tuple(context_lines))

    def _read_range(self, statement: StatementText, account: Account, *, first: int,
                    last: int, context: Sequence[str],
                    feedback: str | None) -> dict[str, Any]:
        """Read one line range, splitting it if the reply fails at the edges.

        Two failures mean "this range is too big for this endpoint" rather than
        "the reading is wrong", and both shrink when the range does:

        * a **timeout** — how fast a model is is not something to make the user
          configure;
        * a **malformed reply** — a range whose output was cut off, which a
          shorter range will not cut off.

        Anything else (an unreadable date, an amount that is not a number) is a
        problem with the *reading*, so it propagates to the gate, where the model
        gets told what it did wrong.
        """
        try:
            reply = self._ask(statement, account, first=first, last=last,
                              context=context, feedback=feedback)
        except (json.JSONDecodeError, urllib.error.URLError, OSError) as exc:
            if not _splittable(exc) or (last - first) < MIN_SPLIT_LINES:
                raise
            middle = (first + last) // 2
            return _merge(
                self._read_range(statement, account, first=first, last=middle,
                                 context=context, feedback=feedback),
                self._read_range(statement, account, first=middle + 1, last=last,
                                 context=context, feedback=feedback))
        note = reply.get("notes")
        return {
            "rows": _rows_of(reply),
            "skipped": _skips_of(reply),
            "opening_balance": parse_amount(reply.get("opening_balance")),
            "closing_balance": parse_amount(reply.get("closing_balance")),
            "notes": note.strip() if isinstance(note, str) and note.strip() else None,
        }

    def _ask(self, statement: StatementText, account: Account, *, first: int,
             last: int, context: Sequence[str], feedback: str | None) -> dict[str, Any]:
        messages = [
            {"role": "system", "content": system_prompt()},
            {"role": "user", "content": user_prompt(
                statement, account, first=first, last=last, context=context,
                feedback=feedback)},
        ]
        return self.client.chat_json(messages)


def _merge(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    """Two halves, as one range: rows and skips join, the ends stay the ends."""
    return {
        "rows": left["rows"] + right["rows"],
        "skipped": left["skipped"] + right["skipped"],
        "opening_balance": (left["opening_balance"] if left["opening_balance"]
                            is not None else right["opening_balance"]),
        "closing_balance": (right["closing_balance"] if right["closing_balance"]
                            is not None else left["closing_balance"]),
        "notes": " ; ".join(part for part in (left["notes"], right["notes"]) if part)
                 or None,
    }


def _splittable(exc: BaseException) -> bool:
    """Whether this failure is one that a shorter range would fix.

    ``urllib`` wraps a connect timeout in ``URLError`` and lets a read timeout
    through as ``TimeoutError``; both mean the endpoint was too slow. A malformed
    reply means the output was cut off — which is also about size.
    """
    if isinstance(exc, json.JSONDecodeError):
        return True
    return isinstance(exc, TimeoutError) or isinstance(
        getattr(exc, "reason", None), TimeoutError)


def _chunks(statement: StatementText, first_line: int, size: int,
            ) -> list[tuple[int, int]]:
    """The line ranges to ask about, after the context lines."""
    ranges: list[tuple[int, int]] = []
    start = first_line
    while start <= statement.count:
        end = min(start + size - 1, statement.count)
        ranges.append((start, end))
        start = end + 1
    return ranges


def _rows_of(reply: dict[str, Any]) -> list[ExtractedRow]:
    """Parse the reply's transactions, refusing anything the engine cannot parse.

    An unparseable amount is an error rather than a guess, because a guessed
    amount is a wrong number in a court filing.
    """
    raw_rows = reply.get("transactions")
    if not isinstance(raw_rows, list):
        raise ValueError("the reply has no 'transactions' list")
    rows: list[ExtractedRow] = []
    for index, raw in enumerate(raw_rows):
        if not isinstance(raw, dict):
            raise ValueError("transaction %d is not an object" % index)
        amount = parse_amount(raw.get("amount"))
        if amount is None:
            raise ValueError("transaction %d has no readable amount (%r)"
                             % (index, raw.get("amount")))
        try:
            day = parse_date(raw.get("date"))
        except ValueError as exc:
            raise ValueError("transaction %d: %s" % (index, exc)) from exc
        rows.append(ExtractedRow(
            line=_line(raw.get("line")), date=day,
            description=str(raw.get("description") or "").strip(), amount=amount,
            raw=dict(raw)))
    return rows


def _skips_of(reply: dict[str, Any]) -> list[SkippedLine]:
    """The lines the model says are not rows. A skip with no reason is dropped —
    the gate will report the line as unaccounted for, which is the honest result.
    """
    raw_skips = reply.get("skipped")
    if not isinstance(raw_skips, list):
        return []
    skips: list[SkippedLine] = []
    for raw in raw_skips:
        if not isinstance(raw, dict):
            continue
        reason = str(raw.get("reason") or "").strip()
        if not reason:
            continue
        skips.append(SkippedLine(line=_line(raw.get("line")), reason=reason))
    return skips


def _line(value: Any) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def parse_date(text: Any, *, fmt: str | None = None) -> date:
    """A date from a statement, or a ValueError naming the problem.

    ``fmt`` is the model's stated format for a column, tried before the general
    spellings — it is a hint, not a contract, so a wrong hint still gets a read.
    """
    value = str(text or "").strip()
    stated = normalise_date_format(fmt)
    patterns = ([stated] if stated else []) + list(DATE_FORMATS)
    for spelling in patterns:
        try:
            return datetime.strptime(value, spelling).date()
        except ValueError:
            continue
    raise ValueError("unreadable date (%r)" % (text,))


# The spelled-out date tokens a model writes instead of strptime patterns, longest
# first so YYYY is not read as YY and MMM not as MM.
_DATE_TOKENS = (("MMMM", "%B"), ("MMM", "%b"), ("YYYY", "%Y"), ("YY", "%y"),
                ("MM", "%m"), ("DD", "%d"))


def normalise_date_format(text: Any) -> str | None:
    """A strptime pattern from however a model writes a date format.

    ``%m/%d/%Y`` is returned as it stands; ``MM/DD/YYYY`` is translated. A pattern
    with no recognisable token is dropped, and the general spellings are tried
    instead — a bad hint must not cost a read.
    """
    value = str(text or "").strip()
    if not value:
        return None
    if "%" in value:
        return value
    out = value
    for token, pattern in _DATE_TOKENS:
        out = out.replace(token, pattern)
    return out if "%" in out else None


def parse_amount(value: Any) -> Decimal | None:
    """An exact decimal from what the model wrote, stripping currency furniture.

    Parentheses mean negative (``(26.99)``) and a trailing minus is a negative —
    both are how United States statements print money. Returns ``None`` when there
    is no number to be had, which the caller turns into a refusal rather than a
    guess.
    """
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    negative = text.startswith("(") and text.endswith(")")
    if negative:
        text = text[1:-1]
    cleaned = text.replace("$", "").replace(",", "").replace(" ", "")
    if cleaned.startswith("-"):
        negative = True
    cleaned = cleaned.lstrip("+-")
    if not cleaned:
        return None
    try:
        amount = Decimal(cleaned)
    except InvalidOperation:
        return None
    return -amount if negative else amount


# --------------------------------------------------------------------------- #
# tables: the model decides the columns, the engine reads the rows
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class TableReading:
    """The model's whole decision about a table — which column is what.

    This is the cheap half of D20. A table is already a table: the engine has
    every row and every field, so the only thing it cannot know is which column is
    the date and which is the amount, and that is a question one small request can
    answer. Everything after that is deterministic, exact, and instant.
    """

    header_line: int
    date_column: int
    amount_column: int
    first_data_line: int
    last_data_line: int
    description_columns: tuple[int, ...] = ()
    date_format: str | None = None
    sign_column: int | None = None
    # The words in `sign_column` that mean money went *out*. Used when a statement
    # prints every amount as a positive number beside a "Withdrawal" column.
    sign_out_values: tuple[str, ...] = ()
    skip_lines: tuple[SkippedLine, ...] = ()
    opening_balance: Decimal | None = None
    closing_balance: Decimal | None = None
    notes: str | None = None


def table_system_prompt() -> str:
    return (
        "You are given the first and last lines of a financial statement, laid out "
        "as a table with one record per line and fields separated by tabs. Each "
        "line is prefixed by its line number.\n\n"
        "Your ONLY job is to say which column is what. Do not list transactions — "
        "the engine reads the rows itself once you have said which column is "
        "which, so naming the columns correctly is the whole task.\n\n"
        "RULES:\n"
        "1. Columns are counted from ZERO: the first field is column 0.\n"
        "2. `date_column` and `amount_column` are required and must be the two "
        "columns that actually hold the transaction date and the money.\n"
        "3. `description_columns` are the columns carrying the payee or memo; list "
        "as many as describe the transaction, and leave it empty rather than "
        "guessing.\n"
        "4. `first_data_line` is the first line holding a transaction, and "
        "`last_data_line` the last one — a totals line or a disclaimer at the "
        "bottom is NOT a transaction.\n"
        "5. Give `date_format` as a strptime pattern (for example %m/%d/%Y).\n"
        "6. If every amount is printed as a positive number and a separate column "
        "says whether it is money in or out, name that column in `sign_column` and "
        "list the value(s) that mean OUT in `sign_out_values`. Otherwise both are "
        "null and empty — do NOT guess.\n"
        "7. If the statement states an opening or a closing balance, copy it "
        "exactly; otherwise null. Do not derive one from the rows.\n\n"
        "Respond with ONLY this JSON object, nothing else:\n" + _TABLE_RESPONSE_SHAPE
    )


def table_user_prompt(statement: StatementText, account: Account, *,
                      feedback: str | None = None) -> str:
    """The head and the tail of the table, numbered, with the account in context."""
    lines = ["Choose the columns for this statement.", _account_context(account), ""]
    if statement.origin:
        lines.append("The file is: %s" % statement.origin)
    lines.append("The table has %d line(s)." % statement.count)
    lines.append("")
    head = list(range(1, min(SAMPLE_HEAD_LINES, statement.count) + 1))
    tail_start = max(len(head) + 1, statement.count - SAMPLE_TAIL_LINES + 1)
    tail = list(range(tail_start, statement.count + 1))
    for number in head:
        lines.append("%d\t%s" % (number, statement.lines[number - 1]))
    if tail:
        lines.append("...")
        for number in tail:
            lines.append("%d\t%s" % (number, statement.lines[number - 1]))
    if feedback:
        lines.append("")
        lines.append("Your previous answer was rejected. Fix exactly this:")
        lines.append(feedback)
    return "\n".join(lines)


class MappingExtractor:
    """Reads a *table* by asking the model only which column is which (D20).

    One request per statement, then the engine extracts every row itself: the
    amounts are its own parse, the row count is its own count, and a column the
    model named wrongly shows up immediately as a line that will not parse.
    """

    def __init__(self, client: ModelClient, *, allow_remote: bool = False) -> None:
        self.client = client
        self.allow_remote = allow_remote

    def extract(self, statement: StatementText, account: Account, *,
                feedback: str | None = None) -> ExtractionProposal:
        if not self.allow_remote and not self.client.is_local:
            raise RemoteEndpointRefused(
                "%s is not on this machine: reading a statement sends its "
                "contents there" % self.client.endpoint)
        reply = self.client.chat_json([
            {"role": "system", "content": table_system_prompt()},
            {"role": "user", "content": table_user_prompt(statement, account,
                                                          feedback=feedback)},
        ])
        reading = table_reading(reply)
        rows, skips, problems = read_table_rows(statement, reading)
        return ExtractionProposal(
            path=statement.path, statement=statement, rows=tuple(rows),
            skipped=tuple(skips), opening_balance=reading.opening_balance,
            closing_balance=reading.closing_balance, notes=reading.notes,
            endpoint=self.client.endpoint,
            context_lines=tuple(range(1, reading.header_line + 1)),
            problems=tuple(problems), reading=reading)


def table_reading(reply: dict[str, Any]) -> TableReading:
    """The model's column mapping, or a ValueError the caller can retry on.

    A ``date_column`` may be absent: a balances export lists accounts and figures
    and no transactions at all, and the honest answer there is to name no date
    column rather than to invent one.
    """
    if not isinstance(reply, dict):
        raise ValueError("the answer is not an object")
    date_column = _index(reply.get("date_column"))
    amount_column = _index(reply.get("amount_column"))
    if date_column is None and amount_column is None:
        raise ValueError("the answer names neither a date column nor an amount "
                         "column (%r, %r)"
                         % (reply.get("date_column"), reply.get("amount_column")))
    header_line = _index(reply.get("header_line"))
    first = _index(reply.get("first_data_line"))
    last = _index(reply.get("last_data_line"))
    described = reply.get("description_columns")
    out_values = reply.get("sign_out_values")
    skip_lines = reply.get("skip_lines")
    return TableReading(
        header_line=header_line if header_line is not None else 1,
        date_column=date_column, amount_column=amount_column,
        first_data_line=first if first is not None else (
            (header_line or 1) + 1),
        last_data_line=last if last is not None else 0,     # 0 = "to the end"
        description_columns=tuple(
            index for index in (_index(value) for value in described or ())
            if index is not None) if isinstance(described, list) else (),
        date_format=(str(reply.get("date_format")).strip()
                     if reply.get("date_format") else None),
        sign_column=_index(reply.get("sign_column")),
        sign_out_values=tuple(
            str(value).strip().casefold() for value in out_values
            if str(value).strip()) if isinstance(out_values, list) else (),
        skip_lines=tuple(
            SkippedLine(line=_index(item.get("line")),
                        reason=str(item.get("reason") or "").strip())
            for item in skip_lines if isinstance(item, dict)
            and str(item.get("reason") or "").strip())
        if isinstance(skip_lines, list) else (),
        opening_balance=parse_amount(reply.get("opening_balance")),
        closing_balance=parse_amount(reply.get("closing_balance")),
        notes=(str(reply.get("notes")).strip() if reply.get("notes") else None))


def read_table_rows(statement: StatementText, reading: TableReading,
                    ) -> tuple[list[ExtractedRow], list[SkippedLine], list[str]]:
    """Apply the mapping to every line. Deterministic; the model is not consulted.

    Returns the rows, the lines that are explicitly not rows, and the *problems* —
    a line the mapping could not read. A problem is not silently dropped: it fails
    the gate, and the model is told which line and why, so a wrong column shows up
    as a correction rather than as a missing transaction.
    """
    last = reading.last_data_line or statement.count
    explained = {skip.line: skip.reason for skip in reading.skip_lines
                 if skip.line is not None}
    skips: list[SkippedLine] = []
    for number in range(1, statement.count + 1):
        if number <= reading.header_line:
            skips.append(SkippedLine(number, "column header"))
        elif number < reading.first_data_line:
            skips.append(SkippedLine(number, "before the first transaction"))
        elif number > last:
            skips.append(SkippedLine(number, "after the last transaction"))
        elif number in explained:
            skips.append(SkippedLine(number, explained[number]))
    skip_numbers = {skip.line for skip in skips}

    if reading.date_column is None:
        # No transactions to read — a balances export. Every data line is
        # explained rather than read, and the gate leans on the stated balance.
        for number in range(reading.first_data_line, min(last, statement.count) + 1):
            if number not in skip_numbers:
                skips.append(SkippedLine(number, "not a transaction (no date "
                                                 "column named)"))
        return [], skips, []

    rows: list[ExtractedRow] = []
    problems: list[str] = []
    for number in range(reading.first_data_line, min(last, statement.count) + 1):
        if number in skip_numbers:
            continue
        values = statement.lines[number - 1].split(SEPARATOR)
        row, problem = _row_from(values, statement, number, reading)
        if problem is not None:
            problems.append(problem)
        elif row is not None:
            rows.append(row)
    return rows, skips, problems


def _row_from(values: Sequence[str], statement: StatementText, number: int,
              reading: TableReading) -> tuple[ExtractedRow | None, str | None]:
    """One line, through the mapping. Returns the row or the reason it failed."""
    needed = max(reading.date_column, reading.amount_column)
    if reading.sign_column is not None:
        needed = max(needed, reading.sign_column)
    if len(values) <= needed:
        return None, ("line %d has %d field(s) but column %d was named — the "
                      "mapping does not fit this line (%r)"
                      % (number, len(values), needed, statement.lines[number - 1]))

    try:
        day = parse_date(values[reading.date_column], fmt=reading.date_format)
    except ValueError as exc:
        return None, ("line %d: column %d is not a date (%s): %r"
                      % (number, reading.date_column, exc,
                         statement.lines[number - 1]))
    amount = parse_amount(values[reading.amount_column])
    if amount is None:
        return None, ("line %d: column %d is not an amount (%r): %r"
                      % (number, reading.amount_column,
                         values[reading.amount_column], statement.lines[number - 1]))
    if (reading.sign_column is not None
            and reading.sign_out_values
            and values[reading.sign_column].strip().casefold()
            in reading.sign_out_values):
        amount = -abs(amount)

    description = _description(values, reading)
    return ExtractedRow(line=number, date=day, description=description,
                        amount=amount,
                        raw={"line": number, "fields": list(values)}), None


def _description(values: Sequence[str], reading: TableReading) -> str:
    """The payee or memo, from the named columns — else whatever is left over."""
    if reading.description_columns:
        chosen = [values[index] for index in reading.description_columns
                  if index < len(values)]
        if chosen:
            return " ".join(part for part in chosen if part).strip()
    skip = {reading.date_column, reading.amount_column}
    if reading.sign_column is not None:
        skip.add(reading.sign_column)
    return " ".join(value for index, value in enumerate(values)
                    if index not in skip and value).strip()


def _index(value: Any) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def read_statement_with(client: ModelClient, path: str, account: Account, *,
                        attempts: int = DEFAULT_ATTEMPTS,
                        allow_remote: bool = False,
                        chunk_lines: int = DEFAULT_CHUNK_LINES,
                        on_chunk: Callable[[int, int], None] | None = None,
                        ) -> ExtractionProposal:
    """Read a statement, hold the proposal to the gate, and retry while it fails.

    Two ways in, one way out (D20):

    * a **table** (CSV, XLSX) is read by :class:`MappingExtractor` — the model
      names the columns, the engine reads every row, so it is exact and costs one
      request;
    * **prose** (a PDF's text) is read by :class:`StatementExtractor` — there is no
      table, so the model has to supply the rows, in chunks.

    Either way the gate is :func:`~.extract_check.check_extraction`; a failure is
    handed back to the model as text, and after ``attempts`` the import is refused.
    Nothing is written anywhere in the meantime.
    """
    statement = read_statement(path)
    extractor: MappingExtractor | StatementExtractor = (
        MappingExtractor(client, allow_remote=allow_remote)
        if statement.structured
        else StatementExtractor(client, chunk_lines=chunk_lines,
                                allow_remote=allow_remote, on_chunk=on_chunk))
    return read_with_retries(extractor, statement, account, attempts=attempts,
                            path=str(path))


def read_with_retries(extractor: Any, statement: StatementText, account: Account,
                      *, attempts: int = DEFAULT_ATTEMPTS,
                      path: str | None = None) -> ExtractionProposal:
    """Hold a reading to the gate, handing a failure back, ``attempts`` times.

    Shared by both readers — a wrong column mapping and a dropped row are the same
    kind of failure as far as this loop is concerned: the model is told what was
    wrong, in the engine's own words, and gets a bounded number of tries.
    """
    where = path or statement.path
    feedback: str | None = None
    proposal: ExtractionProposal | None = None
    checks: list[Check] = []
    for _ in range(max(1, attempts)):
        try:
            proposal = extractor.extract(statement, account, feedback=feedback)
        except (urllib.error.URLError, urllib.error.HTTPError, OSError,
                KeyError, ValueError) as exc:
            raise ExtractionRefused(
                where, [Check("the model could not be reached or understood",
                              False, str(exc))]) from exc
        checks = check_extraction(proposal)
        if all(check.ok for check in checks):
            return proposal
        feedback = failure_text(checks)
    raise ExtractionRefused(where, checks)


__all__ = [
    "ExtractionProposal", "ExtractionRefused", "ExtractedRow",
    "RemoteEndpointRefused", "SkippedLine", "StatementExtractor",
    "parse_amount", "parse_date", "read_statement_with",
]
