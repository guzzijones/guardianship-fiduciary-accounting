"""The figures a report payload exposes, plus money formatting.

One definition, used by the renderer (to write) and the verifier (to read back
and compare). A *figure* is a flat ``key -> value`` with a human label and the
report part it belongs to, derived entirely from the snapshot payload — so the
rendered artifact and the snapshot speak the same language.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Mapping

from ..compute import LIABILITY_SECTIONS

# Part IV's figures: each line's increase/(decrease), and — for a disposal — its
# sale price less selling costs. The document renderer writes these as the report's
# Part IV table (one row per line) and reads them back by these same labels, so the
# writer and its reader share them rather than spelling them twice.
CHANGE_FIGURE = "Change — %s"
SALE_PRICE_FIGURE = "Change — %s: sale price less selling costs"
TOTAL_CHANGES_FIGURE = "Total changes"

# Part II's figures, in the form's own shape: each stated debt, one subtotal per
# section (A–D, every section whether or not it has rows), and the total.
LIABILITY_FIGURE = "%s — %s"
LIABILITY_SECTION_FIGURE = "%s — total"
TOTAL_LIABILITIES_FIGURE = "Part II — total liabilities"

# Part I.A's mortgage columns, on the property's own row. The balance is printed
# beside the fair market value and never subtracted from it, so it gets its own
# figures rather than a total that could be mistaken for the estate's.
MORTGAGE_FIGURE = "%s — mortgage, %s"
MORTGAGE_LENDER_FIGURE = "%s — %s"          # "… — mortgage, beginning — Wells Fargo"
TOTAL_MORTGAGE_FIGURE = "Part I — total mortgages, %s"

ZERO = Decimal("0")


@dataclass(frozen=True)
class Figure:
    key: str
    label: str
    part: str
    value: Decimal


def _money(value: Any) -> Decimal:
    return Decimal(str(value))


def report_figures(payload: Mapping[str, Any]) -> list[Figure]:
    """Flatten a report payload into labelled figures, in presentation order."""
    figures: list[Figure] = []

    part_i = payload["part_i"]
    for index, line in enumerate(part_i["lines"]):
        figures.append(Figure("part_i.l%d.beginning" % index,
                              "%s — beginning" % line["category"], "I",
                              _money(line["beginning"])))
        figures.append(Figure("part_i.l%d.ending" % index,
                              "%s — ending" % line["category"], "I",
                              _money(line["ending"])))
        figures.extend(_mortgage_figures(index, line))
    if any(_stated_mortgage(line) for line in part_i["lines"]):
        for side in ("beginning", "ending"):
            figures.append(Figure(
                "part_i.mortgage_%s" % side, TOTAL_MORTGAGE_FIGURE % side, "I",
                _money(part_i["mortgage_%s" % side])))
    figures.append(Figure("part_i.beginning", "Part I — grand total, beginning",
                          "I", _money(part_i["beginning"])))
    figures.append(Figure("part_i.ending", "Part I — grand total, ending",
                          "I", _money(part_i["ending"])))

    figures.extend(_liability_figures(payload["part_ii"]))
    figures.append(Figure("part_ii.total", TOTAL_LIABILITIES_FIGURE, "II",
                          _money(payload["part_ii"]["total"])))

    part_iii = payload["part_iii"]
    for line in part_iii["income"]:
        figures.append(Figure("part_iii.income.%s" % line["income_class"],
                              "Income — %s" % line["income_class"], "III.A",
                              _money(line["amount"])))
    figures.append(Figure("part_iii.income_total", "Total income", "III.A",
                          _money(part_iii["income_total"])))
    for line in part_iii["disbursements"]:
        where = " x%s" % line["number_last4"] if line["number_last4"] else ""
        figures.append(Figure("part_iii.disbursement.%s" % line["account_id"],
                              "Disbursement — %s%s" % (line["name"], where),
                              "III.B", _money(line["amount"])))
    figures.append(Figure("part_iii.disbursement_total", "Total disbursements",
                          "III.B", _money(part_iii["disbursement_total"])))

    part_iv = payload["part_iv"]
    for index, line in enumerate(part_iv["lines"]):
        figures.append(Figure("part_iv.l%d" % index,
                              CHANGE_FIGURE % line["label"], "IV",
                              _money(line["amount"])))
        if line.get("sale_price") is not None:
            figures.append(Figure(
                "part_iv.l%d.sale_price" % index,
                SALE_PRICE_FIGURE % line["label"], "IV",
                _money(line["sale_price"])))
    figures.append(Figure("part_iv.total", TOTAL_CHANGES_FIGURE, "IV",
                          _money(part_iv["total"])))

    summary = payload["summary"]
    for name, label in (("beginning", "Summary — beginning"),
                        ("income", "Summary — income"),
                        ("disbursements", "Summary — disbursements"),
                        ("changes", "Summary — changes"),
                        ("total", "Summary — total"),
                        ("ending", "Summary — ending"),
                        ("difference", "Summary — difference")):
        figures.append(Figure("summary.%s" % name, label, "Summary",
                              _money(summary[name])))
    return figures


def _stated_mortgage(line: Mapping[str, Any]) -> bool:
    """Whether a Part I row states a mortgage (the form's I.A columns)."""
    return (bool(line.get("lender"))
            or line.get("mortgage_beginning") is not None
            or line.get("mortgage_ending") is not None)


def _mortgage_figures(index: int, line: Mapping[str, Any]) -> list[Figure]:
    """A property's mortgage balances, each labelled with the lender that holds it."""
    figures: list[Figure] = []
    for side in ("beginning", "ending"):
        value = line.get("mortgage_%s" % side)
        if value is None:
            continue
        label = MORTGAGE_FIGURE % (line["category"], side)
        if line.get("lender"):
            label = MORTGAGE_LENDER_FIGURE % (label, line["lender"])
        figures.append(Figure("part_i.l%d.mortgage_%s" % (index, side), label,
                              "I", _money(value)))
    return figures


def _liability_figures(part_ii: Mapping[str, Any]) -> list[Figure]:
    """Part II as the form prints it: each debt under its section, then subtotals.

    Every section is emitted, empty or not: the form has four, and a report that
    listed only the ones with rows would leave the reader guessing whether the rest
    were considered. The subtotals are summed here from the payload's lines, never
    read from a stored total.
    """
    by_kind: dict[str, list[Mapping[str, Any]]] = {}
    for line in part_ii["lines"]:
        by_kind.setdefault(line["kind"], []).append(line)
    figures: list[Figure] = []
    for kind, title in LIABILITY_SECTIONS:
        lines = by_kind.get(kind.value, [])
        for index, line in enumerate(lines):
            figures.append(Figure(
                "part_ii.%s.l%d" % (kind.value, index),
                LIABILITY_FIGURE % (title, line["description"]), "II",
                _money(line["balance"])))
        figures.append(Figure(
            "part_ii.section.%s" % kind.value, LIABILITY_SECTION_FIGURE % title,
            "II", sum((_money(line["balance"]) for line in lines), ZERO)))
    return figures


def format_money(value: Decimal) -> str:
    """Format like the legacy report: ``1,234.56`` and ``(1,234.56)``."""
    if value < 0:
        return "(%s)" % f"{abs(value):,.2f}"
    return f"{value:,.2f}"


def parse_money(text: str) -> Decimal:
    """Inverse of :func:`format_money`. Raises ``InvalidOperation`` on junk."""
    stripped = text.strip()
    negative = stripped.startswith("(") and stripped.endswith(")")
    value = Decimal(stripped.strip("()").replace(",", "").strip())
    return -value if negative else value
