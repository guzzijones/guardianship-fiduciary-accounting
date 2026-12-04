The terminal application
========================

``gfa`` — the application itself. It *is* the product: a checklist on the left, a
screen for the step you are on, and no command line to learn. Everything that
decides anything lives in :doc:`workflow` (what is done) and
:class:`~guardianship_fiduciary_accounting.app.App` (what to do); what is left here
is translation — form values into the arguments a use case takes, and results back
onto the screen.

The **translators** are pure and tested on their own: they turn the text a form
holds into the exact values the engine takes (a ``Decimal`` amount, a ``date``, an
:class:`~guardianship_fiduciary_accounting.app.LabelFilter`), refusing what cannot
be read rather than guessing.

``textual`` is the optional ``tui`` extra.

The entry point and screens
---------------------------

.. automodule:: guardianship_fiduciary_accounting.application
   :members: main, run_app, Workbench, TableRow, step_rows, progress_line, mark_for, period_values, account_values, change_line, remote_notice
   :undoc-members:
   :show-inheritance:

The reusable translators
------------------------

.. automodule:: guardianship_fiduciary_accounting.tui
   :members: money, day, optional_money, optional_day, edit_from, filter_from, optional_rows, record_filter_from, describe_filter, describe_record_filter, record_edit_from, EditLabel, Filters
   :undoc-members:
   :show-inheritance:
