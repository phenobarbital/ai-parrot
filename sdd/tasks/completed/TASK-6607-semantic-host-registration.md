# TASK-6607: Bind host dependencies and reserve semantic aliases

**Feature**: FEAT-1049 - Semantic data access integration
**Spec**: `sdd/specs/semantic-data-access-integration.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6603
**Assigned-to**: unassigned

## Context

Host capability and agent-supplied configuration have different lifetimes. Partition validated requests before physical replay and before comparing requested names with replayed names. Handle Python, file and inline inputs consistently. Keep requirement aliases reserved, independent of successful physical replay. Detect conflicts with configured, catalog, user and protected names before writing. Never overwrite an existing entry. Keep the optional package behind a lazy import and the host setter in the unconditional tool exclusion list.

## Scope

**Ladder**: M3 Manager | R7 | load_catalog, verified: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3167`. Gap N3, search `describe_semantic_dataset` | Goals 1, 3, AC3 | Bind and discover declared aliases | 145

Keep aliases and toolkit references out of serialized metadata. Validate a defensive copy of the mapping. Reserve names before ordinary replay without adding empty DatasetEntry objects or protected rows to a shared manager.

**NOT in scope**: Other edit sites, new public APIs beyond the specified skeleton, test file edits and documentation. Module estimates apply across its packets.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | Bind host dependencies and reserve semantic aliases |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.tools.dataset_manager.config import DatasetManagerConfig, DatasourceSpec
```

Use the file’s existing imports and local names. Avoid duplicate imports and importing a module from itself.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:802` — DatasetManager — `class DatasetManager(AbstractToolkit):`
- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:885` — DatasetManager.__init__ — `def __init__( self, df_prefix: str = "df", generate_guide: bool = True, include_summary_stats: bool = False, auto_detect_types: bool = True, policy_guard: Optional["DatasetPolicyGuard"] = None, dataplane_guard: Optional["DataPlanePolicyGuard"] = None, usage_rules: Optional[str] = None, expose_admin_tools: bool = False, contexts: Optional[Dict[str, List[Any]]] = None, data_catalog: Any = None, **kwargs, ):`
- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3270` — DatasetManager._replay_datasources — `async def _replay_datasources( self, datasources: Sequence[Any], *, trusted_slugs: Optional[Mapping[str, str]] = None ) -> list[str]:`
- `packages/ai-parrot/src/parrot/tools/dataset_manager/config.py:137` — DatasetManagerConfig — `class DatasetManagerConfig(BaseModel):`

### Does NOT Exist

N3 | `rg -n 'describe_semantic_dataset' packages -g '*.py'` | Caller-filtered discovery by alias (baseline before dependency changes). Verify prerequisite outputs before using new names.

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
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.__init__",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager._replay_datasources",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/config.py#DatasetManagerConfig"
  ]
}
```

## Implementation Notes

**Parallelism**: Consumes validated requirement and publication types from TASK-6603 (config.py).

### Key Constraints

Follow §3 M3 and AC1. Preserve caller isolation and avoid exposing credentials or hidden identifiers. Revalidate against the actual dependency revision before editing.

## Implementation Blueprint

### Steps (in order)

1. Give the manager private requirement and connection state, copied on input. Keep the setter and programmatic registration unreachable from LLM tools even in admin mode.
2. Reserve aliases before physical replay, reject conflicts with configured, protected and user entries. Persist validated requirements only, with no bound sources or rows on shared instances. On host replacement invalidate old bindings.
3. Verify the setter cannot be discovered and no registration path exposes credentials. Check activation without a satellite fails locally while unrelated descriptors still load.

### `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fc '    async def load_catalog(self, caller: CallerScope | None = None) -> list[str]:' packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py)
# Attachment context: `    async def load_catalog(self, caller: CallerScope | None = None) -> list[str]:` (verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3167)
# DatasetManager DatasetManager.__init__ DatasetManager._replay_datasources — preserve unrelated members. Use the exact method sites in the contract.
# DatasetManager, verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3167
def set_semantic_toolkit(self, toolkit: Any, *, connections: dict[str, str]) -> None:
    """Bind host dependencies only. Reject invalid mappings and invalidate prior bindings on replacement."""
# FILL IN: Reserve aliases before physical replay, reject conflicts with configured, protected and user entries. Persist validated requirements only, with no bound sources or rows on shared instances. On host replacement invalidate old bindings. [AC1]
```

**Why**: No dynamic tool flag may expose the setter or registration helpers.

### FILL IN checklist

- [ ] Complete the marked edits without widening file or API scope.
- [ ] No dynamic tool flag may expose the setter or registration helpers.
- [ ] Verify the failure case and remove all planning markers.

## Acceptance Criteria

**Feature trace**: AC1. Both configuration paths produce identical validated requirements without reading data at startup. Invalid inputs in M1 are rejected.

- [ ] No dynamic tool flag may expose the setter or registration helpers.
- [ ] Verify the setter cannot be discovered and no registration path exposes credentials. Check activation without a satellite fails locally while unrelated descriptors still load.
- [ ] Validation passes and declared file boundaries are respected.

## Validation Commands

- `pytest packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py -q`

## Test Specification

Host capability and agent-supplied configuration have different lifetimes. Use existing focused regressions here. M6 owns the new cross-component tests.

## Agent Instructions

Use the feature worktree. Check dependencies in `sdd/tasks/index/semantic-data-access-integration.json`, confirm anchors before editing, complete every blueprint gap and run the validation command. Record completion evidence through the SDD task finalizer.

## Completion Note


- Task: TASK-6607
- Feature: semantic-data-access-integration
- Implementation SHA: 08ee8737b7048422b9a4134d0a680ac959207ab5
- Closed at (UTC): 2026-12-19T02:04:42+00:00
- Fix commits: 08ee8737b7048422b9a4134d0a680ac959207ab5

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| feedback_id | coder-feedback:849a1f41c4a9a11b1920f58c |
| review | Removed or privatised out-of-scope public methods. _semantic_unavailable has no caller yet; TASK-6612 must use it. |
| seat_summary | Seat: ergo · Backend: nova · Model: us.amazon.ergo-1.0 · Attempts: 1 (salvaged) · Duration: 911.498s · Tokens: 12502182/207304 |
