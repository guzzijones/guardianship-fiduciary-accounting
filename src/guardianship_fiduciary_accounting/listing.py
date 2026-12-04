"""How things are shown — the columns, their widths, and the values.

A label and a ledger row are each presented the same way wherever they appear, so
they are defined here once: two surfaces cannot disagree about them. Presentation
only — every value is derived from the item, and no behaviour lives here.
"""
from __future__ import annotations

from .app import RecordItem
from .categorize import LabelItem

# The label list's columns, in display order. One row here is one **shape**, not one
# transaction: SHAPE is its key, ROWS is how many transactions it covers, and SAMPLE
# is one of them. So ``label_row`` is the whole *review* list, and ``ROWS`` says how
# much a single edit moves.
LABEL_COLUMNS = ("SHAPE", "TYPE", "INCOME_CLASS", "CONF", "ROWS", "TOTAL", "SOURCE",
                 "SAMPLE")
# The two open-ended columns are truncated to these widths.
FINGERPRINT_WIDTH = 12
SAMPLE_WIDTH = 44


# The Records step's columns, in display order — each one is also something the
# filter can be constrained by, which is why the description is last and widest.
RECORD_COLUMNS = ("DATE", "ACCOUNT", "AMOUNT", "DESCRIPTION", "TYPE",
                  "INCOME_CLASS", "PAYEE", "SOURCE")
DESCRIPTION_WIDTH = 44


def record_row(item: RecordItem) -> tuple[str, ...]:
    """One ledger row as display strings, in ``RECORD_COLUMNS`` order.

    An unlabeled row shows blank type and class rather than a guess: at this step it
    may not have been labeled yet, and "nothing decided" is not "none".
    """
    transaction = item.transaction
    labeling = item.categorization
    return (
        transaction.date.isoformat(),
        item.account.label,
        format(transaction.amount, ",.2f"),
        transaction.description[:DESCRIPTION_WIDTH],
        labeling.tx_type.value if labeling else "",
        (labeling.income_class.value
         if labeling is not None and labeling.income_class else ""),
        (labeling.payee or "") if labeling else "",
        transaction.source,
    )


def label_row(item: LabelItem) -> tuple[str, ...]:
    """One label as display strings, in ``LABEL_COLUMNS`` order.

    ``SOURCE`` is what the label's provenance is worth knowing at a glance: a
    label a human touched reads ``edited`` whatever produced it first.
    """
    categorization = item.categorization
    confidence = categorization.confidence
    return (
        item.fingerprint[:FINGERPRINT_WIDTH],
        categorization.tx_type.value,
        categorization.income_class.value if categorization.income_class else "",
        "%.2f" % confidence if confidence is not None else "",
        "%d" % item.occurrences,
        format(float(item.total_amount), ",.2f"),
        "edited" if item.edited_by else categorization.provenance.value,
        item.sample_description[:SAMPLE_WIDTH],
    )
