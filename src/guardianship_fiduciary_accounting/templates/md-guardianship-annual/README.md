# Template — Maryland annual guardianship / fiduciary accounting

Declarative spec for one jurisdiction's **Annual Fiduciary Report**. The engine
(`compute/`, `render/`, `verify/`) reads this so a new year or a second
jurisdiction is configuration, not code (see `PLAN.md` phase 7).

| File | Defines |
|---|---|
| `form.md` | The rendered form — Parts I–V + Summary, field by field (human-facing). |
| `field_map.yaml` | Machine-readable map: report figure → how it is derived → the document token it fills. |
| `sheets.yaml` | Workbook sheets, columns, and pivots. |

Derived from the 2026 reference implementation in `guardianship2026/`
(`report_template.html` for the form, `fill_report.py` for the token map,
`build_2026.py` for the sheets/pivots). Nothing here is a golden number: every
figure is *derived* from the categorized ledger and the statement inputs.

## Conventions

- **Currency** is USD, two decimals. Money is a `Decimal` in code, never a float.
- **Signs**: income is positive; expenses are stored negative in the ledger and
  presented positive under disbursements.
- **Inputs vs derived**: the only hand-entered values are the Part I asset
  beginning/ending values (from the statements) and the explicit Part IV
  inflows ([[field_map.yaml]] marks them `derivation: input`).
- **Residual**: Part IV carries a visible balancing residual for
  statement-date/rounding drift; the verifier bounds it.
