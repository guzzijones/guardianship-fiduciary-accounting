"""Independent verification gate (Phase 5).

Generalizes the harness's ``verify_records.py``: recompute the report from the
categorized ledger, require ``difference == 0`` and a bounded residual, and fail
if any transaction lacks a decision. No golden totals — every expectation is
derived from the data.

* :mod:`.ledger_check` — coverage: every transaction in scope is labeled.
* :mod:`.report_check` — independent recompute + the report's identities.
* :mod:`.render_check` — the artifacts match the snapshot they came from.
* :mod:`.result` — :class:`Check` / :class:`VerificationResult`.
"""
from __future__ import annotations

from .ledger_check import check_coverage
from .render_check import check_render
from .report_check import RESIDUAL_TOLERANCE, check_report, recompute_totals
from .result import Check, VerificationResult

__all__ = [
    "Check", "VerificationResult",
    "check_coverage",
    "check_report", "recompute_totals", "RESIDUAL_TOLERANCE",
    "check_render",
]
