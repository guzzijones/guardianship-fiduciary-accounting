The workflow (the checklist)
============================

The case as **data**: which steps are done, which are blocked and on what, and
which is next. The terminal application *is* a rendering of this — the rules live
here, pure and over domain objects, so the dependencies are unit-tested without a
terminal.

:func:`checklist` turns
:class:`~guardianship_fiduciary_accounting.workflow.Facts` (the stored state) into
a tuple of :class:`~guardianship_fiduciary_accounting.workflow.Step` values, in
order. A step is :class:`State.DONE <guardianship_fiduciary_accounting.workflow.State>`
when there is enough to move on — never "this is correct", which is :doc:`verify`'s
job — and workable steps (``DONE``/``PARTIAL``) let the next one start, so a step
that cannot proceed says so rather than trapping you later.

.. automodule:: guardianship_fiduciary_accounting.workflow
   :members:
   :undoc-members:
   :show-inheritance:
