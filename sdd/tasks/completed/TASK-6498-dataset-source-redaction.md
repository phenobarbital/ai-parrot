# TASK-6498: Redact eager SQL and query-slug diagnostics

**Feature**: FEAT-1033 - Per-Agent `datasets.yaml`
**Spec**: `sdd/specs/agent-datasets-yaml.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Remove data-bearing messages at source so eager replay cannot disclose file values. Independent edits to sql.py and query_slug.py preserve the fetch API.

## Scope

**Ladder**: M4 · Source diagnostics · R6 · SQL and QuerySource fetch paths · Remove file values from eager execution and close logs

Effective file spec registration errors use the same safe reporting. Parrot's eager SQL and
  query-slug source logs omit SQL, driver values, slugs and connector exception text, including
  debug and close messages. Connector logs outside Parrot are deployment-controlled. Operators
  use schema-marked credential fields for secrets.

**NOT in scope**: New datasource kinds, endpoints, hot reload, dependency changes or edits outside the following table.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/sql.py` | MODIFY | Replace the execution message with a fixed event. |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/query_slug.py` | MODIFY | Replace slug-bearing execution and close diagnostics. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Retain existing module imports and self.logger. No additional imports required.

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/tools/dataset_manager/sources/sql.py:181
    async def fetch(self, **params) -> pd.DataFrame:
# packages/ai-parrot/src/parrot/tools/dataset_manager/sources/query_slug.py:216
    async def fetch(self, **params) -> pd.DataFrame:
```

### Does NOT Exist

No connector-level log filter is assumed.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/tools/dataset_manager/sources/sql.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/tools/dataset_manager/sources/query_slug.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/sources/sql.py#SQLQuerySource.fetch",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/sources/query_slug.py#QuerySlugSource.fetch"
  ]
}
```

## Implementation Notes

Preserve public signatures and typed docstrings. Keep all I/O off the event loop. See §2 for failure semantics and §8 for locked defaults.

## Implementation Blueprint

### Steps (in order)

1. Remove data-bearing messages at source so eager replay cannot disclose file values.
2. Inspect success, failure, debug and cleanup paths without changing query arguments, results or exception propagation.
3. Keep close failures secondary to the query outcome and verify captured records contain no interpolated values.

### `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/sql.py` (MODIFY)

Anchor :206 (occurrences: 1, grep -Fc verified)

```python
        self.logger.info("Executing SQL via %s: %s...", self.driver, final_sql[:100])
```

Replace the execution message with a fixed event.
Use `self.logger.info("Executing SQL datasource")` before connection setup. Keep final_sql and driver available only to execution. Omit exception details in every Parrot log.

### `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/query_slug.py` (MODIFY)

Anchor :246 (occurrences: 1, grep -Fc verified)

```python
        self.logger.info("EXECUTING QUERY SOURCE: %s", self.slug)
```

Replace slug-bearing execution and close diagnostics.
Use `self.logger.info("Executing query datasource")` and `self.logger.debug("Query datasource close failed")`. Inspect prefetch and finally blocks reached from eager loading. Avoid exc_info and unused exception bindings.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/sql.py` — Keep close failures secondary to the query outcome and verify captured records contain no interpolated values.
- [ ] Verify the cases below against the actual public entry points and remove any planning markers.

## Acceptance Criteria

- [ ] File diagnostics and eager SQL and query-slug logs satisfy the redaction contract.

## Validation Commands

- `pytest -q packages/ai-parrot/tests/tools/dataset_manager/test_replay_datasources.py`

## Test Specification

Run replay regression tests. For focused verification drive SQLQuerySource.fetch and QuerySlugSource.fetch with fake connectors and capture debug through error logs for query and close failure. Permanent sentinel coverage runs in TASK-6499.

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug agent-datasets-yaml --feature-id FEAT-1033`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/agent-datasets-yaml.json`
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every class/method in "Existing Signatures" still has the listed attributes
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/agent-datasets-yaml.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6498 agent-datasets-yaml verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---


## Completion Note


- Task: TASK-6498
- Feature: agent-datasets-yaml
- Implementation SHA: 28b40e1df1142da33b441ad80984c0862ec86e64
- Closed at (UTC): 2026-12-16T00:47:52+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: n/a · Tokens: n/a |
