Labels and shapes
=================

Everything the engine does rests on one repeated act: **look at a row, decide what
it is, and write that decision down against the *shape* of the row** — so that
neither you nor a model is ever asked about it again.

Almost every behaviour that surprises people follows from those two ideas:

* why one edit can change a hundred rows;
* why a model is asked about some rows and not others;
* why a row can *stop* having a label after you correct it.

A label
-------

A **label** is the engine's decision about a transaction.

.. list-table::
   :header-rows: 1
   :widths: 22 78

   * - Field
     - What it says
   * - ``type``
     - ``income`` · ``expense`` · ``transfer`` · ``none``. ``transfer`` is a
       movement between the estate's own accounts, excluded from income *and*
       disbursements; ``none`` is internal activity to exclude outright (a
       reinvestment or a sweep).
   * - ``income_class``
     - for income only: ``check``, ``interest``, ``pension``, ``refund``,
       ``reimbursement``, ``social security``, ``dividend``, ``capital gain``,
       ``flp``, ``other``.
   * - ``transfer_expense``
     - a transfer *out* to a destination the registry does not claim — money
       leaving the estate, counted as a disbursement.
   * - ``payee``, ``purpose``
     - what it was, for the report and for you.
   * - ``provenance``
     - who closed it: ``rule``, ``provider``, or ``human``.
   * - ``confidence``
     - how sure that decider was: 0 to 1. See `the escalation threshold`_ — this
       field is a *pipeline input*, not just a note.
   * - ``rationale``
     - why, in the decider's own words.

The report is built from nothing else. Part III, the changes, the ``tx to aj``
detail sheet — all of it is derived from labels. Nothing consults the rules or a
model when the report is computed.

**Labels are live.** There is no approval gate and nothing is frozen: you can
change any label at any time, and you look at them only when you choose to
(:doc:`categorizing`).

Label, or decision?
~~~~~~~~~~~~~~~~~~~

Both words are the same thing at two layers, and the difference between them is
worth knowing because it is what makes the engine's arithmetic trustworthy:

* the **screen** says *label* — the *Labels, by shape* step, and the marks and
  counts beside it;
* the **store** says *decision* — the ``decisions`` table, keyed by the shape.

A classification only exists as a label once it has been **written down against a
shape**, and that writing-down is what closes the question: from then on no
provider is ever asked about that shape again. So *decision* does not mean "a person
decided" — it means **"the question is closed, and ``provenance`` records who closed
it."** A rule closing it is just as much a decision as you closing it, and the audit
trail keeps the difference.

A shape
-------

A **shape** is the key a label is filed under. It is computed from three things —
and it is the *only* three:

.. code-block:: text

   account kind  |  sign of the amount  |  normalised description

.. list-table::
   :header-rows: 1
   :widths: 34 14 52

   * - Is this in the shape?
     - ?
     - What it means
   * - the account's **kind** (checking, savings, brokerage…)
     - **yes**
     - ``Interest Paid`` on a checking account and on a savings account are two
       shapes. On two *checking* accounts it is one.
   * - the account itself — its label, its last four
     - no
     - Two accounts of the same kind share shapes.
   * - the **sign** of the amount
     - **yes**
     - ``+10`` and ``-10`` with the same description are two shapes.
   * - the **size** of the amount
     - no
     - ``+0.29`` and ``+5,000`` with the same description are one shape — which is
       right, because both are interest.
   * - the description, upper-cased and whitespace-collapsed
     - **yes**
     - Case and extra spaces do not matter. **Digits do.**

Worked example — one shop, two shapes
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The reference case's own statements show it. These two are the same shop, the same
branch, and the same store number, and they are **two shapes**:

.. code-block:: text

   GIANT FOOD INC #161 16837 CRABBS BRANCH WAY DERWOOD, MD, US   -> one shape, 23 rows
   GIANT FOOD INC #161 16 DERWOOD, MD, US                        -> another, 6 rows

The bank wrote the address differently in two of its own exports, and the whole
description is in the key — so the rows split. This is worth knowing before you
work through the list: **the digits are not the cause.** A different branch number
would also split a shape, but so does a stray ``WAY``, a trailing ``, US``, or a
second space — the key is *exact*, deliberately, because the alternative is deciding
by fuzzy match which payees are "really" the same, and that is the kind of guess a
fiduciary report cannot carry.

Two ways to deal with it, both of which keep the key honest:

* **filter by the merchant** — ``Filters`` → *sample description contains* →
  ``GIANT`` shows every shape that shop makes, together, with the rows each one
  covers, so you can label them consistently in one pass;
* or **fix the row** — if two descriptions should have been one, the record's
  description is editable in Records, and correcting it there merges the rows into
  one shape (:doc:`workflow`, step 5). That is the only way to truly merge two
  shapes, and it changes the ledger, so it is a decision about the data rather than
  about the label.

And the compression is still what makes the whole thing cheap: measured on the
reference case, **630 rows came to 162 shapes** — about four rows per label, one
shape covering 88 of them. The shape is local and precise. What is *sent* to a model
is neither: account numbers and SSNs are masked on the way out (see `What a model is
sent`_).

What follows from a shape
~~~~~~~~~~~~~~~~~~~~~~~~~

1. **One label covers every row of its shape.** Label it once and you have labelled
   all of them — the report prints 88 rows and reads one decision.
2. **Editing a label edits the shape.** Making one branch's row an expense makes
   every row of that shape an expense. That is right for *"all of these are
   expenses"* and means a single row cannot yet disagree with its shape-mates — the
   shape, not the row, is the unit you can disagree with.
3. **A row's shape moves when you change the row.** Edit its description, flip the
   sign of its amount, or move it to an account of a different **kind**, and it
   becomes a shape nobody has decided — so it shows up as unlabeled until you
   categorize again. This is exactly why the **Records** step comes *before*
   labeling: fix the rows, then label the shapes they make.
4. **Moving a row between two accounts of the same kind changes nothing** about its
   label. The kind is in the key; the account is not.
5. **``ROWS`` is how much one edit moves.** A shape covering 88 rows carries eighty-eight
   transactions on one decision, which is why the review sorts and filters by it —
   *what one edit would move* is the useful way to choose what to look at first.

The determinism contract
------------------------

Three promises, all of them resting on the shape:

* **Nothing is decided twice.** Categorizing checks the shape first; a known shape
  is never put to a provider again. That is why the second run is instant and why a
  model sees a shape once rather than every row of it.
* **Your edits survive.** An edited label is stored under the same shape, so
  re-running never overwrites the review you did.
* **Every row must carry one.** The verifier walks the rows, computes each row's
  shape, and requires a decision to exist for it. A report with an unlabeled row in
  scope is refused, because an unlabeled row contributes nothing and the totals
  would be quiet about it (:doc:`report-and-verify`).

Chaining a model in: rules first, the tail to AI
------------------------------------------------

Providers are a **chain**, not a choice:

.. code-block:: text

   rules  ──►  (not confident enough)  ──►  llm
     │                                        │
     └──── confident ──── accepted            └── the last one is the backstop

* Each provider is offered the rows still unresolved.
* A **non-final** provider's answer is accepted only at or above the escalation
  threshold (0.8 by default); below it, the row moves on.
* The **last** provider is the backstop: its answer is taken whatever its
  confidence.
* A provider that returns nothing for a row passes it on.
* If nothing resolves it, the row is recorded as ``type=none``, confidence ``0.0``,
  rationale *"no provider produced a confident label"*. Read that as **a to-do, not
  an answer**: it is excluded from the report, and the residual is what tells you it
  happened.

``rules`` — deterministic, offline, free
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The default, and it is where most labels come from: the transfer rules (a
destination the registry claims is internal; anything else is money leaving), income
(interest, Social Security, pension, eCheck deposits, ATM fee reimbursement, Amazon
refunds, the FLP distribution), Vanguard's dividend, capital gain, transfer and
internal sweep, and three fallbacks for everything else — an unrecognised
withdrawal, deposit or brokerage row.

``llm`` — any OpenAI-compatible endpoint
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Consulted only on the tail: rows no earlier provider was confident about, and only
for a shape nobody has decided. It is given the estate's **account roster** so it
can tell a movement to one of the ward's accounts at another bank from a real
payment.

What a model is sent
~~~~~~~~~~~~~~~~~~~~~

A **redacted** description — account numbers and SSNs masked — plus the amount, the
account's kind, and the roster. Note the deliberate asymmetry with the shape: **the
key keeps the digits, the egress does not.**

.. note::

   Labeling sends a redacted description. Reading a statement (Step 5 of
   :doc:`workflow`) sends the statement's *contents*. Same endpoint setting, two
   very different disclosures — and it is the reading that requires
   ``allow_remote``.

.. _the escalation threshold:

The escalation threshold, and the trap in it
--------------------------------------------

The threshold is one number, and it decides what leaves your machine.

The trap is that ``confidence`` answers two different questions at once: *how sure
am I of this category* and *how sure am I of this payee*. The shipped
``unrecognized withdrawal`` fallback carries **0.50** — it is entirely sure the row
is an **expense**, and merely does not know who was paid. Anything below the
threshold escalates, so with the shipped defaults **every unrecognised withdrawal is
put to the model** — asking it to confirm that a payment is a payment. On the
reference case that is **137 of its 162 labels, covering 519 of its 630 rows**: most
of the year, for an answer the rules already had.

You have two levers, and they do different things:

.. list-table::
   :header-rows: 1
   :widths: 26 74

   * - Lever
     - Effect
   * - **Narrow the chain** — ``providers: [rules]``
     - Nothing escalates at all. The rules' fallbacks stand. Cheaper, nothing
       leaves the machine, and the fallbacks are right about the *category* — just
       not about the payee.
   * - **Raise the fallbacks' confidence**
     - Keeps the model for rows that are genuinely ambiguous — an unrecognised
       *deposit*, where the real question is income, refund or transfer — and stops
       sending it payments it can only agree with.

To see what a chain would escalate, press **Categorize** on the *Labels, by shape*
step and read the line it prints:

.. code-block:: text

   scanned 630, newly labeled 630 · 137 labels below 0.80

That last figure is the labels sitting below the threshold — exactly what **Only the
shaky ones** then shows you, and the shapes to work through. Ordering them *most
rows first* puts the ones an edit moves most at the top (:doc:`categorizing`).

Set the threshold itself with ``GFA_ESCALATE_BELOW`` when a chain has a provider
that is confident but not *that* confident; raising it escalates more, lowering it
escalates less.

.. note::

   Two thresholds look alike and are not: ``GFA_ESCALATE_BELOW`` decides what moves
   on to the next provider, while the *low confidence* marker — 0.8 — decides what
   the Labels step flags as worth your attention. They share a default value and
   nothing else.

Configuring the chain
---------------------

.. code-block:: yaml

   # ~/.config/guardianship/config.yaml
   providers:
   - rules
   - llm

``GFA_PROVIDERS=rules,llm`` overrides it for one shell. The names come from the
``gfa.categorizers`` entry point, so a third-party provider is discovered the same
way the built-ins are; ``ollama`` is a name alias for ``llm``. The endpoint, the
key and the timeouts are the settings :doc:`configuration` describes — and they
default to a model on **this machine**, so nothing leaves it until you point the URL
somewhere else.

Working through the labels
--------------------------

Reviewing, filtering and editing them is :doc:`categorizing` — which is also where
the *by shape* part lives: **filtering** by the kind, by how many rows a shape
covers, and by type or class; **ordering** by confidence or by impact; and **Show
these rows**, which leaves that step for Records with the rows behind the selected
shape already filtered to exactly those.
