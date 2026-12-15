# TASK-6420: Prepare and verify isolated refresh candidates

---

**Feature**: FEAT-1027 - DatasetManager Background Refresh v1
**Spec**: `sdd/specs/datasetmanager-background-refresh.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6418
**Assigned-to**: unassigned

## Context

Implement the private CPU candidate preparation portion of M2: a valid source result is not publishable until transformation, schema and lossless read-back checks pass.

## Scope

**Ladder**: R7 · reuses source `fetch`, Redis client and computation helpers; stdlib executor; `infer_dtype`; no version publication service (N2) · est. 480 LOC

- Add private module-level, spawn-picklable worker helpers in refresh.py; do not introduce a public symbol or another file.
- Apply only verified built-in math_operation/concatenate definitions to an isolated candidate; propagate failures and reject overwritten registry callables.
- Implement ordered schema-family comparison, unknown-to-resolved families, NULL-compatible numeric/bool cases and timezone-aware distinctions.
- Normalize zero-column/empty input using prior schema where available. Preserve index; reject containers before serialization; verify read-back values, nulls and type families without demanding identical dtypes.
- Return payload and read-back-derived metadata through private Pydantic values. This task defines processing; executor ownership is the execution task.

**NOT in scope**: No Redis, scheduler, source I/O, live client passed to CPU worker or toolkit/entry mutation.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py` | MODIFY | Scoped deliverable described above |
| `packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh.py` | MODIFY | Regression coverage |

## Codebase Contract

Verified on 2026-12-14 at `01d6e5b91b5584d1d01571492304838e1a6400c9`. Existing anchors were recounted against §6; dependency-created anchors are explicitly labeled and must be verified after their producer lands.

### Verified Imports

```python
from __future__ import annotations
import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, TYPE_CHECKING
import pandas as pd
import pytest
from io import BytesIO
from pandas.api.types import infer_dtype
from pydantic import BaseModel, ConfigDict
from parrot.tools.dataset_manager.computed import (
    get_computed_function, _builtin_math_operation, _builtin_concatenate,
)
from parrot.tools.dataset_manager.refresh import DatasetRefreshError
```

Standard-library imports are available in the active interpreter. Pydantic, pandas, Arrow, Redis, pytest, aiohttp and APScheduler were import-checked; declarations match spec §7. QuerySource remains optional and must be imported lazily. Imports from new refresh modules are planned exports from this task or its named predecessors, not falsely claimed existing symbols.

### Existing Signatures to Use

- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/computed.py#ComputedColumnDef` — `packages/ai-parrot/src/parrot/tools/dataset_manager/computed.py:49`: `class ComputedColumnDef(BaseModel)`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/computed.py#get_computed_function` — `packages/ai-parrot/src/parrot/tools/dataset_manager/computed.py:232`: `def get_computed_function(name: str) -> Optional[Callable]`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/computed.py#_ensure_builtins` — `packages/ai-parrot/src/parrot/tools/dataset_manager/computed.py:204`: `def _ensure_builtins() -> None`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/computed.py#_builtin_math_operation` — `packages/ai-parrot/src/parrot/tools/dataset_manager/computed.py:78`: `def _builtin_math_operation(df: pd.DataFrame, field: str, columns: List[str], operation: str='add', **kwargs: Any) -> pd.DataFrame`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/computed.py#_builtin_concatenate` — `packages/ai-parrot/src/parrot/tools/dataset_manager/computed.py:132`: `def _builtin_concatenate(df: pd.DataFrame, field: str, columns: List[str], sep: str=' ', **kwargs: Any) -> pd.DataFrame`.
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetEntry._compute_columns_on` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:396`: `def _compute_columns_on(self, frame: pd.DataFrame) -> pd.DataFrame`.

### Does NOT Exist

- No fenced version serialization or strict candidate helper exists; legacy _compute_columns_on logs and skips errors, so it cannot be used unchanged.
- No new public API or implementation file outside spec §§3/6 is authorized; private helpers remain in their declared owner files.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/computed.py#ComputedColumnDef",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/computed.py#get_computed_function",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/computed.py#_ensure_builtins",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/computed.py#_builtin_math_operation",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/computed.py#_builtin_concatenate",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetEntry._compute_columns_on"
  ]
}
```

## Implementation Notes

Consumes error/models from TASK-6418 and serializes edits to refresh.py and test_dataset_refresh.py created there.

Use strict type hints, Google-style docstrings and `self.logger`; format touched Python with black (120 columns) and run ruff. No dependency or manifest changes. Keep implementation complete: all blueprint gaps below are planning markers and must be removed from finished code. Follow spec §7 shortcut comments.

Tests use deterministic barriers/clock injection and synthetic sources. Redis publication coverage must use an isolated real backend and test-owned keys; report unavailability explicitly and do not count skipped tests as passing merge evidence. Save logs under `artifacts/logs/FEAT-1027/`.

## Implementation Blueprint

### Steps (in order)

1. Re-read the scoped §2/§3 requirements and verify predecessor exports and anchors — because task-time line numbers can move.
2. Apply the declared blocks, preserving existing APIs outside the scope — because callers and authorization boundaries must stay compatible.
3. Complete the bounded branches and regression cases below — because concurrency, failures and empty data must have explicit behavior.
4. Run this task’s validation commands and formatting/lint checks — because the feature-wide contract is cached separately in the index.

### `packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py` (MODIFY)

```python
# MODIFY after `class DatasetRefreshError(RuntimeError):` supplied by TASK-6418.
# Dependency-created anchor: absent on the authoring base; expected once after predecessor.
# Re-read and count this anchor after the dependency lands before editing.

# Append private typed worker helpers after the complete model/error block.
class _CandidateInput(BaseModel):
    """Serializable worker inputs without clients or authorization contexts."""
    model_config = ConfigDict(extra="forbid", arbitrary_types_allowed=True)
    frame: pd.DataFrame
    previous_frame: pd.DataFrame | None
    previous_families: dict[str, str]
    computed_columns: list[dict[str, Any]]

class _PreparedCandidate(BaseModel):
    """Verified payload and schema metadata for a single publication."""
    model_config = ConfigDict(extra="forbid")
    payload: bytes
    columns: list[str]
    families: dict[str, str]
    column_types: dict[str, str]
    dtypes: dict[str, str]

def _prepare_candidate(candidate: _CandidateInput) -> _PreparedCandidate:
    """Transform, validate and round-trip one isolated candidate in a spawned worker."""
    # FILL IN: work on a copy, apply verified built-ins and propagate failures.
    # Infer families over non-null values; retain resolved families across all-NULL
    # versions and split naive/aware datetimes by tzinfo; spec §2 / AC5, AC19.
    # Normalize empty results with previous_frame.iloc[0:0] when appropriate.
    # FILL IN: refuse dict/list/tuple/set/array cells before Arrow conversion.
    # Write indexed Parquet, read back, compare values/nulls/index/families without
    # float-casting away precision (2**60+1 beside NULL); AC5.
    # Map failures to exact safe refresh codes. Read-back dtypes and semantic
    # column types define published metadata; identical dtypes are not required.
    # FILL IN: return the complete _PreparedCandidate only after all checks pass.
```

**Why**: Strict private preparation prevents partial computed columns, schema drift and silently lossy payloads from entering the version store.

### `packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh.py` (MODIFY)

```python
# MODIFY after `class TestRefreshContracts:` supplied by TASK-6418.
# Dependency-created anchor: absent on the authoring base; expected once after predecessor.
# Re-read and count this anchor after the dependency lands before editing.

class TestRefreshCandidates:
    """Validate complete candidate preparation independently of Redis."""
    def test_nullable_type_families(self) -> None:
        """First NULL values must not be mistaken for incompatible schemas."""
        # FILL IN: integer/bool NULL and all-NULL unknown-to-resolved cases; AC19.
    def test_serialization_round_trip(self) -> None:
        """Published metadata belongs to the lossless read-back frame."""
        # FILL IN: index, UUID/decimal/date/tz, dtype normalization, precision and
        # forbidden container cases; include equal and unequal dict keys; AC5.
    # FILL IN: strict transformation failure, reordered columns, timezone drift,
    # empty-first schema establishment and source-becomes-empty cases.
```

**Why**: Separate pure CPU tests give deterministic evidence for each publication precondition.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py`: complete every bounded FILL IN branch and all related scope/acceptance cases; preserve its declared signatures and ownership.
- [ ] `packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh.py`: complete every bounded FILL IN branch and all related scope/acceptance cases; preserve its declared signatures and ownership.

## Acceptance Criteria

- [ ] A failure never mutates the input/previous snapshot or returns a publishable partial candidate.
- [ ] Schema cases in spec §4 pass, including first NULL and empty-result replacement.
- [ ] Container and precision-loss cases return refresh_unserializable; accepted payloads preserve index and values with read-back dtypes.

## Validation Commands

- `pytest packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh.py::TestRefreshContracts packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh.py::TestRefreshCandidates -q`

## Test Specification

Table-drive all spec §4 schema and serialization examples. Include missing/raising/overwritten computed functions and preservation of original frames on every failure.

## Agent Instructions

1. Implement in the FEAT-1027 feature worktree provisioned by `$sdd-start`; never on `dev`.
2. Verify dependencies are done in `sdd/tasks/index/datasetmanager-background-refresh.json` and refresh this task’s contract if predecessor anchors moved.
3. Activate the shared main-checkout venv; in a worktree set `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src` so tests import the changed code. Never `uv sync` in a worktree.
4. Implement only declared targets, complete the checklist, and store validation logs under `artifacts/logs/FEAT-1027/`.
5. Commit scoped changes and finalize through `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD; let finalization own the Completion Note and active-to-completed move.


## Completion Note


- Task: TASK-6420
- Feature: datasetmanager-background-refresh
- Implementation SHA: bc4dfd36e16af79f2bf5864e4335ba0baab4510c
- Closed at (UTC): 2026-12-14T19:00:02+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 3 (2 prior kimi-k3 attempts failed validation) · Duration: 1178.5s · Tokens: n/a (kimi-k3 5.0M in / 52.7k out) |
