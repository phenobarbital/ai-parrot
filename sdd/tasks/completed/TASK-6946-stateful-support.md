# TASK-6946: Share machine settings and async runners across pytest roots

**Feature**: FEAT-1103 — Model-Based Stateful Testing with Hypothesis State Machines
**Spec**: `sdd/specs/stateful-test-hypothesis.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6945
**Assigned-to**: unassigned

---

## Context

§3 M1 — The root, core and server each have their own collection boundary. A fixed module key lets tests share fixtures even when pytest starts with a single node.

---

## Scope

**Ladder**: R7 · reuses `_load_tests_helper` — verified: `conftest.py:35`. Nothing provides machine settings or bridges: Does NOT Exist `register_profile` / `load_profile` usage (query: `grep -rnE "register_profile\|load_profile" packages tests scripts conftest.py`) · est. ~110 LOC

- Define settings, two bounded bridges and the support fixture.
- Expose the fixture after the existing root session hook.
- Generalize the core guard loader and bind both helpers.
- Bind the fixture using the server worktree root.
- Exercise profile isolation, CI suppression and runner lifetimes.

**NOT in scope**: Changes under `packages/*/src`, new dependencies beyond §7, or files outside the table.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `tests/stateful_support.py` | CREATE | Define settings, two bounded bridges and the support fixture |
| `conftest.py` | MODIFY | Expose the fixture after the existing root session hook |
| `packages/ai-parrot/conftest.py` | MODIFY | Generalize the core guard loader and bind both helpers |
| `packages/ai-parrot-server/tests/conftest.py` | MODIFY | Bind the fixture using the server worktree root |
| `tests/test_stateful_support.py` | CREATE | Exercise profile isolation, CI suppression and runner lifetimes |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from __future__ import annotations
import asyncio
import contextlib
import os
import sys
import types
from collections.abc import Callable, Coroutine, Iterator
from typing import TYPE_CHECKING, Any, Final, TypeVar
import pytest
import hypothesis
from hypothesis import HealthCheck, settings
from types import ModuleType
import subprocess
from pathlib import Path
from hypothesis import HealthCheck
```

Keep Hypothesis imports local to the settings function in the helper. The tests may import Hypothesis directly.

### Existing Signatures to Use

The root already imports importlib.util and sys. Core imports importlib.util, sys and Path. Server imports importlib.util, sys, types and Path and sets _WORKTREE_ROOT at line 70. Package pytest roots are declared at core pyproject.toml:1118 and server pyproject.toml:153. Hypothesis 6.170.15 is installed.

- `conftest.py:35` — `_load_tests_helper(repo_root: str, filename: str, module_name: str)`
- `packages/ai-parrot-server/tests/conftest.py:70` — `_WORKTREE_ROOT = Path(__file__).parents[3].resolve()`
- `packages/ai-parrot/conftest.py:24` — `_load_fspath_guard(repo_root: Path)`

### Does NOT Exist

No shared parrot.testing package, global project profile registration or fixture import from another conftest exists.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "tests/stateful_support.py",
      "action": "CREATE"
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
      "path": "tests/test_stateful_support.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:conftest.py#_load_tests_helper",
    "sym:packages/ai-parrot-server/tests/conftest.py#_WORKTREE_ROOT",
    "sym:packages/ai-parrot/conftest.py#_load_fspath_guard"
  ]
}
```

---

## Implementation Notes

Consumes the workspace Hypothesis pin from TASK-6945. Exclusive because all three conftest.py files are loaded by other suites.

Use the activated shared environment with worktree sources first on PYTHONPATH. Before pytest, unset HYPOTHESIS_PROFILE and PARROT_TEST_E2E and export HYPOTHESIS_STORAGE_DIRECTORY="$(mktemp -d /tmp/parrot-stateful.XXXXXXXX)". Use fresh external storage for each run. Keep logs under `artifacts/logs/` and leave existing caches untouched.

---

## Implementation Blueprint

### Steps (in order)

1. Create a lightweight support module because collection must work before Hypothesis is imported.
2. Load it by absolute path at each root because import parrot can change the working directory. Reuse the guard cache and let loader errors propagate.
3. Test both transports under gate, nightly and fresh CI startup to expose inherited Hypothesis defaults.

### `tests/stateful_support.py` (CREATE)

```python
"""Local settings and bridges for stateful test suites."""
from __future__ import annotations
import asyncio
import contextlib
import os
import sys
import types
from collections.abc import Callable, Coroutine, Iterator
from typing import TYPE_CHECKING, Any, Final, TypeVar
import pytest

if TYPE_CHECKING:
    import hypothesis

GATE_EXAMPLES: Final = 100
GATE_STEPS: Final = 30
NIGHTLY_EXAMPLES: Final = 500
NIGHTLY_STEPS: Final = 50
RUN_TIMEOUT_S: Final = 10.0
PROFILE_ENV: Final = "HYPOTHESIS_PROFILE"
T = TypeVar("T")
Runner = Callable[[Coroutine[Any, Any, T]], T]

def machine_settings(*, wire: bool = False) -> hypothesis.settings:
    """Choose local settings without registering profiles."""
    from hypothesis import HealthCheck, settings
    # FILL IN: AC2 profile selection and explicit suppression, even under CI.

@contextlib.contextmanager
def own_loop_runner(timeout: float = RUN_TIMEOUT_S) -> Iterator[Runner]:
    """Own and close a new loop for synchronous tests."""
    loop = asyncio.new_event_loop()
    def run(coro: Coroutine[Any, Any, T]) -> T:
        """Wait for one bounded operation."""
        # FILL IN: AC3 run_until_complete with asyncio.wait_for.
    # FILL IN: yield run in try/finally and close the loop (AC3).

def thread_runner(loop: asyncio.AbstractEventLoop, timeout: float = RUN_TIMEOUT_S) -> Runner:
    """Bridge a worker to the pytest event loop."""
    def run(coro: Coroutine[Any, Any, T]) -> T:
        """Schedule one bounded operation from another thread."""
        future = asyncio.run_coroutine_threadsafe(coro, loop)
        # FILL IN: result(timeout), cancel on timeout and propagate (AC3).
    return run

@pytest.fixture(scope="session")
def stateful_support() -> types.ModuleType:
    """Return the shared support module."""
    return sys.modules["parrot_stateful_support"]
```

**Why**: Per-machine settings keep the existing @given tests independent. Timeout cancellation prevents hung rule execution.

### `conftest.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc 'pytest_sessionstart = _load_tests_helper(  # noqa: F401 - registers the session hook' conftest.py)
# Anchor at conftest.py:100 — `pytest_sessionstart = _load_tests_helper(  # noqa: F401 - registers the session hook`
# AFTER the complete assignment ending at conftest.py:102
_stateful = _load_tests_helper(_WORKTREE_ROOT, "stateful_support.py", "parrot_stateful_support")
stateful_support = _stateful.stateful_support
```

**Why**: Placing the alias outside the multiline expression preserves xdist startup.

### `packages/ai-parrot/conftest.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc '_guard = _load_fspath_guard(_REPO_ROOT)' packages/ai-parrot/conftest.py)
# Anchor at packages/ai-parrot/conftest.py:54 — `_guard = _load_fspath_guard(_REPO_ROOT)`
# REPLACE the loader signature at line 24. Preserve the guard call at line 54 and bind the fixture after it.
# occurrences: 1 (grep -Fxc 'def _load_fspath_guard(repo_root: Path):' packages/ai-parrot/conftest.py)
from types import ModuleType

def _load_fspath_guard(
    repo_root: Path, filename: str = "mock_fspath_guard.py", name: str = "parrot_mock_fspath_guard"
) -> ModuleType:
    """Load a cached worktree helper by absolute path."""
    # FILL IN: use repo_root / "tests" / filename, keep importlib.util and sys.modules behavior (AC1).

_guard = _load_fspath_guard(_REPO_ROOT)
_stateful = _load_fspath_guard(_REPO_ROOT, "stateful_support.py", "parrot_stateful_support")
stateful_support = _stateful.stateful_support
```

**Why**: Core-only collection stops before reaching the root conftest.

### `packages/ai-parrot-server/tests/conftest.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc '_THIS_PKG_SRC = (Path(__file__).parent.parent / "src").resolve()' packages/ai-parrot-server/tests/conftest.py)
# Anchor at packages/ai-parrot-server/tests/conftest.py:73 — `_THIS_PKG_SRC = (Path(__file__).parent.parent / "src").resolve()`
# BEFORE the anchor, after _WORKTREE_ROOT at line 70
def _load_stateful_support() -> types.ModuleType:
    """Reuse the cached support module or load it from this checkout."""
    name = "parrot_stateful_support"
    path = _WORKTREE_ROOT / "tests" / "stateful_support.py"
    # FILL IN: check sys.modules first, guard spec.loader, cache before exec_module (AC1).

_stateful = _load_stateful_support()
stateful_support = _stateful.stateful_support
```

**Why**: The E2E runner starts pytest in a subprocess that may only see the server conftest.

### `tests/test_stateful_support.py` (CREATE)

```python
"""Prove support behavior without a server."""
from __future__ import annotations
import asyncio
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType
import pytest
from hypothesis import HealthCheck

def test_machine_settings_gate_default(stateful_support: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    """Check all gate fields with the profile unset."""
    # FILL IN: AC2 gate assertions.

def test_machine_settings_nightly(stateful_support: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    """Check the randomized nightly budget."""
    # FILL IN: AC2 nightly assertions.

def test_machine_settings_wire_suppresses_only_too_slow(
    stateful_support: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Check exact suppression for both profiles and transports."""
    # FILL IN: AC2 repeat in a fresh CI=true pytest subprocess. Bound recursion with a child marker.

def test_own_loop_runner_returns_and_times_out(stateful_support: ModuleType) -> None:
    """Check result, timeout and closure."""
    # FILL IN: AC3 exercise success and asyncio.sleep exceeding a short timeout.

@pytest.mark.asyncio
async def test_thread_runner_returns_and_times_out(stateful_support: ModuleType) -> None:
    """Call the bridge off the running loop and check cancellation."""
    # FILL IN: AC3 await asyncio.to_thread for both cases and verify no pending operation remains.
```

**Why**: A separate pytest process observes the true CI profile at import time.

### FILL IN checklist

- [ ] `tests/stateful_support.py` — Define settings, two bounded bridges and the support fixture. Check the constraints above against AC1, AC2, AC3, AC14.
- [ ] `conftest.py` — Expose the fixture after the existing root session hook. Check the constraints above against AC1, AC2, AC3, AC14.
- [ ] `packages/ai-parrot/conftest.py` — Generalize the core guard loader and bind both helpers. Check the constraints above against AC1, AC2, AC3, AC14.
- [ ] `packages/ai-parrot-server/tests/conftest.py` — Bind the fixture using the server worktree root. Check the constraints above against AC1, AC2, AC3, AC14.
- [ ] `tests/test_stateful_support.py` — Exercise profile isolation, CI suppression and runner lifetimes. Check the constraints above against AC1, AC2, AC3, AC14.

---

## Acceptance Criteria

Covers: AC1, AC2, AC3, AC14

- [ ] All three roots bind the identical session fixture without importing Hypothesis during helper load. The guard and xdist hooks still work.
- [ ] Gate uses derandomize=True and 100 × 30. Only HYPOTHESIS_PROFILE=nightly switches to False and 500 × 50. Both disable database and deadline.
- [ ] CI and local settings explicitly suppress nothing in process and only HealthCheck.too_slow over HTTP. No checkout cache or persisted examples appear with §4 isolation.
- [ ] Both runners return values and raise TimeoutError. The owned loop closes and the cross-thread timeout cancels its future.

## Validation Commands

- `pytest -q tests/test_stateful_support.py`

---

## Test Specification

Run also with CI=true in a fresh process. Verify standalone collection in each package as the dependent nodes land. Inspect the external storage for a constants cache only. Never call the blocking bridge on its own loop.

---

## Agent Instructions

Use the FEAT-1103 implementation worktree and check prerequisites in `sdd/tasks/index/stateful-test-hypothesis.json`. Reverify the contracts before editing. Complete every planning gap, run the focused checks and inspect the scoped diff. Use the SDD lifecycle to record validation evidence and finalize against the implementation commit.

---

## Completion Note

- Task: TASK-6946
- Feature: stateful-test-hypothesis
- Implementation SHA: 9fc4add9386a6dc699890a6e45472dad73e49dc1
- Closed at (UTC): 2026-12-31T19:48:21+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 271s · Tokens: n/a |
