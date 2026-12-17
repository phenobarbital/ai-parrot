# TASK-6525: Documentation — wiki/tools/data-catalog.md

**Feature**: FEAT-1034 — Shared Catalog Dataset Snapshots
**Spec**: `sdd/specs/shared-catalog-dataset-snapshots.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S
**Depends-on**: TASK-6521, TASK-6522, TASK-6523, TASK-6524
**Assigned-to**: unassigned

## Context

Operators need a migration guide for the opt-in cache and its worker lifetime.

## Scope



Documents TASK-6521 DatasetCachePolicy, TASK-6522 seed_public_snapshot, TASK-6523 DatasetRefreshScheduler constructor and TASK-6524 borrow_catalog_snapshots. Use sdd/templates/techwiki-page.md and update the existing page.

**NOT in scope**: Cross-worker distribution, host migration, new dependencies or edits outside this table.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/tools/data-catalog.md` | MODIFY | Merge into existing sections to preserve other catalog guidance. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.datacatalog.catalog import DataCatalog  # verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:234
from parrot.tools.dataset_manager.tool import DatasetManager  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:794
from parrot.bots.data import PandasAgent  # verified: packages/ai-parrot/src/parrot/bots/data.py:520
```

### Existing Signatures to Use

```python
class DataCatalog:  # verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:234
    def from_config(cls, value: DataCatalog | CatalogGrant | dict | None) -> DataCatalog | None:  # verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:265
    async def _rows(self, effective_tenants: frozenset[str], now: float) -> tuple[CatalogEntry, ...]:  # verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:294
    async def resolve(self, caller: CallerScope) -> CatalogView:  # verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:323
    def invalidate(self) -> None:  # verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:380
class DatasetManager(AbstractToolkit):  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:794
    async def load_catalog(self, caller: CallerScope | None = None) -> list[str]:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2871
    def bind_catalog_source(self, name: str, metadata: Optional[Dict[str, Any]]) -> None:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2892
    async def replay_datasources(self, datasources: Sequence[Any]) -> list[str]:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2909
class PandasAgent(IntentRouterMixin, BasicAgent):  # verified: packages/ai-parrot/src/parrot/bots/data.py:520
    def session_dataset_manager_scope(self, dm: DatasetManager) -> Iterator[DatasetManager]:  # verified: packages/ai-parrot/src/parrot/bots/data.py:725
    def _sync_dataframes_from_dm(self) -> None:  # verified: packages/ai-parrot/src/parrot/bots/data.py:818
    def _start_refresh_operation(self) -> Optional[_AgentRefreshOperation]:  # verified: packages/ai-parrot/src/parrot/bots/data.py:1004
    async def configure(self, app: web.Application = None, queries: Union[List[str], dict] = None) -> None:  # verified: packages/ai-parrot/src/parrot/bots/data.py:1384
```

### Does NOT Exist

At base revision before dependencies land:

- `CatalogSnapshotCache` — There is no public catalog publisher with revision fencing. Search `rg -n CatalogSnapshotCache packages/*/src -g "*.py"` returned no matches.
- `seed_public_snapshot` — No session-aware version adoption method exists. Search `rg -n seed_public_snapshot packages/*/src -g "*.py"` returned no matches.
- `borrow_catalog_snapshots` — No explicit scoped-bot handoff exists for catalog versions. Search `rg -n borrow_catalog_snapshots packages/*/src -g "*.py"` returned no matches.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/tools/data-catalog.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/datacatalog/catalog.py#DataCatalog",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent"
  ]
}
```

## Implementation Notes

Operators need a migration guide for the opt-in cache and its worker lifetime. Preserve disabled behavior and the existing catalog authorization boundary. Follow §2 and §8.

## Implementation Blueprint

### Steps (in order)

1. Retain the techwiki template structure and existing links. Link the three §10 modules with ref: targets so readers can find the caller, manager and agent APIs.
2. Show configuration, trusted revision rotation, anonymous grant semantics, stale limits, host scheduling and fallback. Explain per-turn checks, private edits and removal of custom seeding only after host equivalence checks.

### `wiki/tools/data-catalog.md` (MODIFY)

Anchor at `wiki/tools/data-catalog.md:2` (occurrences: 1, grep -Fc)

```text
title: Data Catalog
```

Keep frontmatter and merge these sections below it. Merge into existing sections to preserve other catalog guidance.

```markdown
## Public API
- [DataCatalog](ref:parrot.datacatalog.catalog) resolves each caller independently.
- [DatasetManager](ref:parrot.tools.dataset_manager.tool) owns private frames.
- [PandasAgent](ref:parrot.bots.data) borrows compatible worker snapshots.

## Usage Examples
Set the policy before configuration. An explicit manager policy takes precedence.
Rotate the trusted entry revision whenever the underlying query changes.
```

### FILL IN checklist

- [ ] Merge into existing sections to preserve other catalog guidance.
- [ ] Complete all marked decisions and validation cases. Leave no placeholders.

## Acceptance Criteria

- [ ] Retain the techwiki template structure and existing links. Link the three §10 modules with ref: targets so readers can find the caller, manager and agent APIs.
- [ ] Show configuration, trusted revision rotation, anonymous grant semantics, stale limits, host scheduling and fallback. Explain per-turn checks, private edits and removal of custom seeding only after host equivalence checks.
- [ ] All cases below pass offline and changes stay within the declared files.

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/shared-catalog-dataset-snapshots.spec.md --root .`

## Test Specification

Check the page structure, working configuration example and all three API reference links against the implemented signatures.

Verify instructions cover disabled defaults and safe rollback.

## Agent Instructions

Read the spec and project conventions, check dependencies in `sdd/tasks/index/shared-catalog-dataset-snapshots.json` and reverify anchors before editing. Follow $sdd-start, run scoped validation and commit only declared targets. Use parrot sdd task finalize with completion evidence and implementation HEAD.

## Completion Note


- Task: TASK-6525
- Feature: shared-catalog-dataset-snapshots
- Implementation SHA: 56fbc5e88d9dacb7fac924bc192d618e407d99a6
- Closed at (UTC): 2026-12-16T17:37:41+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: <1m · Tokens: n/a |
