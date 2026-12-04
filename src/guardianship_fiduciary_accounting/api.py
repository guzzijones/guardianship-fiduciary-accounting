"""HTTP API — a thin FastAPI adapter over :class:`~.app.App`.

Every route maps a request onto an existing :class:`App` use case and back. No
behaviour lives here, so the API and the CLI cannot drift; the Pydantic models
are the single schema (``GET /openapi.json``), from which a client's types can be
generated. Nothing bundled consumes it — it is the seam for a script or a browser
front end.

Requires the optional ``api`` extra::

    pip install -e ".[api]"
    gfa serve --port 8000
"""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from . import __version__
from .app import App, LabelEdit, LabelFilter

# A front end served from one of these during local development may call the API
# from the browser. Nothing ships here; a real browser client would need its own
# origin added.
LOCAL_DEV_ORIGINS = ("http://localhost:5173", "http://127.0.0.1:5173")


# --------------------------------------------------------------------------- #
# schema (the single source of truth for the client's types)
# --------------------------------------------------------------------------- #
class Meta(BaseModel):
    types: list[str]
    income_classes: list[str]
    account_kinds: list[str]
    liability_kinds: list[str]
    provenances: list[str]
    providers: list[str]


class CategorizationOut(BaseModel):
    type: str
    income_class: str | None = None
    transfer_expense: bool = False
    payee: str | None = None
    purpose: str | None = None
    provenance: str
    confidence: float | None = None
    rationale: str | None = None


class LabelOut(BaseModel):
    fingerprint: str
    categorization: CategorizationOut
    occurrences: int
    total_amount: float
    sample_description: str
    edited_by: str | None = None
    # The kind the shape is keyed by: ``None`` when no row of it is left in the
    # store (a label outlives the rows it covered).
    account_kind: str | None = None


class DecisionOut(BaseModel):
    fingerprint: str
    categorization: CategorizationOut
    edited_by: str | None = None
    edited_at: datetime | None = None


class LabelEditIn(BaseModel):
    type: str | None = None
    income_class: str | None = None
    payee: str | None = None
    purpose: str | None = None
    transfer_expense: bool | None = None


class RunSummaryOut(BaseModel):
    scanned: int
    known: int
    labeled: int
    low_confidence: int


class CountsOut(BaseModel):
    labels: int
    low_confidence: int
    edited: int


# --------------------------------------------------------------------------- #
# mapping
# --------------------------------------------------------------------------- #
def _categorization_out(cat) -> CategorizationOut:
    return CategorizationOut(
        type=cat.tx_type.value,
        income_class=cat.income_class.value if cat.income_class else None,
        transfer_expense=cat.transfer_expense,
        payee=cat.payee,
        purpose=cat.purpose,
        provenance=cat.provenance.value,
        confidence=cat.confidence,
        rationale=cat.rationale,
    )


def _label_out(item) -> LabelOut:
    return LabelOut(
        fingerprint=item.fingerprint,
        categorization=_categorization_out(item.categorization),
        occurrences=item.occurrences,
        total_amount=float(item.total_amount),
        sample_description=item.sample_description,
        edited_by=item.edited_by,
        account_kind=item.account_kind.value if item.account_kind else None,
    )


def _decision_out(decision) -> DecisionOut:
    return DecisionOut(
        fingerprint=decision.fingerprint,
        categorization=_categorization_out(decision.categorization),
        edited_by=decision.edited_by,
        edited_at=decision.edited_at,
    )


def _to_edit(payload: LabelEditIn) -> LabelEdit:
    return LabelEdit(
        type=payload.type, income_class=payload.income_class, payee=payload.payee,
        purpose=payload.purpose, transfer_expense=payload.transfer_expense)


# --------------------------------------------------------------------------- #
# app factory
# --------------------------------------------------------------------------- #
def create_app(app: App, *, title: str = "Guardianship Fiduciary Accounting"):
    """Build the FastAPI application around an existing :class:`App`."""
    from fastapi import FastAPI, HTTPException, Query, status
    from fastapi.middleware.cors import CORSMiddleware

    api = FastAPI(title=title, version=__version__)
    api.add_middleware(
        CORSMiddleware,
        allow_origins=list(LOCAL_DEV_ORIGINS),
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @api.get("/", include_in_schema=False)
    def index() -> dict[str, str]:
        return {"name": title, "docs": "/docs"}

    @api.get("/meta", response_model=Meta)
    def meta() -> Meta:
        return Meta(**app.meta())

    @api.get("/counts", response_model=CountsOut)
    def counts(period: str = Query(...)) -> CountsOut:
        return CountsOut(**app.counts(period))

    @api.post("/categorize", response_model=RunSummaryOut)
    def categorize(
        period: str = Query(...),
        start: str | None = None,
        end: str | None = None,
        actor: str | None = None,
    ) -> RunSummaryOut:
        summary = app.categorize(
            period, _parse_date(start), _parse_date(end), actor=actor)
        return RunSummaryOut(
            scanned=summary.scanned, known=summary.known,
            labeled=summary.labeled, low_confidence=summary.low_confidence)

    @api.get("/labels", response_model=list[LabelOut])
    def labels(
        period: str = Query(...),
        type: str | None = None,
        income_class: str | None = None,
        max_confidence: float | None = Query(default=None, ge=0.0, le=1.0),
        search: str | None = None,
        edited: bool | None = None,
        account_kind: str | None = None,
        min_rows: int | None = Query(default=None, ge=1),
        sort: str | None = None,
        limit: int | None = Query(default=None, ge=1),
    ) -> list[LabelOut]:
        try:
            items = app.list_labels(period, LabelFilter(
                tx_type=type, income_class=income_class,
                max_confidence=max_confidence, search=search, edited=edited,
                account_kind=account_kind, min_rows=min_rows, sort=sort))
        except ValueError as exc:            # an order we do not know
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc))
        if limit is not None:
            items = items[:limit]
        return [_label_out(item) for item in items]

    @api.get("/labels/{reference}", response_model=DecisionOut)
    def get_label(reference: str, period: str = Query(...)) -> DecisionOut:
        try:
            decision = app.get_label(period, reference)
        except ValueError as exc:            # ambiguous prefix
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
        if decision is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                detail="no such label")
        return _decision_out(decision)

    @api.patch("/labels/{reference}", response_model=DecisionOut)
    def edit_label(reference: str, payload: LabelEditIn,
                   period: str = Query(...)) -> DecisionOut:
        try:
            decision = app.edit_label(period, reference, _to_edit(payload))
        except KeyError:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                detail="no such label")
        except ValueError as exc:            # e.g. empty edit
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
        return _decision_out(decision)

    return api


def _parse_date(value: str | None):
    from datetime import date

    return date.fromisoformat(value) if value else None
