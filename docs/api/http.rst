The HTTP API
============

A thin `FastAPI <https://fastapi.tiangolo.com/>`_ adapter over
:class:`~guardianship_fiduciary_accounting.app.App`. Every route maps a request
onto an existing use case and back; **no behaviour lives here**, so the API and the
terminal application cannot drift apart. The Pydantic models are the single schema
— served at ``/openapi.json`` — from which a client's types can be generated.

Nothing bundled consumes it: it is the **seam** for a script or a browser front
end. It needs the optional ``api`` extra::

    pip install -e ".[api]"

The routes are ``GET /meta``, ``GET /counts``, ``POST /categorize``,
``GET /labels``, ``GET /labels/{reference}``, ``PATCH /labels/{reference}`` — the
same list, filter and edit use cases the application calls.

.. automodule:: guardianship_fiduciary_accounting.api
   :members: create_app, Meta, CategorizationOut, LabelOut, DecisionOut, LabelEditIn, RunSummaryOut, CountsOut, LOCAL_DEV_ORIGINS
   :undoc-members:
   :show-inheritance:
