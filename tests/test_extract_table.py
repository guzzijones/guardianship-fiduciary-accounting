"""Tests for the model naming the columns and the engine reading the rows (D20).

This is the cheap half of D20, and the properties that matter are:

* the model is asked **once**, however many rows there are — a mapping is a
  question about columns, not about transactions;
* the amount in the ledger is the engine's own parse of the file's own text;
* a column named wrongly does not slip through — it shows up as lines that will
  not parse, which the gate turns into a correction for the model.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from guardianship_fiduciary_accounting.domain import Account, AccountKind
from guardianship_fiduciary_accounting.ingest.extract import (ExtractedRow,
                                                             ExtractionProposal,
                                                             ExtractionRefused,
                                                             MappingExtractor,
                                                             normalise_date_format,
                                                             parse_date,
                                                             read_statement_with,
                                                             read_table_rows,
                                                             read_with_retries,
                                                             table_reading)
from guardianship_fiduciary_accounting.ingest.extract_check import (check_extraction,
                                                                   failure_text)
from guardianship_fiduciary_accounting.ingest.text import StatementText, read_statement
from model_stub import StubModel

ACCOUNT = Account(id="a", label="Ally Checking", 
                  kind=AccountKind.CHECKING, institution="Ally Bank")

# What an Ally checking export looks like.
ALLY = ("Date,Time,Amount,Type,Description\n"
        "2026-09-10,23:33:17,0.29,Deposit,Interest Paid\n"
        "2026-09-06,15:22:23,-26.99,Withdrawal,BLACKBEAR SPORTS TV\n"
        "2026-09-04,17:53:02,3000.00,Deposit,Internet transfer from Savings\n")
ALLY_MAPPING = {"header_line": 1, "date_column": 0, "amount_column": 2,
                "description_columns": [4], "first_data_line": 2,
                "date_format": "YYYY-MM-DD"}


@pytest.fixture
def ally(tmp_path):
    path = tmp_path / "ally.csv"
    path.write_text(ALLY, encoding="utf-8")
    return str(path)


def mapping(**overrides) -> dict:
    return dict(ALLY_MAPPING, **overrides)


# --------------------------------------------------------------------------- #
# the date format a model writes
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("written,expected", [
    ("%m/%d/%Y", "%m/%d/%Y"),
    ("MM/DD/YYYY", "%m/%d/%Y"),
    ("YYYY-MM-DD", "%Y-%m-%d"),
    ("MM/DD/YY", "%m/%d/%y"),
    ("DD-MMM-YYYY", "%d-%b-%Y"),
    ("", None),
    ("the date column", None),
])
def test_a_spelled_out_date_format_becomes_a_pattern(written, expected) -> None:
    assert normalise_date_format(written) == expected


def test_a_wrong_date_format_hint_still_reads_the_date() -> None:
    # A hint is a hint: the general spellings are tried after it.
    assert parse_date("2026-01-02", fmt="MM/DD/YYYY") == date(2026, 1, 2)


# --------------------------------------------------------------------------- #
# the mapping
# --------------------------------------------------------------------------- #
def test_a_mapping_is_read_from_a_reply() -> None:
    reading = table_reading(mapping(sign_column=3, sign_out_values=["Withdrawal"]))
    assert reading.date_column == 0 and reading.amount_column == 2
    assert reading.description_columns == (4,)
    assert reading.first_data_line == 2
    assert reading.sign_column == 3
    assert reading.sign_out_values == ("withdrawal",)
    assert reading.last_data_line == 0                 # "to the end"


def test_a_reply_that_names_no_columns_is_refused() -> None:
    with pytest.raises(ValueError) as exc:
        table_reading({"header_line": 1})
    assert "date column" in str(exc.value)


def test_a_balances_only_file_may_name_no_date_column() -> None:
    # A balances export lists accounts and figures, and no transactions at all.
    # The honest answer is to name no date column rather than invent one.
    statement = StatementText(
        path="balances.csv",
        lines=("Account\tType\tEnding Balance",
               "Retirement (IRA + ESOP)\tretirement\t101690.65"),
        structured=True)
    reading = table_reading({"header_line": 1, "date_column": None,
                             "amount_column": 2, "first_data_line": 2,
                             "last_data_line": 2,
                             "closing_balance": "101690.65"})
    rows, skips, problems = read_table_rows(statement, reading)

    assert rows == [] and problems == []
    assert {skip.line: skip.reason for skip in skips}[2].startswith("not a transaction")
    proposal = ExtractionProposal(path="balances.csv", statement=statement,
                                  rows=(), skipped=tuple(skips),
                                  closing_balance=Decimal("101690.65"))
    assert all(check.ok for check in check_extraction(proposal))


# --------------------------------------------------------------------------- #
# reading the rows
# --------------------------------------------------------------------------- #
def test_every_row_is_read_exactly(ally) -> None:
    statement = read_statement(ally)
    rows, skips, problems = read_table_rows(
        statement, table_reading(mapping(last_data_line=statement.count)))

    assert problems == []
    assert len(rows) == 3
    assert [row.amount for row in rows] == [Decimal("0.29"), Decimal("-26.99"),
                                            Decimal("3000.00")]
    assert rows[1].date == date(2026, 9, 6)
    assert rows[1].description == "BLACKBEAR SPORTS TV"
    # the header is accounted for, so the gate's coverage check is satisfied
    assert [skip.line for skip in skips] == [1]


def test_the_description_falls_back_to_the_leftovers(ally) -> None:
    statement = read_statement(ally)
    rows, _skips, _problems = read_table_rows(
        statement, table_reading(mapping(last_data_line=statement.count,
                                         description_columns=[])))
    # the date, time and type columns are left out; the rest is the memo
    assert "Interest Paid" in rows[0].description
    assert "2026-09-10" not in rows[0].description


def test_a_footer_after_the_last_transaction_is_explained(ally) -> None:
    statement = read_statement(ally)
    rows, skips, _problems = read_table_rows(
        statement, table_reading(mapping(last_data_line=2)))
    assert [row.line for row in rows] == [2]
    assert {skip.line: skip.reason for skip in skips}[3] == \
        "after the last transaction"


def test_a_separate_sign_column_flips_the_outs(ally) -> None:
    # Ally prints the sign itself, but a statement that prints debits as positive
    # beside a "Withdrawal" column needs the column read.
    statement = StatementText(
        path="x.csv",
        lines=("Date\tAmount\tType", "2026-09-10\t0.29\tDeposit",
               "2026-09-06\t26.99\tWithdrawal"),
        structured=True)
    rows, _skips, problems = read_table_rows(statement, table_reading(
        {"header_line": 1, "date_column": 0, "amount_column": 1,
         "first_data_line": 2, "last_data_line": 3,
         "sign_column": 2, "sign_out_values": ["Withdrawal"]}))
    assert problems == []
    assert [row.amount for row in rows] == [Decimal("0.29"), Decimal("-26.99")]


# --------------------------------------------------------------------------- #
# a wrong column cannot slip through
# --------------------------------------------------------------------------- #
def test_a_wrong_amount_column_shows_up_as_lines_that_will_not_parse(ally) -> None:
    statement = read_statement(ally)
    # column 1 is the time, not the amount
    rows, _skips, problems = read_table_rows(
        statement, table_reading(mapping(last_data_line=statement.count,
                                         amount_column=1)))
    assert rows == []
    assert len(problems) == 3
    assert "line 2" in problems[0] and "column 1" in problems[0]


def test_a_wrong_date_column_shows_up_too(ally) -> None:
    statement = read_statement(ally)
    _rows, _skips, problems = read_table_rows(
        statement, table_reading(mapping(last_data_line=statement.count,
                                         date_column=4)))
    assert problems and "not a date" in problems[0]


def test_the_gate_fails_on_a_line_that_would_not_parse(ally) -> None:
    statement = read_statement(ally)
    proposal = MappingExtractor(StubModel(mapping(last_data_line=4,
                                                  amount_column=1))).extract(
        statement, ACCOUNT)
    checks = check_extraction(proposal)
    assert not all(check.ok for check in checks)
    assert "column mapping" in failure_text(checks)
    assert "line 2" in failure_text(checks)


def test_a_column_outside_the_table_is_reported_not_raised(ally) -> None:
    statement = read_statement(ally)
    rows, _skips, problems = read_table_rows(
        statement, table_reading(mapping(last_data_line=statement.count,
                                         amount_column=99)))
    assert rows == []
    assert "does not fit this line" in problems[0]


# --------------------------------------------------------------------------- #
# one request, however many rows
# --------------------------------------------------------------------------- #
def test_a_large_table_costs_exactly_one_request(ally) -> None:
    statement = read_statement(ally)
    model = StubModel(mapping(last_data_line=statement.count))
    proposal = MappingExtractor(model).extract(statement, ACCOUNT)
    assert len(model.calls) == 1
    assert len(proposal.rows) == 3


def test_many_rows_still_cost_one_request(tmp_path) -> None:
    lines = ["Date,Amount,Description"] + [
        "2026-01-%02d,%d.00,Row %d" % (day, day, day) for day in range(1, 29)]
    path = tmp_path / "long.csv"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    statement = read_statement(path)

    model = StubModel(mapping(first_data_line=2, last_data_line=statement.count,
                              amount_column=1, description_columns=[2]))
    proposal = MappingExtractor(model).extract(statement, ACCOUNT)
    assert len(model.calls) == 1
    assert len(proposal.rows) == 28


def test_a_wrong_mapping_is_handed_back_and_corrected(ally) -> None:
    # The model names the wrong column; the engine says which line would not
    # parse; the model fixes it. One row per retry, not one per row.
    model = StubModel(mapping(amount_column=1, last_data_line=4),
                      mapping(last_data_line=4))
    proposal = read_with_retries(MappingExtractor(model), read_statement(ally),
                                 ACCOUNT, attempts=3)

    assert len(model.calls) == 2
    assert "column 1" in model.calls[1][-1]["content"]
    assert [row.amount for row in proposal.rows] == [Decimal("0.29"),
                                                     Decimal("-26.99"),
                                                     Decimal("3000.00")]


def test_a_mapping_that_never_works_is_refused(ally) -> None:
    model = StubModel(*[mapping(amount_column=1, last_data_line=4)] * 3)
    with pytest.raises(ExtractionRefused) as exc:
        read_with_retries(MappingExtractor(model), read_statement(ally), ACCOUNT,
                          attempts=3)
    assert "column mapping" in str(exc.value)


def test_read_statement_with_picks_the_engine_for_a_table(ally) -> None:
    model = StubModel(mapping(last_data_line=4))
    proposal = read_statement_with(model, ally, ACCOUNT, allow_remote=True)
    assert len(model.calls) == 1                     # the table path, not chunks
    assert len(proposal.rows) == 3
    assert proposal.reading is not None


def test_the_balance_a_table_states_is_carried(ally) -> None:
    # 0.29 - 26.99 + 3000.00 = 2973.30, so those rows must come to that.
    model = StubModel(mapping(last_data_line=4, opening_balance="100.00",
                              closing_balance="3073.30"))
    proposal = read_statement_with(model, ally, ACCOUNT, allow_remote=True)
    assert proposal.opening_balance == Decimal("100.00")
    assert proposal.closing_balance == Decimal("3073.30")
    assert all(check.ok for check in check_extraction(proposal))


def test_a_table_whose_balance_does_not_add_up_is_refused(ally) -> None:
    model = StubModel(*[mapping(last_data_line=4, opening_balance="100.00",
                                closing_balance="9999.00")] * 2)
    with pytest.raises(ExtractionRefused) as exc:
        read_with_retries(MappingExtractor(model), read_statement(ally), ACCOUNT,
                          attempts=2)
    assert "reconcile" in str(exc.value)
