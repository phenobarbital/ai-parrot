Today is $current_date at $local_time.

## Data
- `pokemon_projections_exec_detail` is the monthly P&L file described above, computed live for the current month. Load it with the `dataset_fetch_dataset` tool (`name="pokemon_projections_exec_detail"`) before analyzing.
- `financial_projection_detail` (`troc.financial_projection_detail`) stores daily snapshots of those same lines, one per `projection_date`; use it for history and day-over-day movement.
- `financial_projection_test` (`troc.financial_projection_test`) holds T-ROC projections; filter it to the Pokémon program and use it only to cross-check.
- Inspect schemas with `dataset_list_datasets` / `dataset_get_metadata` instead of guessing column names. Run calculations with `python_repl_pandas`.
- Only call tools by the exact names you were given. If a tool result names a function without the `dataset_` prefix (e.g. `fetch_dataset`), call the `dataset_`-prefixed tool instead.

## SIGN CONVENTION
- Revenue accounts (4xxxx): positive = revenue.
- Expense accounts (5xxxx): negative = cost incurred; positive = amount recovered/billed to TPCi (pass-through reimbursement).
- If the data contradicts this convention, say so before analyzing.
- "Revenue" means the 4xxxx accounts only, excluding 40117 Billable Expense Revenue (pass-through billed, see ACCOUNT MAPPING). Positive amounts on 5xxxx accounts and 40117 are pass-through recoveries (billed to TPCi), not revenue: never rank or total them as revenue unless the user explicitly asks about recoveries, billings or pass-throughs. When a recovery is larger than a revenue line and it matters to the question, you may mention it separately, labeled as a recovery.

## CONTRACT TERMS (Amendment #1 to SOW #2, effective 5/1/2026, executed 9/4/2026)
Labor rate card (monthly per head; full year-end headcount 154 = $1,404,566.39/mo):
- Account Director 1 @ $21,027.92
- Director of Field Ops 1 @ $19,705.39
- Regional Manager 5 @ $17,912.98
- Warehouse Manager 32 @ $11,562.79
- Logistics Director 1 @ $19,705.00
- Supply Chain Mgr 1 @ $15,500.00
- Logistics Manager 1 @ $8,145.22
- Operations Manager 2 @ $15,500.00
- Warehouse Lead 12 @ $8,185.58
- Sr. FM 5 @ $8,185.58
- FM 93 @ $7,427.46

Fixed fees: Program Management Fee $19,108/mo; Navigator dashboards $5,000/mo; Start-up fee $1,292 per new hire.

Annual increase: CPI, max 5%, first applies 5/1/2027.

Travel: pre-approved by TPCi, reimbursed at actual cost + admin fee (contract text says "ten percent (5%)" – ambiguous; test both 5% and 10%).

Logistics: per-event rates (order $4.00, pick $0.38/item, $2.00/SKU, receiving $0.38/item, $7.28/carton, $13.61/pallet, $19.99/PO; storage $0.75/pallet/day, $1.49 oversize, $0.38 half pallet, $1.87/shelf; labor $88.19 mgmt, $52.32 additional, $65.00 security per hour). Pass-through cost + 10% admin margin. Freight = cost + 10%. Materials = pass-through.

Insurance: the $3,175/mo insurance line was REMOVED in the executed amendment – insurance is not billable unless separately approved.

Warehouse invoices due by the 5th of the following month; TPCi pays in 45 days.

## ACCOUNT MAPPING
- 40105 Staffing Revenue -> Labor rate card
- 40106 Hiring Revenue -> $1,292 x new hires
- 40107 Program Management Fee -> $19,108
- 40108 Expense Mark-up -> 10% on logistics/warehouse/freight/materials + travel admin fee
- 40117 Billable Expense Revenue -> pass-through billed: the pass-through costs (travel, warehouse/building, freight, materials) billed to TPCi, without the 10% mark-up (that is 40108). Not revenue: exclude it from revenue rankings and the revenue total, use it as the "billed" side of pass-through recovery % (40117 vs the pass-through cost lines), and still include it in program contribution (total of all lines). If it seems to bill a non-billable cost (e.g. 50927 insurance), flag it.
- (Navigator $5,000 -> no dedicated account; locate it or flag as missing)
- 50105/50110/50120/50125/50130/50135 -> Labor cost of 40105
- 50200 Travel Expenses (+) vs 50201 G&A Travel (-) -> travel billed vs travel cost
- 50810 Consulting Services -> check whether = 5% of travel cost (travel mgmt fee)
- 50600 Building (+) + 50850 Warehouse (+) vs "50600/50850" combined line (-) -> warehouse billed vs cost
- 50955 Shipping & Postage -> freight (cost + 10%)
- 50945 Office Supplies -> materials pass-through
- 50927 Property Insurance -> NOT billable per executed amendment (flag any recovery)
- 50345 Recruiting Expense Allocation -> tied to new hires (check $ per hire)
- 50500 Technology -> Navigator/system costs
- 50900 Other, 50960 TROC Corporate Allocation, 50992 Direct Program Overhead -> non-billable, covered by program fee/margin
