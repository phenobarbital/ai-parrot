# TASK-6030: Documentation — wiki/bots/graph-database-toolkit.md

**Feature**: FEAT-961 — Graph database follow-ups — targeted refresh keys, no sampling, comment-aware hash, PostgreSQL limits
**Spec**: `sdd/specs/schema-graph-service-tech-debt.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6027, TASK-6028, TASK-6029
**Assigned-to**: unassigned

---

## Context

The spec's `docs.policy` is `required` with page `wiki/bots/graph-database-toolkit.md`. The page still says hosts may
enable sampling, and says nothing about comment edits, the upgrade refresh, adapter saturation or privilege errors.
This task brings it in line with TASK-6027, TASK-6028 and TASK-6029.

---

## Scope

- §Grants: the `sample` bullet says the grant is reserved; graph builds do not sample in this version.
- §Sampling: builds and refreshes are metadata-only; `SamplePolicy(enabled=True)` fails with `sampling_denied`;
  pass `SamplePolicy(enabled=False, ...)`.
- §Freshness: a table or column comment edit counts as a schema change (governed queries on that table get
  `schema_changed` until `refresh`); snapshots built before FEAT-961 need one `refresh` per connection; a targeted
  refresh keeps the declared keys of the refreshed tables and records new ones whose target is in the graph.
- §Engines: a PostgreSQL adapter runs one query at a time, so a concurrent query gets `capacity_exceeded`; a missing
  table privilege gets `access_denied`.
- Edit in place with the page's existing style (plain sentences, no new headings unless needed).

**NOT in scope**: code or tests; other wiki pages.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/bots/graph-database-toolkit.md` | MODIFY | Sampling, freshness and engine notes |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# none — documentation only
```

### Existing Signatures to Use
```text
wiki/bots/graph-database-toolkit.md (verified at 09b26ad738):
  line 69:  - `sample` — the column may be sampled, only when it also has `project` and the host enables sampling.
  line 75:  ### Sampling
  line 77-78: Graph builds are metadata-only unless the host passes `SamplePolicy(enabled=True, ...)`. ...
  line 118: sampling = SamplePolicy(enabled=False, max_rows=limits.max_rows, max_bytes=limits.max_result_bytes)
  line 212: ### Freshness
  line 214-215: The graph never refreshes by itself. ... Run `refresh` and retrieve a new context.
  line 217: ### Engines
```

### Does NOT Exist
- ~~a `sampling_unavailable` error code~~ — the code is `sampling_denied`.
- ~~automatic refresh after an upgrade~~ — the host runs `refresh` explicitly.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/bots/graph-database-toolkit.md", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Keep the example at line 118 as is: it already passes a disabled policy.
- Do not add `ref:` links; the page's existing references stay untouched.

---

## Implementation Blueprint

### Steps (in order)
1. Rewrite the `sample` bullet and §Sampling — *why*: TASK-6027 refuses enabled policies.
2. Extend §Freshness — *why*: TASK-6026 and TASK-6028 changed what a refresh keeps and what counts as a change.
3. Extend §Engines — *why*: TASK-6029 changed the PostgreSQL error codes.

### `wiki/bots/graph-database-toolkit.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -c '### Sampling' wiki/bots/graph-database-toolkit.md) -->
### Sampling

<!-- FILL IN: two or three sentences: builds and refreshes never read rows; SamplePolicy(enabled=True) fails with
     `sampling_denied`; pass SamplePolicy(enabled=False, ...). -->
```

### FILL IN checklist
- [ ] `sample` grant bullet, §Sampling, §Freshness, §Engines

---

## Acceptance Criteria

- [ ] AC6: the page states the sampling refusal, the comment/upgrade refresh rule, and the PostgreSQL codes.
- [ ] `parrot sdd techwiki check --spec sdd/specs/schema-graph-service-tech-debt.spec.md --root .` passes.
- [ ] The validation command still passes (regression of the behaviour the page describes).

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py -q`

---

## Test Specification

No new test: documentation only.

---

## Agent Instructions

1. Work in the feature worktree; TASK-6027, TASK-6028 and TASK-6029 must be `done`.
2. Mark the task `in-progress`; edit the page; run the techwiki check and the validation command.
3. Commit only the page; close with `scripts/sdd/close_task.sh TASK-6030 schema-graph-service-tech-debt verified`;
   fill in the Completion Note; commit the SDD state.

---

## Completion Note

**Completed**: 2026-12-04 · implementation commit `9e99d6d494` · verification: verified

- `wiki/bots/graph-database-toolkit.md`: the `sample` grant is reserved; §Sampling states builds and refreshes
  never read rows and an enabled `SamplePolicy` fails with `sampling_denied` before any database or LLM call;
  §Freshness adds the comment-edit rule, the one-time refresh after upgrading (every table re-described) and what a
  targeted refresh keeps; §Engines adds PostgreSQL `capacity_exceeded` (one query at a time) and `access_denied`.
- Claims checked against the code: `_authorize` runs before the store read and scan; `refresh(table_ids=...)`;
  old structural hashes never match the comment-aware ones, so `_physical_signature` differs.
- No FEAT id in the page body (avoids the techwiki title/reference pitfall). `parrot sdd techwiki check` → `Docs:
  required — ok`; `test_graph_runtime.py` 57 passed.
