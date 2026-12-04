Reading a statement
===================

There is **no statement format** — no spec, no ``ally_csv``, no saved column
mapping. A statement file is turned into numbered text, a model answers the one
question the engine cannot answer for itself, and the engine reads the rows. The
reading is then held to a **gate** before a single row reaches the ledger.

The work splits by what each side is good at:

* a **table** (CSV, XLSX) — the model names the columns and the engine reads
  every row itself, so the amounts are the engine's own exact parse and a wrong
  column shows up immediately as lines that will not parse;
* **prose** (a PDF's text) — there is no table, so the model supplies the rows, in
  chunks.

The gate refuses a proposal that does not account for every line, that carries an
amount the engine cannot parse as an exact decimal, or that fails to reconcile
against the statement's own closing balance. Nothing about a file's layout is ever
stored: the next import asks again.

Reading a file as text
----------------------

.. automodule:: guardianship_fiduciary_accounting.ingest.text
   :members:
   :undoc-members:

The proposal, and the two readers
---------------------------------

.. automodule:: guardianship_fiduciary_accounting.ingest.extract
   :members:
   :undoc-members:

The gate
--------

.. automodule:: guardianship_fiduciary_accounting.ingest.extract_check
   :members:
   :undoc-members:

Row identity
------------

.. automodule:: guardianship_fiduciary_accounting.ingest.identity
   :members:
   :undoc-members:
