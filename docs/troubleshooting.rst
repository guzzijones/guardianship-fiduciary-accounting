Troubleshooting
===============

``gfa`` will not open
---------------------

The application needs ``textual``:

.. code-block:: console

   $ uv pip install -e ".[tui]"

If it opens and the screen looks wrong, make the terminal bigger — the checklist
and a panel want about 100 columns.

The database is from an older version
-------------------------------------

A local SQLite file is brought up to date **the moment the application opens it**, so
this normally needs nothing from you. If it cannot, it says so and names the column:

.. code-block:: text

   accounts.oldflag is NOT NULL and this build no longer fills it, so the next write
   would fail.
     Either start with a fresh database file, or add a migration under
     providers/sqlite/migrations/versions/ if the change is a deliberate one.

Before that check existed, the same situation surfaced much less kindly — as a write
that failed with the name of a column you had never heard of:

.. code-block:: text

   sqlite3.IntegrityError: NOT NULL constraint failed: accounts.owner

Your data is not at risk in either case; the file is only read, and the repair is a
dropped column. Take a copy first if you want one.

A statement will not read
-------------------------

The error names the file, the line, and what was wrong with it. The common ones:

.. list-table::
   :header-rows: 1
   :widths: 40 60

   * - Message
     - What to do
   * - *needs the 'xlsx'/'pdf' extra*
     - ``uv pip install -e ".[statements]"`` (or just the one reader you need).
   * - *has no extractable text — it is a scan*
     - The PDF is a picture. Supply the text or spreadsheet export instead.
   * - *not on this machine … contents will be sent there*
     - Either set ``model.allow_remote: true`` in ``config.yaml``, or point
       ``model.url`` at a model on this machine. See :doc:`configuration`.
   * - *line N: column C is not an amount / is not a date*
     - The reading named the wrong column. It will have been retried already; if
       it still fails, the file's layout is unusual — check the line the message
       quotes.
   * - *N line(s) neither read nor explained*
     - The model skipped rows. Nothing was written; try again, and if it persists
       the file has an odd footer or preamble.
   * - *the transactions reconcile with the stated balance*
     - The rows do not add up to the closing figure the statement gives. The
       reading is incomplete, and the message says by how much.

A refused reading changes nothing — the ledger is exactly as it was, so it is
always safe to try again or fix the file.

The model is not being used at all
----------------------------------

Reading a statement always needs the model. Labeling does not: the ``rules``
provider is deterministic and offline, and the model only sees the rows the rules
could not decide. If nothing is being sent anywhere, that is the chain — check
``providers`` in ``config.yaml``.

The report step will not file ("waiting on …")
----------------------------------------------

Filing refuses until the step is reachable — a report a case is not ready for should
not become the record. The status names what it is waiting on (*labels, by shape*,
then *summary reconciliation*). Finish that step and the button files. Nothing is
lost by the refusal: and filing writes **no** file — the workbook and the document
come from **Report rendered**.

Note the second one in particular: filing requires the **Summary to tie**. If the
report step says *"waiting on summary reconciliation"*, the residual is outside
tolerance and something is still unexplained — go to **Summary reconciliation**,
and either add the missing change or **Ask the model to reconcile**. The engine
refuses to store a snapshot that does not reconcile, so a figure the court reads as
true is never a draft.

Have AI reconcile says the model could not be asked
---------------------------------------------------

Reconciling sends the report's figures and the ledger rows to the model, so it
follows the same rule as reading a statement: an endpoint that is not on this
machine needs an explicit opt-in (``model.allow_remote`` in ``config.yaml``). With
no model set up, point ``model.url`` at one — see :doc:`configuration`. The message
says which of the two it is.

Have AI reconcile hangs, or says the model did not answer
---------------------------------------------------------

Two things can make one call run long, and both have a setting.

**The model just generates, and generates.** An OpenAI-compatible endpoint is free
to keep going until it stops; with no limit the call hangs until the *socket* gives
up. ``model.max_tokens`` (default ``4096``) is the ceiling. Without it, a
reconcile call was observed running past **100 seconds** and timing out; with a cap
the same call finishes in seconds.

**It is a reasoning model.** A reasoner can spend every token it is given on private
reasoning and return an *empty* answer — ``deepseek-v4.1-flash`` filled a 4096-token
cap with reasoning and answered with nothing at all, then reported
``finish_reason: length``. ``model.reasoning_effort: none`` makes it answer
directly:

.. code-block:: yaml

   model:
     name: deepseek-v4.1-flash
     reasoning_effort: none

Nothing is sent unless you set it, because a strict endpoint may reject a field it
does not know. If a reconciliation still runs long, lower ``model.max_tokens`` for
it (the reply is a handful of lines) or raise ``model.timeout``.

The beginning value is 0 after I read a balance
-----------------------------------------------

Expected, and it is waiting for you to fill it in. A balances file states a closing
figure, so the reader writes that as the account's Part I **ending** value and
leaves the **beginning** at ``0`` — the opening figure is not in the file. Correct
it with **Add or change an asset** on the Assets step, picking the *same* account so
the row is replaced rather than a second one added. Until then the whole balance
looks like movement. The beginning is normally last year's ending, off the prior
report.

Part IV shows a line I never entered
------------------------------------

That is the **calculated** change. Every brokerage or retirement account has a
value at each end on Part I, and the difference is its movement — an investment
going up or down. It is worked out for you, because it is neither income nor a
disbursement and Part IV is the only place it can show. Cash accounts get no such
line: their movement is already income and disbursements.

If you would rather explain an account's change your own way — the 2026 Vanguard
account is *"funds transferred in"*, not its net change — add a change and name that
account in the form. The entered line then **replaces** the calculated one, rather
than both appearing and the movement being counted twice.

The AI proposal does not tie
----------------------------

A proposal is the model's *suggestion*, not a fact: the engine recomputes the
residual from whichever lines you leave ticked, and the review shows it **before**
you apply. If unticking a line pushes the residual past tolerance, the model was
explaining the movement with a line that does not hold up — leave it out, or add the
change by hand with **Add a change**. Nothing is written until you press Apply.

Disbursements are far too high
------------------------------

The classic mistake, and it is quiet. Every account you register is the ward's, so
the registry **is** the case's estate: a transfer *out* to a destination the registry
claims is an internal movement, and a transfer to **anything else** is money
leaving the estate — an ``expense`` counted as a disbursement. So a ward account
you **forgot to register** makes its incoming transfers read as payments, and
disbursements come out **too high**.

The money market account ``0303`` is the 2026 case's example: three $1,000
transfers arrive from savings, and they stay internal only while ``0303`` is
registered. Leave it out of the registry and those become payments.

Register the account under **Accounts**. A label is keyed to the transaction's
*shape*, so registering it afterwards does not re-decide the rows — ``Categorize``
reports the shape as already labeled. Fix any row by hand in Step 7 if it does not
change.

The tell is a residual of the wrong size rather than cents. See
:doc:`report-and-verify`.

I put the transactions on the wrong account
-------------------------------------------

Two ways back, depending on how much is wrong.

**A whole statement went into the wrong account.** On the **Statements** step,
**Undo the last import** removes exactly the rows that one read added, after asking
— it names the file, the account and the row count. It only ever reverses the most
recent read, and it says "there is nothing to undo" when no statement has been read
since the feature existed. Because a label is keyed to a row's shape, re-reading
the statement afterwards lands on the review you already did.

**One row is in the wrong account.** Fix it in the **Records** step, which lets you
change which account a row is in, one row at a time (choose **Change the selected
record**). Changing a row's account — like its date or amount — moves its *shape*,
so a label that used to cover it may no longer apply; re-check it on the labeling
step.

Either way the ledger has changed, so a report that was already filed will no longer
tie out: file it again once the rows are right.

The residual is a few cents and will not go away
-------------------------------------------------

It should not. Statement dates and the reporting period do not line up exactly,
and money is rounded to cents, so a small unexplained remainder is expected and
shown rather than hidden. The verifier allows up to **$100**.

One wrinkle worth knowing: the reference workbook stores floats, so a residual of
``24.45`` can round-trip as ``24.45000000001``. Compare to the cent.

The Assets step stays yellow after I added a house
--------------------------------------------------

The Assets mark tracks the **registry**, not the rows you list: it turns green only
when *every registered account* has a beginning and ending value. A house, a
vehicle, or anything entered with **Add an asset that is not an account** is an
optional extra — it is reported on Part I, but it never moves the mark, because the
app cannot require an asset nobody told it about. The step's own line carries both
numbers — how many accounts are valued, then how many other assets there are — so
the count and the mark agree.

Everything is double-counted
----------------------------

A Part I value entered twice — once by hand, once from a statement that stated a
balance — makes the report's opening or closing too high by that asset. Step 3
lists the period's values with the account each is linked to, so a duplicate shows
as two rows for one account. **Remove the selected asset** drops the extra.

Verify says a transaction is unlabeled
--------------------------------------

The verifier refuses to trust a report with an unlabeled row in scope, because an
unlabeled row contributes nothing and the totals would be silent about it. It
fails even if the report was filed before the row arrived. Re-run **Categorize**,
then file the report again.

I changed a labeling rule and last year's report is different
-------------------------------------------------------------

It should not be. A filed report is an **immutable snapshot**; the engine's job
afterwards is to prove the snapshot still ties out against the ledger, not to
recompute it. Re-filing is what picks up a change.

The same shop appears as two labels
-----------------------------------

Almost always the statement's own text, not the labeling. A shape's key is the
account kind, the sign of the amount, and the **whole** normalised description, so if
the bank wrote the address differently in two exports the rows split:

.. code-block:: text

   GIANT FOOD INC #161 16837 CRABBS BRANCH WAY DERWOOD, MD, US   -> 23 rows
   GIANT FOOD INC #161 16 DERWOOD, MD, US                        -> 6 rows

Two things to do about it, and they are different decisions:

* **label both** — search the merchant's name in the Labels step's filters and every
  shape it makes appears together, so they can be given the same label in one pass.
  This changes nothing about the ledger, and for a report it is enough: two shapes
  with the same label read the same.
* **fix the row** — if the two descriptions *should* have been one, correct the
  description in the Records step. That merges the rows into a single shape, because
  the shape is computed from the row. It changes the ledger, so it is a decision
  about the data — and it is the only way to make the two rows literally one label.

Do **not** expect the engine to guess which payees are "really" the same: deciding
that by fuzzy match is exactly the kind of guess a fiduciary report cannot carry, so
the key is exact on purpose (:doc:`labels`).

``secrets.env`` is refused
--------------------------

.. code-block:: text

   /home/you/.config/guardianship/secrets.env is readable by other users (mode 0644).
     fix it with:  chmod 600 …

A key another local user could read is worth stopping for, so the file is refused
rather than quietly used.

Migrating an existing database
------------------------------

There is nothing to run. A SQLite file is created and brought up to date **when the
application opens it**, by the Alembic migrations in
``providers/sqlite/migrations/`` — the same tool a server store would use, because
there is only one store now.

A file written before the migrations existed already has its tables and no version
stamp, so it is **adopted**: recognised from its shape, stamped at the matching
revision, and then brought forward with the rest. That is how a database in the wild
acquires the two dropped account columns' history — the statement ``format`` field and
then the ``owner`` field, neither of which is a concept any more
(:doc:`statements`).

A shape that cannot be repaired is refused **by name**, naming the column at fault,
rather than left to fail on the next write — see "The database is from an older
version" above.

Where the numbers are checked
-----------------------------

If you want to see the arithmetic rather than the application's word for it, the
test suite is the authority: ``.venv/bin/python -m pytest``. The golden test reads
the 2026 reference workbook and asserts every derived figure against it.
