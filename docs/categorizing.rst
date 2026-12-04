Labeling transactions
=====================

Working through the labels — worst first — and fixing the ones that are wrong.

The ideas underneath are in :doc:`labels`: what a **label** is, what a **shape** is,
and how a model gets chained in behind the rules. This page is the doing.

Categorize
----------

The **Categorize** button labels everything not already labeled. It is safe to press
whenever you like: a shape that already has a decision is never put to a provider
again, so a second press reports what it knows and looks only at what is new. Your
edits are not revisited (:doc:`labels`).

The status line reports the run:

.. code-block:: text

   scanned 630, newly labeled 630 · 137 labels below 0.80

*scanned* is the rows in scope. *newly labeled* is the rows that gained a label
**this run** — a second press reports ``0``, because a shape is never decided twice.
The last figure is how many **labels** sit below the marker *right now*, which is
exactly what **Only the shaky ones** will show you.

It is deliberately the standing figure rather than this run's own: this run's would
read ``0`` on a second press, which looks like all-clear while 137 labels are still
shaky. Two different counts, and the one on screen is the one the filter agrees
with.

What the table shows
--------------------

**One row per shape**, not per transaction — which is why this step is the review:

.. list-table::
   :header-rows: 1
   :widths: 18 82

   * - Column
     - What it is
   * - ``SHAPE``
     - the shape's key, short enough to read and quote — and what you can paste into
       the Records step's *shape* filter
   * - ``TYPE``, ``INCOME_CLASS``
     - the label itself
   * - ``CONF``
     - how sure the decider was
   * - ``ROWS``, ``TOTAL``
     - how many transactions this shape covers, and what they come to — **how much
       one edit here changes**
   * - ``SOURCE``
     - ``rule`` / ``provider``, or ``edited`` when a person has touched it
   * - ``SAMPLE``
     - one of the rows, so you can see what is being decided

The step's line says both counts — *162 labels · 630 of 630 rows decided* — because
each hides the other: the labels are how long the review is, the rows are how much
of the ledger stands behind it.

Everything is shown by default, and the filters in force are named in the step's
heading: a fiduciary tool should not hide rows behind a filter you have forgotten
about.

Filtering and ordering
----------------------

* **Filters** opens one field per constraint — type, income class, **account kind**
  (the shape's first field, so this narrows to one kind of account), maximum
  confidence, **at least this many rows**, a word in the sample description, "only
  the ones you have edited", and the **order**.
* **order** is either *shakiest first* — the default, and the reviewing order,
  because that is where a mistake is most likely hiding — or *most rows first*,
  which is the working order: a shape covering 88 rows is worth more attention than
  one covering two.
* **Only the shaky ones** is the one-key version of the confidence filter:
  everything at or below the marker. This is where you work from.
* **Clear filters** puts everything back.

Sorting by rows and filtering by *at least N rows* are the same idea from two
directions: **show me what one edit would move**.

Editing a label
---------------

Select a row and press ``Enter``: the type, the income class, the payee, the
purpose, and whether a transfer out counts as a disbursement. The form tells you how
many transactions the shape covers before you save, so the size of what you are
about to change is on screen.

**Only the fields you actually change are recorded**, so opening a label and saving
it untouched writes nothing — no false *"edited by"* in the audit trail. What you
save is attributed to you, and the ``SOURCE`` column then reads ``edited``.

The edit applies to the **shape** — every row under it, not just the one you were
looking at. That is usually exactly what you want; if a single row needs to differ
from its shape-mates, fix the *row* instead (its description, its account) so it
becomes a shape of its own, in :doc:`workflow`'s Records step.

Seeing the rows behind a shape
------------------------------

**Show these rows** leaves for the Records step with the filter already set to that
shape's rows — nothing else. It is how you check a label against what it claims
before deciding it is right: the table saying *88 transactions* should not be
something you have to take on faith.

Getting back is the usual navigation — the shape filter is a field in the Records
step's *Filters* form, so it is visible there among the other constraints, and
**Clear filters** there widens the list again. The value it holds is the ``SHAPE``
you came from, and a *prefix* of it is enough: the twelve characters the table shows
are what you would paste if you typed it by hand.

When the mark goes green
------------------------

The step's mark turns green when **every row** carries a label. That is not
decoration: the verifier refuses to trust a report with an unlabeled row in scope,
because an unlabeled row contributes nothing and the totals would be quiet about it
(:doc:`report-and-verify`).

A practical pass
----------------

#. Press **Categorize**.
#. Press **Only the shaky ones**.
#. Work down the list, editing what is wrong. The worst are at the top.
#. For the ones covering many rows, press **Show these rows** and read a few of
   them before you decide — that is what the label is claiming.
#. For a shop whose statement text varies, search its name: every shape it makes
   appears together, and you can label them all in one pass (:doc:`labels`).
#. Press **Clear filters** and run **Categorize** again if you want to see what is
   left — new shapes often appear from the rows you just corrected.
#. File the report and press **Verify**.

If a row ends up as ``type none`` with confidence ``0.00`` and the rationale *"no
provider produced a confident label"*, treat it as **a to-do, not an answer**: it is
excluded from the report. Either decide it yourself, or fix the row it came from —
and the residual will tell you that something is missing if you do neither.
