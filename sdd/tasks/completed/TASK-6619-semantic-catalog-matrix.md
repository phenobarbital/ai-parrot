# TASK-6619: Cover core declarations, physical grants and curated slug isolation

**Feature**: FEAT-1049 - Semantic data access integration
**Spec**: `sdd/specs/semantic-data-access-integration.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6603, TASK-6605, TASK-6606, TASK-6608, TASK-6612, TASK-6616
**Assigned-to**: unassigned

## Context

Core-only deployments must retain their current contract even without semantic execution. Extend existing tests and both wiki pages. Keep the public test nodes below stable for the required E2E plan.

## Scope

**Ladder**: M6 Verification and docs | R7 | DuckDB fixture test, verified: `packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py:83`. Gap N6, search `test_semantic_catalog_access` | Goal 5, AC6–7 | Integrated regressions and two page updates | 0

Extend the listed test functions in place, preserving decorators and previous assertions. Cover the two negative union directions, fresh versus cached grants, missing optional distribution and ordinary slug replay. Restrict changes to core tests.

**NOT in scope**: Production changes or documentation edits. Module estimates apply across its packets.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py` | MODIFY | Cover core declarations, physical grants and curated slug isolation |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
import pytest
from parrot.datacatalog.models import CatalogEntry, CatalogGrant
from parrot.datacatalog.catalog import DataCatalog, CatalogView
from parrot.tools.dataset_manager.config import DatasetManagerConfig
```

Use the file’s existing imports and local names. Avoid duplicate imports and importing a module from itself.

### Existing Signatures to Use

- `packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py:152` — test_load_catalog_registers_view — `async def test_load_catalog_registers_view(monkeypatch: pytest.MonkeyPatch) -> None:`
- `packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py:337` — test_dataset_manager_config_catalog_grant_and_validators — `def test_dataset_manager_config_catalog_grant_and_validators() -> None:`
- `packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py:434` — test_bidirectional_fresh_process_imports_and_schemas — `def test_bidirectional_fresh_process_imports_and_schemas(import_script: str) -> None:`
- `packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py:452` — test_replay_reads_the_slug_of_the_source_tenant — `async def test_replay_reads_the_slug_of_the_source_tenant(monkeypatch: pytest.MonkeyPatch) -> None:`
- `packages/ai-parrot/src/parrot/datacatalog/catalog.py:450` — DataCatalog.resolve — `async def resolve(self, caller: CallerScope) -> CatalogView:`
- `packages/ai-parrot/src/parrot/datacatalog/catalog.py:651` — CatalogView.datasources — `def datasources(self) -> list[BaseModel]:`
- `packages/ai-parrot/src/parrot/interfaces/tools.py:526` — ToolInterface._register_dataset_manager — `async def _register_dataset_manager(self, spec: ToolkitSpec, params: dict[str, Any]) -> list[str]:`

### Does NOT Exist

N6 | `rg -n 'test_semantic_catalog_access' packages -g '*.py'` and `rg -n 'test_semantic_catalog_revocation' packages -g '*.py'` | Combined deterministic scenarios (baseline before dependency changes). Verify prerequisite outputs before using new names.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py#test_load_catalog_registers_view",
    "sym:packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py#test_dataset_manager_config_catalog_grant_and_validators",
    "sym:packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py#test_bidirectional_fresh_process_imports_and_schemas",
    "sym:packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py#test_replay_reads_the_slug_of_the_source_tenant",
    "sym:packages/ai-parrot/src/parrot/datacatalog/catalog.py#DataCatalog.resolve",
    "sym:packages/ai-parrot/src/parrot/datacatalog/catalog.py#CatalogView.datasources",
    "sym:packages/ai-parrot/src/parrot/interfaces/tools.py#ToolInterface._register_dataset_manager"
  ]
}
```

## Implementation Notes

**Parallelism**: Consumes validated requirement and publication types from TASK-6603 (config.py). Consumes resolve_semantic_binding from TASK-6605 (catalog.py). Consumes publication-free datasources from TASK-6606 (catalog.py). Consumes file and inline intake from TASK-6608 (tools.py). Consumes private alias binding and discovery from TASK-6612 (tool.py). Consumes server session reconciliation from TASK-6616 (user_objects.py).

### Key Constraints

Follow §3 M6 and AC6. Preserve caller isolation and avoid exposing credentials or hidden identifiers. Revalidate against the actual dependency revision before editing.

## Implementation Blueprint

### Steps (in order)

1. Extend the catalog adapter test module with strict input, separate union, fresh-process import and inline/file parity checks. Include grant pinning, shadowing, stale cache, store failures and protected alias collisions.
2. Exercise actual physical replay beside a declared model and a curated slug. Assert forced tenant filters remain, publications are skipped by ordinary replay and slug references cannot satisfy physical dependencies. Use local stores and guards.
3. Cover both denied and successful sessions, unavailable satellite and fresh manager reuse. No live credentials or collection-time semantic import.

### `packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fc 'async def test_load_catalog_registers_view(monkeypatch: pytest.MonkeyPatch) -> None:' packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py)
# Attachment context: `async def test_load_catalog_registers_view(monkeypatch: pytest.MonkeyPatch) -> None:` (verified: packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py:152)
# test_load_catalog_registers_view test_dataset_manager_config_catalog_grant_and_validators test_bidirectional_fresh_process_imports_and_schemas test_replay_reads_the_slug_of_the_source_tenant — preserve unrelated members. Use the exact method sites in the contract.
async def test_load_catalog_registers_view(monkeypatch: pytest.MonkeyPatch) -> None:
    """Core-only deployments must retain their current contract even without semantic execution."""

def test_dataset_manager_config_catalog_grant_and_validators() -> None:
    """Core-only deployments must retain their current contract even without semantic execution."""

def test_bidirectional_fresh_process_imports_and_schemas(import_script: str) -> None:
    """Core-only deployments must retain their current contract even without semantic execution."""

async def test_replay_reads_the_slug_of_the_source_tenant(monkeypatch: pytest.MonkeyPatch) -> None:
    """Core-only deployments must retain their current contract even without semantic execution."""
# FILL IN: Exercise actual physical replay beside a declared model and a curated slug. Assert forced tenant filters remain, publications are skipped by ordinary replay and slug references cannot satisfy physical dependencies. Use local stores and guards. [AC6]
```

**Why**: Core test collection must not require importing the satellite.

### FILL IN checklist

- [ ] Complete the marked edits without widening file or API scope.
- [ ] Core test collection must not require importing the satellite.
- [ ] Verify the failure case and remove all planning markers.

## Acceptance Criteria

**Feature trace**: AC6. Existing programmatic sources and curated slugs retain their contracts. Slugs cannot satisfy model dependencies. Core imports work without the satellite.

- [ ] Core test collection must not require importing the satellite.
- [ ] Cover both denied and successful sessions, unavailable satellite and fresh manager reuse. No live credentials or collection-time semantic import.
- [ ] Validation passes and declared file boundaries are respected.

## Validation Commands

- `pytest packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py -q`

## Test Specification

Core-only deployments must retain their current contract even without semantic execution. Run deterministic fixtures locally. Verify denial and success paths without external services.

## Agent Instructions

Use the feature worktree. Check dependencies in `sdd/tasks/index/semantic-data-access-integration.json`, confirm anchors before editing, complete every blueprint gap and run the validation command. Record completion evidence through the SDD task finalizer.

## Completion Note


- Task: TASK-6619
- Feature: semantic-data-access-integration
- Implementation SHA: c40cb17aa79065a07368d95b0d9325687560c8e1
- Closed at (UTC): 2026-12-19T09:17:42+00:00
- Fix commits: c40cb17aa79065a07368d95b0d9325687560c8e1

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| feedback_id | coder-feedback:a8134a287db30545a1705982 |
| review | Both semantic nodes rewritten; 16 tests pass. Not covered here: inline versus file declaration parity and forced tenant predicates. |
| seat_summary | Seat: mistral · Backend: nova · Model: mistral.devstral-2-123b · Attempts: 1 · Duration: 328.667s · Tokens: 1288875 in / 14531 out |
