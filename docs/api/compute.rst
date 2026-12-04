Computing the report
====================

The Annual Fiduciary Report, derived from the categorized ledger and the
statement inputs. **Every figure is computed; none is hard-coded.** Money is a
:class:`~decimal.Decimal`, and the whole design is arranged so the Summary must
reconcile — a residual line carries only statement-date and rounding differences,
and it must stay within tolerance.

This package is ORM-free: the caller supplies a list of categorized
:class:`~guardianship_fiduciary_accounting.compute.LedgerEntry` values and the
period's inputs, and gets a :class:`~guardianship_fiduciary_accounting.compute.Report`
back. That keeps it testable without a database and lets the verifier re-derive
the same figures independently.

The stages are:

* **Parts I, III and IV** (:mod:`~guardianship_fiduciary_accounting.compute.parts`)
  — assets, income/disbursements, and the changes in assets.
* **The Summary** (:mod:`~guardianship_fiduciary_accounting.compute.summary`) —
  the identity the report must satisfy.
* **Reconciliation** (:mod:`~guardianship_fiduciary_accounting.compute.reconcile`)
  — the required changes, the residual, and its tolerance.
* **Calculated changes** (:mod:`~guardianship_fiduciary_accounting.compute.candidates`)
  — the Part IV lines the engine can derive itself.
* **A proposal** (:mod:`~guardianship_fiduciary_accounting.compute.propose`) — a
  model's suggested lines and the problems it noticed, **recomputed here** and
  never trusted as figures.

.. automodule:: guardianship_fiduciary_accounting.compute
   :members:
   :undoc-members:
   :show-inheritance:
