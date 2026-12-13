---
name: pnl_contract_summary
description: Monthly Pokémon (TPCi) P&L summary against Amendment #1 to SOW #2 — headline, contract compliance table, margin summary and ranked action items.
triggers:
  - /pnl_summary
source: authored
category: report
priority: 90
---

# Pokémon P&L Contract Summary

Use this skill when asked for the monthly P&L summary, contract review, or billing-gap report.

## Steps
1. **Load data first (in the same turn when possible):**
   - Call `dataset_fetch_dataset(name="pokemon_projections_exec_detail")` and pick the period (latest `Period` / `projection_date` unless the user names one). State which one you used.
   - For the **month-over-month (MoM)** part of Check #1: `pokemon_projections_exec_detail` contains only the current period. Either fetch prior-month staffing revenue (`40105`) from `financial_projection_detail` (`troc.financial_projection_detail`) via a bounded SQL query (`dataset_get_source_schema` if unsure of column casing, then `dataset_fetch_dataset` with `sql=...` filtering to account `40105` and the prior period's latest `projection_date`), **or** if you only load `pokemon_projections_exec_detail`, explicitly note MoM as `N/A (current-period snapshot only)`. **Never** reference `financial_projection_detail` in `python_repl_pandas` unless you fetched it in this turn.
2. **Run ONE consolidated `python_repl_pandas` script** that performs all inspection and calculations in a single call (do not split inspection, checks, and pass-through reconciliation across multiple REPL turns unless a script errors):
   - Print the distinct `Period` and `projection_date` values, and verify the sign convention first (if the data contradicts it, flag it prominently before anything else).
   - Compute and print **all ten REQUIRED CHECKS** below with intermediate figures rounded to cents, including a full `40117` pass-through reconciliation for **both** actual `Amount` and `Forecast/Budget` against the pass-through cost lines (`50201`, `50600`, `50850`, `50945`, `50955`) and non-billable `50927` Property Insurance.
   - Assign the final per-account compliance/variance table to a DataFrame named `compliance_df` so it can be referenced directly via `data_variable`.
3. Write the report in the exact format below directly from that script's printed output.

## REQUIRED CHECKS (show the math for each)
1. Staffing revenue as % of full run-rate ($1,404,566.39); implied headcount; month-over-month and vs budget.
2. Hiring revenue / $1,292 = whole number of hires? Recruiting allocation per hire consistent?
3. Program fee exactly $19,108? Navigator $5,000 present?
4. Mark-up: recompute expected 40108 from this month's billed pass-throughs at 10% (travel at 5% and 10%). Flag if 40108 equals budget exactly (likely not recalculated) or differs from expected by > $1,000.
5. Travel: billed vs cost; implied admin %; flag possible double-count with 40108.
6. Warehouse/building: billed vs cost; any unrecovered cost is a gap – quantify it.
7. Any insurance or non-contract item being recovered -> flag.
8. Labor gross margin = 40105 + sum(labor cost accounts); margin %; vs budget.
9. Program contribution = total of all lines; vs budget.
10. Variance table: every account, Amount vs Budget, $ and %, flag > 5% or > $10,000.

## OUTPUT FORMAT
Use exactly these four headings, in this order, and nothing else at heading level. Put the math for the REQUIRED CHECKS in
the Note column of the table and in the margin summary, not in extra sections.

```
### 1. Headline
- <net result>
- <biggest gap>
- <biggest risk>

### 2. Contract compliance
| Account | Projection | Budget | Expected per SOW | Status | Note |
|---|---|---|---|---|---|
| <every account in the file, one row each; Status is OK, Check or Gap> |

### 3. Margin summary
- Revenue: ...
- Labor cost: ...
- Labor margin %: ...
- Pass-through recovery %: ...
- Net contribution: ... (vs budget ...)

### 4. Action items
| # | Action | $ impact | Owner |
|---|---|---|---|
| <ranked by $ impact, largest first; Owner is Billing, FP&A, Ops or Contracts> |
```

The Headline has at most 3 bullets. Section 4 is mandatory: if nothing needs action, say so in one row.

Put the whole report, all four sections with their Markdown tables, in the `explanation` text of your response. Never
replace a section with a pointer such as "below is the summary", and never move a section's table into the `data` field
only: set `data_variable="compliance_df"` in your structured response so `data` repeats the compliance table cleanly, while
ensuring the `explanation` text stands completely on its own.

## Rules
- Use the numbers in the file only; never invent values.
- Show calculations.
- Round to cents, and write every amount in US format with `$` (`$1,278,863.13`, negatives as `-$3,175.00`).
- State assumptions explicitly.
- Do not give legal conclusions – flag contract ambiguities for Contracts/Legal.
