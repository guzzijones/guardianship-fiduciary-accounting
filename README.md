# guardianship-fiduciary-accounting

Annual **fiduciary / guardianship accounting**: read bank and brokerage
statements, label every transaction, compute the Annual Fiduciary Report, render
the court workbook and document, and **verify every number reconciles**.

Generalizes a working one-off harness (the `guardianship2025/` and
`guardianship2026/` directories) into a reusable, testable engine. It runs
locally: your data stays on your machine.

## Why

Guardians and other fiduciaries must file a periodic accounting: every asset,
every dollar of income and disbursement, reconciled end to end. Done by hand it
is slow and error-prone. This project makes it **reproducible, auditable, and
verifiable** — and keeps sensitive financial data (SSNs, account numbers)
**local**.

## How it works

`gfa` is a **terminal application**, and it is the whole product — there is no
command line to learn. The case is a **checklist**: a period, its accounts, their
beginning and ending values, the statements, the records, the labels, the changes,
the report. Each step shows a tick once it is done, and a step is only reachable
once what it depends on is done.

Reading a statement is the one place a model is used, and there is **no format to
choose** — no `ally_csv`, no spec to write, no column mapping to save. The file is
handed over and the transactions come out:

- a **table** (CSV, XLSX) is read by the engine, once a model has said *which
  column is which*. One small request, then every row is parsed by the engine into
  an exact decimal — so the amounts are the file's, not a model's arithmetic, and a
  column named wrongly cannot pass silently: it becomes lines that will not parse.
- **prose** (a PDF's text) has no table to read, so the model supplies the rows.

Either way the reading is a **proposal** until it passes the gate — every line
accounted for, every amount parsed exactly, the statement's own closing balance
reconciled — and nothing about a bank's layout is ever stored.

Measured on the real 2026 statements, the table path reproduces the reference
totals exactly: 572 checking rows (`-11715.02`) in **1.7 s**, savings 30 rows
(`-4835.74`), Vanguard 28 rows (`0.00`), Fidelity 9 rows (`0.37`).

## Design at a glance

- **The model reads; the engine computes.** Extraction is a proposal, never a
  fact. Amounts are the engine's own exact parse; every total is recomputed from
  the rows; the verifier re-derives everything independently and fails loudly.
- **No hard-coded totals.** Every figure is derived, and nothing is stored that
  could later be trusted instead of recomputed.
- **Determinism boundary.** Categorization providers only *propose*. A persisted
  label (keyed by a stable fingerprint) is the system of record, so your edits
  survive re-runs and an LLM can never corrupt the arithmetic.
- **Accounts are the user's.** An account's *label* is its identity — no
  hard-coded institution or account numbers.
- **One store, behind a seam.** Repository Protocols over a provider-agnostic
  domain model, implemented by **SQLite** — a single embedded file, yours to back
  up. A URL of another scheme is refused rather than silently replaced.
- **Pluggable rendering.** Pure-Python default; optional LibreOffice/UNO backend
  for native ODS pivot fidelity.
- **One behaviour layer.** The application and the HTTP API are thin adapters over
  `App`; neither re-implements a rule, a filter, or a default.

See [`PLAN.md`](PLAN.md) for the full design and build order.

## Documentation

One Sphinx site, in reStructuredText, with two halves:

- the **usage guide** — prepare a report with `gfa`, or drive the same engine
  from a script — starts at [`docs/index.rst`](docs/index.rst);
- the **API reference** — the Python surface a script, a provider or a render
  backend is written against — starts at [`docs/api/index.rst`](docs/api/index.rst)
  and is generated from the source with `sphinx.ext.autodoc`.

Build it locally. The API reference imports the modules it documents, so install
the extras they need, not just Sphinx:

```sh
uv pip install -e ".[docs,api,render-python,tui,statements]"
sphinx-build -W -b html docs docs/_build/html   # -> docs/_build/html/index.html
```

CI runs the test suite and builds the site (warnings are errors) on every push;
on the default branch it publishes the site to **GitHub Pages**.

## Install and run

```sh
uv venv
uv pip install -e ".[tui,statements]"   # the application + the file readers
gfa                                     # opens the application
```

`tui` is `textual` — the application itself. `statements` is `xlsx` + `pdf`; a
plain CSV needs neither. The store is a local SQLite file in the directory you run
from, so there is nothing to set up.

Reading a statement needs a model endpoint. It defaults to a **local** Ollama
(`http://localhost:11434/v1`), so nothing leaves the machine. To use anywhere
else:

```yaml
# ~/.config/guardianship/config.yaml
providers: [rules, llm]
model:
  url: https://ollama.com/v1
  name: glm-5.3-flash
  allow_remote: true          # statement CONTENTS may leave this machine
```

```sh
chmod 600 ~/.config/guardianship/secrets.env   # GFA_AI_API_KEY=...
```

`allow_remote` is the consent that matters: reading a statement sends the
statement, not a redacted shape, so with it off a remote endpoint is refused.
`OLLAMA_*` environment variables are **not** read — `GFA_AI_*` is the set, with
`GFA_LLM_*` as an alias. See [`docs/configuration.rst`](docs/configuration.rst).

## Stack

- **Python 3.10+** — library, engine, and the terminal application (`uv`).
- **SQLite** — the store (embedded; one file, yours to back up).
- **Textual** — the application (optional `tui` extra).
- **FastAPI** — the HTTP API seam (optional `api` extra).

## Status

| Phase | Area | State |
|---|---|---|
| 0 | Domain, the SQLite store behind repository Protocols | **done** |
| 2 | `rules` + `llm` providers, the label store, provider plugins | **done** |
| 3 | Compute Parts I–V + Summary + residual | **done** |
| 4 | Render backends (`python`, `uno`) | **done** |
| 5 | Generalized verify | **done** |
| — | HTTP API (`api.py`) | **done** (a seam; nothing bundled uses it) |
| 8 | `workflow.py` — the checklist as data | **done** |
| 9 | The reader: mapping + prose, the gate; the spec layer **deleted** | **done** |
| 10 | Balances read off a statement | in progress |
| 11 | The application: the checklist, a screen per step, `gfa` | **done** |
| 12 | Retire the CLI (deleted), rewrite the docs | **done** |
| 13 | The shape review: *Labels, by shape*, ordered by impact, drill-through to the rows | **done** |
| 6 | A scanned PDF (no text layer) read as an image | not started |
| 7 | Multi-year / multi-case + a second jurisdiction | not started |

Test suite: `python -m pytest` (449 tests). The golden test reads the 2026
reference workbook and asserts every derived figure against it — no golden numbers
live in the test.

## Layout

```
src/guardianship_fiduciary_accounting/
  domain/        provider-agnostic dataclasses
  repositories/  Protocol interfaces every provider implements
  providers/
    _repository.py  shared SQLAlchemy implementation of the Protocols
    sqlite/         embedded store — the one store
  ingest/        text.py (any file -> numbered text), extract.py (the two readers),
                 extract_check.py (the gate), identity.py (row identity)
  workflow.py    the case checklist: steps, state, what is next
  categorize/    rules + llm providers, service, plugin API, fingerprinting
  llm/           the one model client (categorization + reading)
  userconfig.py  your config.yaml and secrets.env, and how settings resolve
  compute/       report computation (Parts I–V + Summary)
  render/        workbook/document backends
  verify/        the independent verification gate
  settings.py    Settings + env-file loading
  app.py         App + LabelFilter/LabelEdit — the one behaviour layer
  listing.py     how a label is shown
  application.py the application: the checklist, a screen per step, `gfa`
  tui.py         the reusable pieces: pure translators + the small modal forms
  api.py         the HTTP seam over the same App
  templates/     the jurisdiction's form, inside the package so it ships
tests/           conformance, the gate with a stub model, the golden 2026 run
scripts/         dev helpers: offline mock model, Ollama install
```

## License

Apache-2.0.
