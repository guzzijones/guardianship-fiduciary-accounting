"""A statement as text — whatever the file happens to be.

There is no statement format any more (D20): the file itself is read, and the
model is asked to pull the transactions out. This module does the part that must
stay deterministic — turning the file into text — and reports what the engine
**independently** knows about it.

That second job is the important one. The gate in :mod:`.extract_check` has to
check the model accounted for every row, and it can only do that against a row
count the model did not supply. So the text emitted here is *normalised*: one
record per line, numbered, blank lines dropped. The engine therefore knows
exactly which lines exist, and a claim about line 41 can be checked.

Two kinds of statement, and the distinction matters downstream:

* **structured** — CSV, TSV, XLSX. One line is one record, so line accounting is
  enforceable.
* **prose** — a PDF's text, where a "line" is a wrapped fragment and not a record.
  There is nothing to count against, so the balance reconcile carries the weight
  instead.

A format we cannot read is a clear error naming the extra to install — never a
silent, empty statement.
"""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from pathlib import Path

# The cell separator of the emitted text. A tab, because a bank description is
# full of commas and almost never contains a tab.
SEPARATOR = "\t"

# Extensions we treat as text tables rather than spreadsheets or documents.
TEXT_SUFFIXES = frozenset({".csv", ".tsv", ".txt"})
SHEET_SUFFIXES = frozenset({".xlsx", ".xlsm"})
PDF_SUFFIXES = frozenset({".pdf"})

# The extra that provides each optional reader, so the error can name it.
SHEET_EXTRA = "xlsx"
PDF_EXTRA = "pdf"

# How many lines a sheet may contribute before we stop; a runaway sheet is a bug
# in the export, not something to hand to a model.
MAX_SHEET_ROWS = 100_000


class ReaderUnavailable(Exception):
    """A reader this project needs is not installed.

    Carries the ``extra`` to install, so the caller can say so plainly instead of
    failing with an ImportError three frames down.
    """

    def __init__(self, suffix: str, extra: str, package: str) -> None:
        super().__init__(
            "reading %s files needs the %r extra: "
            "pip install 'guardianship-fiduciary-accounting[%s]' (%s)"
            % (suffix, extra, extra, package))
        self.suffix = suffix
        self.extra = extra
        self.package = package


@dataclass(frozen=True)
class StatementText:
    """One statement, as text, plus what the engine knows about the file.

    ``lines`` is the emitted text's lines, numbered from 1 — the numbering the
    model is told to cite and the gate checks against. ``structured`` says whether
    a line is a record (so line accounting is meaningful).
    """

    path: str
    lines: tuple[str, ...]
    structured: bool
    # A hint for the model and the reader, e.g. "sheet 'Activity'" or "12 pages".
    origin: str | None = None

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    @property
    def numbered_text(self) -> str:
        """The text with 1-based line numbers, for the model to cite."""
        return "\n".join("%d\t%s" % (number, line)
                         for number, line in enumerate(self.lines, start=1))

    @property
    def count(self) -> int:
        return len(self.lines)


def read_statement(path: str | Path) -> StatementText:
    """Read any supported statement into text. Raises on an unsupported type."""
    location = Path(path)
    if not location.is_file():
        raise FileNotFoundError("no such statement: %s" % location)
    suffix = location.suffix.casefold()
    if suffix in TEXT_SUFFIXES:
        return _read_table(location)
    if suffix in SHEET_SUFFIXES:
        return _read_sheet(location)
    if suffix in PDF_SUFFIXES:
        return _read_pdf(location)
    raise ValueError(
        "cannot read %s: supported are %s"
        % (location.name,
           ", ".join(sorted(TEXT_SUFFIXES | SHEET_SUFFIXES | PDF_SUFFIXES))))


# --------------------------------------------------------------------------- #
# text tables
# --------------------------------------------------------------------------- #
def _read_table(location: Path) -> StatementText:
    """A CSV/TSV: one record per line, re-emitted so line numbers are exact.

    Re-emitting rather than passing the bytes through is deliberate. A quoted
    field may itself contain a newline, which would make "the file's line 41" a
    different thing from "record 41" — and the gate compares line numbers.
    """
    raw = location.read_text(encoding="utf-8-sig", errors="replace")
    delimiter = _delimiter(raw)
    records = [row for row in csv.reader(io.StringIO(raw), delimiter=delimiter)
               if any(cell.strip() for cell in row)]
    return StatementText(
        path=str(location),
        lines=tuple(SEPARATOR.join(_flat(cell) for cell in row)
                    for row in records),
        structured=True)


def _flat(text: str) -> str:
    """One cell as a single line.

    A field may itself contain a newline or a tab — an address in a memo, say. If
    that survived into the emitted text, a physical line of the text would not be
    an entry of ``lines``, and the line numbers the model cites would mean
    something different from the line numbers the gate checks. So every cell is
    flattened to one line before it is sent.
    """
    collapsed = " ".join(text.split())
    return collapsed.replace(SEPARATOR, " ")


def _delimiter(sample: str) -> str:
    """Comma unless the first line is clearly tab-separated."""
    first = sample.splitlines()[0] if sample.splitlines() else ""
    if first.count(SEPARATOR) and not first.count(","):
        return SEPARATOR
    return ","


# --------------------------------------------------------------------------- #
# spreadsheets
# --------------------------------------------------------------------------- #
def _read_sheet(location: Path) -> StatementText:
    """An XLSX: every non-empty row of every sheet, one emitted line each."""
    try:
        import openpyxl
    except ImportError as exc:                       # pragma: no cover - install
        raise ReaderUnavailable(location.suffix, SHEET_EXTRA, "openpyxl") from exc

    lines: list[str] = []
    names: list[str] = []
    book = openpyxl.load_workbook(location, data_only=True, read_only=True)
    try:
        for sheet in book.worksheets:
            cell_rows = []
            for row in sheet.iter_rows(values_only=True):
                if row is None or all(value is None or str(value).strip() == ""
                                      for value in row):
                    continue
                cell_rows.append(SEPARATOR.join(_cell(value) for value in row))
                if len(cell_rows) >= MAX_SHEET_ROWS:
                    break
            if not cell_rows:
                continue
            names.append(sheet.title)
            lines.extend(cell_rows)
    finally:
        book.close()
    origin = "sheet(s) %s" % ", ".join(names) if names else "no data"
    return StatementText(path=str(location), lines=tuple(lines), structured=True,
                         origin=origin)


def _cell(value: object) -> str:
    """One spreadsheet cell as text: dates as ISO, floats without a tail."""
    if value is None:
        return ""
    if hasattr(value, "isoformat"):                  # datetime/date/time
        return str(value.isoformat())
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return _flat(str(value))


# --------------------------------------------------------------------------- #
# PDFs
# --------------------------------------------------------------------------- #
def _read_pdf(location: Path) -> StatementText:
    """A PDF's text, page by page. Prose, so line accounting is off."""
    try:
        from pypdf import PdfReader
    except ImportError as exc:                       # pragma: no cover - install
        raise ReaderUnavailable(location.suffix, PDF_EXTRA, "pypdf") from exc

    reader = PdfReader(location)
    lines: list[str] = []
    for number, page in enumerate(reader.pages, start=1):
        lines.append("# page %d" % number)
        for line in (page.extract_text() or "").splitlines():
            stripped = line.strip()
            if stripped:
                lines.append(stripped)
    if len(reader.pages) and all(line.startswith("# page") for line in lines):
        raise ValueError(
            "%s has no extractable text — it is a scan, so a model cannot read it "
            "either; supply a text or spreadsheet export instead" % location.name)
    return StatementText(path=str(location), lines=tuple(lines), structured=False,
                         origin="%d page(s)" % len(reader.pages))


__all__ = ["ReaderUnavailable", "StatementText", "read_statement"]
