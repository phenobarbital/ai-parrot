# FEAT-1044 spec reviews — dispositions

Raw reviewer output is not tracked (it contains local paths). Every finding was checked against the code before a
disposition was recorded.

## Review A — Claude subagent, neutral brief, spec v0.1 (15 findings)

| # | Finding | Disposition | Landed in (v0.2) |
|---|---|---|---|
| A1 | Activities tool reuses `_refuse_complete` (wrong type, returns gate) | CONFIRM | §2.3 table, M3 |
| A2 | Committed activity writes lost when the order step fails | CONFIRM | §2.10, AC8 |
| A3 | `already_done` unreachable | CONFIRM | §2.11, Known Risks |
| A4 | Probe/read failure semantics undefined | CONFIRM | §2.1–2.2, AC1 |
| A5 | Approval summary unsanitized, unbounded, no author | CONFIRM | §2.6, MAX_ACTIVITIES |
| A6 | Attribution decision undocumented | CONFIRM | Decisions, §2.8 |
| A7 | `tool_schema` does not validate direct calls | CONFIRM | §2.5 |
| A8 | `_search_all` reuse claim wrong; `Execute` redefined | CONFIRM | §2.1, M2 |
| A9 | Test/edit-site inconsistencies (BATCH2, permissions, imports) | CONFIRM | M4, M5, §6 |
| A10 | Wiki tool list and completion text stale | CONFIRM | M6 |
| A11 | Model naming/normalization inconsistent | CONFIRM | §2.1, Data Models |
| A12 | Test plan gaps | CONFIRM | §4 |
| A13 | Person→user link differs from parent Q1 | CONFIRM | §2.8 |
| A14 | Consumer name and local paths in tracked files | CONFIRM | source.md, F003, Consequences |
| A15 | No Decisions block; race undocumented | CONFIRM | Decisions, Known Risks |

## Review B — Codex, neutral brief, spec v0.2 (12 findings)

| # | Finding | Disposition | Landed in (v0.3) |
|---|---|---|---|
| B1 | action_done/read-back algorithm not exhaustive | CONFIRM | §2.9 matrix, `test_action_done_matrix` |
| B2 | Aggregate result interpretation incomplete | CONFIRM | §2.10–2.11 tables, `activities_applied: bool | None` |
| B3 | Summary names without ids; rename during approval | CONFIRM | §2.6 ids, §2.7 name compared |
| B4 | `_order_refusal` sync but needs awaited `_stage_flags` | CONFIRM | §2.3, M3 skeleton |
| B5 | Author write raised-but-committed mislabelled | CONFIRM | §2.9 step 2, `author_unverified` |
| B6 | Failure test contradicts commit-then-raise path | CONFIRM | split tests, AC8 |
| B7 | Revalidation defined twice, inconsistently | CONFIRM | §2.7 single definition, AC6 |
| B8 | Record rules can hide activities without an error | CONFIRM | §2.1 completeness vs `order_activity_ids` |
| B9 | Fail-closed approval coverage for the new tool | CONFIRM | `test_activity_tools_fail_closed_on_approval`, AC9b |
| B10 | Anchor accuracy | PARTLY REJECT — `fieldservice.py:20` does import `OdooRPCError`; CONFIRM the `__init__.py` wording and the missing reviews directory | M5 wording, this file |
| B11 | Personal handle and local path | PARTLY REJECT — the author handle follows the parent spec's convention; CONFIRM the local path (generated diagnostic) | Consequences regenerated |
| B12 | Deployment sample counts in research | CONFIRM | F003 made qualitative |

## Review C — Codex verification pass, spec v0.3 (27 prior findings re-checked + 4 new)

25 of 27 resolved. All open and new items CONFIRMED after checking the code:

| # | Finding | Disposition | Landed in (v0.4) |
|---|---|---|---|
| C22 | B7 still open: skeleton of `changed_after_approval` omitted names and the per-tool required-set rule | CONFIRM | M2 skeleton, `test_revalidation_activities_tool_ignores_required_set` |
| C25 | B10 still open: `Execute` is declared at `fieldservice_returns.py:15`, not `:14` | CONFIRM | every anchor |
| C28 | Adding `order_activity_ids` to the shared order read breaks deployments without the addon (also `create_return_draft`) | CONFIRM | §2.1: existing reads unchanged, capability-aware relation read; `test_no_addon_keeps_existing_reads` |
| C29 | Completeness check had no data path (`before` undefined in the helper; detail uses `_ORDER_FIELDS`) | CONFIRM | §2.1, `_activity_snapshot` skeleton |
| C30 | Activity error `detail` could leak technical faults | CONFIRM | §2.9 uses `_user_error_message`; `test_activity_error_detail_is_safe` |
| C31 | "Never empty without a warning" contradicts orders with no activities | CONFIRM | §2.2, `test_detail_zero_activities_supported` |
