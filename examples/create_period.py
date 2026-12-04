#!/usr/bin/env python3
"""Create a reporting period and its Part I asset values, from a script.

This is the scripted equivalent of the CLI::

    gfa period add --case … --court … --subject … --filer … --start … --end …
    gfa period asset <id> --category … --beginning … --ending …

Use it when you would rather keep the case details in a file than in your shell
history. Run it with the same settings the CLI uses, for example a local SQLite
file::

    GFA_STORAGE=sqlite DATABASE_URL="sqlite:///guardianship.sqlite3" \
        python examples/create_period.py

See the user guide: ``docs/workflow.rst`` (Step 1).
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from guardianship_fiduciary_accounting.app import App
from guardianship_fiduciary_accounting.settings import Settings

# --- edit for your case ------------------------------------------------------
PERIOD = dict(
    case_number="C-00-FM-00-000000",
    court="Example County, MD",
    subject_name="Jordan Example",
    filer_name="Alex Example",
    start_date=date(2025, 9, 16),
    end_date=date(2026, 9, 16),
)

# (category, beginning, ending) — from the statements and the prior year's report.
# The category names the Part I row.
ASSETS = [
    ("A. Real estate — 662 Example St, Anytown WI", "15000", "0"),
    ("B. Cash — Ally x0101 (checking)", "14280", "2565.61"),
    ("B. Cash — Ally x0202 (savings)", "10781", "5945.51"),
    ("C. Brokerage — Vanguard x0404 (VMFXX)", "73749", "93051.43"),
    ("D. Retirement — Fidelity (Rollover IRA + Example ESOP)", "94265", "101690.65"),
]
# ----------------------------------------------------------------------------


def main() -> int:
    with App(Settings.from_env()) as app:
        period = app.add_period(**PERIOD)
        for category, beginning, ending in ASSETS:
            app.add_asset_value(period.id, category=category,
                                beginning=Decimal(beginning),
                                ending=Decimal(ending))
    print("created period %s  (open `gfa` and pick it under Case & period)"
          % period.id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
