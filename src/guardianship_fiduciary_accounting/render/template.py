"""The declarative report-template spec (Phase 4).

Loads the bundled ``templates/md-guardianship-annual/`` — the jurisdiction's form,
figure map, and workbook sheet/pivot spec — so a new year or jurisdiction is
configuration, not code. See the wiki page ``report-template``.

The workbook renderer uses :attr:`Template.sheets`; the document uses
:attr:`Template.form`. :attr:`Template.figures` and :attr:`Template.pivots` are
the spec for the not-yet-generic form engine and the UNO backend.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any, Mapping

import yaml

TEMPLATE_DIRNAME = "md-guardianship-annual"
ENV_TEMPLATE_DIR = "GFA_TEMPLATE_DIR"
DEFAULT_RESIDUAL_TOLERANCE = Decimal("100.00")


@dataclass(frozen=True)
class SheetSpec:
    name: str
    source: str | None = None
    columns: tuple[str, ...] = ()
    static: bool = False
    kind: str | None = None
    categories: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PivotSpec:
    name: str
    sheet: str
    row: int
    value: int
    function: str = "sum"


@dataclass(frozen=True)
class FigureSpec:
    figure: str
    token: str
    part: str
    label: str
    derivation: Any = None


@dataclass(frozen=True)
class Template:
    form: str
    version: int
    sheets: tuple[SheetSpec, ...]
    pivots: tuple[PivotSpec, ...]
    figures: tuple[FigureSpec, ...]
    residual_tolerance: Decimal = DEFAULT_RESIDUAL_TOLERANCE


def default_template_dir() -> Path:
    """Locate the bundled template, or ``$GFA_TEMPLATE_DIR`` if set.

    The template lives *inside* the package
    (``guardianship_fiduciary_accounting/templates/md-guardianship-annual/``), so
    it travels with the wheel rather than depending on the checkout.
    """
    override = os.environ.get(ENV_TEMPLATE_DIR)
    if override:
        return Path(override)
    bundled = Path(__file__).resolve().parents[1] / "templates" / TEMPLATE_DIRNAME
    if bundled.is_dir():
        return bundled
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "templates" / TEMPLATE_DIRNAME
        if candidate.is_dir():
            return candidate
    raise FileNotFoundError(
        "template %r not found; set %s to its directory"
        % (TEMPLATE_DIRNAME, ENV_TEMPLATE_DIR))


def load_template(directory: str | os.PathLike[str] | None = None) -> Template:
    """Read ``sheets.yaml`` and ``field_map.yaml`` from the template directory."""
    base = Path(directory) if directory is not None else default_template_dir()
    sheets_raw = yaml.safe_load((base / "sheets.yaml").read_text())
    field_raw = yaml.safe_load((base / "field_map.yaml").read_text())

    sheets = tuple(
        SheetSpec(
            name=sheet["name"],
            source=sheet.get("source"),
            columns=tuple(sheet.get("columns", ())),
            static=bool(sheet.get("static", False)),
            kind=sheet.get("kind"),
            categories=sheet.get("categories", {}),
        )
        for sheet in sheets_raw["sheets"])
    pivots = tuple(
        PivotSpec(name=pivot["name"], sheet=pivot["sheet"], row=pivot["row"],
                  value=pivot["value"], function=pivot.get("function", "sum"))
        for pivot in sheets_raw.get("pivots", ()))
    figures = tuple(
        FigureSpec(figure=item["figure"], token=item["token"], part=item["part"],
                   label=item.get("label") or item["figure"],
                   derivation=item.get("derivation"))
        for item in field_raw["figures"])
    tolerance = field_raw.get("invariants", {}).get("residual_tolerance")
    return Template(
        form=field_raw["form"],
        version=int(field_raw.get("version", 1)),
        sheets=sheets,
        pivots=pivots,
        figures=figures,
        residual_tolerance=(
            Decimal(str(tolerance)) if tolerance is not None
            else DEFAULT_RESIDUAL_TOLERANCE))
