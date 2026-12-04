"""Workbook / document render backends (Phase 4).

* :mod:`.backend` — the ``RenderBackend`` protocol, ``RenderResult`` / ``RenderedArtifact``.
* :mod:`.template` — the declarative template-spec loader.
* :mod:`.figures` — the flat figure surface and money formatting.
* :mod:`.python_backend` — the default, pure-Python backend (odfpy + python-docx).

The optional UNO backend (native ODS DataPilot pivots) is planned; see
``PLAN.md`` and ``wiki/roadmap.md``.
"""
from __future__ import annotations

from .backend import (DEFAULT_BACKEND, DEFAULT_DOCUMENT_NAME, DEFAULT_WORKBOOK_NAME,
                      DOCUMENT_KIND, DOCUMENT_SUFFIX, WORKBOOK_KIND, WORKBOOK_SUFFIX,
                      OutputExistsError, RenderBackend, RenderedArtifact, RenderResult)
from .figures import Figure, format_money, parse_money, report_figures
from .python_backend import (PythonRenderBackend, read_document_figures,
                             read_workbook_figures)
from .template import (FigureSpec, PivotSpec, SheetSpec, Template,
                       default_template_dir, load_template)

__all__ = [
    "RenderBackend", "RenderResult", "RenderedArtifact", "DEFAULT_BACKEND",
    "PythonRenderBackend", "OutputExistsError", "WORKBOOK_SUFFIX",
    "DOCUMENT_SUFFIX", "WORKBOOK_KIND", "DOCUMENT_KIND",
    "DEFAULT_WORKBOOK_NAME", "DEFAULT_DOCUMENT_NAME",
    "Template", "SheetSpec", "PivotSpec", "FigureSpec",
    "load_template", "default_template_dir",
    "Figure", "report_figures", "format_money", "parse_money",
    "read_workbook_figures", "read_document_figures",
]
