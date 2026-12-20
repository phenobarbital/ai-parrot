# TASK-6612: Register and describe visible semantic aliases

**Feature**: FEAT-1049 - Semantic data access integration
**Spec**: `sdd/specs/semantic-data-access-integration.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6606, TASK-6607, TASK-6611
**Assigned-to**: unassigned

## Context

The declared alias is the only semantic surface a caller should discover. Partition validated requests before physical replay and before comparing requested names with replayed names. Handle Python, file and inline inputs consistently. Keep requirement aliases reserved, independent of successful physical replay. Detect conflicts with configured, catalog, user and protected names before writing. Never overwrite an existing entry. Keep the optional package behind a lazy import and the host setter in the unconditional tool exclusion list.

## Scope

**Ladder**: M3 Manager | R7 | load_catalog, verified: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3167`. Gap N3, search `describe_semantic_dataset` | Goals 1, 3, AC3 | Bind and discover declared aliases | 145

Expose exactly name, metrics, dimensions, time_dimensions and saved_queries. Return sorted names. Filter every derived listing and saved query, including references in ordering or filters. Construct the protected entry privately with the binding already attached and leave existing host-only registration intact.

**NOT in scope**: Other edit sites, new public APIs beyond the specified skeleton, test file edits and documentation. Module estimates apply across its packets.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | Register and describe visible semantic aliases |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.datacatalog.caller import CallerScope
from parrot.datacatalog.catalog import DataCatalog
```

Use the file’s existing imports and local names. Avoid duplicate imports and importing a module from itself.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3167` — DatasetManager.load_catalog — `async def load_catalog(self, caller: CallerScope | None = None) -> list[str]:`
- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2112` — DatasetManager.add_semantic — `def add_semantic( self, name: str, *, model: str, toolkit: Optional[Any] = None, models_dir: Optional[Union[str, Path]] = None, dialect: Optional[str] = None, default_query: Optional[Dict[str, Any]] = None, description: Optional[str] = None, metadata: Optional[Dict[str, Any]] = None, is_active: bool = True, usage_guidance: Optional[Dict[str, List[str]]] = None, **toolkit_kwargs: Any, ) -> str:`
- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:4113` — DatasetManager.list_datasets — `async def list_datasets(self) -> List[Dict[str, Any]]:`
- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:5184` — DatasetManager.get_source_schema — `async def get_source_schema(self, name: str) -> str:`
- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:4224` — DatasetManager._build_datasets_summary_sync — `def _build_datasets_summary_sync(self) -> str:`
- `packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py:142` — SemanticLayerToolkit.list_metrics — `async def list_metrics(self, model: str) -> list[dict]:`
- `packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py:151` — SemanticLayerToolkit.get_dimensions — `async def get_dimensions(self, model: str, metrics: list[str] | None = None) -> list[dict]:`
- `packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py:187` — SemanticLayerToolkit.list_saved_queries — `async def list_saved_queries(self, model: str) -> list[dict]:`
- `packages/ai-parrot/src/parrot/datacatalog/catalog.py:651` — CatalogView.datasources — `def datasources(self) -> list[BaseModel]:`

### Delivered by earlier tasks (verified; use these, do not re-invent them)

In `tool.py` (TASK-6607): `self._semantic_toolkit`, `self._semantic_connections` ({model connection name: catalog
connection_env}), `self._semantic_requirements` (alias -> `SemanticRequirement`), `self._semantic_aliases`,
`self._semantic_bindings` (alias -> object with `.source`, or the source itself), `_invalidate_semantic_bindings()`,
`_semantic_unavailable()` (returns `semantic_unavailable` when the optional package is missing; it has no caller yet,
you must call it) and `_pending_semantic_aliases()`.

From `parrot.semantic.dataset_source` (lazy import only): `SemanticBinding`, a frozen model with fields `catalog`,
`catalog_ref`, `revision`, `connection_env`; `SemanticBinding.revision_of(publication, view)`;
`validate_publication(toolkit, publication)`; `SemanticDataSource(name=, toolkit=, model=, default_query=,
description=)`. Attach the binding with `source._binding = binding` BEFORE the entry is exposed (protected=True).

From `parrot.datacatalog.catalog` (TASK-6605): `await catalog.resolve_semantic_binding(caller, catalog_ref)` returns
`(ResolvedEntry, CatalogView)`; the publication is `resolved.entry.payload` (`.model`, `.tables`). It raises
`CatalogAccessDenied` for unknown and hidden entries alike.

Also required: a `default_query` naming a member or saved query the caller cannot see, or the wrong type of member,
must be rejected at binding (spec M1), with the same `dataset_unavailable` answer.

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
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.load_catalog",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.add_semantic",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.list_datasets",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.get_source_schema",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager._build_datasets_summary_sync",
    "sym:packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py#SemanticLayerToolkit.list_metrics",
    "sym:packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py#SemanticLayerToolkit.get_dimensions",
    "sym:packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py#SemanticLayerToolkit.list_saved_queries",
    "sym:packages/ai-parrot/src/parrot/datacatalog/catalog.py#CatalogView.datasources"
  ]
}
```

## Implementation Notes

**Parallelism**: Consumes publication-free datasources from TASK-6606 (catalog.py). Consumes host setter and requirement state from TASK-6607 (tool.py). Consumes bound _run_governed from TASK-6611 (toolkit.py).

### Key Constraints

Follow §3 M3 and AC3. Preserve caller isolation and avoid exposing credentials or hidden identifiers. Revalidate against the actual dependency revision before editing.

## Implementation Blueprint

### Steps (in order)

1. Resolve each reserved alias independently and check graph, connection map, manifest and visible members before private registration. Attach the checked binding before exposing a protected entry. Keep unbound add_semantic compatible.
2. Expose only sorted visible names for metrics, dimensions, time dimensions and expanded saved queries. Use the same intersection for summaries, schema and suggestions. Suppress hidden aliases and avoid offering the unrestricted toolkit.
3. Compare unknown and denied responses for dataset_unavailable. Reject hidden order/filter references, invalid defaults and model replacement. No result or raw exception may leak hidden identities.

### `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fc '    async def load_catalog(self, caller: CallerScope | None = None) -> list[str]:' packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py)
# Attachment context: `    async def load_catalog(self, caller: CallerScope | None = None) -> list[str]:` (verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3167)
# DatasetManager.load_catalog DatasetManager.add_semantic DatasetManager.list_datasets DatasetManager.get_source_schema DatasetManager._build_datasets_summary_sync — preserve unrelated members. Use the exact method sites in the contract.
async def describe_semantic_dataset(self, name: str) -> dict[str, Any]:
    """Describe a freshly authorized alias. Return the same unavailable error for hidden and unknown names."""

async def _bind_semantic_datasets(self, caller: CallerScope) -> list[str]:
    """Register declared, authorized sources privately. Drop revoked entries and isolate failures by alias."""
# FILL IN: Expose only sorted visible names for metrics, dimensions, time dimensions and expanded saved queries. Use the same intersection for summaries, schema and suggestions. Suppress hidden aliases and avoid offering the unrestricted toolkit. [AC3]
```

**Why**: The agent must not infer the existence of an inaccessible model from autocomplete or errors.

### FILL IN checklist

- [ ] Complete the marked edits without widening file or API scope.
- [ ] The agent must not infer the existence of an inaccessible model from autocomplete or errors.
- [ ] Verify the failure case and remove all planning markers.

## Acceptance Criteria

**Feature trace**: AC3. Only declared, visible aliases and authorized members appear on any discovery surface. Hidden aliases and unknown names are indistinguishable.

- [ ] The agent must not infer the existence of an inaccessible model from autocomplete or errors.
- [ ] Compare unknown and denied responses for dataset_unavailable. Reject hidden order/filter references, invalid defaults and model replacement. No result or raw exception may leak hidden identities.
- [ ] Validation passes and declared file boundaries are respected.

## Validation Commands

- `pytest packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py -q`

## Test Specification

The declared alias is the only semantic surface a caller should discover. Use existing focused regressions here. M6 owns the new cross-component tests.

## Agent Instructions

Use the feature worktree. Check dependencies in `sdd/tasks/index/semantic-data-access-integration.json`, confirm anchors before editing, complete every blueprint gap and run the validation command. Record completion evidence through the SDD task finalizer.

## Completion Note


- Task: TASK-6612
- Feature: semantic-data-access-integration
- Implementation SHA: 5e371638ba6ccbf546f446e6815b7050d1cbac64
- Closed at (UTC): 2026-12-19T03:33:29+00:00
- Fix commits: 5e371638ba6ccbf546f446e6815b7050d1cbac64

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| feedback_id | coder-feedback:b78e4dfe5a121de0f9f0bec7 |
| review | Ownership check now unwraps the guard wrapper. datacatalog + semantic on the fix: 442 passed, 3 failures unrelated to this branch (2 also fail on origin/dev, 1 sandbox read denial). |
| seat_summary | Seats: ergo (us.amazon.ergo-1.0) x3, rejected for scratch files and salvaged; then kimi-k3 (nova, us.moonshotai.kimi-k3) · Attempts: 4 · Duration: 196.389s (final) · Tokens: 2516680/7291 (final) |

**Correction (added after finalize):** the review defect recorded above is not real. Self-governed sources are never
wrapped by `_make_source`, so the ownership check worked as delivered. Fix 5e371638ba was dead code and is reverted;
feedback `coder-feedback:b78e4dfe5a121de0f9f0bec7` (pattern `wrapper-identity-check`) is a false positive.
