Filing and verifying the report
===============================

Step 10 of :doc:`workflow` is where the numbers are settled. Its two buttons are
what settle them.

**File the report**
-------------------

Stores the report as an **immutable snapshot**. A filed year stays reproducible
even if you later change a labeling rule: the snapshot is the record, and the
engine's job afterwards is to prove it still ties out.

The step shows the snapshots on file — one row each, with when it was filed, its
digest, whether it reconciles and its residual — so *filed* is something you can
see, not just a word in the status bar. Filing writes **no** file: the workbook and
the Word document come from Step 11. And the step refuses to file until it is
reachable, naming what it is waiting on — a case that has not had its **Summary
reconciliation** done waits there, because filing requires the Summary to tie and
the engine will not store a report that does not reconcile.

**Ask the model to reconcile**
------------------------------

Step 9 — *Summary reconciliation* — is where the model can be asked to close a
residual. It proposes the Part IV lines that would explain the movement, and flags
the problems it noticed; you review the proposal (each line ticked, untick what you
disagree with), watch the residual recompute, and **Apply** the checked lines. The
model proposes, the engine recomputes, and you decide — nothing is written until
you press Apply.

**Verify**
----------

Recomputes everything from the ledger — income and disbursements summed from the
categorized rows with its own summation, the Part I totals, the changes total, the
Summary and the difference — and compares. It deliberately does **not** call the
code that produced the report: a second derivation is the point, and sharing the
first one would make the check circular.

It fails on any of:

* a transaction in scope with no label;
* a missing snapshot;
* any recomputed figure that disagrees with the filed one, beyond half a cent;
* a residual larger than **$100**.

That residual floor is the one number that is a judgement rather than an identity.
Statement dates and the reporting period do not line up exactly, and figures are
rounded to cents, so the unexplained remainder should be small. A few cents is
statement dates. A large one means something is missing — usually a Part IV change,
or a transfer out that was labeled ``transfer`` because its destination account was
never registered.

The residual is always *derived*. It is never typed, never stored as an input, and
never listed among the changes: it is whatever the explained changes leave
unexplained, and the report shows it.

What the table shows
--------------------

.. list-table::
   :header-rows: 1
   :widths: 16 40 44

   * - Part
     - Line
     - Where it comes from
   * - I
     - assets, beginning and ending
     - the period's values (Step 3); a property's mortgage is printed beside them
       and never deducted
   * - II
     - liabilities, total
     - the case's liability rows (Step 4) — **stated, never deducted**
   * - III
     - income, disbursements
     - the labeled ledger (Steps 5–7)
   * - IV
     - changes
     - the case's change lines (Step 8), the **calculated** investment movements,
       plus the derived residual
   * - Summary
     - difference (must be 0)
     - the identity: beginning + income − disbursements + changes = ending

The Summary is also a step of its own — **Summary reconciliation** — which is where
the identity is presented and where the residual is driven down. Filing
**requires the Summary to tie**, so that step's mark is the last one to turn green
before the report can be stored.

Part II is outside that identity on purpose: the court's form lists debts without
deducting them from the estate, so a liability changes the report's Part II table
and nothing else. Filing does require the section to have an **answer** — a stated
debt, or a dated "none" — because a zero nobody was asked about is not a finding.

One thing to know about the difference: it is **always 0**. The Part IV total is
*defined* as what the identity needs, so the figure that actually says whether the
report reconciles is the **residual** — the part of the movement no line explains.
A residual within tolerance is statement dates and rounding; one that is not means
something is missing.

Rendering
---------

Step 11 writes the artifacts — the court workbook and the Word document — to the
case's output folder (``out`` until you choose one with **Choose the output
folder…**, which is remembered with the case), and then checks them against the
snapshot
they came from: every value in the workbook and the document is compared with the
filed report, to half a cent. A court document is therefore never handed on
unchecked; if the check fails, the app says which value was wrong.

When something does not tie out
-------------------------------

**Disbursements far too low, and the residual enormous.** The classic mistake: a
transfer to the ward's account that was labeled ``transfer`` because the account
was never registered. It is not a disbursement, so it drops out of Part III and
lands in the residual instead. Register the account under **Accounts**, then
re-run **Categorize** — the label is keyed to the transaction's shape, so the row
will not necessarily re-label itself. Fix the label by hand in Step 7 if it does
not.

**A residual of a few cents that will not go away.** That is statement dates and
rounding, and it is meant to be there. The reference workbook stores floats, so
``24.45`` can round-trip as ``24.45000000001``; the engine compares to the cent.

**The differences do not add up.** Check Step 3: the Part I beginning and ending
figures are the inputs everything else is checked against, and every one of them
must be there.
