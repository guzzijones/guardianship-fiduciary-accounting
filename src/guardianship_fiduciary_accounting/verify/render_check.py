"""Verify a rendered artifact against the snapshot it came from (phases 4 and 5).

The renderer's contract is that every figure in a snapshot appears in the workbook
and in the document, with the same value. This reads the artifacts back and
compares, so a workbook or a court document is never handed on unchecked — the
same principle as the ledger verifier, applied to the last mile.

The readers live beside the writer that produced the artifact; a new backend
registers its own pair here.
"""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Callable, Mapping

from ..domain import ReportSnapshot
from ..render import (DOCUMENT_KIND, WORKBOOK_KIND, RenderResult,
                      read_document_figures, read_workbook_figures,
                      report_figures)
from .result import Check

# Which readers invert which backend: (workbook, document), keyed by
# ``RenderResult.backend``.
_READERS: dict[str, tuple[Callable[[Path], Mapping[str, Decimal]],
                          Callable[[Path], Mapping[str, Decimal]]]] = {
    "python": (read_workbook_figures, read_document_figures),
}
# A snapshot can carry more precision than an artifact can show — the reference
# workbook stores floats, so a value like 24.45 round-trips as 24.4499999999971 —
# and the renderer writes money to the cent. An artifact therefore has to agree
# with the snapshot to half a cent, the same tolerance the ledger verifier uses.
HALF_CENT = Decimal("0.005")


def check_render(snapshot: ReportSnapshot, result: RenderResult) -> list[Check]:
    """Every figure in the snapshot is in both artifacts, to the cent."""
    try:
        read_workbook, read_document = _READERS[result.backend]
    except KeyError as exc:
        raise ValueError("no reader registered for render backend %r (have: %s)"
                         % (result.backend, ", ".join(sorted(_READERS)))) from exc
    figures = report_figures(snapshot.payload)
    return [
        _artifact(WORKBOOK_KIND, result.workbook, read_workbook,
                  {figure.key: figure.value for figure in figures}),
        _artifact(DOCUMENT_KIND, result.document, read_document,
                  {figure.label: figure.value for figure in figures}),
    ]


def _artifact(what: str, path: Path | None,
              read: Callable[[Path], Mapping[str, Decimal]],
              expected: Mapping[str, Decimal]) -> Check:
    name = "the %s carries every figure unchanged" % what
    if path is None:
        return Check(name, False, "no %s was written" % what)
    found = read(path)
    missing = sorted(key for key in expected if key not in found)
    if missing:
        return Check(name, False, "%d of %d missing, e.g. %r"
                     % (len(missing), len(expected), missing[0]))
    wrong = sorted(key for key in expected
                   if abs(found[key] - expected[key]) > HALF_CENT)
    if wrong:
        return Check(name, False, "%r reads %s, the snapshot says %s"
                     % (wrong[0], found[wrong[0]], expected[wrong[0]]))
    return Check(name, True, "%d figure(s)" % len(expected))
