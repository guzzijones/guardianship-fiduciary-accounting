Verification
============

The gate that makes the report trustworthy. It **recomputes** the figures from the
categorized ledger with its own summation — deliberately *not* by calling
:doc:`compute`, because sharing the code would make the verification circular.
It then requires the report's internal identities to hold, the residual to stay
within tolerance, and **every transaction in scope to carry a label**.

Each assertion is a :class:`~guardianship_fiduciary_accounting.verify.Check`; the
whole run is a
:class:`~guardianship_fiduciary_accounting.verify.VerificationResult`, whose
``ok`` is true only when every check passes. No golden totals: every expectation is
derived from the data.

* :func:`~guardianship_fiduciary_accounting.verify.check_coverage` — every
  transaction is labeled.
* :func:`~guardianship_fiduciary_accounting.verify.check_report` — the independent
  recompute, and the report's identities.
* :func:`~guardianship_fiduciary_accounting.verify.check_render` — the artifacts
  match the snapshot they came from.

.. automodule:: guardianship_fiduciary_accounting.verify
   :members:
   :undoc-members:
   :show-inheritance:
