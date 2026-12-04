"""Phase 4 — the renderer must reproduce the snapshot, figure for figure.

The gate: every figure in a snapshot is written to the workbook and the document
and read back unchanged. ``python-docx`` / ``odfpy`` are the ``render-python``
extra, so these skip if it is not installed.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from guardianship_fiduciary_accounting.compute import (ChangeLine, LedgerEntry,
                                                       ReportInputs,
                                                       compute_report,
                                                       report_digest,
                                                       report_payload)
from guardianship_fiduciary_accounting.domain import (Account, AccountKind,
                                                      Categorization, IncomeClass,
                                                      Liability, LiabilityKind,
                                                      ReportSnapshot,
                                                      Transaction, TxType,
                                                      Valuation)
from guardianship_fiduciary_accounting.render import (DOCUMENT_KIND,
                                                      PythonRenderBackend,
                                                      RenderedArtifact,
                                                      RenderResult,
                                                      WORKBOOK_KIND,
                                                      load_template,
                                                      read_document_figures,
                                                      read_workbook_figures,
                                                      report_figures)

pytest.importorskip("docx")
pytest.importorskip("odf")

IDENTITY = {"NAME": "Jordan Example", "CASE": "C-00-FM-00-000000",
            "FILER": "Alex Example"}


def _entry(account: Account, amount: str, tx_type: TxType,
           income_class: IncomeClass | None = None) -> LedgerEntry:
    transaction = Transaction(id=str(uuid.uuid4()), account_id=account.id,
                              date=date(2026, 1, 6), amount=Decimal(amount),
                              description="test", source="statement")
    return LedgerEntry(account=account, transaction=transaction,
                       categorization=Categorization(tx_type=tx_type,
                                                     income_class=income_class))


def _snapshot() -> ReportSnapshot:
    checking = Account(id="acct-checking", label="Ally Checking",
                       institution="Ally Bank", number_last4="0101",
                       kind=AccountKind.CHECKING, name="Example")
    savings = Account(id="acct-savings", label="Ally Savings",
                      institution="Ally Bank", number_last4="0202",
                      kind=AccountKind.SAVINGS, 
                      name="Jordan Example")
    ledger = [
        _entry(checking, "1000", TxType.INCOME, IncomeClass.PENSION),
        _entry(checking, "-200", TxType.EXPENSE),
        _entry(savings, "-30", TxType.EXPENSE),
    ]
    inputs = ReportInputs(
        valuations=(Valuation(id=str(uuid.uuid4()), period_id="p",
                              category="Cash x0101", beginning=Decimal("1000"),
                              ending=Decimal("1770")),),
        changes=(ChangeLine("Opening balance restated", Decimal("0")),))
    payload = report_payload(compute_report(ledger, inputs))
    return ReportSnapshot(id=str(uuid.uuid4()), period_id="p",
                          created_at=datetime(2026, 10, 12, tzinfo=timezone.utc),
                          payload=payload, digest=report_digest(payload))


def test_a_disposal_figure_carries_its_sale_price() -> None:
    """The report prints the sale price less selling costs beside the change."""
    payload = {
        "part_i": {"beginning": "15000", "ending": "0", "lines": []},
        "part_ii": {"total": "0", "answered": True,
                    "reviewed_at": "2026-10-01T00:00:00+00:00", "lines": []},
        "part_iii": {"income_total": "0", "disbursement_total": "0",
                     "income": [], "disbursements": []},
        "part_iv": {"total": "-15000", "residual": "0", "lines": [
            {"label": "105 Sample St, Anytown WI", "amount": "-15000",
             "is_residual": False, "kind": "entered", "account_id": None,
             "sale_price": "15000"}]},
        "summary": {"beginning": "15000", "income": "0", "disbursements": "0",
                    "changes": "-15000", "total": "0", "ending": "0",
                    "difference": "0"},
        "residual": "0", "reconciled": True,
    }
    prices = {figure.key: figure.value for figure in report_figures(payload)
              if figure.key.endswith("sale_price")}
    assert prices == {"part_iv.l0.sale_price": Decimal("15000")}


def test_the_document_renders_part_iv_as_the_report_table(tmp_path) -> None:
    """A disposal shows its net sale price and the Part I values, beside the change."""
    inputs = ReportInputs(
        valuations=(Valuation(id="v1", period_id="p",
                              category="105 Sample St, Anytown WI",
                              beginning=Decimal("15000"), ending=Decimal("0")),),
        changes=(ChangeLine("105 Sample St, Anytown WI — sold",
                            Decimal("-15000"), sale_price=Decimal("15000")),))
    payload = report_payload(compute_report([], inputs))
    snapshot = ReportSnapshot(id=str(uuid.uuid4()), period_id="p",
                              created_at=datetime(2026, 10, 12, tzinfo=timezone.utc),
                              payload=payload, digest=report_digest(payload))

    result = PythonRenderBackend().render(
        snapshot, template=load_template(), out_dir=tmp_path)

    from docx import Document
    table = next(t for t in Document(str(result.document)).tables
                 if t.rows[0].cells[0].text.strip()
                 == "DESCRIPTION OF ASSET AND TRANSACTION")
    assert [cell.text.strip() for cell in table.rows[0].cells] == [
        "DESCRIPTION OF ASSET AND TRANSACTION", "SALES PRICE LESS SELLING COSTS",
        "ENDING VALUE FROM PART I", "BEGINNING VALUE FROM PART I",
        "INCREASE / (DECREASE)"]
    assert [cell.text.strip() for cell in table.rows[1].cells] == [
        "105 Sample St, Anytown WI — sold", "15,000.00", "0.00", "15,000.00",
        "(15,000.00)"]

    # and the reader inverts it, so the gate still sees every figure
    figures = read_document_figures(result.document)
    assert figures["Change — 105 Sample St, Anytown WI — sold"] == Decimal("-15000")
    assert figures["Change — 105 Sample St, Anytown WI — sold: sale price "
                   "less selling costs"] == Decimal("15000")
    assert figures["Total changes"] == Decimal("-15000")


def test_the_document_prints_part_ii_by_section(tmp_path) -> None:
    """Part II is the form's table: each debt under its section, then the total."""
    inputs = ReportInputs(
        valuations=(Valuation(id="v1", period_id="p", category="Cash x0101",
                              beginning=Decimal("100"), ending=Decimal("100")),),
        liabilities=(
            Liability(id="l1", period_id="p", kind=LiabilityKind.LOANS,
                      description="Wells Fargo auto 1234",
                      balance=Decimal("4500.00")),
            Liability(id="l2", period_id="p", kind=LiabilityKind.CREDIT_CARDS,
                      description="Chase Sapphire 4321",
                      balance=Decimal("1200.10"))))
    payload = report_payload(compute_report([], inputs))
    snapshot = ReportSnapshot(id=str(uuid.uuid4()), period_id="p",
                              created_at=datetime(2026, 10, 12, tzinfo=timezone.utc),
                              payload=payload, digest=report_digest(payload))

    result = PythonRenderBackend().render(
        snapshot, template=load_template(), out_dir=tmp_path)

    from docx import Document
    table = next(t for t in Document(str(result.document)).tables
                 if t.rows[1].cells[0].text.strip().startswith("A. Loans"))
    rows = [[cell.text.strip() for cell in row.cells] for row in table.rows[1:]]
    assert [row[0] for row in rows] == [
        "A. Loans — Wells Fargo auto 1234", "A. Loans — total",
        "B. Credit Cards — Chase Sapphire 4321", "B. Credit Cards — total",
        "C. Judgments/Liens — total", "D. Other — total",
        "Part II — total liabilities"]
    assert [row[1] for row in rows] == [
        "4,500.00", "4,500.00", "1,200.10", "1,200.10", "0.00", "0.00", "5,700.10"]

    # and the reader inverts it, so the render gate sees Part II too
    figures = read_document_figures(result.document)
    assert figures["Part II — total liabilities"] == Decimal("5700.10")
    assert figures["A. Loans — total"] == Decimal("4500.00")


def test_an_empty_part_ii_says_whether_it_was_answered(tmp_path) -> None:
    """The section's sentence: "none" is an answer; an unanswered one says so."""
    for name, reviewed_at, expected in (
            ("answered", datetime(2026, 10, 20, tzinfo=timezone.utc),
             "No liabilities reported."),
            ("unanswered", None, "Part II has not been answered yet.")):
        inputs = ReportInputs(liabilities_reviewed_at=reviewed_at)
        payload = report_payload(compute_report([], inputs))
        snapshot = ReportSnapshot(
            id=str(uuid.uuid4()), period_id="p",
            created_at=datetime(2026, 10, 12, tzinfo=timezone.utc),
            payload=payload, digest=report_digest(payload))
        result = PythonRenderBackend().render(
            snapshot, template=load_template(), out_dir=tmp_path / name)

        from docx import Document
        text = "\n".join(p.text for p in Document(str(result.document)).paragraphs)
        assert expected in text
        assert read_document_figures(result.document)["Part II — total liabilities"] \
            == Decimal("0")


def test_python_backend_round_trips_every_figure(tmp_path) -> None:
    snapshot = _snapshot()
    template = load_template()

    result = PythonRenderBackend().render(
        snapshot, template=template, out_dir=tmp_path, identity=IDENTITY)

    assert result.backend == "python"
    assert result.workbook.exists() and result.document.exists()

    figures = report_figures(snapshot.payload)
    assert read_workbook_figures(result.workbook) == {f.key: f.value for f in figures}
    assert read_document_figures(result.document) == {f.label: f.value for f in figures}


def test_a_result_names_the_artifacts_it_wrote(tmp_path) -> None:
    """A caller reads kinds and paths off ``artifacts``, not two nullable fields."""
    workbook, document = tmp_path / "case.ods", tmp_path / "case.docx"
    result = RenderResult(backend="python", workbook=workbook, document=document)
    assert result.artifacts == (
        RenderedArtifact(WORKBOOK_KIND, workbook),
        RenderedArtifact(DOCUMENT_KIND, document))
    assert [artifact.name for artifact in result.artifacts] == ["case.ods", "case.docx"]


def test_a_result_drops_the_side_a_backend_did_not_write(tmp_path) -> None:
    document = tmp_path / "case.docx"
    result = RenderResult(backend="python", workbook=None, document=document)
    assert result.artifacts == (RenderedArtifact(DOCUMENT_KIND, document),)


def test_workbook_carries_the_template_sheets(tmp_path) -> None:
    from odf.opendocument import load
    from odf.table import Table

    template = load_template()
    result = PythonRenderBackend().render(_snapshot(), template=template,
                                          out_dir=tmp_path)
    document = load(str(result.workbook))
    names = [table.getAttribute("name")
             for table in document.spreadsheet.getElementsByType(Table)]
    for sheet in template.sheets:
        assert sheet.name in names


def test_template_spec_loads(tmp_path) -> None:
    template = load_template()
    assert template.form == "md-guardianship-annual"
    assert template.residual_tolerance == Decimal("100.0")
    assert {sheet.name for sheet in template.sheets} >= {"ally_checking", "report_2026"}
    assert len(template.figures) == 44
    assert len(template.pivots) == 4


def test_render_is_deterministic(tmp_path) -> None:
    snapshot = _snapshot()
    template = load_template()
    a = PythonRenderBackend().render(snapshot, template=template, out_dir=tmp_path / "a")
    b = PythonRenderBackend().render(snapshot, template=template, out_dir=tmp_path / "b")
    assert read_workbook_figures(a.workbook) == read_workbook_figures(b.workbook)
    assert read_document_figures(a.document) == read_document_figures(b.document)
