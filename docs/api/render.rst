Rendering the report
====================

A **backend** turns an immutable
:class:`~guardianship_fiduciary_accounting.domain.ReportSnapshot` into the court's
artifacts — the workbook (``.ods``) and the document (``.docx``). The default
backend is pure Python (``odfpy`` + ``python-docx``); an optional
LibreOffice/UNO backend is planned for the one thing pure Python cannot reproduce
faithfully — native ODS DataPilot pivot tables.

The contract the verifier cares about: **every figure in the snapshot must appear
in the rendered artifact with the same value**, so the readers
(:func:`~guardianship_fiduciary_accounting.render.read_workbook_figures`,
:func:`~guardianship_fiduciary_accounting.render.read_document_figures`) invert
what the backend wrote and the gate compares the two.

A backend **refuses an existing target** unless overwriting is asked for
(:class:`~guardianship_fiduciary_accounting.render.OutputExistsError`), so a render
can never silently replace a file the case did not write.

The declarative template
------------------------

The jurisdiction's form, figure map, and sheet/pivot spec are **data**
(``templates/md-guardianship-annual/``), loaded through
:func:`~guardianship_fiduciary_accounting.render.load_template`, so a new year or
jurisdiction is configuration rather than code.

.. automodule:: guardianship_fiduciary_accounting.render
   :members:
   :undoc-members:
   :show-inheritance:
