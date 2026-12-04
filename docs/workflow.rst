The workflow
=============

``gfa`` shows the case as a checklist. The left pane is the steps; the right pane
is the step you are on. Move with the arrow keys, press ``q`` to quit, ``r`` to
re-read the case, and ``Esc`` to abandon a form.

.. list-table::
   :header-rows: 1
   :widths: 8 20 72

   * - Mark
     - Means
     - What to do
   * - ``✔``
     - done
     - nothing
   * - ``◐``
     - started, something missing
     - read the reason at the top of the step
   * - ``○``
     - not started
     - this is usually where you are
   * - ``·``
     - waiting on another step
     - the reason names the step to finish first

There are eleven steps: period → accounts → assets → liabilities → statements →
records → labels → changes → reconcile → report → render. A step is reachable once
the step above it is done — you can always jump around the checklist, and a step
that cannot be done yet says so rather than failing later.

Adding something does **not** walk you forward. Creating a period leaves you on
the period; adding an account leaves you on Accounts; entering a value leaves you
on Assets. Accounts are entered in a batch, and being sent to the next task after
every one means walking back after every one, so the checklist's marks simply
update where you stand: the next step is visibly waiting, and you move when you are
done. The one button that still navigates is the one whose label *says* it goes
somewhere — **Read a balance off a statement**, on Assets, takes you to Statements.

No picker preselects a value for you. Importing a statement, entering an asset, and
adding an account each start with an empty choice and a prompt, and refuse to save
until you pick. That is deliberate: the form's picker hands back its *first* option
when nothing has been chosen, so "no value set" would otherwise mean "the first
account" — and one button press could read a whole statement into the wrong one.
When you are changing something that already exists, though, the picker shows what
it *actually* is; that is the truth about it, not a default.

Three buttons ask a model to do something: **Read it** on Statements (from the
"Read a statement" button, which does the spinning), **Categorize** on Labels, and
**Ask the model to reconcile** on Summary reconciliation. Each is a network round
trip that can take seconds, so the button that started it shows a **loading
indicator** and is **disabled** until the answer comes back. The lock matters as
much as the spinner: a thread worker cannot be cancelled mid-request, so a second
press would leave two calls running. Only one is allowed at a time, and pressing
another says *"still waiting on the last call"*; the status line carries the detail
("asking the model to reconcile …", "reading allychecking2026.csv — part 2 of 3").

Step 1 — Case & period
----------------------

**New period** asks for the five facts the report's cover needs: the case number,
the court, **the ward** (the person the report is about), **the fiduciary** (who
prepares it), and the period's start and end.

Dates take any spelling a statement uses — ``2025-09-16``, ``9/16/2025``. The
period cannot end before it starts.

The checklist opens the most recent case; picking another one here **scopes every
other step to it** — its accounts, values, rows and labels, and nothing from any
other case. Two cases share nothing: a transfer to an account registered in another
case is money *leaving this one*, and a label is that case's label.

Step 2 — Accounts
-----------------

The accounts are what the report is about, and the **label is the identity**: the
name *you* give each one, unique **within the case** — so next year's "Ally
Checking" is a separate account. Everything else is optional — a person who only
knows "my checking account" can leave the rest blank.

**Add account** asks for:

.. list-table::
   :header-rows: 1
   :widths: 22 78

   * - Field
     - What it decides
   * - label
     - the identity — unique, and what the report prints if you give no other name
   * - kind
     - selects which labeling rules apply — ``checking``, ``savings``,
       ``money_market``, ``brokerage``, ``retirement``, ``other``. ``other``
       matches none of them, so it is **never preselected**: choose it deliberately
       when that is the truth about the account.
   * - institution, last four, product name
     - optional; they are only ever printed, never decided on.

The **kind** picker starts empty, with a prompt, and the form refuses to save
until you pick one — because ``other`` matches no rule, so an account that silently
got it would never label anything. Changing an account is different: it opens with
the kind the account actually has.

**The registry is the case's estate.** Every account you register belongs to the
open case and is the ward's — there is no ownership field to set, because you
register only the ward's accounts. That one fact decides the money: a transfer *out*
whose destination **is** an account registered **in this case** — the masked last
four in the memo, e.g. ``Internet transfer to Savings account XXXXXX0202`` — is an
internal movement, so it is a ``transfer`` and is excluded from income and
disbursements. A transfer out to **anything else** — a number no account in this case
claims, or a memo with no account number at all — is **money leaving the case**: an
``expense`` with ``transfer_expense`` set, which counts as a disbursement and is
detailed on the "tx to aj" sheet.

.. warning::

   **The registry has to be complete.** Because every registered account is the
   ward's, a transfer out to one of the ward's accounts you *forgot* to register is
   money leaving the estate, and disbursements come out **too high**. Registering
   *only* the ward's accounts is the answer: the fiduciary's own accounts stay out,
   which is what makes transfers to them payments. On the 2026 case the money
   market account ``0303`` is the one to watch — three $1,000 transfers arrive from
   savings, and they stay internal only while ``0303`` is registered. The Accounts
   step names any destination no account claims, and :doc:`report-and-verify` shows
   the size of the mistake.

The step's buttons are **Add account**, **Change the selected account**, and
**Remove the selected account**; selecting a row opens the editor. A changed label
is a **rename** — the label is the identity, so that is how a typo is fixed.
**Remove** is refused while the account still holds transactions, so a row is never
orphaned; change the label instead if the account is merely misnamed.

The step's own line is *informational, not a warning*: *"3 registered · money
leaving to 0505, 0606 (not registered)"* simply names the transfer destinations no
account claims. Not registering somebody else's account is a legitimate answer; a
destination you *forgot* shows up instead as a residual the wrong size, at the
report step.

Step 3 — Assets
---------------

Part I of the report lists every asset, each with the figure it stood at when the
period began and when it ended. **Add or change an asset** takes the account it
belongs to, what the report should call it, and the two figures.

.. code-block:: text

   beginning value   14,280
   ending value      2,565.61

Figures take what a statement prints: ``$1,234.50``, ``2,565.61``, ``(26.99)``.

A property also states its **mortgage** — who holds it, and what was owed at each
end (the form's ``NAME OF LENDER`` and ``BALANCE OF MORTGAGE`` columns). Leave all
three blank for an asset with no loan against it; the form reads a blank as "no
mortgage" and a ``0.00`` as "a mortgage paid off". The balances are reported beside
the fair market value and **never deducted from it**: the grand totals stay gross,
and a mortgage never touches the Summary.

.. code-block:: text

   lender                        Wells Fargo
   owed at the beginning         12,000.00
   owed at the end               11,400.00

A mortgage balance without a lender is refused — the court would be reading a
figure with no counterparty — and so is a negative balance, and a lender with no
balance at all.

An asset does not have to be an account. **Add an asset that is not an account**
enters a house, a vehicle or a valuation: choose the picker's "not an account"
option — it reads **"(no account — property, vehicles, valuables)"** — and name it,
and it goes on Part I all the same. The picker starts unchosen and the form refuses
to save until you answer, with one of the accounts or *that* option; it does not
quietly decide for you that an asset belongs to the first account. Changing an
existing asset shows where it actually is. The table shows four columns — asset,
backed by, beginning, ending — and prints "no account" for an asset that is not
one.

**Remove the selected asset** drops one. **Read a balance off a statement** goes to
the next step, because a balance usually comes off a statement rather than out of
your head.

Step 4 — Liabilities (Part II)
------------------------------

Part II lists the estate's debts, **other than a mortgage or a lien** — a mortgage
balance belongs beside its property in Part I. A debt is *stated*, not summed: a
card balance is not the net of the rows the engine imported, so it is an input,
like a Part I value.

**Add a liability** asks for the section the form lists it under, what is owed and
to whom, and the balance due:

.. code-block:: text

   section          A. Loans / B. Credit Cards / C. Judgments/Liens / D. Other
   what is owed     Wells Fargo — auto loan 1234
   balance due      4,500.00

The balance is what is *owed*, so it is a positive amount: a negative figure is
refused, and so is the same wording twice under the same section. The section
picker starts unchosen, like every other picker in the application.

**Confirm there are none** is the other answer — and it is an answer. The step
then reads *"none reported — confirmed 2026-10-20"*, and adding a debt later
reopens it. That date is the point of the step: a zero nobody was asked about is
not a finding, so a report whose Part II has no answer says exactly that instead
of printing ``0.00``, and filing refuses it.

Part II is informational. The form says to state indebtedness "but do not deduct
when determining estimated fair market value", and the Summary has no liabilities
line, so these figures never move the reconciliation — only the report's Part II
table, which prints each debt under its section, the section subtotal, and the
total.

Step 5 — Statements imported
----------------------------

**Read a statement** asks for the file and the account it belongs to, and shows you
where the reading will happen:

.. code-block:: text

   Reading with glm-5.3-flash@ollama.com — NOT on this machine. The statement's
   contents will be sent there.

**Choose a file…** opens a file chooser (filtered to ``.csv``, ``.xlsx`` and
``.pdf``) so the path need not be typed; a path can still be typed instead.

The account picker starts empty, with a prompt, and **Read it** refuses until you
choose one; nothing is preselected. That is on purpose — one button press otherwise
reads a whole statement into the first account in the list, which is a mistake you
would be discovering long afterwards.

Nothing is written until the reading passes its checks, and the checks are what
make this step safe to trust:

* **every line accounted for** — a line is either a transaction or is explicitly
  explained. A model cannot quietly drop the row it could not read.
* **every amount is the engine's own parse** of the file's own text, into an exact
  decimal — never a model's arithmetic.
* **a wrong column cannot pass** — for a table the engine reads every row under the
  columns the model named, so a mis-named column shows up as lines that will not
  parse, and the model is told which line.
* **the balance reconciles** when the statement states both ends: opening plus the
  rows must come to the closing figure.

When a reading fails, the app says why, and a failed reading leaves the ledger
exactly as it was. :doc:`statements` covers what happens file by file.

When a reading succeeds, the status names the account the rows went into — *572
rows read, 572 added to Ally Checking* — because the account is the thing most
easily got wrong, and it should be visible at the moment it is got wrong.

Reading the same statement twice is harmless: each row keeps an identity derived
from what it says, so a second import adds nothing.

**Undo the last import** reverses the most recent read. It asks first, naming the
file, the account and the row count — *"allychecking2026.csv went into Ally
Checking — 572 rows. Until the report is filed again it will not tie out."* — then
removes exactly that run's rows and records the reversal in the audit trail. It
says *"there is nothing to undo"* when no statement has been read since the feature
existed. A label is keyed to a row's **shape** rather than to the row, so an undo
does not throw away a review: re-reading the statement lands on the labels you
already have.

.. _step-5-records:

Step 6 — Records
----------------

The ledger rows themselves, and the place a wrong row is fixed. It sits **before**
labeling, because a label is keyed to a row's *shape* — and the description is part
of that shape — so fixing a row belongs before the review, not after.

The table shows the ledger rows with their columns — date, account, amount,
description, type, income class, payee, source — and lets you:

* **filter by any column.** *Filters* opens one field per column; a blank field
  means "do not constrain this one". The active filters are described in the step's
  heading, so nothing is hidden behind a default. *Clear filters* puts everything
  back.
* **change a row.** Select one and press ``Enter`` (or **Change the selected
  record**) to change its date, amount, description, or **which account it is in**
  — that last one is the wrong-account fix, one row at a time. Only what differs is
  sent. A changed date, amount or description is a changed *shape*, so the row's
  label may no longer apply and it may need labeling again; the app says so when it
  happens.
* **add a row by hand** — something no statement shows. A hand-added row is stamped
  ``source=manual``, so it is never mistaken for one that came off a statement, and
  an undo cannot remove it.
* **remove a row**, after a confirmation naming what will go.

Every add, change and remove is written to the audit trail.

What this step is **not**: it does **not** edit a row's *label*. Labels are keyed
to a shape — "all Kohl's are expenses" is the next step's model — and this step is
about the row itself. The type and income class columns are shown here for context,
not for editing.

Step 7 — Labels, by shape
-------------------------

This step reviews the **shapes** the rows make, not the rows: the table has **one
row per shape**, so the ``SHAPE`` column is the shape's key, ``ROWS`` is how many
transactions it covers, and ``SAMPLE`` is one of them. Edit that row and you have
edited *every* transaction of the shape — which is the point of the step, and why
it sits after Records (:doc:`labels` explains what a shape is and what follows from
one).

**Categorize** labels everything not already labeled. A shape that already has a
label is never decided twice, so a second press is cheap and your edits survive.
The ``rules`` labeling is deterministic and offline; if a model is in the chain,
only the rows the rules were not confident about go to it, with a redacted
description.

Working through the list:

* **Only the shaky ones** narrows to the labels below the confidence marker — the
  ones worth a look, and the usual starting point.
* **Filters** opens one field per constraint: type, income class, **account kind**
  (the shape's first field), maximum confidence, **at least this many rows**,
  a word in the sample description, whether you have edited it, and the **order**.
  The active filters are named in the step's heading, so nothing is hidden.
* **order** is either *shakiest first* (the default — where a mistake is most
  likely hiding) or *most rows first* (where one edit changes the most). The
  ``ROWS`` column is what makes the second one useful: a shape covering 88 rows is
  worth more attention than one covering two.
* **Show these rows** leaves for :ref:`the records step <step-5-records>` with the
  filter already set to exactly that shape's rows — so you can read the
  transactions a label is about before deciding the label is right.
* Select a row and press ``Enter`` to edit the label: the type, the income class,
  the payee, the purpose, and whether a transfer out counts as a disbursement. The
  form says how many transactions the shape covers, so what saving will change is
  on screen before you save it.

Your edits are the system of record. Re-running **Categorize** never overwrites
them, because a label is stored against the transaction's shape rather than
recomputed. That is what makes a second pass safe, and why the step's mark only
goes green when *every* row carries a label — which is what the verifier checks
too.

Step 8 — Part IV changes
------------------------

Part IV is the movements the ledger cannot show. Most of it is **calculated for
you**: every **investment** account — a brokerage or a retirement account — has a
value at each end on Part I, and the difference is its change. That is what a
market going up or down looks like in the report, and nobody types it. Cash
accounts get no such line: their movement is already income and disbursements, so
a line for one would count it twice.

**Add a change** enters the rest — a house sold, funds arriving from outside the
estate. It takes a label, an amount (negative if money left the estate), and
optionally **an account it explains**, which *replaces* that account's calculated
line rather than being listed beside it. That last case is the useful one when an
investment's movement is not simply the market: the 2026 Vanguard account is
explained as *"funds transferred in"*, so its net change is not also listed.

.. code-block:: text

   Part IV line                 amount      how it is known
   Vanguard x0404              19,302.43    calculated — ending less beginning
   Real estate sold (662 …)   (15,000.00)   entered
   Funds transferred in        36,000.00    entered, in place of Vanguard's change
   Residual — statement …          24.45    balances the rest

The **residual** is always derived — the engine's sum of whatever the lines leave
unexplained — and is shown, never stored. A residual of a few cents is statement
dates; a large one means a change is missing. This step's mark never blocks
anything: it is where lines are added, and *Summary reconciliation* is what judges
the result.

Step 9 — Summary reconciliation
-------------------------------

The identity the whole report exists to satisfy, on its own screen:

.. code-block:: text

   Fiduciary estate, beginning (Part I)        208,075.00
   Add: income (Part III-A)                     81,700.34
   Deduct: disbursements (Part III-B)         (115,292.24)
   Add/(Deduct): changes in assets (Part IV)    28,770.10
   Summary total                               203,253.20
   Fiduciary estate, ending (Part I)           203,253.20
   Difference (must be 0)                            0.00
   Residual — statement dates / rounding            24.45

Beneath it, the Part IV lines behind that changes figure. The step is **done when
it ties** — the residual is within the tolerance statement dates and rounding can
account for — and **filing requires it**: the report step waits until this one is
green, so a draft is never stored as a filed figure.

`The difference is always 0`: the Part IV total is *defined* as what the identity
needs, so the number that actually says whether the report reconciles is the
**residual**. That is the one to watch.

**Ask the model to reconcile** is the way in when it does not tie. It is shown the
report's figures *and* the categorized rows, and proposes the Part IV lines that
would explain the movement — free amounts, or lines naming an investment's account
— plus any problems it thinks it found (a row that looks mislabeled, a counterparty
nobody registered, a movement nothing accounts for). Nothing is applied by itself:
the proposal opens for review with every line ticked, you untick what you disagree
with and the residual recomputes as you do, and **Apply** writes only the checked
lines. A flagged problem can carry a piece of a description and offer to show you
those rows. The model only ever *proposes*; the engine recomputes every figure, and
the residual is still derived.

.. note::

   A model that reasons can spend its whole reply thinking and never answer; a
   token cap stops the call hanging, and ``model.reasoning_effort: none`` makes it
   answer. See :doc:`troubleshooting`.

Step 10 — Report filed
----------------------

The table shows the whole report, recomputed live from the ledger and the inputs:
Part I at each end, Part II's liabilities (with whether the section was answered),
Part III's income and disbursements, Part IV's changes and residual, and the
Summary's difference. Below it, **filed snapshots** lists what is actually on
file — when each was filed, its digest, whether it reconciles, and its residual.

**File the report** stores the report as an immutable snapshot; a filed year stays
reproducible even if the labeling rules change later. It writes **no file** — the
workbook and the Word document come from Step 11. Filing **requires the Summary to
tie** *and* Part II to have an answer: the engine refuses to store a report whose
residual is outside tolerance, or whose liabilities section nobody answered,
because a snapshot the court reads as true should not be a figure you are still
chasing or a section you never looked at. **Verify** recomputes everything from the
ledger, independently of the code that computed it, and compares. The step refuses
to work until it is reachable — it says what it is waiting on.

.. note::

   The engine never stores a total. Every figure is derived, and this step is
   where you see two independent derivations agree.

Step 11 — Report rendered
-------------------------

**Render** writes the court workbook and the Word document to the case's **output
folder** (``out`` until you choose one; **Choose the output folder…** sets it, and it
is remembered with the case), and then *checks them against the filed snapshot* — so
a document is never handed on unchecked. The table lists what was written.

Once every step shows ``✔``, the report is done.
