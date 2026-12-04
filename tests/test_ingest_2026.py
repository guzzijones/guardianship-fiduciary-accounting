"""Gate: the reader must reproduce the real 2026 statements value for value.

Reads ``../guardianship2026/*.csv`` (read-only) when present, and is skipped
otherwise. This is the acceptance test for the reading path (D20): every row, and
the net total, must match the CSV the bank produced.

The column mappings are **the ones a live model actually gave** for these files,
kept in ``tests/fixtures/readings/`` and replayed through ``RecordedModel``, so the
suite exercises the whole path — file in, gate, rows out — without a network.
"""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from guardianship_fiduciary_accounting.domain import Account, AccountKind
from guardianship_fiduciary_accounting.ingest import (check_extraction,
                                                      read_statement_with)
from model_stub import RecordedModel, readings_for

SOURCE_DIR = Path(__file__).resolve().parents[2] / "guardianship2026"

# file, label, kind, the rows the bank's own file has, and their net.
STATEMENTS = (
    ("allychecking2026.csv", "Ally Checking", AccountKind.CHECKING, 572,
     Decimal("-11715.02")),
    ("allysavings2026.csv", "Ally Savings", AccountKind.SAVINGS, 30,
     Decimal("-4835.74")),
    ("vanguard2026.csv", "Vanguard Brokerage", AccountKind.BROKERAGE, 28,
     Decimal("0.00")),
    ("Fidelitytx2026.csv", "Fidelity Retirement", AccountKind.RETIREMENT, 9,
     Decimal("0.37")))

pytestmark = pytest.mark.skipif(
    not (SOURCE_DIR / "allychecking2026.csv").exists(),
    reason="2026 statements not present")


def read(name: str, label: str, kind: AccountKind):
    """Read one real statement with the mapping a real model gave for it."""
    path = str(SOURCE_DIR / name)
    account = Account(id="acceptance", label=label, kind=kind)
    model = RecordedModel(readings_for(path))
    return read_statement_with(model, path, account, allow_remote=True)


@pytest.mark.parametrize("name,label,kind,rows,total", STATEMENTS)
def test_a_statement_reads_exactly(name, label, kind, rows, total) -> None:
    proposal = read(name, label, kind)
    assert len(proposal.rows) == rows
    assert sum((row.amount for row in proposal.rows), Decimal("0")) == total
    assert all(check.ok for check in check_extraction(proposal)), [
        (check.name, check.detail) for check in check_extraction(proposal)
        if not check.ok]


def test_a_balances_statement_yields_its_figure_and_no_rows() -> None:
    # The Fidelity export is a balance, not activity: no date column, one figure.
    proposal = read("fidelity2026.csv", "Fidelity Retirement",
                    AccountKind.RETIREMENT)
    assert proposal.rows == ()
    assert proposal.closing_balance == Decimal("101690.65")
    assert all(check.ok for check in check_extraction(proposal))


def test_every_row_of_the_checking_statement_carries_its_line() -> None:
    # The line a row came from is kept, so a reviewer can go and look at the file.
    proposal = read("allychecking2026.csv", "Ally Checking", AccountKind.CHECKING)
    assert [row.line for row in proposal.rows] == list(range(2, 574))
    assert all(row.description for row in proposal.rows)
