Getting started
===============

This page takes you from nothing to an open case, using a local SQLite file (no
database server). The next page, :doc:`workflow`, walks the whole reporting task.

Requirements
------------

* Python 3.10 or newer.
* `uv <https://docs.astral.sh/uv/>`_ (recommended) — or plain ``pip``.

Install
-------

The application needs the ``tui`` extra, and reading a statement needs the readers
for the files your bank produces:

.. code-block:: console

   $ uv venv
   $ uv pip install -e ".[tui,statements]"

``statements`` is ``xlsx`` + ``pdf``. A plain CSV needs neither, so you can install
just what you need — extras are additive, e.g. ``".[tui,xlsx,pdf]"``.

.. list-table::
   :header-rows: 1
   :widths: 22 78

   * - Extra
     - Adds
   * - ``tui``
     - ``textual`` — **the application**. Without it, ``gfa`` cannot open.
   * - ``xlsx``
     - ``openpyxl``, to read a spreadsheet export.
   * - ``pdf``
     - ``pypdf``, to read the text of a PDF.
   * - ``statements``
     - Both readers at once.
   * - ``render-python``
     - ``python-docx`` + ``odfpy``, to render the ``.docx`` and ``.ods``.
   * - ``api``
     - FastAPI + uvicorn, for the optional HTTP API.
   * - ``docs``
     - Sphinx, to build this documentation.
   * - ``dev``
     - ``pytest`` + ``httpx``, to run the test suite.

The store
---------

There is **one** store: a local **SQLite** file, ``guardianship.sqlite3``, in the
directory you run from. Nothing to install, no server. To put it somewhere else,
set ``DATABASE_URL``:

.. code-block:: console

   $ export DATABASE_URL="sqlite:///guardianship.sqlite3"   # optional

An absolute path needs four slashes — ``sqlite:////home/you/guardianship.sqlite3``.
A URL of any other scheme is refused by name, not quietly replaced by a local file:

.. code-block:: text

   only SQLite is supported: 'postgresql://x/y' is not a sqlite: URL. Set
   DATABASE_URL to a file, e.g. sqlite:///guardianship.sqlite3 (an absolute path
   needs four slashes).

There is no migration command and no database server to run. The file is created on
first use, and an existing one is brought up to date when the application opens it
(:doc:`troubleshooting`). :doc:`configuration` has the settings in full.

Tell it where the model is
--------------------------

Reading a statement is a model call, so ``gfa`` needs to know which endpoint to
use. It defaults to a **local** one — ``http://localhost:11434/v1``, which is
Ollama on your machine — and nothing leaves the machine there.

To use somewhere else, two files under ``~/.config/guardianship`` (or
``$GFA_CONFIG_DIR``):

.. code-block:: console

   $ cat ~/.config/guardianship/config.yaml
   providers:
   - rules
   - llm
   model:
     url: https://ollama.com/v1
     name: glm-5.3-flash
     allow_remote: true

   $ chmod 600 ~/.config/guardianship/secrets.env
   $ cat ~/.config/guardianship/secrets.env
   GFA_AI_API_KEY=...

``allow_remote`` is the consent that matters: a statement's **contents** are case
data, and without it ``gfa`` refuses to send them off the machine. Turning it on
is a deliberate choice; leaving it out keeps everything local.
:doc:`configuration` has the whole picture.

Open the case
-------------

.. code-block:: console

   $ gfa

The application opens on the case's checklist:

.. code-block:: text

   ✔  Case & period                      0 of 11 done — next: Case & period
   ○  Accounts
   ·  Assets
   ·  Liabilities (Part II)
   ·  Statements imported
   ·  Records
   ·  Labels, by shape
   ·  Part IV changes
   ·  Summary reconciliation
   ·  Report filed
   ·  Report rendered

Move with the arrow keys to see any step, and press ``r`` to re-read the case.
Everything the app offers is a menu — there is no command to remember. From here,
go to :doc:`workflow`.
