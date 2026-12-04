"""Pure-Python render backend (the default).

Writes an ``.ods`` workbook (odfpy) and a ``.docx`` document (python-docx) from
an immutable report snapshot. It deliberately does **not** emit native DataPilot
pivots — that is the one thing pure Python cannot reproduce faithfully, and the
reason the optional UNO backend exists (see ``PLAN.md``).

The readers here invert the writers, so the gate can confirm that every rendered
figure equals the snapshot. ``python-docx`` / ``odfpy`` are imported lazily, so
importing this module needs only the ``render-python`` extra to actually render.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Mapping, Sequence

from ..domain import ReportSnapshot
from .backend import (DEFAULT_DOCUMENT_NAME, DEFAULT_WORKBOOK_NAME,
                      DOCUMENT_SUFFIX, WORKBOOK_SUFFIX, OutputExistsError,
                      RenderResult)
from .figures import (CHANGE_FIGURE, SALE_PRICE_FIGURE, TOTAL_CHANGES_FIGURE,
                      Figure, format_money, parse_money, report_figures)
from .template import Template

REPORT_SHEET = "report_2026"
TITLE = "ANNUAL FIDUCIARY REPORT (FIDUCIARY'S ACCOUNT)"

# Report parts, in presentation order: (figure part, document heading).
PART_HEADINGS = (
    ("I", "Part I — Assets (Fiduciary Estate)"),
    ("II", "Part II — Liabilities"),
    ("III.A", "Part III-A — Income"),
    ("III.B", "Part III-B — Disbursements"),
    ("IV", "Part IV — Changes in Assets"),
    ("Summary", "Summary"),
)

# Part IV is the report's own table (the 2026 document's "Changes in Assets"): a
# disposal shows its net sale price and the Part I values it moved between, beside
# the increase/(decrease). Its first heading is also how the reader recognises it.
PART_II = "II"
PART_IV = "IV"
PART_IV_HEADINGS = ("DESCRIPTION OF ASSET AND TRANSACTION",
                    "SALES PRICE LESS SELLING COSTS",
                    "ENDING VALUE FROM PART I",
                    "BEGINNING VALUE FROM PART I",
                    "INCREASE / (DECREASE)")
TOTALS_ROW = "TOTALS"


class PythonRenderBackend:
    name = "python"

    def render(self, snapshot: ReportSnapshot, *, template: Template,
               out_dir: Path, identity: Mapping[str, str] | None = None,
               stem: str | None = None, overwrite: bool = False,
               ) -> RenderResult:
        out = Path(out_dir)
        workbook = out / _artifact_name(stem, WORKBOOK_SUFFIX, DEFAULT_WORKBOOK_NAME)
        document = out / _artifact_name(stem, DOCUMENT_SUFFIX, DEFAULT_DOCUMENT_NAME)
        _require_absent((workbook, document), overwrite)
        out.mkdir(parents=True, exist_ok=True)
        figures = report_figures(snapshot.payload)
        _write_workbook(figures, template, workbook)
        _write_document(snapshot.payload, figures, dict(identity or {}), document)
        return RenderResult(backend=self.name, workbook=workbook, document=document)


def _artifact_name(stem: str | None, suffix: str, default: str) -> str:
    """The file to write: a case's own name plus the backend's suffix, else default."""
    return default if stem is None else stem + suffix


def _require_absent(paths: Sequence[Path], overwrite: bool) -> None:
    """Refuse to replace a file that is already there, unless told to.

    Checked before the first write, so a refusal leaves the folder as it was rather
    than half-written.
    """
    if overwrite:
        return
    for path in paths:
        if path.exists():
            raise OutputExistsError(path)


# ---- workbook ---------------------------------------------------------------
def _string_row(values: Sequence[Any]):
    from odf.table import TableCell, TableRow
    from odf.text import P

    row = TableRow()
    for value in values:
        cell = TableCell(valuetype="string")
        cell.addElement(P(text=str(value)))
        row.addElement(cell)
    return row


def _write_workbook(figures: Sequence[Figure], template: Template,
                    path: Path) -> None:
    from odf.opendocument import OpenDocumentSpreadsheet
    from odf.table import Table

    document = OpenDocumentSpreadsheet()
    for sheet in template.sheets:
        if sheet.kind == "report":            # written below, from the figures
            continue
        table = Table(name=sheet.name)
        table.addElement(_string_row(sheet.columns))
        document.spreadsheet.addElement(table)

    report = Table(name=REPORT_SHEET)
    report.addElement(_string_row(("figure", "label", "value")))
    for figure in figures:
        report.addElement(_string_row((figure.key, figure.label,
                                       format_money(figure.value))))
    document.spreadsheet.addElement(report)
    document.save(str(path))


def read_workbook_figures(path: str | Path) -> dict[str, Decimal]:
    """Read the report sheet back into ``key -> value``."""
    from odf import teletype
    from odf.opendocument import load
    from odf.table import Table, TableCell, TableRow

    document = load(str(path))
    figures: dict[str, Decimal] = {}
    for table in document.spreadsheet.getElementsByType(Table):
        if table.getAttribute("name") != REPORT_SHEET:
            continue
        for row in table.getElementsByType(TableRow):
            cells = [teletype.extractText(cell)
                     for cell in row.getElementsByType(TableCell)]
            if len(cells) >= 3 and cells[0] and cells[0] != "figure":
                figures[cells[0]] = parse_money(cells[2])
    return figures


# ---- document ---------------------------------------------------------------
def _write_document(payload: Mapping[str, Any], figures: Sequence[Figure],
                    identity: Mapping[str, str], path: Path) -> None:
    from docx import Document

    document = Document()
    document.add_heading(TITLE, level=1)
    if identity:
        document.add_paragraph(" · ".join("%s: %s" % (key, value)
                                          for key, value in identity.items()))
    for part, heading in PART_HEADINGS:
        part_figures = [figure for figure in figures if figure.part == part]
        if not part_figures:
            continue
        document.add_heading(heading, level=2)
        if part == PART_IV:
            _add_part_iv_table(document, payload["part_iv"])
        elif part == PART_II:
            _add_part_ii(document, payload["part_ii"], part_figures)
        else:
            _add_item_amount_table(document, part_figures)
    document.save(str(path))


def _add_part_ii(document, part_ii: Mapping[str, Any],
                 figures: Sequence[Figure]) -> None:
    """Part II as the form prints it — and an answer when there is nothing to print.

    An empty Part II is not the same as an unanswered one, so the sentence says
    which it is. The table still carries every section's subtotal: "0.00 in B.
    Credit Cards" is a finding, where a missing row would only be a silence.
    """
    if not part_ii["lines"]:
        document.add_paragraph("No liabilities reported."
                               if part_ii.get("answered")
                               else "Part II has not been answered yet.")
    _add_item_amount_table(document, figures)


def _add_item_amount_table(document, figures: Sequence[Figure]) -> None:
    table = document.add_table(rows=1, cols=2)
    header = table.rows[0].cells
    header[0].text = "Item"
    header[1].text = "Amount"
    for figure in figures:
        cells = table.add_row().cells
        cells[0].text = figure.label
        cells[1].text = format_money(figure.value)


def _add_part_iv_table(document, part_iv: Mapping[str, Any]) -> None:
    """Part IV as the report's own table — one row per line, then the total.

    A disposal shows its net sale price and the Part I beginning/ending it moved
    between; the other lines leave those columns blank and carry only their
    increase/(decrease), which is the report's own layout (see
    ``guardianship2026_report.docx``).
    """
    table = document.add_table(rows=1, cols=len(PART_IV_HEADINGS))
    for cell, text in zip(table.rows[0].cells, PART_IV_HEADINGS):
        cell.text = text
    for line in part_iv["lines"]:
        cells = table.add_row().cells
        cells[0].text = line["label"]
        cells[1].text = _cell_money(line.get("sale_price"))
        cells[2].text = _cell_money(line.get("ending"))
        cells[3].text = _cell_money(line.get("beginning"))
        cells[4].text = format_money(Decimal(str(line["amount"])))
    totals = table.add_row().cells
    totals[0].text = TOTALS_ROW
    totals[-1].text = format_money(Decimal(str(part_iv["total"])))


def _cell_money(value: Any) -> str:
    """A money cell, or blank when the line has no value for that column."""
    return "" if value is None else format_money(Decimal(str(value)))


def read_document_figures(path: str | Path) -> dict[str, Decimal]:
    """Read the document's figures back out, ``label -> value``.

    The Part IV table is the report's own shape, so it is read as one: a row's
    description and increase/(decrease) are a ``Change`` figure, its sale-price cell
    (when filled) is the sale-price figure, and the total row is the changes total.
    Every other part is a plain ``Item -> Amount`` table.
    """
    from docx import Document

    document = Document(str(path))
    figures: dict[str, Decimal] = {}
    for table in document.tables:
        cells = [[cell.text.strip() for cell in row.cells] for row in table.rows]
        if cells and cells[0] and cells[0][0] == PART_IV_HEADINGS[0]:
            _read_part_iv(figures, cells[1:])
            continue
        for row in cells:
            if len(row) < 2 or not row[0] or not row[1]:
                continue
            try:
                figures[row[0]] = parse_money(row[1])
            except InvalidOperation:
                continue                         # a header such as "Amount"
    return figures


def _read_part_iv(figures: dict[str, Decimal], rows: list[list[str]]) -> None:
    for row in rows:
        if not row or not row[0]:
            continue
        if row[0] == TOTALS_ROW:
            figures[TOTAL_CHANGES_FIGURE] = parse_money(row[-1])
            continue
        figures[CHANGE_FIGURE % row[0]] = parse_money(row[-1])
        if len(row) > 1 and row[1]:
            figures[SALE_PRICE_FIGURE % row[0]] = parse_money(row[1])
