"""Orchestration: build the whole report from the ledger and the inputs.

This is the phase-3 entry point. It wires the parts together and exposes the two
things the gate cares about: ``summary.difference`` (must be 0) and
``residual`` (must be within tolerance). It is ORM-free — the caller supplies
the categorized :class:`LedgerEntry` list.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Sequence

from .candidates import matching_valuation
from .parts import (ASSET, LedgerEntry, PartI, PartII, PartIII, PartIV,
                    ReportInputs, build_part_i, build_part_ii, build_part_iii,
                    build_part_iv)
from .reconcile import within_tolerance
from .summary import Summary, build_summary


@dataclass(frozen=True)
class Report:
    inputs: ReportInputs
    part_i: PartI
    part_ii: PartII
    part_iii: PartIII
    part_iv: PartIV
    summary: Summary

    @property
    def residual(self) -> Decimal:
        return self.part_iv.residual

    @property
    def reconciled(self) -> bool:
        """The gate: the Summary ties *and* the residual is small enough."""
        return self.summary.reconciled and within_tolerance(self.residual)


def compute_report(ledger: Sequence[LedgerEntry], inputs: ReportInputs) -> Report:
    """Build Parts I–IV and the Summary. Part V is static prose (the renderer)."""
    part_i = build_part_i(inputs.valuations)
    # Part II is stated, not summed: the debts come from the filer's rows, and the
    # date records a confirmed "none". It is deliberately absent from the Summary
    # below — the form lists indebtedness without deducting it from the estate.
    part_ii = build_part_ii(inputs.liabilities,
                            reviewed_at=inputs.liabilities_reviewed_at)
    part_iii = build_part_iii(ledger)
    part_iv = build_part_iv(grand_beginning=part_i.beginning,
                            grand_ending=part_i.ending,
                            income_total=part_iii.income_total,
                            disbursement_total=part_iii.disbursement_total,
                            explained=inputs.changes,
                            investments=inputs.investments)
    summary = build_summary(beginning=part_i.beginning, income=part_iii.income_total,
                            disbursements=part_iii.disbursement_total,
                            changes=part_iv.total, ending=part_i.ending)
    return Report(inputs=inputs, part_i=part_i, part_ii=part_ii,
                  part_iii=part_iii, part_iv=part_iv, summary=summary)


def report_payload(report: Report) -> dict[str, Any]:
    """A JSON-serialisable rendering of the report (money as strings)."""
    return {
        "part_i": {
            "beginning": str(report.part_i.beginning),
            "ending": str(report.part_i.ending),
            # The mortgages are printed beside the estate, never inside it.
            "mortgage_beginning": str(report.part_i.mortgage_beginning),
            "mortgage_ending": str(report.part_i.mortgage_ending),
            "lines": [{"category": line.category,
                       "beginning": str(line.beginning),
                       "ending": str(line.ending),
                       "lender": line.lender,
                       "mortgage_beginning": (
                           str(line.mortgage_beginning)
                           if line.mortgage_beginning is not None else None),
                       "mortgage_ending": (
                           str(line.mortgage_ending)
                           if line.mortgage_ending is not None else None)}
                      for line in report.part_i.lines],
        },
        "part_ii": {
            "total": str(report.part_ii.total),
            "answered": report.part_ii.answered,
            "reviewed_at": (report.part_ii.reviewed_at.isoformat()
                            if report.part_ii.reviewed_at is not None else None),
            "lines": [{"kind": line.kind.value,
                       "description": line.description,
                       "balance": str(line.balance)}
                      for line in report.part_ii.lines],
        },
        "part_iii": {
            "income_total": str(report.part_iii.income_total),
            "disbursement_total": str(report.part_iii.disbursement_total),
            "income": [{"income_class": line.income_class.value,
                        "amount": str(line.amount)}
                       for line in report.part_iii.income],
            "disbursements": [{"account_id": line.account_id,
                               "institution": line.institution,
                               "number_last4": line.number_last4,
                               "name": line.name, "amount": str(line.amount)}
                              for line in report.part_iii.disbursements],
        },
        "part_iv": {
            "total": str(report.part_iv.total),
            "residual": str(report.part_iv.residual),
            "lines": [
                {"label": line.label, "amount": str(line.amount),
                 "is_residual": line.is_residual, "kind": line.kind,
                 "account_id": line.account_id,
                 "sale_price": (str(line.sale_price)
                                if line.sale_price is not None else None),
                 "beginning": (str(beginning) if beginning is not None else None),
                 "ending": (str(ending) if ending is not None else None)}
                for line, (beginning, ending)
                in zip(report.part_iv.lines, _line_asset_values(report))],
        },
        "summary": {
            "beginning": str(report.summary.beginning),
            "income": str(report.summary.income),
            "disbursements": str(report.summary.disbursements),
            "changes": str(report.summary.changes),
            "total": str(report.summary.total),
            "ending": str(report.summary.ending),
            "difference": str(report.summary.difference),
        },
        "residual": str(report.residual),
        "reconciled": report.reconciled,
    }


def _line_asset_values(
        report: Report) -> list[tuple[Decimal | None, Decimal | None]]:
    """For each Part IV line, the Part I ending/beginning it is measured from.

    A **calculated** investment line carries its account's own movement (the
    ``InvestmentMove``); a **disposal** (a line with a sale price) is matched to the
    asset it sold, by name. Other entered lines — funds from outside the estate —
    have no Part I values of their own, which is why the report's Part IV table
    leaves those columns blank for them.
    """
    moves = {move.account_id: move for move in report.inputs.investments}
    values: list[tuple[Decimal | None, Decimal | None]] = []
    for line in report.part_iv.lines:
        beginning = ending = None
        move = moves.get(line.account_id) if line.account_id else None
        if move is not None and line.kind == ASSET:
            beginning, ending = move.beginning, move.ending
        elif line.sale_price is not None:
            asset = matching_valuation(line.label, report.inputs.valuations)
            if asset is not None:
                beginning, ending = asset.beginning, asset.ending
        values.append((beginning, ending))
    return values


def report_digest(payload: dict[str, Any]) -> str:
    """A stable content hash of a report payload — the snapshot's identity."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                           default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
