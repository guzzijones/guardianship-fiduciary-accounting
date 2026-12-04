"""Sphinx configuration for the guardianship-fiduciary-accounting documentation.

The site has two halves — the **user guide** (the pages at the top of ``docs/``)
and the **API reference** (``docs/api/``, generated from the source).

Build it locally with::

    uv pip install -e ".[docs,api,render-python,tui,statements]"
    sphinx-build -W -b html docs docs/_build/html   # -> docs/_build/html/index.html

The API reference is generated with ``sphinx.ext.autodoc``, so the package and the
modules the reference touches must be **importable** at build time. The extras are
listed in the install line above; anything still missing is mocked (below), so a
docs-only install builds the guide and leaves the reference's optional types as
placeholders rather than failing the build.
"""

from __future__ import annotations

import importlib.util
import os
import sys

# Make the source tree importable even when the package is not installed (which is
# how readthedocs and a bare `sphinx-build` run).
sys.path.insert(0, os.path.abspath("../src"))

project = "Guardianship Fiduciary Accounting"
author = "guardianship-fiduciary-accounting contributors"
copyright = "2026, guardianship-fiduciary-accounting contributors"

try:  # prefer the packaged version; fall back if the package is not installed
    from guardianship_fiduciary_accounting import __version__ as release
except ImportError:
    release = "0.1.0"

version = ".".join(release.split(".")[:2])

# The modules the API reference imports but that live in an **extra**. autodoc can
# only document a module it can import, so a missing one is mocked rather than
# failing the build: a docs-only install still produces the guide, and the
# reference degrades instead of disappearing. Everything core (SQLAlchemy, Alembic,
# PyYAML) is a real dependency and is deliberately **not** in this list — if it is
# missing, the package cannot be imported at all and that should fail loudly.
OPTIONAL_IMPORTS = (
    "textual", "textual_fspicker",   # the `tui` extra
    "fastapi", "pydantic",           # the `api` extra
    "openpyxl", "pypdf",             # the `statements` extra (xlsx + pdf)
    "docx", "odf",                   # the `render-python` extra
)
autodoc_mock_imports = [
    module for module in OPTIONAL_IMPORTS
    if importlib.util.find_spec(module) is None
]

extensions: list[str] = [
    "sphinx.ext.autodoc",
    "sphinx.ext.viewcode",
]

# How a documented object's signature and members are shown. `bysource` keeps the
# members in the order the module defines them, which matches how the code reads.
autodoc_default_options = {
    "members": True,
    "show-inheritance": True,
    "member-order": "bysource",
}
# Short names (`App`, not `guardianship_fiduciary_accounting.app.App`) — the module
# each page covers is already the page's subject.
add_module_names = False
# Do not borrow an inherited docstring: an override with none of its own (a
# Textual `compose`, say) would otherwise be documented with the framework's RST,
# which is not ours to fix and can be invalid here.
autodoc_inherit_docstrings = False
viewcode_follow_imported_members = False

templates_path: list[str] = []
html_static_path: list[str] = []
exclude_patterns = ["_build", "Thumbs.db", ".DS_Store"]

html_theme = "alabaster"
html_title = "Guardianship Fiduciary Accounting"
