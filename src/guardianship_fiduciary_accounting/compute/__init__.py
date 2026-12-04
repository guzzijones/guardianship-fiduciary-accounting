"""Annual Fiduciary Report computation (Phase 3).

Every figure is derived from the categorized ledger and the statement inputs;
nothing is hard-coded. The rendered form is described in
``templates/md-guardianship-annual/``.

* :mod:`.parts` — Parts I, III and IV, and the report inputs.
* :mod:`.summary` — the Summary identity.
* :mod:`.reconcile` — required changes, the Part IV residual, and its tolerance.
* :mod:`.report` — :func:`compute_report`, the orchestration over a ledger.
* :mod:`.propose` — a model's **proposal** for a reconciliation (the lines to
  apply and the problems it found), recomputed here and never trusted as figures.

The Part IV *changes* are rows now (D29), read from the store rather than a file;
this package only consumes them as :class:`ChangeLine`.
"""
from __future__ import annotations

from .candidates import ChangeCandidate, candidate_changes
from .parts import (ASSET, ENTERED, INVESTMENT_KINDS, LIABILITY_SECTIONS, RESIDUAL,
                    AssetLine, ChangeLine, DisbursementLine, IncomeLine,
                    InvestmentMove, LedgerEntry, LiabilityLine, LiabilitySection,
                    PartI, PartII, PartIII, PartIV, ReportInputs, build_part_i,
                    build_part_ii, build_part_iii, build_part_iv,
                    investment_moves)
from .propose import (PROBLEM_KINDS, ProposedChange, ProposedProblem,
                      ReconciliationProposal, ReconciliationUnavailable,
                      build_proposal, change_lines)
from .reconcile import (CENTS, RESIDUAL_TOLERANCE, required_changes, residual,
                        within_tolerance)
from .report import Report, compute_report, report_digest, report_payload
from .summary import Summary, build_summary

__all__ = [
    "LedgerEntry", "ReportInputs", "Report",
    "AssetLine", "PartI", "build_part_i",
    "LiabilityLine", "LiabilitySection", "PartII", "build_part_ii",
    "LIABILITY_SECTIONS",
    "IncomeLine", "DisbursementLine", "PartIII", "build_part_iii",
    "ChangeLine", "PartIV", "build_part_iv",
    "ASSET", "ENTERED", "RESIDUAL", "INVESTMENT_KINDS",
    "InvestmentMove", "investment_moves",
    "ProposedChange", "ProposedProblem", "ReconciliationProposal",
    "ReconciliationUnavailable", "PROBLEM_KINDS", "build_proposal",
    "change_lines",
    "ChangeCandidate", "candidate_changes",
    "Summary", "build_summary",
    "compute_report", "report_payload", "report_digest",
    "RESIDUAL_TOLERANCE", "CENTS", "required_changes", "residual", "within_tolerance",
]
