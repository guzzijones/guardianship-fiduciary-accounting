# Plan — `guardianship-fiduciary-accounting`

An open-source Python **library and terminal application** for annual
fiduciary/guardianship accounting. Generalizes the existing `guardianship2025/`
and `guardianship2026/` harness into a reusable, testable engine that reads
financial statements (a model proposes the rows; you confirm them), categorizes
transactions (with a pluggable provider — rules by default, a model on the
uncertain tail), computes the Annual Fiduciary Report, renders the court workbook
and Word document, and **verifies every number ties out**.

## Decisions log

| Area | Decision |
|---|---|
| Delivery | A **terminal application** (`gfa`, Textual) — the whole workflow and every configuration menu live in it. There is **no CLI**. One `App` layer underneath, shared with the HTTP adapter. |
| Distribution | Installable (pip/uv/pipx-friendly); dependency-light where practical. |
| Categorization | Pluggable providers. Core ships `rules` (deterministic) and `llm`; a plugin is discovered via the `gfa.categorizers` entry point. Labels are live and editable — no approval gate. |
| Input | **There is no format spec, and no bank-specific preset.** A **table** (CSV, XLSX) is read by the engine, once a model has said *which column is which* — one small request, then every row is parsed deterministically. **Prose** (a PDF's text) has no table to read, so the model supplies the rows themselves. Either way the engine validates the proposal against the file and **you confirm it**, and nothing is remembered between imports. |
| Scope | Full pipeline end-to-end. |
| Render | **Pluggable backend**: pure-Python default, optional LibreOffice/UNO for exact fidelity. |
| Persistence | **SQLAlchemy 2.0**, repository pattern over the Protocols in `repositories/`. |
| DB provider | **SQLite, and only SQLite** — one file, no server, nothing to administer. A schema change reaches an existing file because the store catches itself up on open. The Protocols stay, so a second store would be a new package rather than a rewrite — but nothing else is built for one. |
| Accounts | Users register their own accounts; the **label is the identity**. `owner` is required (it decides disbursements); institution, last four, kind and name are optional metadata. Statements are imported against a label. |
| Name | `guardianship-fiduciary-accounting` — import `guardianship_fiduciary_accounting`, CLI `gfa`. |
| Hosting | Cloud is explicitly out of scope for v1; the repository seam leaves it as a later deployment target. |
| License | Apache-2.0. |

## Design principles

- **Determinism boundary.** Providers only *label*. A persisted label
  (keyed by a stable fingerprint) is the system of record; replay never re-invokes
  a provider for a known fingerprint, so your edits survive re-runs. An LLM can
  never poison the arithmetic.
- **No hard-coded totals.** Every figure in the report is *derived*; the verifier
  recomputes independently and fails loudly on any mismatch.
- **The model reads; the engine computes.** Extraction is a *proposal*, never a
  fact, and the work is split where each side is strong. A model is asked what it
  is genuinely better at — which column is the amount, what a document means, which
  lines are not transactions — and the engine does what it cannot be wrong about:
  parsing every amount into an exact decimal, counting every line, summing every
  total itself. The model's own arithmetic is never trusted and never stored. A
  proposal that does not account for every line of the statement, or that fails to
  reconcile its closing balance, is refused — and you see the rows before they
  reach the ledger.
- **Reversible, and reviewable at the row.** Anything the application does to the
  ledger it can also undo: a statement read stamps the rows it creates with the run
  that produced them, and removing that run is one confirmed press that names the
  file, the account and the count. The rows themselves are reviewable too — filtered by
  any column, changed, added, removed — and the one thing that review cannot change is
  a *label*, because labels belong to shapes. Two reviews, two subjects: the **row**
  (Records) and the **shape** (Labels) — and since a label is keyed to a shape, the
  shape review is where an edit changes many transactions at once, so it is ordered and
  filtered by how many rows a shape covers and can hand you the rows behind any label
  to check ("Show these rows"). An edit you cannot see the reach of is not reviewable,
  and a shape you cannot look inside is not either.
- **Nothing decides for you.** A picker starts unchosen and refuses to submit, adding
  something never navigates you somewhere you did not ask to go, and a message that
  could be about two different accounts names the one it means.
- **Privacy.** Financial PII (SSNs, account numbers, addresses) stays local.
  Providers receive a **redacted** context by default, and only on a cache-miss.
- **Fidelity where it matters.** Pure-Python rendering for a light install;
  UNO backend for the one thing pure Python can't reproduce faithfully — native
  ODS DataPilot pivot tables.

## Layout

```
guardianship_fiduciary_accounting/
  domain/            plain dataclasses: Account, Transaction, Categorization, Decision,
                     ProviderRun, Period, Valuation, ReportSnapshot, AuditEntry
  repositories/      Protocol interfaces (in domain terms) + UnitOfWork
  providers/
    _repository.py   the SQLAlchemy implementation of the Protocols
    sqlite/          the store: the ORM, migrations/ (Alembic), schema.py (the check)
  ingest/            the model extractor: text.py (csv/xlsx/pdf → text),
                     extract.py (the proposal), extract_check.py (the gate)
  workflow.py        the case checklist: which steps are done, and what is next
  categorize/        rules + llm providers, service, discovery, provider API
  llm/               the one model client (categorization + extraction)
  userconfig.py      the user's config.yaml + secrets.env, and how settings resolve
  settings.py        Settings + env-file loading (shared config)
  app.py             App + LabelFilter/LabelEdit (shared use cases)
  compute/           parts.py (I–V), summary.py, reconcile.py
  render/
    backend.py       RenderBackend protocol
    python_backend.py default — pure-Python .ods/.docx
    uno_backend.py   optional — LibreOffice, exact fidelity
    template.py      declarative form + sheet spec
  verify/            ledger_check.py, report_check.py (generalized verifier)
  application.py     the application (`gfa`): the checklist, a screen per step
  api.py             FastAPI adapter over App — a seam, nothing bundled uses it
  tui.py             the reusable pieces: pure translators + the small modal forms
  listing.py         how a label is shown, shared by the CLI and the review screen
templates/                           (inside the package) the jurisdiction's form
  md-guardianship-annual/            form + field map + sheet/pivot spec
tests/                fixtures (2026 CSVs, scrubbed) + provider conformance suite
scripts/              dev helpers: install_ollama.sh, mock_llm.py, try_extract.py
pyproject.toml        entry points: gfa.categorizers, gfa.renderers
```

## Persistence

- **SQLAlchemy 2.0.** The domain model is plain dataclasses; the store implements the
  repository Protocols over its own ORM and owns its own schema.
- **Portability is guaranteed by a conformance suite**, not a shared schema: a
  contract test every provider passes (CRUD, transactions, fingerprint uniqueness,
  snapshot immutability). One provider passes it today.
- Tables: `accounts`, `transactions`, `decisions`, `provider_runs`, `periods`,
  `valuations`, `report_snapshots`, `audit_log`.
- The `decisions` table is the determinism boundary: `fingerprint`, `type`,
  `income_class`, `transfer_expense`, `payee`, `purpose`, `provenance`
  (`rule | provider | human`), `confidence`, `rationale`, `edited_by`, `edited_at`.
- **Report snapshots are immutable** — a filed year stays reproducible even after
  rules change.
- The store is **SQLite** (`sqlite:///guardianship.sqlite3`) — a file, no server.
- **A schema change has to reach an existing file.** `create_all` creates a table
  that is missing and silently ignores one that already exists, so a file written by
  an earlier version keeps that version's columns and the next write fails on a
  constraint the code stopped satisfying. The store is therefore migrated by
  **Alembic** when the file is opened (`providers/sqlite/migrations/`, batch mode on
  because SQLite alters little in place), and a file written *before* the history
  existed is **adopted**: recognised from its shape, stamped at the matching revision,
  then brought forward. `check_shape` then refuses a file whose shape would still break
  the next write, naming the table or column. This is what an earlier split into two
  stores got wrong: the second store had a migration history and the one people
  actually used had none.

## Pipeline

```
register accounts ─► set Part I values (or let the model read them) ─► DB
import a statement ─► a model proposes rows ─► you confirm ─► DB
categorize(provider) ─► labels (live; no approval gate)
edit (optional) ─► corrected labels
compute ─► report_snapshot
render ─► .ods / .docx   (--backend python|uno)
verify ─► gate: recompute Parts I–V; difference == 0; residual <= $100;
                fail if any transaction lacks a label
```

One surface, `tui.py` (`gfa`), drives the `App` use cases through the workflow
checklist; `api.py` exposes the same use cases over HTTP for a future hosted
edition. There is no CLI adapter.

## Categorization providers

```python
class CategorizationProvider(Protocol):
    name: str
    def propose(self, ctx: TxContext, *, redact: bool = True) -> Categorization: ...
```

- Core ships `rules` (ported from `build_2026.py`'s `classify_checking`,
  `classify_savings`, `classify_vanguard`, plus a growing `rules.yaml`) and an
  optional `llm`/`ollama` provider (any OpenAI-compatible endpoint).
- Providers are consulted **only** on a fingerprint cache-miss, with a
  **redacted context**; their labels are written live and can be edited.

## Accounts

The user registers the accounts the report covers; the **label is the identity**
(unique). `Account.owner` ∈ `self | dependent | joint | external` is required
because it drives `transfer_expense` and the `tx to aj` detail sheet; the
institution, last four, kind and name are optional metadata, so an account can be
registered from its name alone. Statements are imported against a label and an
unknown label is refused, never created. The hard-coded `OWN`/`AJ` sets from
`build_2026.py` and `DEFAULT_ACCOUNTS` are gone.

**There is no statement format.** `ally_csv` was a spec for one bank's export;
another bank's export needs another spec, and the user should never have to name
one. So the statement itself is handed over — but not blindly, and not one row at a
time. `ingest/text.py` normalises any supported file (CSV, XLSX, or a PDF's text)
into numbered text, and then the work divides:

- **A table** (`structured`) is read by `ingest/extract.py`'s `MappingExtractor`.
  The model is asked one question — which column is the date, which is the amount,
  which carries the payee, which line is the first and last transaction — and the
  engine then reads *every row itself*. One small request, exact amounts, and a
  wrong column shows up immediately as lines that will not parse.
- **Prose** (a PDF's text) has no table to read, so `StatementExtractor` asks the
  model for the rows, in chunks sized to the endpoint's patience, splitting a range
  that times out.

Either way the model is told the account it is reading for, so the sign convention
and the account's own transfer counterparties are in context.

Extraction is **always confirmed and never remembered**: every import shows the
rows it proposes, and nothing about the file (columns, bank, layout) is stored, so
a second import of the same bank asks again. `ingest/extract_check.py` is the gate.
It refuses a proposal that does not account for every line, that carries an amount
the engine cannot parse as an exact decimal, or that fails to reconcile against the
statement's own closing balance when one is given. The model's claimed totals are
never stored — the engine recomputes from the rows (`compute/`, `verify/`), exactly
as it does for every other figure.

Part I balances come the same way: the TUI hands the balance statement (often a
PDF) to the model, which proposes a beginning and an ending value per asset
category, and you confirm them onto the **period** — the values stay on the period
(`Valuation`), not on the account, because an asset the report lists is not always
an account and vice versa.

## Build order (each phase gated)

| Phase | Deliverable | Gate |
|---|---|---|
| 0 | Skeleton, `domain/`, the SQLite store | a fresh file has exactly the expected tables |
| 1 | Statement ingest, first cut: declarative format specs | loads match current CSV values — **superseded by phase 9** |
| 2 | `rules` + `llm` providers, the label store, the provider plugin API | every transaction shape labeled; edits survive re-runs |
| 3 | Compute Parts I–V + Summary + residual | independent recompute ties out; residual <= $100 |
| 4 | Render backends (python default, uno optional) | rendered values == snapshot values |
| 5 | Generalized verify + the review screen | 2026 end-to-end reproduces current outputs |
| 6 | PDF text and balances | balances extracted and reconciled |
| 7 | Multi-year/case config + a second jurisdiction template | new case runs with no code changes |
| 8 | **`workflow.py`** — the case checklist: its steps, each one's state, what is next | the 2026 case reports the expected checklist; pure functions unit-tested |
| 9 | **The model names the columns and reads the prose; the engine reads the rows** — any CSV/XLSX/PDF-text in, validated proposals out; the whole spec layer deleted | the 2026 statements load from proposals and the golden figures reproduce exactly, and the 572-row checking statement reads in seconds; no `format` concept remains |
| 10 | **Balances read from the statement** — the model proposes Part I values; you confirm them onto the period | 2026 Part I values derived from the statements; residual <= $100 |
| 11 | **The application** — the checklist on the left, a menu for every step, `gfa` opens it | the whole 2026 pipeline is doable from the TUI alone |
| 12 | **Retire the CLI** — `cli.py` deleted, the tests drive the library, the docs rewritten | no CLI remains; the full suite still passes on the golden figures |
| 13 | **The shape review** — *Labels, by shape*: one row per shape, ordered by impact, filtered by account kind and rows covered, and **Show these rows** to read the rows behind a label | the 2026 case shows 162 labels over 630 rows; a shape's rows are reachable by the key the table shows; the docs' numbers are measured |

## Testing strategy

- **Golden regression:** the 2026 artifacts are the reference; the pipeline must
  reproduce current outputs exactly before/after refactor.
- **Provider conformance suite:** parametrized contract tests every DB provider
  passes.
- **Migration tests:** up/down clean, plus a schema-shape assertion.
- **Extraction gate:** a proposal that does not account for every row, or that
  does not reconcile its closing balance, must be refused — tested with a stub
  model, so the suite never needs a network.
- **Verifier gate:** end-to-end `verify` must pass (recompute ties,
  `difference == 0`, `residual <= $100`, every transaction decided).
- **UI tests:** Textual's own test driver (`Pilot`) drives the screens, so the
  application is tested without a terminal.

## Open items

- **Fixtures:** the 2026 data must be scrubbed of account numbers/SSNs before
  public commit.
- **PDF text quality:** a scanned (image-only) statement yields no text; the
  extractor must say so plainly rather than propose nothing.

## Non-goals for v1

- No desktop GUI, no hosted service.
- No bundled LLM provider.
- No hosting of client data; the engine stores locally (SQLite by default).
