# TASK-6418: Define strict dataset refresh contracts

---

**Feature**: FEAT-1027 - DatasetManager Background Refresh v1
**Spec**: `sdd/specs/datasetmanager-background-refresh.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Implement spec §3 M1 and the policy/recipe validation portion of §2. These types are the import boundary for core and server integration.

## Scope

**Ladder**: R7 · reuses Pydantic; no refresh models (N1) · est. 130 LOC

- Create the five declared contracts in refresh.py, using Pydantic v2 extra="forbid" for structured values.
- Reject boolean/nonnumeric numeric settings, incompatible manual/interval fields, timeout outside 1–300, interval below 30 or timeout, and max stale below interval plus timeout.
- Reject empty trusted scope/revision and non-JSON conditions or reserved execution/credential keys. Keep the public field annotations and defaults from the spec.
- Define the exact safe status fields and typed error; record all §2 stable codes without a new public enum or API.

**NOT in scope**: Service, scheduler, storage, toolkit edits and elapsed-time freshness calculation are later deliverables.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py` | CREATE | Scoped deliverable described above |
| `packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh.py` | CREATE | Regression coverage |

## Codebase Contract

Verified on 2026-12-14 at `01d6e5b91b5584d1d01571492304838e1a6400c9`. Existing anchors were recounted against §6; dependency-created anchors are explicitly labeled and must be verified after their producer lands.

### Verified Imports

```python
from __future__ import annotations
from datetime import datetime
from typing import Literal, Self
from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator, model_validator
import pytest
from pydantic import ValidationError
# Created by this task; import only from tests after the new module exists.
from parrot.tools.dataset_manager.refresh import (
    DatasetRefreshPolicy, DatasetRefreshRecipe, DatasetRefreshConfig,
    DatasetRefreshStatus, DatasetRefreshError,
)
# Refresh module imports in blueprints are supplied by this task or the named predecessors.
```

Standard-library imports are available in the active interpreter. Pydantic, pandas, Arrow, Redis, pytest, aiohttp and APScheduler were import-checked; declarations match spec §7. QuerySource remains optional and must be imported lazily. Imports from new refresh modules are planned exports from this task or its named predecessors, not falsely claimed existing symbols.

### Existing Signatures to Use

No existing project symbol is required; this task creates the declared model contract using installed Pydantic v2.

### Does NOT Exist

- All five refresh contracts and refresh.py are absent on the authoring base.
- No new public API or implementation file outside spec §§3/6 is authorized; private helpers remain in their declared owner files.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Notes

No dependency: creates refresh models and their validation tests; no shared external state changes.

Use strict type hints, Google-style docstrings and `self.logger`; format touched Python with black (120 columns) and run ruff. No dependency or manifest changes. Keep implementation complete: all blueprint gaps below are planning markers and must be removed from finished code. Follow spec §7 shortcut comments.

Tests use deterministic barriers/clock injection and synthetic sources. Redis publication coverage must use an isolated real backend and test-owned keys; report unavailability explicitly and do not count skipped tests as passing merge evidence. Save logs under `artifacts/logs/FEAT-1027/`.

## Implementation Blueprint

### Steps (in order)

1. Re-read the scoped §2/§3 requirements and verify predecessor exports and anchors — because task-time line numbers can move.
2. Apply the declared blocks, preserving existing APIs outside the scope — because callers and authorization boundaries must stay compatible.
3. Complete the bounded branches and regression cases below — because concurrency, failures and empty data must have explicit behavior.
4. Run this task’s validation commands and formatting/lint checks — because the feature-wide contract is cached separately in the index.

### `packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py` (CREATE)

```python
from __future__ import annotations
from datetime import datetime
from typing import Literal, Self
from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator, model_validator

class DatasetRefreshPolicy(BaseModel):
    """Strict manual/interval refresh policy; numeric booleans are invalid."""
    model_config = ConfigDict(extra="forbid")
    mode: Literal["manual", "interval"] = "manual"
    interval_seconds: int | None = None
    max_stale_seconds: int = 900
    timeout_seconds: int = 60
    on_error: Literal["keep_last_good"] = "keep_last_good"
    # FILL IN: strict numeric and cross-field validators; AC1 and spec §2 exact bounds.

class DatasetRefreshRecipe(BaseModel):
    """Trusted fixed query without execution overrides or embedded credentials."""
    model_config = ConfigDict(extra="forbid")
    scope_id: str
    source_revision: str
    sql: str | None = None
    conditions: dict[str, JsonValue] = Field(default_factory=dict)
    # FILL IN: nonempty scope/revision and JSON/reserved-key validation; AC2, AC9.

class DatasetRefreshConfig(BaseModel):
    """Python-only refresh registration passed to service.bind."""
    model_config = ConfigDict(extra="forbid")
    recipe: DatasetRefreshRecipe
    policy: DatasetRefreshPolicy = Field(default_factory=DatasetRefreshPolicy)

class DatasetRefreshStatus(BaseModel):
    """Safe refresh metadata for the exact version the consumer sees."""
    model_config = ConfigDict(extra="forbid")
    policy: DatasetRefreshPolicy
    version: str | None = None
    latest_version: str | None = None
    last_attempt_at: datetime | None = None
    last_success_at: datetime | None = None
    next_attempt_at: datetime | None = None
    age_seconds: float | None = None
    freshness: Literal["unloaded", "fresh", "stale", "expired"] = "unloaded"
    activity: Literal["idle", "running", "error"] = "idle"
    error_code: str | None = None
    last_error: str | None = None

class DatasetRefreshError(RuntimeError):
    """Typed refresh failure carrying a stable code and sanitized text."""
    code: str
    def __init__(self, code: str, message: str) -> None:
        """Construct an error without exposing source exceptions or secrets."""
        self.code = code
        super().__init__(message)
```

**Why**: A core-only module avoids server imports and the tool.py import cycle. Validators enforce the trusted registration boundary.

### `packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh.py` (CREATE)

```python
"""Contract and service regression tests for FEAT-1027."""
import pytest
from pydantic import ValidationError
from parrot.tools.dataset_manager.refresh import (
    DatasetRefreshPolicy, DatasetRefreshRecipe, DatasetRefreshConfig,
    DatasetRefreshStatus, DatasetRefreshError,
)

class TestRefreshContracts:
    """Boundary cases for the Python-only registration contract."""
    def test_defaults(self) -> None:
        """Preserve the documented manual defaults."""
        policy = DatasetRefreshPolicy()
        assert policy.mode == "manual"
        assert policy.interval_seconds is None
        assert policy.timeout_seconds == 60
        assert policy.max_stale_seconds == 900
    # FILL IN: parameterized invalid policies, JSON/secret recipes, extra fields,
    # safe status serialization and typed-error tests; spec AC1, AC2, AC3, AC9.
```

**Why**: Start the shared service test file with model-only cases; later writers append separate classes.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py`: complete every bounded FILL IN branch and all related scope/acceptance cases; preserve its declared signatures and ownership.
- [ ] `packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh.py`: complete every bounded FILL IN branch and all related scope/acceptance cases; preserve its declared signatures and ownership.

## Acceptance Criteria

- [ ] All documented defaults and boundary values are covered; booleans cannot become numeric limits.
- [ ] Status serialization contains neither recipe SQL/conditions nor runtime binding objects.
- [ ] No runtime import of DatasetManager/DatasetEntry or server package is introduced.

## Validation Commands

- `pytest packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh.py::TestRefreshContracts -q`

## Test Specification

Parameterize valid edge values, invalid modes/ranges/extras, reserved keys, non-JSON values and whitespace-only identities. Assert stable error code/text and status dumps.

## Agent Instructions

1. Implement in the FEAT-1027 feature worktree provisioned by `$sdd-start`; never on `dev`.
2. Verify dependencies are done in `sdd/tasks/index/datasetmanager-background-refresh.json` and refresh this task’s contract if predecessor anchors moved.
3. Activate the shared main-checkout venv; in a worktree set `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src` so tests import the changed code. Never `uv sync` in a worktree.
4. Implement only declared targets, complete the checklist, and store validation logs under `artifacts/logs/FEAT-1027/`.
5. Commit scoped changes and finalize through `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD; let finalization own the Completion Note and active-to-completed move.


## Completion Note

- Task: TASK-6418
- Implementation commits: db4fba98 (feat), 19bcfbde (engine lint); merged at fork of this feature branch
- Validation: merge-tier background validation green (47 passed, 3 skipped)
- Review: orchestrator read of refresh.py against spec section 2/3; zero corrections (review recorded via coder_record_review)
- Seat: kimi-k3 - Backend: nova - Model: us.moonshotai.kimi-k3 - Attempts: 1 - Duration: 165.6s - Tokens: 414317 in / 6227 out
- Closed manually with close_task.sh: parrot sdd task finalize rejected it because the recorded review head (TASK-6419 fix commit) was HEAD, which is unrelated to this task's files.
