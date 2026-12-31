# TASK-6950: Exercise E2E run-state persistence in temporary worktrees

**Feature**: FEAT-1103 — Model-Based Stateful Testing with Hypothesis State Machines
**Spec**: `sdd/specs/stateful-test-hypothesis.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6946
**Assigned-to**: unassigned

---

## Context

§3 M6 — The run-state API uses synchronous filesystem operations. Case-sensitive names, replacement and repeated deletion should agree with a simple map.

---

## Scope

**Ladder**: R7 · reuses `write_state` — verified: `packages/ai-parrot-server/src/parrot/e2e/state.py:311`. No machine exists: Does NOT Exist `RuleBasedStateMachine` usage (query: `grep -rnE "RuleBasedStateMachine\|hypothesis\.stateful" packages tests scripts`) · est. ~110 LOC

- Add the RunState builder and write/read/delete machine.

**NOT in scope**: Changes under `packages/*/src`, new dependencies beyond §7, or files outside the table.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/tests/unit/e2e/test_state_stateful.py` | CREATE | Add the RunState builder and write/read/delete machine |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from __future__ import annotations
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import mkdtemp
from types import ModuleType
from typing import Final
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule, run_state_machine_as_test
from parrot.e2e import state
from parrot.e2e.errors import E2EConfigError
from parrot.e2e.models import ProcessIdentity, RunState
```

### Existing Signatures to Use

Follow test_state.py:63–78 locally. Set feature_id="FEAT-1103", run_id, owner_id, resolved worktree string, controller_identity, supervisor_identity, process_identity, target_id, status="starting", control_socket, started_at, deadline and log_path under the temporary root where applicable. Use the same captured identity for the three identity fields.

- `packages/ai-parrot-server/src/parrot/e2e/state.py:268` — `read_state(run_id: str, *, worktree: Path) -> RunState`
- `packages/ai-parrot-server/src/parrot/e2e/state.py:311` — `write_state(state: RunState, *, worktree: Path) -> None`
- `packages/ai-parrot-server/src/parrot/e2e/state.py:358` — `delete_state(run_id: str, *, worktree: Path) -> None`
- `packages/ai-parrot-server/src/parrot/e2e/state.py:374` — `list_run_ids(*, worktree: Path) -> list[str]`
- `packages/ai-parrot-server/src/parrot/e2e/state.py:491` — `capture_process_identity(pid: int, *, owned: bool) -> ProcessIdentity`
- `packages/ai-parrot-server/src/parrot/e2e/errors.py:75` — `E2EConfigError`
- `packages/ai-parrot-server/src/parrot/e2e/models.py:316` — `ProcessIdentity`
- `packages/ai-parrot-server/src/parrot/e2e/models.py:351` — `RunState`
- `packages/ai-parrot-server/tests/unit/e2e/test_state.py:48` — `_make_state(*, worktree: Path, run_id: str='run-1', process_identity: Optional[ProcessIdentity]=None, owner_id: str=_OWNER_ID, status: str='starting', deadline: Optional[datetime]=None) -> RunState`

### Does NOT Exist

No parrot.e2e.exceptions module or safely importable sibling _make_state helper exists.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/tests/unit/e2e/test_state_stateful.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/e2e/state.py#read_state",
    "sym:packages/ai-parrot-server/src/parrot/e2e/state.py#write_state",
    "sym:packages/ai-parrot-server/src/parrot/e2e/state.py#delete_state",
    "sym:packages/ai-parrot-server/src/parrot/e2e/state.py#list_run_ids",
    "sym:packages/ai-parrot-server/src/parrot/e2e/state.py#capture_process_identity",
    "sym:packages/ai-parrot-server/src/parrot/e2e/errors.py#E2EConfigError",
    "sym:packages/ai-parrot-server/src/parrot/e2e/models.py#ProcessIdentity",
    "sym:packages/ai-parrot-server/src/parrot/e2e/models.py#RunState",
    "sym:packages/ai-parrot-server/tests/unit/e2e/test_state.py#_make_state"
  ]
}
```

---

## Implementation Notes

Uses TASK-6946 stateful_support.machine_settings in the server unit suite. All run files stay in tmp_path.

Use the activated shared environment with worktree sources first on PYTHONPATH. Before pytest, unset HYPOTHESIS_PROFILE and PARROT_TEST_E2E and export HYPOTHESIS_STORAGE_DIRECTORY="$(mktemp -d /tmp/parrot-stateful.XXXXXXXX)". Use fresh external storage for each run. Keep logs under `artifacts/logs/` and leave existing caches untouched.

---

## Implementation Blueprint

### Steps (in order)

1. Construct real schema-valid states from the current process so the roundtrip exercises validation without spawning a child.
2. Allocate a resolved directory for each example to prevent the state store from reaching the checkout or another example.
3. Compare full reads and sorted IDs after changes because a broad exception handler would hide corrupt state.

### `packages/ai-parrot-server/tests/unit/e2e/test_state_stateful.py` (CREATE)

```python
"""State-store lifecycle on disposable worktrees."""
from __future__ import annotations
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import mkdtemp
from types import ModuleType
from typing import Final
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule, run_state_machine_as_test
from parrot.e2e import state
from parrot.e2e.errors import E2EConfigError
from parrot.e2e.models import ProcessIdentity, RunState

RUN_IDS: Final = ("a", "A", "a.b", "r-1", "r_2")

def build_run_state(worktree: Path, run_id: str, owner_id: str) -> RunState:
    """Build a valid record rooted in the resolved temporary worktree."""
    identity: ProcessIdentity = state.capture_process_identity(os.getpid(), owned=True)
    now = datetime.now(timezone.utc)
    # FILL IN: AC13 supply all fields below, including a future deadline.

def make_state_store_machine(tmp_root: Path) -> type[RuleBasedStateMachine]:
    """Build the file-backed machine."""
    class Machine(RuleBasedStateMachine):
        """Compare persisted records with complete expected RunState values."""
        def __init__(self) -> None:
            """Start with an isolated empty worktree."""
            super().__init__()
            self.worktree = Path(mkdtemp(dir=tmp_root)).resolve()
            self.model: dict[str, RunState] = {}
            # FILL IN: AC13 verify the initial list is empty.
        @rule(run_id=st.sampled_from(RUN_IDS), owner=st.sampled_from(("owner-1", "owner-2")))
        def write(self, run_id: str, owner: str) -> None:
            """Persist a new or replacement record."""
            # FILL IN: AC13 write then update the model.
        @rule(run_id=st.sampled_from(RUN_IDS))
        def read(self, run_id: str) -> None:
            """Distinguish absent IDs from broken records."""
            # FILL IN: AC13 compare the whole record, accept only state_missing for an absent ID.
        @rule(run_id=st.sampled_from(RUN_IDS))
        def delete(self, run_id: str) -> None:
            """Delete even when absent."""
            # FILL IN: AC13 delete unconditionally then discard from the model.
        @invariant()
        def check_listing(self) -> None:
            """Compare ordered IDs after every step."""
            # FILL IN: AC13 compare list_run_ids(worktree=self.worktree) to sorted(self.model).
    return Machine

def test_state_store_machine(stateful_support: ModuleType, tmp_path: Path) -> None:
    """Exercise run persistence without a supervised target."""
    run_state_machine_as_test(make_state_store_machine(tmp_path), settings=stateful_support.machine_settings())
```

**Why**: Explicit worktree parameters isolate synchronous persistence. Exact missing reasons distinguish absence from invalid state.

### FILL IN checklist

- [ ] `packages/ai-parrot-server/tests/unit/e2e/test_state_stateful.py` — Add the RunState builder and write/read/delete machine. Check the constraints above against AC1, AC13, AC14.

---

## Acceptance Criteria

Covers: AC1, AC13, AC14

- [ ] The server unit node resolves the fixture without process opt-in. Every API call specifies the temporary worktree.
- [ ] Rewrites, successful reads, missing reads, deletion and sorted listings match the model. Propagate state_invalid and every other unexpected error.
- [ ] The checkout sdd/state/e2e tree remains untouched. Record gate timing and verify external-only storage.

## Validation Commands

- `pytest -q --hypothesis-show-statistics packages/ai-parrot-server/tests/unit/e2e/test_state_stateful.py`

---

## Test Specification

Run without PARROT_TEST_E2E. Check both case variants, punctuation, replacement by a different owner and repeated deletes. Inspect the aggregate gate duration at feature validation.

---

## Agent Instructions

Use the FEAT-1103 implementation worktree and check prerequisites in `sdd/tasks/index/stateful-test-hypothesis.json`. Reverify the contracts before editing. Complete every planning gap, run the focused checks and inspect the scoped diff. Use the SDD lifecycle to record validation evidence and finalize against the implementation commit.

---

## Completion Note

- Task: TASK-6950
- Feature: stateful-test-hypothesis
- Implementation SHA: 7c78594449a2606de1f90109dbba0e00abc5e450
- Closed at (UTC): 2026-12-31T20:04:52+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 173s · Tokens: n/a |
