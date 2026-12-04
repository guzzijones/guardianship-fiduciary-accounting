"""Tests for turning a statement file into text (D20).

The property that matters most: **a physical line of the emitted text is one entry
of ``lines``.** The model cites line numbers, and the gate checks those citations
against ``lines``, so if the two could drift the gate would be checking the wrong
thing.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

from guardianship_fiduciary_accounting.ingest.text import (ReaderUnavailable,
                                                           read_statement)


def write(tmp_path: Path, name: str, content: str) -> Path:
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    return path


def test_a_csv_becomes_one_line_per_record(tmp_path: Path) -> None:
    statement = read_statement(write(
        tmp_path, "s.csv",
        "Date,Amount,Description\n"
        "2026-01-01,-5.00,COFFEE\n"
        "2026-01-02,10.00,Interest\n"))
    assert statement.structured is True
    assert statement.count == 3
    assert statement.lines[0] == "Date\tAmount\tDescription"
    assert statement.lines[2] == "2026-01-02\t10.00\tInterest"


def test_an_embedded_newline_does_not_add_a_line(tmp_path: Path) -> None:
    # A memo spanning two lines is still one record. If the newline survived into
    # the text, the model would read more lines than the gate knows about.
    statement = read_statement(write(
        tmp_path, "s.csv",
        'Date,Amount,Description\n'
        '2026-01-02,-6.00,"line one\nline two"\n'))
    assert statement.count == 2
    assert "line one line two" in statement.lines[1]
    assert len(statement.text.splitlines()) == statement.count


def test_an_embedded_tab_does_not_add_a_column(tmp_path: Path) -> None:
    statement = read_statement(write(
        tmp_path, "s.csv", 'Date,Amount\n2026-01-01,-5.00\n"a\tb",2\n'))
    assert statement.lines[1].count("\t") == 1


def test_blank_lines_are_dropped(tmp_path: Path) -> None:
    statement = read_statement(write(tmp_path, "s.csv",
                                     "Date,Amount\n\n2026-01-01,-5.00\n\n"))
    assert statement.count == 2


def test_a_tab_separated_file_is_detected(tmp_path: Path) -> None:
    statement = read_statement(write(tmp_path, "s.tsv",
                                     "Date\tAmount\n2026-01-01\t-5.00\n"))
    assert statement.count == 2


def test_numbered_text_prefixes_every_line(tmp_path: Path) -> None:
    statement = read_statement(write(tmp_path, "s.csv",
                                     "Date,Amount\n2026-01-01,-5\n"))
    assert statement.numbered_text.splitlines()[0] == "1\tDate\tAmount"


@pytest.mark.parametrize("content", [
    'A,B\n"x\ny",2\n"z",3\n',
    'A,B\n"x\ty",2\n',
    'A,B\n"a\nb\nc",1\n"d",2\n',
])
def test_lines_and_text_cannot_drift(tmp_path: Path, content: str) -> None:
    statement = read_statement(write(tmp_path, "s.csv", content))
    assert len(statement.text.splitlines()) == statement.count


def test_an_unsupported_type_is_refused_and_names_what_is_supported(
        tmp_path: Path) -> None:
    path = write(tmp_path, "s.docx", "nope")
    with pytest.raises(ValueError) as exc:
        read_statement(path)
    assert "s.docx" in str(exc.value)
    assert ".csv" in str(exc.value) and ".pdf" in str(exc.value)


def test_a_missing_file_is_refused(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        read_statement(tmp_path / "nope.csv")


# --------------------------------------------------------------------------- #
# the readers that are optional
# --------------------------------------------------------------------------- #
def test_a_spreadsheet_becomes_text(tmp_path: Path) -> None:
    openpyxl = pytest.importorskip("openpyxl")
    from datetime import datetime

    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "Activity"
    sheet.append(["Date", "Amount", "Memo"])
    sheet.append([datetime(2026, 1, 2), -6.5, "A, B"])
    sheet.append([None, None, None])                 # a blank row
    sheet.append([datetime(2026, 1, 3), 10, "Deposit"])
    path = tmp_path / "s.xlsx"
    book.save(path)

    statement = read_statement(path)
    assert statement.structured is True
    assert statement.origin == "sheet(s) Activity"
    assert statement.count == 3                      # header + two rows
    assert statement.lines[1] == "2026-01-02T00:00:00\t-6.5\tA, B"
    assert statement.lines[2].endswith("\t10\tDeposit")


def test_a_pdf_with_no_text_says_it_is_a_scan(tmp_path: Path) -> None:
    pypdf = pytest.importorskip("pypdf")

    path = tmp_path / "s.pdf"
    writer = pypdf.PdfWriter()
    writer.add_blank_page(width=200, height=200)
    with open(path, "wb") as handle:
        writer.write(handle)

    with pytest.raises(ValueError) as exc:
        read_statement(path)
    assert "scan" in str(exc.value)


def test_a_spreadsheet_without_its_reader_names_the_extra(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "s.xlsx"
    path.write_bytes(b"PK\x03\x04")                  # enough to pick the reader
    monkeypatch.setitem(sys.modules, "openpyxl", None)
    with pytest.raises(ReaderUnavailable) as exc:
        read_statement(path)
    assert exc.value.extra == "xlsx"
    assert "openpyxl" in str(exc.value)


def test_a_pdf_without_its_reader_names_the_extra(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "s.pdf"
    path.write_bytes(b"%PDF-1.4\n")
    monkeypatch.setitem(sys.modules, "pypdf", None)
    with pytest.raises(ReaderUnavailable) as exc:
        read_statement(path)
    assert exc.value.extra == "pdf"
    assert "pypdf" in str(exc.value)
