# TASK-6951: Validate MCP working-memory responses offline

**Feature**: FEAT-1103 — Model-Based Stateful Testing with Hypothesis State Machines
**Spec**: `sdd/specs/stateful-test-hypothesis.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6949
**Assigned-to**: unassigned

---

## Context

§3 M5 — The HTTP adapter also reports backend and argument failures through isError. The driver needs enough evidence to distinguish those responses from verified absence.

---

## Scope

**Ladder**: R7 · reuses `e2e_supervisor_factory` — verified: `packages/ai-parrot-server/tests/e2e/conftest.py:43`. No reset tool exists on the target: Does NOT Exist `wm_reset` / `wm_clear` (query: `tools/list` against a running `mcp-toolkit` child, 13 tools) · est. ~160 LOC

- Add HttpDriver implementing the four normalized operations.
- Cover valid and malformed replies without starting a target.

**NOT in scope**: Changes under `packages/*/src`, new dependencies beyond §7, or files outside the table.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `tests/stateful_working_memory.py` | MODIFY | Add HttpDriver implementing the four normalized operations |
| `tests/test_stateful_working_memory.py` | MODIFY | Cover valid and malformed replies without starting a target |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
import json
import re
import aiohttp
from types import ModuleType
from unittest.mock import AsyncMock, MagicMock
import pytest
```

### Existing Signatures to Use

TASK-6949 defines WorkingMemoryDriver.store(key, value), drop(key), get(key), keys() and MISSING. `packages/ai-parrot-server/tests/e2e/test_mcp_http.py:13–35` shows session.post and response.json usage. Require HTTP 200, jsonrpc "2.0", the matching request ID, no error field, a result object, boolean isError, and content[0] of type text with string text. On success decode the first block via json.loads and validate a dictionary. On error the only accepted example for an empty list is:

```text
Error: Error in wm_get_result: "'wm_run_12_a' not found. Available: []"
```

Allow a comma-separated list of quoted ASCII letters, digits and underscore keys in the brackets. Match the precise key including both quotation layers.

- `packages/ai-parrot/src/parrot/mcp/adapter.py:141` — `async MCPToolAdapter.execute(self, arguments: dict[str, Any]) -> dict[str, Any]`
- `packages/ai-parrot/src/parrot/tools/working_memory/internals.py:968` — `WorkingMemoryCatalog.get(self, key: str) -> CatalogEntry | GenericEntry`
- `packages/ai-parrot/src/parrot/tools/working_memory/tool.py:374` — `async WorkingMemoryToolkit.store_result(self, key: str, data: Any, data_type: str='auto', description: str='', metadata: Optional[dict]=None, turn_id: Optional[str]=None) -> dict`
- `packages/ai-parrot/src/parrot/tools/working_memory/tool.py:408` — `async WorkingMemoryToolkit.drop_stored(self, key: str) -> dict`
- `packages/ai-parrot/src/parrot/tools/working_memory/tool.py:425` — `async WorkingMemoryToolkit.get_result(self, key: str, max_length: int=500, include_raw: bool=False, max_rehydrate_bytes: Optional[int]=None, offset: int=0, limit: Optional[int]=None) -> dict`
- `packages/ai-parrot/src/parrot/tools/working_memory/tool.py:631` — `async WorkingMemoryToolkit.list_stored(self, turn_id: Optional[str]=None) -> dict`

### Does NOT Exist

No wm_reset or wm_clear tool. isError alone does not establish a missing key. No cross-test _request import is available.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "tests/stateful_working_memory.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/test_stateful_working_memory.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:tests/stateful_working_memory.py#make_working_memory_machine",
    "sym:tests/test_stateful_working_memory.py#test_in_process_driver_outcomes",
    "sym:packages/ai-parrot/src/parrot/mcp/adapter.py#MCPToolAdapter.execute",
    "sym:packages/ai-parrot/src/parrot/tools/working_memory/internals.py#WorkingMemoryCatalog.get",
    "sym:packages/ai-parrot/src/parrot/tools/working_memory/tool.py#WorkingMemoryToolkit.store_result",
    "sym:packages/ai-parrot/src/parrot/tools/working_memory/tool.py#WorkingMemoryToolkit.drop_stored",
    "sym:packages/ai-parrot/src/parrot/tools/working_memory/tool.py#WorkingMemoryToolkit.get_result",
    "sym:packages/ai-parrot/src/parrot/tools/working_memory/tool.py#WorkingMemoryToolkit.list_stored"
  ]
}
```

---

## Implementation Notes

Extends TASK-6949 tests/stateful_working_memory.py and tests/test_stateful_working_memory.py, consuming WorkingMemoryDriver and the shared MISSING sentinel.

Use the activated shared environment with worktree sources first on PYTHONPATH. Before pytest, unset HYPOTHESIS_PROFILE and PARROT_TEST_E2E and export HYPOTHESIS_STORAGE_DIRECTORY="$(mktemp -d /tmp/parrot-stateful.XXXXXXXX)". Use fresh external storage for each run. Keep logs under `artifacts/logs/` and leave existing caches untouched.

---

## Implementation Blueprint

### Steps (in order)

1. Keep the shared module and sentinel because independent module loads would break missing-value identity.
2. Send tools/call to the loopback /mcp endpoint with increasing integer IDs. Verify the envelope and the first text block before inspecting tool output to avoid accidental success on malformed replies.
3. Match the entire missing-key error only for wm_get_result. Escape the requested key and treat the available list as text because evaluating server content is unsafe.
4. Use offline response doubles so every negative branch can run without opt-in or a server.

### `tests/stateful_working_memory.py` (MODIFY)

```python
# Prerequisite anchor from TASK-6949 in tests/stateful_working_memory.py: `def make_working_memory_machine(`
# occurrences: 1 in CREATE blueprint. Before editing, verify grep -Fxc 'def make_working_memory_machine(' tests/stateful_working_memory.py returns 1.
# Record the landed line and count in this contract. Stop on drift.
# BEFORE the machine factory. Merge imports at the top without duplicating re.
import json
import re
import aiohttp

class HttpDriver:
    """Drive one supervised MCP working-memory endpoint."""
    def __init__(self, session: aiohttp.ClientSession, base_url: str) -> None:
        """Keep the loop-owned client and URL."""
        self.session = session
        self.base_url = base_url
        self._request_id = 1

    async def _call(self, name: str, arguments: dict[str, object]) -> object:
        """Validate one correlated tools/call response."""
        self._request_id += 1
        payload = {"jsonrpc": "2.0", "id": self._request_id, "method": "tools/call",
                   "params": {"name": name, "arguments": arguments}}
        # FILL IN: AC9/11 POST with the session, verify envelope, match only exact absence or parse JSON.
        # Fail with method, key and failure detail for every other outcome.

    async def store(self, key: str, value: dict[str, int]) -> None:
        """Require a stored status."""
        # FILL IN: AC9 wm_store_result with key and data.
    async def drop(self, key: str) -> bool:
        """Check the echoed key and both recognized statuses."""
        # FILL IN: AC9 wm_drop_stored with key, map dropped/not_found only.
    async def get(self, key: str) -> object:
        """Return verified absence or raw data."""
        # FILL IN: AC9 wm_get_result with key and include_raw=True. Require raw_data on success.
    async def keys(self) -> set[str]:
        """List every string key without filtering."""
        # FILL IN: AC9 wm_list_stored with {}, validate entries and key types.
```

**Why**: A single transport check ensures identical error semantics across all four methods. The second Metadata block is irrelevant.

### `tests/test_stateful_working_memory.py` (MODIFY)

```python
# Prerequisite anchor from TASK-6949 in tests/test_stateful_working_memory.py: `async def test_in_process_driver_outcomes(stateful_working_memory: ModuleType) -> None:`
# occurrences: 1 in CREATE blueprint. Before editing, verify grep -Fxc 'async def test_in_process_driver_outcomes(stateful_working_memory: ModuleType) -> None:' tests/test_stateful_working_memory.py returns 1.
# Record the landed line and count in this contract. Stop on drift.
# BEFORE the in-process test and its decorator. Merge the mock types into existing imports without duplicating names.
from types import ModuleType
from unittest.mock import AsyncMock, MagicMock
import pytest

@pytest.mark.asyncio
async def test_http_driver_outcomes(stateful_working_memory: ModuleType) -> None:
    """Exercise all driver methods with controlled response envelopes."""
    # FILL IN: AC9 check request bodies and the positive and negative matrix below.
```

**Why**: Testing invalid envelopes separately makes it possible to distinguish transport problems from model violations.

### FILL IN checklist

- [ ] `tests/stateful_working_memory.py` — Add HttpDriver implementing the four normalized operations. Check the constraints above against AC9, AC11.
- [ ] `tests/test_stateful_working_memory.py` — Cover valid and malformed replies without starting a target. Check the constraints above against AC9, AC11.

---

## Acceptance Criteria

Covers: AC9, AC11

- [ ] The four methods satisfy the common protocol and validate exact arguments, statuses, key echo, raw_data and entries.
- [ ] Verified missing responses with empty and nonempty lists return the shared MISSING object. Every unrelated failure remains observable.
- [ ] Offline tests cover malformed envelopes and invalid payloads without E2E opt-in.

## Validation Commands

- `pytest -q tests/test_stateful_working_memory.py`

---

## Test Specification

Use CI=true. Test non-200, wrong version or ID, top-level error, missing/non-object result, non-boolean flag, absent or malformed content, bad JSON, wrong key, extra error text, invalid arguments and backend failures. Reject invalid store/drop status, incorrect drop key, missing raw_data and malformed listing entries. Include a successful response with a second metadata block.

---

## Agent Instructions

Use the FEAT-1103 implementation worktree and check prerequisites in `sdd/tasks/index/stateful-test-hypothesis.json`. Reverify the contracts before editing. Complete every planning gap, run the focused checks and inspect the scoped diff. Use the SDD lifecycle to record validation evidence and finalize against the implementation commit.

---

## Completion Note

- Task: TASK-6951
- Feature: stateful-test-hypothesis
- Implementation SHA: ea6964ec5764d21df30758ca273ed7e6c00d3886
- Closed at (UTC): 2026-12-31T20:04:54+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 1 · Duration: 232s · Tokens: n/a |
