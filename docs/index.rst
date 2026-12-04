Guardianship Fiduciary Accounting
=================================

An engine for **annual fiduciary (guardianship) accounting**: read bank and
brokerage statements, label every transaction, compute the Annual Fiduciary
Report, render the court workbook and Word document, and **verify every number
ties out**. It runs locally — your data stays on your machine.

This site has two halves. The **usage guide** — how to prepare a report with
``gfa``, and how to drive the same engine from a script — is the pages below. The
**API reference** documents the Python surface a script, a provider or a render
backend is written against.

Design and internals live in ``PLAN.md``; contributor and agent notes live in
``AGENTS.md``.

.. toctree::
   :maxdepth: 2
   :caption: Usage guide

   getting-started
   workflow
   statements
   labels
   categorizing
   report-and-verify
   library
   configuration

.. toctree::
   :maxdepth: 2
   :caption: API reference

   api/index

.. toctree::
   :maxdepth: 1
   :caption: Reference

   troubleshooting
   glossary

How it works, in one paragraph
------------------------------

``gfa`` is a terminal application, and it is the whole product — there is no
command line to learn. It shows the case as a **checklist**: a period, its
accounts, their beginning and ending values, the statements, the labels, the
changes, the reconciliation, the report. Each step shows a tick once it is done, and
a step is only reachable once the thing it depends on is done, so the order looks
after itself.

Reading a statement is the one place a model is used. There is no format to choose
and no ``ally_csv`` to name: the file is handed over and the transactions come
out. For a spreadsheet or CSV the engine reads every row itself and asks the model
only *which column is which* — so the amounts are the engine's own exact parse
from the file, and a column named wrongly cannot pass silently. A PDF's text has
no table to read, so there the model supplies the rows. Either way the engine
checks the reading against the file before a single row reaches the ledger, and
you confirm it: nothing about a bank's layout is ever stored.

.. note::

   The HTTP API (``api.py``) exposes the same use cases for anything that wants
   them — a script, or a browser front end later. It is a seam, not a surface:
   nothing bundled uses it.
