# Annual Fiduciary Report — form

The rendered report (Word/`.docx` via the renderer). Tokens in `{{...}}` are
filled from the report figures in `field_map.yaml`. This mirrors the 2026
`report_template.html`.

## Header / identity

`{{NAME}}` (the ward) · Family Law No. `{{CASE}}` · filer `{{FILER}}` ·
period `{{PERIOD_START}}` – `{{PERIOD_END}}`.

## Part I — Assets (Fiduciary Estate)

| Section | Rows | Columns |
|---|---|---|
| A. Real Estate | location / description | beginning FMV, ending FMV |
| B. Cash and Equivalents | account no., institution, type, account name | beginning, ending |
| C. Brokerage / Securities | company + account no. | beginning, ending |
| D. Retirement Accounts | company + account no. | beginning, ending |
| E. Vehicles · F. Personal Property · G. Other | (none reported here) | beginning, ending |
| H. Grand Totals | Total Fiduciary Estate | beginning, ending |

A **real-estate** row also carries the form's mortgage columns: `NAME OF LENDER`,
`BEGINNING BALANCE OF MORTGAGE`, `ENDING BALANCE OF MORTGAGE` (tokens
`RE_MORTGAGE_BEG/RE_MORTGAGE_END`). The form's instruction is to state the
indebtedness "but do not deduct when determining estimated fair market value", so
the grand totals stay **gross** and a mortgage never enters the Summary.

Tokens: `RE_BEG/RE_END/RE_SALE`, `RE_MORTGAGE_BEG/RE_MORTGAGE_END`,
`CASH_CHECKING_*`, `CASH_SAVINGS_*`, `CASH_BEG/CASH_END`,
`VAN_BEG/VAN_END`, `FID_BEG/FID_END`, `GRAND_BEG/GRAND_END`.

## Part II — Liabilities

List debts owed, **other than a mortgage or a lien** — a mortgage balance belongs
beside its property in Part I.A. Four sections, each with a description and a
`BALANCE DUE`:

| Section | The form asks for | Token |
|---|---|---|
| A. Loans | lender name, loan type, loan number | `LIA_LOANS` |
| B. Credit Cards | company, type of card, last four | `LIA_CARDS` |
| C. Judgments/Liens | type of judgment or lien | `LIA_JUDGMENTS` |
| D. Other | alimony, child support, garnishment — and to whom owed | `LIA_OTHER` |
| | total | `LIA_TOTAL` |

Rows are **stated**, never summed: a card balance is not the net of the rows the
engine imported. "None" is an answer too, and it carries the date it was
confirmed — a zero nobody was asked about is not a finding, so an unanswered
section says so rather than printing `0.00`.

Part II is informational: the form says to state indebtedness "but do not deduct
when determining estimated fair market value", and the Summary has no liabilities
line. Nothing here touches the reconciliation.

## Part III — Income and Disbursements

### A. Income
One row per income class — date range, received-from, type, amount.
Tokens: `INC_PENSION`, `INC_SS`, `INC_CHECK`, `INC_INTEREST`, `INC_REFUND`,
`INC_DIV`, `INC_FLP`, total `INC_TOTAL`.

### B. Disbursements
One row per account — payee, purpose, amount.
Tokens: `DISB_CHECK`, `DISB_SAV`, total `DISB_TOTAL`.

## Part IV — Changes in Assets

Rows: real-estate sale, external transfers in, retirement market-value change,
plus the **Residual — statement-date / rounding** line; then totals.
Tokens: `CHG_RE`, `CHG_VAN`, `CHG_FID`, `CHG_OTH`, `CHG_RES`, `CHG_TOTAL`.

## Part V — Other

A. Health insurance and expenses (Medicare). B. Other matters (none). Static.

## Summary

| Line | Token |
|---|---|
| Fiduciary Estate, beginning (Part I) | `SUM_BEG` |
| Add: Income (Part III-A) | `SUM_INC` |
| Deduct: Disbursements (Part III-B) | `SUM_DISB` |
| Add/(Deduct): Changes in Assets (Part IV) | `SUM_CHG` |
| Summary Total | `SUM_TOTAL` |
| Fiduciary Estate, ending (Part I) | `SUM_END` |
| Difference (must be 0) | — (checked, not printed) |

## Verification

The perjury affirmation block; filer signature/email/address/phone. Static.
