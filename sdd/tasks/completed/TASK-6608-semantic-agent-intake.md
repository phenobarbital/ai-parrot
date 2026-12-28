# TASK-6608: Partition file and inline requests before physical replay

**Feature**: FEAT-1049 - Semantic data access integration
**Spec**: `sdd/specs/semantic-data-access-integration.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6603, TASK-6607
**Assigned-to**: unassigned

## Context

The existing physical adapter cannot validate a semantic alias. Partition validated requests before physical replay and before comparing requested names with replayed names. Handle Python, file and inline inputs consistently. Keep requirement aliases reserved, independent of successful physical replay. Detect conflicts with configured, catalog, user and protected names before writing. Never overwrite an existing entry. Keep the optional package behind a lazy import and the host setter in the unconditional tool exclusion list.

## Scope

**Ladder**: M3 Manager | R7 | load_catalog, verified: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3167`. Gap N3, search `describe_semantic_dataset` | Goals 1, 3, AC3 | Bind and discover declared aliases | 145

Partition both initialization branches before comparing replayed_names. Pass only ordinary descriptors to the existing physical adapter and preserve its failure identifiers. Maintain inline precedence and do not attach partial state on a rejected merge.

**NOT in scope**: Other edit sites, new public APIs beyond the specified skeleton, test file edits and documentation. Module estimates apply across its packets.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/interfaces/tools.py` | MODIFY | Partition file and inline requests before physical replay |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.tools.dataset_manager.tool import DatasetManager
```

Use the file’s existing imports and local names. Avoid duplicate imports and importing a module from itself.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/interfaces/tools.py:526` — ToolInterface._register_dataset_manager — `async def _register_dataset_manager(self, spec: ToolkitSpec, params: dict[str, Any]) -> list[str]:`
- `packages/ai-parrot/src/parrot/interfaces/tools.py:621` — ToolInterface._requested_datasources — `def _requested_datasources(cls, datasources: list[Any]) -> list[tuple[str, str | None]]:`
- `packages/ai-parrot/src/parrot/interfaces/tools.py:566` — ToolInterface._validate_reused_dataset_manager — `def _validate_reused_dataset_manager( self, spec: ToolkitSpec, dataset_manager: DatasetManager, params: dict[str, Any], contexts: dict[str, Any] | None, file_state: dict[str, Any], ) -> tuple[dict[str, Any], dict[str, Any], DataCatalog | None]:`
- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3270` — DatasetManager._replay_datasources — `async def _replay_datasources( self, datasources: Sequence[Any], *, trusted_slugs: Optional[Mapping[str, str]] = None ) -> list[str]:`

### Does NOT Exist

N3 | `rg -n 'describe_semantic_dataset' packages -g '*.py'` | Caller-filtered discovery by alias (baseline before dependency changes). Verify prerequisite outputs before using new names.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/interfaces/tools.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/interfaces/tools.py#ToolInterface._register_dataset_manager",
    "sym:packages/ai-parrot/src/parrot/interfaces/tools.py#ToolInterface._requested_datasources",
    "sym:packages/ai-parrot/src/parrot/interfaces/tools.py#ToolInterface._validate_reused_dataset_manager",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager._replay_datasources"
  ]
}
```

## Implementation Notes

**Parallelism**: Consumes validated requirement and publication types from TASK-6603 (config.py). Consumes host setter and requirement state from TASK-6607 (tool.py).

### Key Constraints

Follow §3 M3 and AC1. Preserve caller isolation and avoid exposing credentials or hidden identifiers. Revalidate against the actual dependency revision before editing.

## Implementation Blueprint

### Steps (in order)

1. Partition merged file and inline inputs before the physical adapter and replay accounting. Validate the full projected list once, including duplicate aliases and incompatible contexts.
2. Transfer requirements through manager-owned state on both construction and reuse. Reject missing effective catalogs at activation and report safe locations using invalid_semantic_requirement. Do not fetch at setup.
3. Compare file-only, inline and reused-manager setup. Semantic names must never produce a spurious physical replay failure or bypass alias collision checks.

### `packages/ai-parrot/src/parrot/interfaces/tools.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fc '    async def _register_dataset_manager(self, spec: ToolkitSpec, params: dict[str, Any]) -> list[str]:' packages/ai-parrot/src/parrot/interfaces/tools.py)
# Attachment context: `    async def _register_dataset_manager(self, spec: ToolkitSpec, params: dict[str, Any]) -> list[str]:` (verified: packages/ai-parrot/src/parrot/interfaces/tools.py:526)
# ToolInterface._register_dataset_manager ToolInterface._requested_datasources ToolInterface._validate_reused_dataset_manager — preserve unrelated members. Use the exact method sites in the contract.
async def _register_dataset_manager(self, spec: ToolkitSpec, params: dict[str, Any]) -> list[str]:
    """The existing physical adapter cannot validate a semantic alias."""

def _requested_datasources(cls, datasources: list[Any]) -> list[tuple[str, str | None]]:
    """The existing physical adapter cannot validate a semantic alias."""

def _validate_reused_dataset_manager( self, spec: ToolkitSpec, dataset_manager: DatasetManager, params: dict[str, Any], contexts: dict[str, Any] | None, file_state: dict[str, Any], ) -> tuple[dict[str, Any], dict[str, Any], DataCatalog | None]:
    """The existing physical adapter cannot validate a semantic alias."""
# FILL IN: Transfer requirements through manager-owned state on both construction and reuse. Reject missing effective catalogs at activation and report safe locations using invalid_semantic_requirement. Do not fetch at setup. [AC1]
```

**Why**: Alias validation cannot depend on the order of file and inline inputs.

### FILL IN checklist

- [ ] Complete the marked edits without widening file or API scope.
- [ ] Alias validation cannot depend on the order of file and inline inputs.
- [ ] Verify the failure case and remove all planning markers.

## Acceptance Criteria

**Feature trace**: AC1. Both configuration paths produce identical validated requirements without reading data at startup. Invalid inputs in M1 are rejected.

- [ ] Alias validation cannot depend on the order of file and inline inputs.
- [ ] Compare file-only, inline and reused-manager setup. Semantic names must never produce a spurious physical replay failure or bypass alias collision checks.
- [ ] Validation passes and declared file boundaries are respected.

## Validation Commands

- `pytest packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py -q`

## Test Specification

The existing physical adapter cannot validate a semantic alias. Use existing focused regressions here. M6 owns the new cross-component tests.

## Agent Instructions

Use the feature worktree. Check dependencies in `sdd/tasks/index/semantic-data-access-integration.json`, confirm anchors before editing, complete every blueprint gap and run the validation command. Record completion evidence through the SDD task finalizer.

## Completion Note


- Task: TASK-6608
- Feature: semantic-data-access-integration
- Implementation SHA: 35e4bdffbd28fe19d00f741931782c52e6d297e7
- Closed at (UTC): 2026-12-19T02:19:32+00:00
- Fix commits: 35e4bdffbd28fe19d00f741931782c52e6d297e7

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| feedback_id | coder-feedback:ea610d2e8151c9ae9bd890e0 |
| review | Aliases now reserved without a catalog. Contract tests run directly on 35e4bdffbd: 37 passed. |
| seat_summary | Seats: qwen (qwen.qwen3-coder-next, failed: no JSON output, 155.538s) then kimi-k3 (us.moonshotai.kimi-k3) · Attempts: 2 · Duration: 516.707s · Tokens: 4456630/24421 |
