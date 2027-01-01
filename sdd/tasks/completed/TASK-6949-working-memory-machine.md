# TASK-6949: Share the working-memory model and test the in-process driver

**Feature**: FEAT-1103 — Model-Based Stateful Testing with Hypothesis State Machines
**Spec**: `sdd/specs/stateful-test-hypothesis.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6946
**Assigned-to**: unassigned

---

## Context

§3 M4 — The same synchronous rule set must run on either transport. A module-scoped sentinel and strict missing-key diagnostic distinguish an absent value from a broken response.

---

## Scope

**Ladder**: R7 · reuses `WorkingMemoryToolkit` — verified: `packages/ai-parrot/src/parrot/tools/working_memory/tool.py:47`. No shared helper package exists: Does NOT Exist `parrot.testing` (query: `ls packages/ai-parrot/src/parrot/testing`) · est. ~200 LOC

- Load and cache the adjacent working-memory helper on first fixture use.
- Bind stateful_working_memory beside stateful_support at the repository root.
- Bind stateful_working_memory beside stateful_support at the core root.
- Bind stateful_working_memory beside stateful_support at the server root.
- Define the protocol, sentinel, in-process driver and shared machine.
- Cover in-process driver outcomes offline.
- Run the real toolkit and a seeded faulty drop against the shared model.

**NOT in scope**: Changes under `packages/*/src`, new dependencies beyond §7, or files outside the table.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `tests/stateful_support.py` | MODIFY | Load and cache the adjacent working-memory helper on first fixture use |
| `conftest.py` | MODIFY | Bind stateful_working_memory beside stateful_support at the repository root |
| `packages/ai-parrot/conftest.py` | MODIFY | Bind stateful_working_memory beside stateful_support at the core root |
| `packages/ai-parrot-server/tests/conftest.py` | MODIFY | Bind stateful_working_memory beside stateful_support at the server root |
| `tests/stateful_working_memory.py` | CREATE | Define the protocol, sentinel, in-process driver and shared machine |
| `tests/test_stateful_working_memory.py` | CREATE | Cover in-process driver outcomes offline |
| `packages/ai-parrot/tests/tools/working_memory/test_working_memory_stateful.py` | CREATE | Run the real toolkit and a seeded faulty drop against the shared model |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from __future__ import annotations
import importlib.util
import sys
import types
from pathlib import Path
import pytest
import re
from collections.abc import Callable, Coroutine, Iterator
from typing import Any, Final, Protocol, TypeVar
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule
from parrot.tools.working_memory.tool import WorkingMemoryToolkit
from types import ModuleType
from unittest.mock import AsyncMock
from itertools import count
from hypothesis.stateful import run_state_machine_as_test
```

### Existing Signatures to Use

At internals.py:971 the exact diagnostic for an empty catalog is `'wm_run_12_a' not found. Available: []`. Match the full text for the requested escaped key and a possibly nonempty list of generated keys. Re-raise unrelated errors. TASK-6946 provides own_loop_runner, machine_settings and the alias `stateful_support = _stateful.stateful_support` at each root. Recheck that alias once per root after merge. The root hook, core guard call and server source anchor below are base landmarks. TASK-6946 preserves the guard call using default parameters. Use the fixture alias for insertion and verify the prerequisite stateful_support() symbol after merge.

- `packages/ai-parrot/src/parrot/tools/working_memory/tool.py:47` — `WorkingMemoryToolkit`
- `packages/ai-parrot/src/parrot/tools/working_memory/tool.py:374` — `async WorkingMemoryToolkit.store_result(self, key: str, data: Any, data_type: str='auto', description: str='', metadata: Optional[dict]=None, turn_id: Optional[str]=None) -> dict`
- `packages/ai-parrot/src/parrot/tools/working_memory/tool.py:408` — `async WorkingMemoryToolkit.drop_stored(self, key: str) -> dict`
- `packages/ai-parrot/src/parrot/tools/working_memory/tool.py:425` — `async WorkingMemoryToolkit.get_result(self, key: str, max_length: int=500, include_raw: bool=False, max_rehydrate_bytes: Optional[int]=None, offset: int=0, limit: Optional[int]=None) -> dict`
- `packages/ai-parrot/src/parrot/tools/working_memory/tool.py:631` — `async WorkingMemoryToolkit.list_stored(self, turn_id: Optional[str]=None) -> dict`
- `packages/ai-parrot/src/parrot/tools/working_memory/internals.py:968` — `WorkingMemoryCatalog.get(self, key: str) -> CatalogEntry | GenericEntry`
- `conftest.py:35` — `_load_tests_helper(repo_root: str, filename: str, module_name: str)`
- `packages/ai-parrot-server/tests/conftest.py:70` — `_WORKTREE_ROOT = Path(__file__).parents[3].resolve()`
- `packages/ai-parrot/conftest.py:24` — `_load_fspath_guard(repo_root: Path)`

### Does NOT Exist

No wm_reset, wm_clear, async rules, injected pytest rule arguments or importable parrot.testing helper exists.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "tests/stateful_support.py",
      "action": "MODIFY"
    },
    {
      "path": "conftest.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/conftest.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/conftest.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/stateful_working_memory.py",
      "action": "CREATE"
    },
    {
      "path": "tests/test_stateful_working_memory.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/tools/working_memory/test_working_memory_stateful.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/working_memory/tool.py#WorkingMemoryToolkit",
    "sym:packages/ai-parrot/src/parrot/tools/working_memory/tool.py#WorkingMemoryToolkit.store_result",
    "sym:packages/ai-parrot/src/parrot/tools/working_memory/tool.py#WorkingMemoryToolkit.drop_stored",
    "sym:packages/ai-parrot/src/parrot/tools/working_memory/tool.py#WorkingMemoryToolkit.get_result",
    "sym:packages/ai-parrot/src/parrot/tools/working_memory/tool.py#WorkingMemoryToolkit.list_stored",
    "sym:packages/ai-parrot/src/parrot/tools/working_memory/internals.py#WorkingMemoryCatalog.get",
    "sym:tests/stateful_support.py#stateful_support",
    "sym:conftest.py#_load_tests_helper",
    "sym:packages/ai-parrot-server/tests/conftest.py#_WORKTREE_ROOT",
    "sym:packages/ai-parrot/conftest.py#_load_fspath_guard"
  ]
}
```

---

## Implementation Notes

Extends TASK-6946 tests/stateful_support.py and its fixture bindings. Exclusive because other tests load the three modified conftest.py files.

Use the activated shared environment with worktree sources first on PYTHONPATH. Before pytest, unset HYPOTHESIS_PROFILE and PARROT_TEST_E2E and export HYPOTHESIS_STORAGE_DIRECTORY="$(mktemp -d /tmp/parrot-stateful.XXXXXXXX)". Use fresh external storage for each run. Keep logs under `artifacts/logs/` and leave existing caches untouched.

---

## Implementation Blueprint

### Steps (in order)

1. Add the lazy session fixture at each collection root because separate test invocations cannot rely on importing tests by package name.
2. Check the exact catalog diagnostic around only the toolkit call. Read raw_data outside the handler so a malformed success fails.
3. Allocate a fresh driver and next prefix for every construction, including shrink and replay, because the HTTP child will be shared.
4. Inject a drop that reports success but retains a stored key. Require the listing-specific assertion so unrelated failures cannot satisfy the regression.

### `tests/stateful_support.py` (MODIFY)

```python
# Prerequisite anchor from TASK-6946 in tests/stateful_support.py: `def stateful_support() -> types.ModuleType:`
# occurrences: 1 in CREATE blueprint. Before editing, verify grep -Fxc 'def stateful_support() -> types.ModuleType:' tests/stateful_support.py returns 1.
# Record the landed line and count in this contract. Stop on drift.
# AFTER the complete session fixture. Add imports at the top.
import importlib.util
import sys
import types
from pathlib import Path
import pytest

@pytest.fixture(scope="session")
def stateful_working_memory() -> types.ModuleType:
    """Load the adjacent machine module once on demand."""
    name = "parrot_stateful_working_memory"
    path = Path(__file__).resolve().with_name("stateful_working_memory.py")
    # FILL IN: AC1 reuse sys.modules or cache before exec_module, propagate loader failures.
```

**Why**: Absolute paths avoid cwd changes and caching preserves sentinel identity.

### `conftest.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc 'pytest_sessionstart = _load_tests_helper(  # noqa: F401 - registers the session hook' conftest.py)
# Anchor at conftest.py:100 — `pytest_sessionstart = _load_tests_helper(  # noqa: F401 - registers the session hook`
# AFTER `stateful_support = _stateful.stateful_support` (1 occurrence in the TASK-6946 blueprint for this file).
# Recheck the alias and record its actual line after TASK-6946 lands.
stateful_working_memory = _stateful.stateful_working_memory
```

**Why**: Export the same decorated fixture object for standalone collection.

### `packages/ai-parrot/conftest.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc '_guard = _load_fspath_guard(_REPO_ROOT)' packages/ai-parrot/conftest.py)
# Anchor at packages/ai-parrot/conftest.py:54 — `_guard = _load_fspath_guard(_REPO_ROOT)`
# AFTER `stateful_support = _stateful.stateful_support` (1 occurrence in the TASK-6946 blueprint for this file).
# Recheck the alias and record its actual line after TASK-6946 lands.
stateful_working_memory = _stateful.stateful_working_memory
```

**Why**: Export the same decorated fixture object for standalone collection.

### `packages/ai-parrot-server/tests/conftest.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc '_THIS_PKG_SRC = (Path(__file__).parent.parent / "src").resolve()' packages/ai-parrot-server/tests/conftest.py)
# Anchor at packages/ai-parrot-server/tests/conftest.py:73 — `_THIS_PKG_SRC = (Path(__file__).parent.parent / "src").resolve()`
# AFTER `stateful_support = _stateful.stateful_support` (1 occurrence in the TASK-6946 blueprint for this file).
# Recheck the alias and record its actual line after TASK-6946 lands.
stateful_working_memory = _stateful.stateful_working_memory
```

**Why**: Export the same decorated fixture object for standalone collection.

### `tests/stateful_working_memory.py` (CREATE)

```python
"""Transport-independent working-memory properties."""
from __future__ import annotations
import re
from collections.abc import Callable, Coroutine, Iterator
from typing import Any, Final, Protocol, TypeVar
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule
from parrot.tools.working_memory.tool import WorkingMemoryToolkit

T = TypeVar("T")
MISSING: Final = object()
KEYS: Final = ("a", "b", "c", "d")

class WorkingMemoryDriver(Protocol):
    """Expose normalized working-memory operations."""
    async def store(self, key: str, value: dict[str, int]) -> None:
        """Store or replace one key."""
    async def drop(self, key: str) -> bool:
        """Return whether the key was dropped."""
    async def get(self, key: str) -> object:
        """Return raw data or MISSING for verified absence."""
    async def keys(self) -> set[str]:
        """List every key across namespaces."""

class InProcessDriver:
    """Adapt one toolkit instance."""
    def __init__(self, toolkit: WorkingMemoryToolkit) -> None:
        """Keep the supplied instance."""
        self.toolkit = toolkit

    async def store(self, key: str, value: dict[str, int]) -> None:
        """Check storage status."""
        # FILL IN: AC9 store_result(key=key, data=value) must report stored.
    async def drop(self, key: str) -> bool:
        """Check key and status."""
        # FILL IN: AC9 drop_stored(key=key), only dropped or not_found.
    async def get(self, key: str) -> object:
        """Normalize verified absence only."""
        # FILL IN: AC9 get_result(key=key, include_raw=True), verify KeyError.args then read raw_data.
    async def keys(self) -> set[str]:
        """List unfiltered string keys."""
        # FILL IN: AC9 validate entries from list_stored().

def make_working_memory_machine(
    driver_factory: Callable[[], WorkingMemoryDriver],
    run: Callable[[Coroutine[Any, Any, T]], T],
    namespaces: Iterator[str],
) -> type[RuleBasedStateMachine]:
    """Build the same model for either driver."""
    class Machine(RuleBasedStateMachine):
        """Track unprefixed keys for one isolated example."""
        def __init__(self) -> None:
            """Allocate an example prefix and driver."""
            super().__init__()
            self.ns = next(namespaces)
            self.driver = driver_factory()
            self.model: dict[str, dict[str, int]] = {}
            # FILL IN: AC9 verify no keys initially match this fresh namespace.
        @rule(key=st.sampled_from(KEYS), value=st.fixed_dictionaries({"v": st.integers()}))
        def store(self, key: str, value: dict[str, int]) -> None:
            """Upsert one prefixed value."""
            # FILL IN: AC9 write then update model.
        @rule(key=st.sampled_from(KEYS))
        def drop(self, key: str) -> None:
            """Check membership before deletion."""
            # FILL IN: AC9 compare drop result then remove from model.
        @rule(key=st.sampled_from(KEYS))
        def get(self, key: str) -> None:
            """Compare raw data or sentinel."""
            # FILL IN: AC9 compare to model.get(key, MISSING).
        @invariant()
        def check_listing(self) -> None:
            """Check this namespace only."""
            # FILL IN: AC10 strip prefix and compare key sets with a unique listing mismatch message.
        def teardown(self) -> None:
            """Drop remaining model keys and check emptiness."""
            # FILL IN: AC9 preserve the original error if cleanup also fails.
    return Machine
```

**Why**: Each rule uses the synchronous bridge and checks a plain model. Namespace filtering allows one HTTP target to host the same machine later.

### `tests/test_stateful_working_memory.py` (CREATE)

```python
"""Offline driver contract checks."""
from __future__ import annotations
from types import ModuleType
from unittest.mock import AsyncMock
import pytest

@pytest.mark.asyncio
async def test_in_process_driver_outcomes(stateful_working_memory: ModuleType) -> None:
    """Check store, drop, get and key listing without a server."""
    # FILL IN: AC9 exercise successful outcomes and reject each invalid case below.
```

**Why**: A stub can expose malformed successes and unexpected errors that the real object rarely emits.

### `packages/ai-parrot/tests/tools/working_memory/test_working_memory_stateful.py` (CREATE)

```python
"""Run the shared model against real and faulty in-process memory."""
from __future__ import annotations
from itertools import count
from types import ModuleType
import pytest
from hypothesis.stateful import run_state_machine_as_test
from parrot.tools.working_memory.tool import WorkingMemoryToolkit

def test_working_memory_machine_in_process(stateful_support: ModuleType, stateful_working_memory: ModuleType) -> None:
    """Use a fresh toolkit per generated example."""
    wm = stateful_working_memory
    with stateful_support.own_loop_runner() as run:
        machine = wm.make_working_memory_machine(
            lambda: wm.InProcessDriver(WorkingMemoryToolkit()), run, (f"wm_run_{i}_" for i in count())
        )
        run_state_machine_as_test(machine, settings=stateful_support.machine_settings())

def test_working_memory_machine_detects_seeded_bug(
    stateful_support: ModuleType, stateful_working_memory: ModuleType
) -> None:
    """Prove that a false successful drop violates the listing invariant."""
    # FILL IN: AC10 drive store then faulty drop and require the precise listing assertion via pytest.raises.
    # Preserve the primary assertion even when the stale entry is found during cleanup.
```

**Why**: A passing positive test and a narrow failing control show that the model detects a retained key.

### FILL IN checklist

- [ ] `tests/stateful_support.py` — Load and cache the adjacent working-memory helper on first fixture use. Check the constraints above against AC1, AC9, AC10, AC14.
- [ ] `conftest.py` — Bind stateful_working_memory beside stateful_support at the repository root. Check the constraints above against AC1, AC9, AC10, AC14.
- [ ] `packages/ai-parrot/conftest.py` — Bind stateful_working_memory beside stateful_support at the core root. Check the constraints above against AC1, AC9, AC10, AC14.
- [ ] `packages/ai-parrot-server/tests/conftest.py` — Bind stateful_working_memory beside stateful_support at the server root. Check the constraints above against AC1, AC9, AC10, AC14.
- [ ] `tests/stateful_working_memory.py` — Define the protocol, sentinel, in-process driver and shared machine. Check the constraints above against AC1, AC9, AC10, AC14.
- [ ] `tests/test_stateful_working_memory.py` — Cover in-process driver outcomes offline. Check the constraints above against AC1, AC9, AC10, AC14.
- [ ] `packages/ai-parrot/tests/tools/working_memory/test_working_memory_stateful.py` — Run the real toolkit and a seeded faulty drop against the shared model. Check the constraints above against AC1, AC9, AC10, AC14.

---

## Acceptance Criteria

Covers: AC1, AC9, AC10, AC14

- [ ] All three roots share the lazy module fixture. Loading conftests alone imports no machine or Hypothesis.
- [ ] The model covers replacement, repeated drop, missing reads and post-step key sets. Teardown verifies emptiness without masking the original failure.
- [ ] Only verified absence yields MISSING. Offline checks reject malformed successes, wrong keys and unrelated errors.
- [ ] The gate passes with isolated storage and the seeded fault specifically triggers the listing assertion. Record durations.

## Validation Commands

- `pytest -q tests/test_stateful_working_memory.py::test_in_process_driver_outcomes`
- `pytest -q --hypothesis-show-statistics packages/ai-parrot/tests/tools/working_memory/test_working_memory_stateful.py`

---

## Test Specification

Run root offline tests under CI=true without E2E opt-in. Cover stored, dropped, not_found, raw_data, nonempty listings, correct and wrong-key KeyError, unrelated KeyError, missing raw_data, wrong drop key and invalid status. Use delimited ASCII prefixes such as wm_run_12_ and never reuse an example counter. Preserve any shrunk genuine counterexample in the appropriate declared test.

---

## Agent Instructions

Use the FEAT-1103 implementation worktree and check prerequisites in `sdd/tasks/index/stateful-test-hypothesis.json`. Reverify the contracts before editing. Complete every planning gap, run the focused checks and inspect the scoped diff. Use the SDD lifecycle to record validation evidence and finalize against the implementation commit.

---

## Completion Note

- Task: TASK-6949
- Feature: stateful-test-hypothesis
- Implementation SHA: 47266b22b61c073a32cedbe17c597864347fca3b
- Closed at (UTC): 2026-12-31T19:55:48+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 1 · Duration: 290s · Tokens: n/a |
