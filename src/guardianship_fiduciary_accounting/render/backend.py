"""The renderer plugin API (Phase 4).

A backend turns an immutable :class:`~guardianship_fiduciary_accounting.domain.ReportSnapshot`
into artifacts (a workbook and/or a document). The contract the gate cares
about: every figure in the snapshot must appear in the rendered artifact with the
same value — see :mod:`.figures` and each backend's reader.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Protocol, runtime_checkable

from ..domain import ReportSnapshot
from .template import Template

# The backend used when none is named. The UNO backend (native ODS pivots) is
# planned; see PLAN.md and wiki/roadmap.md.
DEFAULT_BACKEND = "python"

# What the default backend names its artifacts when a case has not named them, and
# the suffixes a case's own name gets. Kept here, not inside the backend, so the
# application can plan, show and existence-check the same paths that get written.
WORKBOOK_SUFFIX = ".ods"
DOCUMENT_SUFFIX = ".docx"
DEFAULT_WORKBOOK_NAME = "all_data" + WORKBOOK_SUFFIX
DEFAULT_DOCUMENT_NAME = "report" + DOCUMENT_SUFFIX

# The two kinds of artifact a render can write. Named where the renderer names them,
# so the panel that shows them and the verifier that reads them speak the same
# vocabulary as the thing produced.
WORKBOOK_KIND = "workbook"
DOCUMENT_KIND = "document"


class OutputExistsError(Exception):
    """A render target already exists and overwriting was not asked for.

    Raised **before** anything is written, naming the file — so a case cannot quietly
    replace a file it did not write. The 2026 reference workbook was lost exactly that
    way (a render into ``guardianship2026/`` wrote ``all_data.ods`` over it).
    """

    def __init__(self, path: Path) -> None:
        super().__init__("%s already exists" % path)
        self.path = Path(path)


@dataclass(frozen=True)
class RenderedArtifact:
    """One file a render wrote — what it is, and where it landed.

    A render writes up to two: the workbook and the document. ``kind`` names it
    (``WORKBOOK_KIND`` / ``DOCUMENT_KIND``), ``path`` is the file itself. This is how
    the application shows them and how the verifier finds them, so the kind↔path
    pairing lives in exactly one place: :attr:`RenderResult.artifacts`.
    """

    kind: str
    path: Path

    @property
    def name(self) -> str:
        """The file's name, for display."""
        return self.path.name


@dataclass(frozen=True)
class RenderResult:
    backend: str
    workbook: Path | None
    document: Path | None

    @property
    def artifacts(self) -> tuple[RenderedArtifact, ...]:
        """The files written, named, in the order the report presents them.

        A backend may write only one — a snapshot rendered to a document alone, say —
        so the absent side is dropped rather than carried as ``None``.
        """
        written = ((WORKBOOK_KIND, self.workbook), (DOCUMENT_KIND, self.document))
        return tuple(RenderedArtifact(kind, path) for kind, path in written
                     if path is not None)


@runtime_checkable
class RenderBackend(Protocol):
    name: str

    def render(self, snapshot: ReportSnapshot, *, template: Template,
               out_dir: Path, identity: Mapping[str, str] | None = None,
               stem: str | None = None, overwrite: bool = False,
               ) -> RenderResult:
        """Write the snapshot's artifacts under ``out_dir`` and return them.

        ``stem`` names them (``<stem>.ods`` / ``<stem>.docx``); ``None`` keeps the
        backend's own names. An existing target is refused with
        :class:`OutputExistsError` unless ``overwrite``.
        """
        ...
