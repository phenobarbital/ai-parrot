# TASK-6232: Explicit exemptions for trusted infrastructure

**Feature**: FEAT-988 — Data Catalog

**Spec**: `sdd/specs/data-catalog.spec.md`

**Status**: done

**Priority**: high

**Estimated effort**: S (1–2h)

**Depends-on**: TASK-6225, TASK-6226

**Assigned-to**: unassigned


## Context


Implement spec module(s) M11 for the default-deny data catalog. The approved spec is authoritative; this task supplies bounded implementation and verification instructions.


## Scope


**Ladder**: R6 · reuses construction sites — verified: `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py:275`, `packages/ai-parrot-tools/src/parrot_tools/navigator/toolkit.py:139`, `packages/ai-parrot/src/parrot/knowledge/wiki/schema/producers/live.py:18`, `packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py:96`, `packages/ai-parrot-semantic/src/parrot/semantic/accounting/toolkit.py:173`, `packages/ai-parrot-tools/src/parrot_tools/metrics/toolkit.py:72` · est. ~25 LOC — M11: trusted consumers and MetricsToolkit

Pass TRUSTED_INTERNAL only at PgGraphAdapter, toolkit_for, NavigatorToolkit and the two default semantic Executor construction sites. Preserve caller-injected semantic toolkits unchanged and retain their existing governance pipeline.

**NOT in scope**: other tasks’ implementation files, clients/base.py, new dependencies, changing RequestScope, or broad refactoring.

**Parallelism**: Explicit exemptions for trusted infrastructure: TASK-6225: serialize writes to packages/ai-parrot/tests/datacatalog/test_sql_toolkit_gate.py; TASK-6226: consume packages/ai-parrot/src/parrot/tools/databasequery/toolkit.py.


## Files to Create / Modify


| File | Action | Description |

|---|---|---|

| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py` | MODIFY | Scoped module deliverable |

| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/producers/live.py` | MODIFY | Scoped module deliverable |

| `packages/ai-parrot-tools/src/parrot_tools/navigator/toolkit.py` | MODIFY | Scoped module deliverable |

| `packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py` | MODIFY | Scoped module deliverable |

| `packages/ai-parrot-semantic/src/parrot/semantic/accounting/toolkit.py` | MODIFY | Scoped module deliverable |

| `packages/ai-parrot/tests/datacatalog/test_sql_toolkit_gate.py` | MODIFY | Acceptance tests |


## Codebase Contract (Anti-Hallucination)


Verified against checkout `c9e8ca8bc2`. Existing symbols below were reread; feature outputs are explicitly labeled, not claimed to exist.


### Verified Imports


```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/models.py`; available after its producer dependency

```python
import pytest
```
standard library / installed project dependency

```python
from unittest.mock import AsyncMock, MagicMock
```
stdlib, or installed dependency verified in pyproject.toml and existing import sites

```python
from parrot.datacatalog.models import CatalogEntry, CatalogGrant, Confidentiality, TRUSTED_INTERNAL
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/models.py`; available after its producer dependency


### Existing Signatures to Use


- `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py:262` — `class PgGraphAdapter()`; symbol `sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py#PgGraphAdapter`.

- `packages/ai-parrot/src/parrot/knowledge/wiki/schema/producers/live.py:15` — `logger = logging.getLogger(__name__)`; symbol `sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/producers/live.py#logger`.

- `packages/ai-parrot-tools/src/parrot_tools/navigator/toolkit.py:42` — `class NavigatorToolkit(PostgresToolkit)`; symbol `sym:packages/ai-parrot-tools/src/parrot_tools/navigator/toolkit.py#NavigatorToolkit`.

- `packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py:38` — `class SemanticLayerToolkit(AbstractToolkit)`; symbol `sym:packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py#SemanticLayerToolkit`.

- `packages/ai-parrot-semantic/src/parrot/semantic/accounting/toolkit.py:111` — `class AccountingToolkit(AbstractToolkit)`; symbol `sym:packages/ai-parrot-semantic/src/parrot/semantic/accounting/toolkit.py#AccountingToolkit`.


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
      "path": "packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/wiki/schema/producers/live.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/navigator/toolkit.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-semantic/src/parrot/semantic/accounting/toolkit.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/datacatalog/test_sql_toolkit_gate.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py#PgGraphAdapter",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/producers/live.py#logger",
    "sym:packages/ai-parrot-tools/src/parrot_tools/navigator/toolkit.py#NavigatorToolkit",
    "sym:packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py#SemanticLayerToolkit",
    "sym:packages/ai-parrot-semantic/src/parrot/semantic/accounting/toolkit.py#AccountingToolkit"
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


### `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py` (MODIFY)


- `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py:275`; occurrences: 1; exact anchor:
```text
        self._toolkit = PostgresToolkit(
```

```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
# ADD to the exact internal toolkit constructor identified by the verified anchor:
data_catalog=TRUSTED_INTERNAL,
# Preserve all existing constructor arguments and caller-supplied toolkit instances.
# Semantic Executor sites change only DatabaseQueryToolkit() to the keyword-bearing constructor.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot/src/parrot/knowledge/wiki/schema/producers/live.py` (MODIFY)


- `packages/ai-parrot/src/parrot/knowledge/wiki/schema/producers/live.py:18`; occurrences: 1; exact anchor:
```text
def toolkit_for(cfg: SchemaSourceConfig, dsn: str) -> SQLToolkit:
```

```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
# ADD to the exact internal toolkit constructor identified by the verified anchor:
data_catalog=TRUSTED_INTERNAL,
# Preserve all existing constructor arguments and caller-supplied toolkit instances.
# Semantic Executor sites change only DatabaseQueryToolkit() to the keyword-bearing constructor.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot-tools/src/parrot_tools/navigator/toolkit.py` (MODIFY)


- `packages/ai-parrot-tools/src/parrot_tools/navigator/toolkit.py:143`; occurrences: 1; exact anchor:
```text
            tables=self._NAVIGATOR_TABLES,
```

```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
# ADD to the exact internal toolkit constructor identified by the verified anchor:
data_catalog=TRUSTED_INTERNAL,
# Preserve all existing constructor arguments and caller-supplied toolkit instances.
# Semantic Executor sites change only DatabaseQueryToolkit() to the keyword-bearing constructor.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py` (MODIFY)


- `packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py:96`; occurrences: 1; exact anchor:
```text
        self._executor = Executor(database_toolkit or DatabaseQueryToolkit(), ConnectionResolver())
```

```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
# ADD to the exact internal toolkit constructor identified by the verified anchor:
data_catalog=TRUSTED_INTERNAL,
# Preserve all existing constructor arguments and caller-supplied toolkit instances.
# Semantic Executor sites change only DatabaseQueryToolkit() to the keyword-bearing constructor.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot-semantic/src/parrot/semantic/accounting/toolkit.py` (MODIFY)


- `packages/ai-parrot-semantic/src/parrot/semantic/accounting/toolkit.py:173`; occurrences: 1; exact anchor:
```text
            Executor(database_toolkit or DatabaseQueryToolkit(), ConnectionResolver()), result_limit=result_limit
```

```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
# ADD to the exact internal toolkit constructor identified by the verified anchor:
data_catalog=TRUSTED_INTERNAL,
# Preserve all existing constructor arguments and caller-supplied toolkit instances.
# Semantic Executor sites change only DatabaseQueryToolkit() to the keyword-bearing constructor.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot/tests/datacatalog/test_sql_toolkit_gate.py` (MODIFY)


File does not exist in the baseline; it is created by TASK-6224. Do not CREATE it again. After that dependency lands, verify this declared anchor (expected occurrence: 1) before appending:
```text
async def test_execute_query_table_gate() -> None:
```

```python
import pytest
from unittest.mock import AsyncMock, MagicMock
from parrot.datacatalog.models import CatalogEntry, CatalogGrant, Confidentiality, TRUSTED_INTERNAL
# APPEND cases and local fixtures; preserve all previous tests.
@pytest.mark.asyncio
async def test_trusted_internal_construction_sites() -> None:
    """Verify this task scope and acceptance matrix using real catalog boundaries."""
    # FILL IN: scope-specific cases, recording I/O fakes, negative assertions and concurrency.
    raise NotImplementedError
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### FILL IN checklist


- [ ] `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot/src/parrot/knowledge/wiki/schema/producers/live.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot-tools/src/parrot_tools/navigator/toolkit.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot-semantic/src/parrot/semantic/accounting/toolkit.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot/tests/datacatalog/test_sql_toolkit_gate.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.


## Acceptance Criteria


- [ ] AC 44–45: exactly the declared production exemption sites; no global config switch or sentinel deserialization.

- [ ] Construction tests confirm the sentinel reaches default internal toolkit instances and supplied instances are preserved.

- [ ] The SQL gate test file is serialized after the Postgres/non-SQL task.


## Validation Commands


- `pytest packages/ai-parrot/tests/datacatalog/test_sql_toolkit_gate.py -q`


## Test Specification


Use the blueprint cases and the acceptance matrix above. Record denied backend calls, not only returned text. Use local fixtures; preserve existing regression assertions. For policy tests, load the actual sample through the installed evaluator. Test logs belong in artifacts/logs/.


## Agent Instructions


1. Provision the feature worktree with `parrot sdd worktree ensure`; implement only the files in this task.

2. Verify all Depends-on tasks are done and any explicit external prerequisite is present.

3. Recheck Codebase Contract and anchor counts before editing; refresh the task contract if dependencies changed a file.

4. Use black (120 columns), ruff and the listed validation commands; preserve unrelated changes.

5. Commit implementation and task state; finalize through `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD. Do not manually move the task or fabricate completion evidence.


## Completion Note



- Task: TASK-6232
- Feature: data-catalog
- Implementation SHA: 3bfd739d244c765dbcab99627596f89204f09c4a
- Closed at (UTC): 2026-12-08T04:44:34+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: agy · Backend: google_coding · Model: gemini-4-neon-high · Attempts: 1 · Duration: 330.4s · Tokens: 414360/22558 · remaining merge-tier failures are querysource and linked-surface tests owned by TASK-6234/6235/6237 |
