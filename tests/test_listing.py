"""How a label is shown — one definition, shared by the CLI listing and the TUI."""
from __future__ import annotations

from decimal import Decimal

from guardianship_fiduciary_accounting.categorize import LabelItem
from guardianship_fiduciary_accounting.domain import (Categorization, IncomeClass,
                                                      Provenance, TxType)
from guardianship_fiduciary_accounting.listing import (LABEL_COLUMNS,
                                                       FINGERPRINT_WIDTH,
                                                       SAMPLE_WIDTH, label_row)


def _item(**overrides) -> LabelItem:
    fields = dict(
        fingerprint="a" * 40,
        categorization=Categorization(tx_type=TxType.EXPENSE,
                                      provenance=Provenance.RULE, confidence=0.5),
        occurrences=3, total_amount=Decimal("-1234.5"),
        sample_description="BLACKBEAR SPORTS TV, SAN DIEGO CA")
    fields.update(overrides)
    return LabelItem(**fields)


def test_a_row_has_one_value_per_column() -> None:
    assert len(label_row(_item())) == len(LABEL_COLUMNS)


def test_the_row_carries_the_facts_the_listing_shows() -> None:
    row = label_row(_item())
    assert row[0] == "a" * FINGERPRINT_WIDTH        # the fingerprint, truncated
    assert row[1] == "expense"
    assert row[3] == "0.50"
    assert row[4] == "3"
    assert row[5] == "-1,234.50"
    assert row[6] == "rule"
    assert row[7] == "BLACKBEAR SPORTS TV, SAN DIEGO CA"


def test_a_human_touch_makes_the_source_column_read_edited() -> None:
    assert label_row(_item(edited_by="tester"))[6] == "edited"


def test_an_income_label_shows_its_class_and_a_missing_confidence() -> None:
    row = label_row(_item(categorization=Categorization(
        tx_type=TxType.INCOME, income_class=IncomeClass.PENSION,
        provenance=Provenance.RULE)))
    assert row[2] == "pension"
    assert row[3] == ""


def test_a_long_sample_is_truncated() -> None:
    assert label_row(_item(sample_description="x" * 200))[7] == "x" * SAMPLE_WIDTH
