# TASK-6234: QuerySource regression fixtures — batch 1

**Feature**: FEAT-988 — Data Catalog

**Spec**: `sdd/specs/data-catalog.spec.md`

**Status**: done

**Priority**: medium

**Estimated effort**: M (2–4h)

**Depends-on**: TASK-6223

**Assigned-to**: unassigned


## Context


Implement spec module(s) M12 for the default-deny data catalog. The approved spec is authoritative; this task supplies bounded implementation and verification instructions.


## Scope


**Ladder**: R6 · reuses every test and example that builds a gated toolkit · est. 0 LOC — M12: existing tests and examples

Migrate each declared constructor/helper to an explicit trusted sentinel for toolkit-internal tests or an in-memory catalog for authorization/configuration tests. Preserve tenant guard assertions, snapshots and public tool schemas.

**NOT in scope**: other tasks’ implementation files, clients/base.py, new dependencies, changing RequestScope, or broad refactoring.

**Already migrated by TASK-6222**: `tests/querysource/test_catalog.py` and `test_catalog_tenant.py` already pass
`data_catalog=TRUSTED_INTERNAL`; verify them, do not duplicate the argument.

**Parallelism**: QuerySource regression fixtures — batch 1: TASK-6223: consume packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py, packages/ai-parrot-tools/src/parrot_tools/querysource/config.py, packages/ai-parrot/src/parrot/mcp/_toolkit_templates/querysource.yaml.


## Files to Create / Modify


| File | Action | Description |

|---|---|---|

| `packages/ai-parrot-tools/tests/querysource/test_build_linked_dashboard_tool.py` | MODIFY | Acceptance tests |

| `packages/ai-parrot-tools/tests/querysource/test_build_linked_python_transform.py` | MODIFY | Acceptance tests |

| `packages/ai-parrot-tools/tests/querysource/test_build_linked_surface_tool.py` | MODIFY | Acceptance tests |

| `packages/ai-parrot-tools/tests/querysource/test_catalog.py` | MODIFY | Acceptance tests |

| `packages/ai-parrot-tools/tests/querysource/test_catalog_tenant.py` | MODIFY | Acceptance tests |

| `packages/ai-parrot-tools/tests/querysource/test_components_validate.py` | MODIFY | Acceptance tests |

| `packages/ai-parrot-tools/tests/querysource/test_dashboard_widget_model.py` | MODIFY | Acceptance tests |

| `packages/ai-parrot-tools/tests/querysource/test_execute_slug.py` | MODIFY | Acceptance tests |


## Codebase Contract (Anti-Hallucination)


Verified against checkout `c9e8ca8bc2`. Existing symbols below were reread; feature outputs are explicitly labeled, not claimed to exist.


### Verified Imports


```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/models.py`; available after its producer dependency


### Existing Signatures to Use


- `packages/ai-parrot-tools/tests/querysource/test_build_linked_dashboard_tool.py:13` — `SLUG = "epson_field_activity"`; symbol `sym:packages/ai-parrot-tools/tests/querysource/test_build_linked_dashboard_tool.py#SLUG`.

- `packages/ai-parrot-tools/tests/querysource/test_build_linked_python_transform.py:13` — `COMPONENT = {"component": "Chart", "type": "bar", "x": "day", "y": ["visits"]}`; symbol `sym:packages/ai-parrot-tools/tests/querysource/test_build_linked_python_transform.py#COMPONENT`.

- `packages/ai-parrot-tools/tests/querysource/test_build_linked_surface_tool.py:17` — `def fake_core_qs(patched_qs, monkeypatch)`; symbol `sym:packages/ai-parrot-tools/tests/querysource/test_build_linked_surface_tool.py#fake_core_qs`.

- `packages/ai-parrot-tools/tests/querysource/test_catalog.py:6` — `async def test_get_uses_per_call_connection_and_no_cache(patched_qs)`; symbol `sym:packages/ai-parrot-tools/tests/querysource/test_catalog.py#test_get_uses_per_call_connection_and_no_cache`.

- `packages/ai-parrot-tools/tests/querysource/test_catalog_tenant.py:15` — `class _TenantError(Exception)`; symbol `sym:packages/ai-parrot-tools/tests/querysource/test_catalog_tenant.py#_TenantError`.

- `packages/ai-parrot-tools/tests/querysource/test_components_validate.py:9` — `class CI()`; symbol `sym:packages/ai-parrot-tools/tests/querysource/test_components_validate.py#CI`.

- `packages/ai-parrot-tools/tests/querysource/test_dashboard_widget_model.py:12` — `def test_dashboard_widget_defaults() -> None`; symbol `sym:packages/ai-parrot-tools/tests/querysource/test_dashboard_widget_model.py#test_dashboard_widget_defaults`.

- `packages/ai-parrot-tools/tests/querysource/test_execute_slug.py:8` — `class _Exc()`; symbol `sym:packages/ai-parrot-tools/tests/querysource/test_execute_slug.py#_Exc`.


### Does NOT Exist


- `parrot.catalog` and `ResourceType.CATALOG` are not catalog APIs; do not invent them.

- A named connection registry is not provided. Resolve declared environment variable names only.

- Feature-created files and methods in this task do not exist in the verified baseline; follow the CREATE blocks and producer dependencies.

- `RequestScope.tenants` is not present before FEAT-989; core callers must not import server runtime modules.


## Complexity Contract


```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-tools/tests/querysource/test_build_linked_dashboard_tool.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/tests/querysource/test_build_linked_python_transform.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/tests/querysource/test_build_linked_surface_tool.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/tests/querysource/test_catalog.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/tests/querysource/test_catalog_tenant.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/tests/querysource/test_components_validate.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/tests/querysource/test_dashboard_widget_model.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/tests/querysource/test_execute_slug.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/tests/querysource/test_build_linked_dashboard_tool.py#SLUG",
    "sym:packages/ai-parrot-tools/tests/querysource/test_build_linked_python_transform.py#COMPONENT",
    "sym:packages/ai-parrot-tools/tests/querysource/test_build_linked_surface_tool.py#fake_core_qs",
    "sym:packages/ai-parrot-tools/tests/querysource/test_catalog.py#test_get_uses_per_call_connection_and_no_cache",
    "sym:packages/ai-parrot-tools/tests/querysource/test_catalog_tenant.py#_TenantError",
    "sym:packages/ai-parrot-tools/tests/querysource/test_components_validate.py#CI",
    "sym:packages/ai-parrot-tools/tests/querysource/test_dashboard_widget_model.py#test_dashboard_widget_defaults",
    "sym:packages/ai-parrot-tools/tests/querysource/test_execute_slug.py#_Exc"
  ]
}
```


## Implementation Notes


Use async I/O and existing logging. Preserve existing behavior behind the explicit trusted sentinel; configuration never grants that sentinel. Dependencies are already in the workspace; do not install new libraries. Planning FILL IN markers are permitted here only; completed implementation must contain no placeholders.


## Implementation Blueprint


### Steps (in order)


1. Verify dependency outputs and the anchors below — because code may have moved after decomposition.

2. Apply each declared file block, preserving existing method arguments and return shapes — because callers rely on those contracts.

3. Complete the task-specific scope and acceptance cases — because both successful and denied paths must be observable.

4. Run only the listed validation commands with package PYTHONPATH set for the worktree — because the shared venv points at the main checkout.


### `packages/ai-parrot-tools/tests/querysource/test_build_linked_dashboard_tool.py` (MODIFY)


- `packages/ai-parrot-tools/tests/querysource/test_build_linked_dashboard_tool.py:78`; occurrences: 1; exact anchor:
```text
    """Eight widgets yield one TOOL-origin surface with eight sources."""
    toolkit = QuerysourceToolkit(dsn="postgres://fake")
    result = await toolkit.build_linked_dashboard(_widgets(), title="Dash")
```
Constructor sites verified at lines 79, 98, 111, 119, 128, 136, 180, 210, 249, 257, 272, 280, 296, 305. Inspect multiline arguments at every site.

```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
# FILL IN: add data_catalog=TRUSTED_INTERNAL to each toolkit-internal constructor below.
# Access-control/config tests instead construct a minimal InMemoryCatalogStore/DataCatalog.
# Preserve denial assertions and update helper constructor signatures, not production behavior.
# For catalog-aware default tests, explicitly assert None denies and trusted identity passes.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot-tools/tests/querysource/test_build_linked_python_transform.py` (MODIFY)


- `packages/ai-parrot-tools/tests/querysource/test_build_linked_python_transform.py:24`; occurrences: 1; exact anchor:
```text
async def test_unregistered_transformer_rejected(fake_core_qs, py_registry):
    toolkit = QuerysourceToolkit(dsn="postgres://fake")
    with pytest.raises(InvalidConditionsError, match="invalid python transform"):
```
Constructor sites verified at lines 25, 31, 41, 47. Inspect multiline arguments at every site.

```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
# FILL IN: add data_catalog=TRUSTED_INTERNAL to each toolkit-internal constructor below.
# Access-control/config tests instead construct a minimal InMemoryCatalogStore/DataCatalog.
# Preserve denial assertions and update helper constructor signatures, not production behavior.
# For catalog-aware default tests, explicitly assert None denies and trusted identity passes.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot-tools/tests/querysource/test_build_linked_surface_tool.py` (MODIFY)


- `packages/ai-parrot-tools/tests/querysource/test_build_linked_surface_tool.py:54`; occurrences: 1; exact anchor:
```text
    """The tool builds a TOOL-origin envelope after exactly one execution."""
    toolkit = QuerysourceToolkit(dsn="postgres://fake")
    result = await toolkit.build_linked_surface(
```
Constructor sites verified at lines 55, 68, 81, 92, 107, 123, 132, 183. Inspect multiline arguments at every site.

```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
# FILL IN: add data_catalog=TRUSTED_INTERNAL to each toolkit-internal constructor below.
# Access-control/config tests instead construct a minimal InMemoryCatalogStore/DataCatalog.
# Preserve denial assertions and update helper constructor signatures, not production behavior.
# For catalog-aware default tests, explicitly assert None denies and trusted identity passes.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot-tools/tests/querysource/test_catalog.py` (MODIFY)


- `packages/ai-parrot-tools/tests/querysource/test_catalog.py:7`; occurrences: 1; exact anchor:
```text
    cat = SlugCatalog("postgres://fake", TenantGuard(["epson"]))
```
Constructor sites verified at lines 7, 14, 28, 33. Inspect multiline arguments at every site.

```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
# FILL IN: add data_catalog=TRUSTED_INTERNAL to each toolkit-internal constructor below.
# Access-control/config tests instead construct a minimal InMemoryCatalogStore/DataCatalog.
# Preserve denial assertions and update helper constructor signatures, not production behavior.
# For catalog-aware default tests, explicitly assert None denies and trusted identity passes.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot-tools/tests/querysource/test_catalog_tenant.py` (MODIFY)


- `packages/ai-parrot-tools/tests/querysource/test_catalog_tenant.py:94`; occurrences: 1; exact anchor:
```text
async def test_catalog_get_tenant_uses_definition_repository(fake_repo):
    catalog = SlugCatalog("postgres://fake", TenantGuard(None))
    rec = await catalog.get("epson_field_activity", tenant="acme")
```
Constructor sites verified at lines 95, 102, 108, 116, 123. Inspect multiline arguments at every site.

```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
# FILL IN: add data_catalog=TRUSTED_INTERNAL to each toolkit-internal constructor below.
# Access-control/config tests instead construct a minimal InMemoryCatalogStore/DataCatalog.
# Preserve denial assertions and update helper constructor signatures, not production behavior.
# For catalog-aware default tests, explicitly assert None denies and trusted identity passes.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot-tools/tests/querysource/test_components_validate.py` (MODIFY)


- `packages/ai-parrot-tools/tests/querysource/test_components_validate.py:50`; occurrences: 1; exact anchor:
```text
    tk = QuerysourceToolkit(dsn="postgres://fake")
```
Constructor sites verified at lines 50, 68, 76, 80. Inspect multiline arguments at every site.

```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
# FILL IN: add data_catalog=TRUSTED_INTERNAL to each toolkit-internal constructor below.
# Access-control/config tests instead construct a minimal InMemoryCatalogStore/DataCatalog.
# Preserve denial assertions and update helper constructor signatures, not production behavior.
# For catalog-aware default tests, explicitly assert None denies and trusted identity passes.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot-tools/tests/querysource/test_dashboard_widget_model.py` (MODIFY)


- `packages/ai-parrot-tools/tests/querysource/test_dashboard_widget_model.py:43`; occurrences: 1; exact anchor:
```text
    toolkit = QuerysourceToolkit(dsn="postgres://fake", forced_conditions={"program": "epson"})
```
Constructor sites verified at lines 43. Inspect multiline arguments at every site.

```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
# FILL IN: add data_catalog=TRUSTED_INTERNAL to each toolkit-internal constructor below.
# Access-control/config tests instead construct a minimal InMemoryCatalogStore/DataCatalog.
# Preserve denial assertions and update helper constructor signatures, not production behavior.
# For catalog-aware default tests, explicitly assert None denies and trusted identity passes.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot-tools/tests/querysource/test_execute_slug.py` (MODIFY)


- `packages/ai-parrot-tools/tests/querysource/test_execute_slug.py:44`; occurrences: 1; exact anchor:
```text
    tk = QuerysourceToolkit(dsn="postgres://fake", max_rows=200)
```
Constructor sites verified at lines 44, 59, 65, 70. Inspect multiline arguments at every site.

```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
# FILL IN: add data_catalog=TRUSTED_INTERNAL to each toolkit-internal constructor below.
# Access-control/config tests instead construct a minimal InMemoryCatalogStore/DataCatalog.
# Preserve denial assertions and update helper constructor signatures, not production behavior.
# For catalog-aware default tests, explicitly assert None denies and trusted identity passes.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### FILL IN checklist


- [ ] `packages/ai-parrot-tools/tests/querysource/test_build_linked_dashboard_tool.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot-tools/tests/querysource/test_build_linked_python_transform.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot-tools/tests/querysource/test_build_linked_surface_tool.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot-tools/tests/querysource/test_catalog.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot-tools/tests/querysource/test_catalog_tenant.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot-tools/tests/querysource/test_components_validate.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot-tools/tests/querysource/test_dashboard_widget_model.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot-tools/tests/querysource/test_execute_slug.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.


## Acceptance Criteria


- [ ] AC 47: all existing assertions remain meaningful under the default-deny constructor.

- [ ] Tests of default deny must not be changed into trusted success tests; test fakes accept the new constructor keywords.

- [ ] No production files or new test files are introduced.


## Validation Commands


- `pytest packages/ai-parrot-tools/tests/querysource/test_build_linked_dashboard_tool.py packages/ai-parrot-tools/tests/querysource/test_build_linked_python_transform.py packages/ai-parrot-tools/tests/querysource/test_build_linked_surface_tool.py packages/ai-parrot-tools/tests/querysource/test_catalog.py packages/ai-parrot-tools/tests/querysource/test_catalog_tenant.py packages/ai-parrot-tools/tests/querysource/test_components_validate.py packages/ai-parrot-tools/tests/querysource/test_dashboard_widget_model.py packages/ai-parrot-tools/tests/querysource/test_execute_slug.py -q`


## Test Specification


Use the blueprint cases and the acceptance matrix above. Record denied backend calls, not only returned text. Use local fixtures; preserve existing regression assertions. For policy tests, load the actual sample through the installed evaluator. Test logs belong in artifacts/logs/.


## Agent Instructions


1. Provision the feature worktree with `parrot sdd worktree ensure`; implement only the files in this task.

2. Verify all Depends-on tasks are done and any explicit external prerequisite is present.

3. Recheck Codebase Contract and anchor counts before editing; refresh the task contract if dependencies changed a file.

4. Use black (120 columns), ruff and the listed validation commands; preserve unrelated changes.

5. Commit implementation and task state; finalize through `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD. Do not manually move the task or fabricate completion evidence.


## Completion Note


Seat: agy · Backend: google_coding · Model: gemini-4-neon-high · Attempts: 1 · Duration: 165.5s.
Reviewed with no corrections: no assertions or tests removed. Its querysource files are green; the remaining 12
querysource failures belong to TASK-6235.
Closed with `close_task.sh`: the task merge was no longer HEAD after TASK-6231, so `finalize` could not run.
