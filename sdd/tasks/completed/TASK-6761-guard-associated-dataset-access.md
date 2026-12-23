# TASK-6761: Reauthorize cached and direct dataset reads

**Feature**: FEAT-1082 - Agent-scoped QuerySource catalog associations
**Spec**: `sdd/specs/agenttalk-catalog-query-slugs.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Protect materialized and lazy associated frames across every read path.

## Scope

**Ladder**: M3: Effective reader view · R7 · `DataCatalog.resolve`, verified: `packages/ai-parrot/src/parrot/datacatalog/catalog.py:451`. Does NOT Exist: association-aware materialization (query: `rg -n 'AgentCatalog' packages`). · AC2, AC5–6 · Scoped resolution, protected session replay and use-time checks · ~155

Uses existing session-local DatasetEntry and DatasetManager read boundaries. TASK-6762 installs the request-bound check.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | On entry access: identify server-bound association and its current request callback. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use the existing module imports. No new import is required by this blueprint.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:4291` — `async def _load_query(self, name: str) -> pd.DataFrame:`
- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:4353` — `def get_active_dataframes(self) -> Dict[str, pd.DataFrame]:`
- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:4365` — `async def get_active_dataframes_lazy(self) -> Dict[str, pd.DataFrame]:`
- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:5462` — `async def fetch_dataset(`

### Does NOT Exist

current-reader authorization for agent catalog associations is absent on the verified base (3488383616).

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager._load_query",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.get_active_dataframes",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.get_active_dataframes_lazy",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager._snapshot_binding_candidate",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager._get_dataframe",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.fetch_dataset",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.list_datasets",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.get_dataset_entry",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.list_dataframes",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetEntry.loaded",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetEntry.df"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Use private server-bound provenance and a request-local async checker. Its input identifies the same association, reader and destination; bind it only from trusted session reconciliation. Never infer trust from arbitrary client metadata.
2. Keep get_active_dataframes() as a read-only reference. It already requires entry.loaded before exposing entry.df (tool.py:4362). Implement the synchronous deny in DatasetEntry.loaded and DatasetEntry.df: an associated frame is unavailable outside an operation with a fresh, matching binding. Scope authorization to the single read and prevent bulk export in every context. Trace direct fetch, cached frames, metadata listing, synchronous entry getters, bulk REPL export and lazy reads. At async access refresh authorization and filter binding before returning data. On denial, error or changed confinement clear stale frame state; reload under current predicates when permitted.
3. Exclude guarded entries from synchronous/unscoped getters, bulk exports and public snapshot adoption where current authorization cannot be established. Preserve independent base access and pre-existing dataset behavior.

### `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` (MODIFY)

Anchor (1 occurrence): `async def _load_query(self, name: str) -> pd.DataFrame:`.

```text
On entry access: identify server-bound association and its current request callback.
Async fetch/list: authorize before cache hits or materialization; invalidate frame when binding changes.
Sync/raw getters: omit guarded results when a current check is unavailable.
Snapshot and bulk export: exclude those guarded entries.
Ordinary catalog/session entries: retain their existing path.
```

### FILL IN checklist

- [ ] Complete the file blocks and verify the specified boundary cases.
- [ ] Run the task validation and record its outcome.

## Acceptance Criteria

- [ ] After a source-read revocation, every direct and bulk path denies or omits even an already loaded frame.
- [ ] Snapshot seeding never exports association-only data.
- [ ] Ordinary entries retain their legacy behavior.

## Validation Commands

- `pytest packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py`

## Test Specification

Protect materialized and lazy associated frames across every read path. Verify the behavior at the entry points and boundaries named above.

## Completion Note


- Task: TASK-6761
- Feature: agenttalk-catalog-query-slugs
- Implementation SHA: a433e68c28a9d805a55aad409cc5bee76f3a00ab
- Closed at (UTC): 2026-12-23T00:54:56+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 616s · Tokens: n/a |
