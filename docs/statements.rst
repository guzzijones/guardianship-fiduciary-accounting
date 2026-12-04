Reading statements
==================

There is no statement format to choose. No ``ally_csv``, no spec to write, no
column mapping to save: the file is handed over and the transactions come out.
This page explains what happens in between, why it can be trusted, and what each
kind of file does.

What you can hand it
--------------------

.. list-table::
   :header-rows: 1
   :widths: 16 26 58

   * - File
     - Needs
     - How it is read
   * - ``.csv``, ``.tsv``, ``.txt``
     - nothing extra
     - a **table**: the engine reads every row
   * - ``.xlsx``, ``.xlsm``
     - the ``xlsx`` extra
     - a **table**: every non-empty row, dates as ISO
   * - ``.pdf``
     - the ``pdf`` extra
     - **prose**: the model supplies the rows

A file with no text is refused by name — a scanned statement is a picture, and a
model cannot read it either, so the error says so and suggests a text or
spreadsheet export instead.

Why the model, and why only a little of it
------------------------------------------

A *format* is a recipe for one bank's file. The next bank needs another recipe, and
you are the one who has to know which to name — which is the burden this removes.

But a **table is already a table**: the engine has every row and every field. The
only thing it cannot know is *which column is what*, and that is one small
question. So for a CSV or a spreadsheet the model answers exactly that — the date
column, the amount column, the payee columns, the first and last transaction, the
date format, and whether a separate column says money went out — and the engine
then reads **every row itself**.

That split is why the amounts can be trusted: they are the engine's own parse of
the file's own characters, into exact decimals. The model's arithmetic is never
used and never stored.

.. note::

   A wrong column cannot slip through. If the model names a column that is not the
   amount, rows stop parsing, and the engine says which line and why — *"line 2:
   column 1 is not an amount"* — and asks again. Reading the whole statement is not
   the model's job; failing loudly is.

For a **PDF** there is no table to read, so the model supplies the rows, in chunks
sized to the endpoint's patience. A chunk that times out is split in half rather
than abandoned, because how fast a model is should not be something you configure.

What the model is told
----------------------

The account the statement is being read for — its label, kind, institution, and
last four — so the sign convention and the account's own transfer counterparties
are in context. And the file's text, which is the point: this is the first place
where a statement's *contents* leave the machine, not a redacted shape. That is
why a remote endpoint needs ``model.allow_remote: true`` in your configuration
(:doc:`configuration`), and why the import form says out loud where the reading
will happen.

Nothing about a bank's layout is stored. The next statement from the same bank is
read afresh.

What the checks catch
---------------------

Every reading is held to the gate before a row reaches the ledger, and a failure
is handed back to the model as a correction — a bounded number of times, then
refused.

.. list-table::
   :header-rows: 1
   :widths: 34 66

   * - Check
     - What it stops
   * - every line accounted for
     - a dropped row. Each line of a table is either a transaction or explicitly
       explained, so the row the model could not read cannot vanish — which is how
       a disbursement disappears from a report.
   * - every cited line exists
     - an invented citation.
   * - no line read twice
     - a row counted twice, and its money counted twice.
   * - every data line read under the mapping
     - a wrong column. The engine applies the mapping to every row, so a mis-named
       column becomes lines that will not parse.
   * - the transactions reconcile with the stated balance
     - a partial reading. When a statement gives both an opening and a closing
       figure, opening plus the rows must come to the closing, to the cent.
   * - it yielded transactions or a balance
     - an empty reading passing as a quiet statement.

Nothing is written until every check passes. A refused reading leaves the ledger
exactly as it was, and the app says why.

Balances, not just transactions
-------------------------------

Many exports state a balance and no activity at all. A balances file — like a
retirement statement — names no date column at all, which is the honest answer,
and yields its closing figure with no rows. That figure becomes the account's
Part I ending value (Step 3 of :doc:`workflow`) and is written **linked** to the
account.

The **beginning value is yours to enter**, and the reader leaves it at **0** — it
is a new asset row you then correct with **Add or change an asset**, picking the
same account so the row is replaced rather than a second one added. A beginning of
``0`` makes the whole balance look like movement, and adding a second row instead
of changing the first is the double-count the :doc:`troubleshooting` page
describes. The beginning is normally **last year's ending**, off the prior report
or the opening statement; nothing carries it forward, so a new case starts blank.

For a **brokerage or retirement** account that ending value also does double duty:
its Part I movement (ending less beginning) becomes Part IV's *calculated* change,
so an investment going up or down is shown in the report without being typed. See
Step 8 of :doc:`workflow`.

Working with what came back
---------------------------

Reading the same statement twice is harmless. Each row keeps an identity derived
from the account, the date, the amount and the description — all taken from the
file by the engine, not from a model's phrasing — so a second import of the same
file adds nothing and says so.

If a statement went into the wrong account, the **Statements** step has **Undo the
last import**: it asks first, naming the file, the account and the row count, then
removes exactly that one read's rows and records the reversal in the audit trail.
It only reverses the most recent read, and says "there is nothing to undo" when no
statement has been read since the feature existed. Because a label is keyed to a
row's *shape* rather than to the row, re-reading after an undo lands on the review
you already did.

Rows keep the line they came from, so a label you are unsure about can be checked
against the statement itself.
