Using the library from Python
=============================

``gfa`` is the way to *prepare* a report, but the engine underneath is an ordinary
Python library, and a script is often the better tool: importing a year of
statements, seeding a case from a file, or checking a case in a cron job. This page
is the programmatic usage of the same engine — the class the terminal application
is built on.

The API reference has the detail for every call; this page is the shape of it. If
you want the checklist and the screens instead, start at
:doc:`getting-started`.

The same behaviour, without the screen
--------------------------------------

One class, :class:`~guardianship_fiduciary_accounting.app.App`, holds every use
case. The terminal application and the HTTP API are thin adapters over it, so a
script gets the same rules — the same filters, the same defaults, the same
refusals — and cannot disagree with what the screen would do.

It is a context manager: open it, work, and let ``close`` release the store.

.. code-block:: python

   from guardianship_fiduciary_accounting.app import App
   from guardianship_fiduciary_accounting.settings import Settings

   with App(Settings.from_env()) as app:
       ...  # every call below goes here

``Settings.from_env()`` reads ``DATABASE_URL`` and the rest of the environment
(:doc:`configuration`). With nothing set it uses a local SQLite file in the
directory you run from, which is usually what a script wants.

A case, from a script
---------------------

A case is a **period** (the reporting window and the filing's identity), its
**accounts**, and each account's beginning and ending value. Creating them is
three calls, and the period's ``id`` is the handle every later call takes.

.. code-block:: python

   from datetime import date
   from decimal import Decimal

   from guardianship_fiduciary_accounting.app import App
   from guardianship_fiduciary_accounting.domain import AccountKind
   from guardianship_fiduciary_accounting.settings import Settings

   with App(Settings.from_env()) as app:
       period = app.add_period(
           case_number="C-00-000000",
           court="Example County",
           subject_name="The ward",
           filer_name="The fiduciary",
           start_date=date(2025, 1, 1),
           end_date=date(2025, 12, 31),
       )

       app.add_account(period.id, "Ally checking", kind=AccountKind.CHECKING,
                       institution="Ally", number_last4="0000")

       # Part I: the figures off the statements (or the prior year's report).
       app.add_asset_value(period.id, category="Cash — Ally checking",
                           beginning=Decimal("2565.61"),
                           ending=Decimal("1234.56"))

``examples/create_period.py`` in the repository is exactly this, in a runnable
form.

Reading a statement
-------------------

:meth:`~guardianship_fiduciary_accounting.app.App.import_statement` hands a
statement file to the model, validates its reading against the file, and loads the
rows. It needs a model endpoint (see :doc:`statements` and :doc:`configuration`),
and an account that is **already registered** — an unknown label is refused, never
created.

.. code-block:: python

   outcome = app.import_statement("statement.csv", account="Ally checking",
                                  period_id=period.id)
   print(outcome.summary)   # "… rows read, … added to Ally checking"

The rows are the engine's own exact parse of the file: the model names the columns
(and, for a PDF, supplies the rows), but every amount is parsed and every total is
recomputed by the engine. Nothing about the bank's layout is stored, so the next
import asks again.

Labeling
--------

:meth:`~guardianship_fiduciary_accounting.app.App.categorize` labels every shape
that does not already have a decision. Re-running is safe and cheap: a known shape
is never put to a provider again, so your edits survive.

.. code-block:: python

   summary = app.categorize(period.id)
   print(summary.labeled, "rows newly labeled")

   for item in app.list_labels(period.id):
       if item.categorization.confidence is not None \
               and item.categorization.confidence < 0.8:
           print(item.fingerprint, item.sample_description, item.occurrences)

A label is keyed to a **shape**, so one edit under a shape changes every row of it —
use :class:`~guardianship_fiduciary_accounting.app.LabelEdit` and
:meth:`~guardianship_fiduciary_accounting.app.App.edit_label` when that is what you
mean.

Filing, verifying and rendering
-------------------------------

The report is computed from the persisted ledger; filing stores it as an
**immutable snapshot**, which is refused unless the Summary ties. Verification then
re-derives the figures independently, and rendering writes the artifacts.

.. code-block:: python

   report = app.build_report(period_id=period.id)
   print("residual", report.residual, "reconciled", report.reconciled)

   snapshot = app.report(period.id)          # files it (requires it to tie)
   result = app.verify(period.id)
   print(result.ok, [check.name for check in result.failures])

   outcome = app.render(period.id, out_dir="out")   # refuses an existing file
   print(outcome.result.workbook, outcome.result.document)

For a report that does not tie yet, the Part IV lines the ledger cannot show are
recorded with :meth:`~guardianship_fiduciary_accounting.app.App.add_change`, or
proposed by the model with
:meth:`~guardianship_fiduciary_accounting.app.App.propose_reconciliation` and
accepted with :meth:`~guardianship_fiduciary_accounting.app.App.apply_reconciliation`.

Checking on a case
------------------

The checklist the application draws is a value, so a script can ask the same
questions: which step is next, and what is blocking.

.. code-block:: python

   for step in app.workflow(period.id):
       print(step.state.value, step.title, "—", step.detail)

Where to go next
----------------

* :doc:`/api/index` — every class and function, generated from the source.
* :doc:`/api/app` — ``App`` and the value types it takes and returns.
* :doc:`/api/categorize` — writing a categorization provider.
* :doc:`/api/render` — writing a render backend.
