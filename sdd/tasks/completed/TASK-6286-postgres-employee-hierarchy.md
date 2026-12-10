# TASK-6286: Implement the Postgres employee hierarchy service

**Feature**: FEAT-999 — Session userdata Layer, UserToolkit and EmployeeToolkit
**Spec**: `sdd/specs/session-userdata-layer.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Implement spec §3 Module 8 for FEAT-999.


## Scope

**Ladder**: R7 · reuses `asyncdb` `AsyncDB('pg', dsn=...)` pattern (`userinfo.py:112-120`), `default_dsn` / `EMPLOYEES_TABLE` (`conf.py:72,684`), the source query of the ArangoDB import (`interfaces/hierarchy.py:232-247`). Nothing queries the hierarchy in SQL: Does NOT Exist `parrot.auth.hierarchy` / `WITH RECURSIVE` over `EMPLOYEES_TABLE` (query: `grep -rn "WITH RECURSIVE\|reports_to_associate_id" packages/*/src --include=*.py`, only the ArangoDB import) · est. ~230 LOC

Binding spec row:

| M8: Postgres hierarchy service | R7 | `asyncdb` `AsyncDB('pg', dsn=...)` pattern (`userinfo.py:112-120`), `default_dsn` / `EMPLOYEES_TABLE` (`conf.py:72,684`), the source query of the ArangoDB import (`interfaces/hierarchy.py:232-247`). Nothing queries the hierarchy in SQL: Does NOT Exist `parrot.auth.hierarchy` / `WITH RECURSIVE` over `EMPLOYEES_TABLE` (query: `grep -rn "WITH RECURSIVE\|reports_to_associate_id" packages/*/src --include=*.py`, only the ArangoDB import) | G7, AC20 | 1 model, 1 service, 9 methods | ~230 |

Implement EmployeeRecord and the nine service methods from M8. Query active rows only, validate [schema.]table, bind all values, enforce MAX_DEPTH=50 and visited-path cycle guards. Database errors propagate; unknown employees use empty/None/False results. Lazy exports belong to TASK-6287.

**NOT in scope**: unrelated refactors, new dependencies, new public APIs beyond the spec,
provider client changes, database migrations, or changes outside the file table.

**Parallelism**: `parallel: true`. No dependencies: creates auth/hierarchy.py and its own unit/PG tests. PG tests use a unique scratch table only with PARROT_TEST_PG_DSN; no shared schema, migration, lockfile or conftest changes.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/auth/hierarchy.py` | CREATE | Replace the copied ArangoDB hierarchy with bounded source queries. |
| `packages/ai-parrot/tests/auth/test_employee_hierarchy_service.py` | CREATE | fake-connection hierarchy query contracts |
| `packages/ai-parrot/tests/auth/test_employee_hierarchy_service_pg.py` | CREATE | optional isolated PostgreSQL recursive-query execution |

## Codebase Contract (Anti-Hallucination)

Verified against `c14e2b5b1b55376f1ecf09827718d2c36d799c36`. Imports supplied by dependencies are explicitly prospective,
not claims that those modules exist on the base branch. Reverify after dependencies land.

### Verified Imports

```python
import logging
import re
import os
from uuid import uuid4
from typing import ClassVar
from asyncdb import AsyncDB
from pydantic import BaseModel, ConfigDict
from parrot.conf import default_dsn, EMPLOYEES_TABLE
import pytest
from parrot.auth.hierarchy import EmployeeHierarchyService, EmployeeRecord  # created here
```

Standard-library imports are runtime built-ins; `pydantic` and `asyncdb` are already declared
in `packages/ai-parrot/pyproject.toml:54,137`; pytest is declared in root `pyproject.toml:64`.
Retain existing imports in MODIFY files unless this task explicitly removes their last use.

### Existing Signatures to Use

`userinfo.py:112-120,132-137`: lazy AsyncDB("pg", dsn=...) and `async with await db.connection() as conn`; `await conn.fetch_one(sql, *params)` / fetch_all. `interfaces/hierarchy.py:232-247`: source columns associate_id, associate_oid, display_name, job_code, position_id, corporate_email, department, reports_to_associate_id, region; status = Active. `conf.py:72-76,684`: default_dsn may be None; EMPLOYEES_TABLE defaults to troc.troc_employees.

Verified symbol IDs:
- `sym:packages/ai-parrot/src/parrot/auth/userinfo.py#UserInfoService._get_db`
- `sym:packages/ai-parrot/src/parrot/interfaces/hierarchy.py#EmployeeHierarchyManager.import_from_postgres`

### Does NOT Exist

- parrot.auth.hierarchy, EmployeeRecord and EmployeeHierarchyService do not yet exist.
- There is no SQL hierarchy service to extend; do not import the ArangoDB manager.
- No new cache, public query helper or dependency is authorized by this task.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/auth/hierarchy.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/auth/test_employee_hierarchy_service.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/auth/test_employee_hierarchy_service_pg.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/auth/userinfo.py#UserInfoService._get_db",
    "sym:packages/ai-parrot/src/parrot/interfaces/hierarchy.py#EmployeeHierarchyManager.import_from_postgres"
  ]
}
```

## Implementation Notes

Use the shared virtualenv from the main checkout. In the implementation worktree set
`PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src:packages/ai-parrot-server/src`
so tests import the worktree. Keep logs under `artifacts/logs/FEAT-999/`.
Use black (120 columns), ruff on changed Python files, strict type hints, Google docstrings,
and async I/O. Blueprint gaps are planning markers: remove all unfinished placeholders
from completed implementation files. Do not copy ellipses or FILL IN markers into a final commit.
No Delegation Contract is signed: the remaining test bodies and behavior checks need implementation judgment.

## Implementation Blueprint

### Steps (in order)

1. Implement lazy AsyncDB access and row mapping — because the source schema is fixed and no copy is needed.
2. Implement bounded recursive queries and relationship precedence — because dirty HR cycles must terminate.
3. Test SQL/parameters with fakes, then an opt-in unique scratch table — because fake rows cannot validate SQL semantics.

### `packages/ai-parrot/src/parrot/auth/hierarchy.py` (CREATE)



```python
"""Bounded Postgres employee hierarchy queries (FEAT-999)."""
import logging
import re
from typing import ClassVar
from asyncdb import AsyncDB
from pydantic import BaseModel, ConfigDict
from parrot.conf import default_dsn, EMPLOYEES_TABLE

class EmployeeRecord(BaseModel):
    """An active EMPLOYEES_TABLE row with its distance from the subject."""
    model_config = ConfigDict(frozen=True)
    employee_id: str
    associate_oid: str | None = None
    display_name: str | None = None
    email: str | None = None
    job_code: str | None = None
    position_id: str | None = None
    department: str | None = None
    program: str | None = None
    reports_to: str | None = None
    level: int = 0

class EmployeeHierarchyService:
    """Query active employees using validated identifiers and bound values."""
    MAX_DEPTH: ClassVar[int] = 50
    def __init__(self, dsn: str | None = None, table: str | None = None) -> None:
        """Configure lazy Postgres access; reject invalid table identifiers."""
        self.logger = logging.getLogger(__name__)
        self._dsn = default_dsn if dsn is None else dsn
        self._table = EMPLOYEES_TABLE if table is None else table
        self._db: AsyncDB | None = None
        # FILL IN: validate [schema.]table immediately; AC20, no blank override fallback.
    async def get_employee(self, employee_id: str) -> EmployeeRecord | None:
        """Return the active employee or None; database errors propagate."""
        # FILL IN: bound lookup and exact row aliases; AC20.
        raise NotImplementedError
    async def get_superiors(self, employee_id: str, levels: int | None = None) -> list[EmployeeRecord]:
        """Return managers nearest first, with positive bounded levels."""
        # FILL IN: upward recursive SQL, visited path and MAX_DEPTH; AC20.
        raise NotImplementedError
    async def get_direct_reports(self, employee_id: str) -> list[EmployeeRecord]:
        """Return active direct reports, or an empty list."""
        # FILL IN: parent equality with bound employee_id; AC20.
        raise NotImplementedError
    async def get_subordinates(self, employee_id: str, depth: int | None = None) -> list[EmployeeRecord]:
        """Return the subtree to a positive bounded depth with levels."""
        # FILL IN: downward recursive SQL with cycle guard; AC20.
        raise NotImplementedError
    async def get_colleagues(self, employee_id: str) -> list[EmployeeRecord]:
        """Return peers excluding self; no manager means no peers."""
        # FILL IN: active rows sharing a non-null parent; AC20.
        raise NotImplementedError
    async def is_manager(self, employee_id: str) -> bool:
        """Whether the employee has active direct reports."""
        # FILL IN: bounded existence query; AC20.
        raise NotImplementedError
    async def reports_to(self, employee_id: str, manager_id: str) -> bool:
        """Whether manager_id appears in the employee's bounded chain."""
        # FILL IN: recursive ancestry; AC20.
        raise NotImplementedError
    async def same_department(self, employee_id: str, other_id: str) -> bool:
        """Whether two active employees have the same known department."""
        # FILL IN: bound lookups; missing employees yield False; AC20.
        raise NotImplementedError
    async def get_relationship(self, employee_id: str, other_id: str) -> dict:
        """Classify the relationship; include a level for reporting relationships."""
        # FILL IN: same_person/manages/reports_to/colleagues/same_department/none.
        raise NotImplementedError
```

**Why**: Replace the copied ArangoDB hierarchy with bounded source queries.

### `packages/ai-parrot/tests/auth/test_employee_hierarchy_service.py` (CREATE)



```python
"""FEAT-999: fake-connection hierarchy query contracts."""
import pytest
from parrot.auth.hierarchy import EmployeeHierarchyService, EmployeeRecord

def test_hierarchy_table_identifier_validation() -> None:
    """Verify hierarchy table identifier validation."""
    # FILL IN: arrange isolated fakes and assert the behavior in Test Specification.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_hierarchy_params_bound() -> None:
    """Verify hierarchy params bound."""
    # FILL IN: arrange isolated fakes and assert the behavior in Test Specification.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_hierarchy_row_mapping() -> None:
    """Verify hierarchy row mapping."""
    # FILL IN: arrange isolated fakes and assert the behavior in Test Specification.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_hierarchy_levels_depth_bounds() -> None:
    """Verify hierarchy levels depth bounds."""
    # FILL IN: arrange isolated fakes and assert the behavior in Test Specification.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_hierarchy_relationship_classification() -> None:
    """Verify hierarchy relationship classification."""
    # FILL IN: arrange isolated fakes and assert the behavior in Test Specification.
    raise NotImplementedError
```

**Why**: fake-connection hierarchy query contracts

### `packages/ai-parrot/tests/auth/test_employee_hierarchy_service_pg.py` (CREATE)



```python
"""FEAT-999: optional isolated PostgreSQL recursive-query execution."""
import pytest
import os
from uuid import uuid4
from asyncdb import AsyncDB
from parrot.auth.hierarchy import EmployeeHierarchyService

@pytest.mark.asyncio
async def test_hierarchy_recursive_sql_pg() -> None:
    """Verify hierarchy recursive sql pg."""
    # FILL IN: arrange isolated fakes and assert the behavior in Test Specification.
    raise NotImplementedError
```

**Why**: optional isolated PostgreSQL recursive-query execution

### FILL IN checklist

- [ ] Complete identifier validation and private connection/query helpers.
- [ ] Complete bounded recursive SQL and relationship classification.
- [ ] Complete fake-connection tests and opt-in PG fixture/cleanup.

## Acceptance Criteria

- [ ] AC20: only active rows, bound ids, validated table, finite cycles and self-references.
- [ ] None depth/levels uses 50; values above 50 clamp; values below 1 raise ValueError.
- [ ] Map associate_id/corporate_email/region/reports_to_associate_id to the declared fields.
- [ ] No connection on construction; unknown employees do not raise; backend errors propagate.
- [ ] PG test skips without PARROT_TEST_PG_DSN and never falls back to default_dsn; scratch table is dropped in finally.
- [ ] Complete every declared file; no unfinished placeholders; changed Python passes black/ruff.

## Validation Commands

- `pytest packages/ai-parrot/tests/auth/test_employee_hierarchy_service.py packages/ai-parrot/tests/auth/test_employee_hierarchy_service_pg.py -q`

## Test Specification

Exercise valid/invalid table names (including empty and three components), hostile ids as parameters, empty employees, active filters, mapping, bounds, no-manager peers and all six relationship kinds. The real-PG test creates a unique scratch table containing a four-level tree, cycle, self-reference and inactive row; verify superiors, subordinates, colleagues and reports_to, and drop only that table even after assertion failure. Use a fake connection patterned on test_userinfo_service.py, kept local to this test file.

## Agent Instructions

1. Use `$sdd-start TASK-6286` and the FEAT-999 feature worktree; do not implement on `dev`.
2. Read the spec, confirm dependencies are done, and reverify the Codebase Contract and anchors.
3. Implement only the declared paths, completing the bounded blueprint gaps.
4. Run the Validation Commands and applicable formatting/lint checks; retain test evidence.
5. Commit scoped implementation changes, then use `parrot sdd task finalize` with real
   TaskCompletionEvidence and the implementation HEAD. The finalizer owns the Completion Note
   and active-to-completed move; do not manually move the task or fabricate verification.

## Completion Note


- Task: TASK-6286
- Feature: session-userdata-layer
- Implementation SHA: 941570966a39bfb05104b0a8d5863f45e9c32615
- Closed at (UTC): 2026-12-09T17:24:19+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: agy · Backend: google_coding · Model: gemini-4-neon-high · Attempts: 1 · Duration: 390.1s · Tokens: 138k/41k |
