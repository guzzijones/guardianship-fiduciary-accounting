The application layer
=====================

:class:`~guardianship_fiduciary_accounting.app.App` is the one place that turns
:class:`~guardianship_fiduciary_accounting.settings.Settings` into behaviour. Every
surface — the terminal application, the HTTP API, a script — is a thin adapter over
it, so a rule, a filter or a default is decided in exactly one place and the
surfaces cannot drift apart.

The types beside it are the **vocabulary** of that layer: the filter and edit
values a screen's form and an HTTP request body both map onto, and the small
results a use case returns. They are plain values (frozen dataclasses), which is
what lets "what a filter means" be tested without a database or a terminal.

.. automodule:: guardianship_fiduciary_accounting.app
   :members: App, LabelFilter, LabelEdit, AccountEdit, RecordFilter, RecordItem, RecordEdit, ImportOutcome, ImportRecord, RenderOutcome
   :undoc-members:
   :show-inheritance:

Row and label formatting
------------------------

The terminal application and any future client show a ledger row and a label the
same way; the columns and the row tuples live in one module so the two cannot
disagree about what a row looks like.

.. automodule:: guardianship_fiduciary_accounting.listing
   :members:
   :undoc-members:
