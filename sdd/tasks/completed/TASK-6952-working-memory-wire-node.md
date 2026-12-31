# TASK-6952: Run the shared machine on one supervised MCP child

**Feature**: FEAT-1103 — Model-Based Stateful Testing with Hypothesis State Machines
**Spec**: `sdd/specs/stateful-test-hypothesis.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6946, TASK-6949, TASK-6951
**Assigned-to**: unassigned

---

## Context

§3 M5 — The deterministic wire scenario has a single stable pytest node. The optional plan can return PASS even if this node fails, so inspect its actual phases.

---

## Scope

**Ladder**: R7 · reuses `e2e_supervisor_factory` — verified: `packages/ai-parrot-server/tests/e2e/conftest.py:43`. No reset tool exists on the target: Does NOT Exist `wm_reset` / `wm_clear` (query: `tools/list` against a running `mcp-toolkit` child, 13 tools) · est. ~160 LOC

- Add the single opt-in HTTP machine node with cleanup and leak checks.

**NOT in scope**: Changes under `packages/*/src`, new dependencies beyond §7, or files outside the table.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/tests/e2e/test_mcp_http_stateful.py` | CREATE | Add the single opt-in HTTP machine node with cleanup and leak checks |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from __future__ import annotations
import asyncio
from collections.abc import Callable
from itertools import count
from types import ModuleType
from uuid import uuid4
import aiohttp
import pytest
from hypothesis.stateful import run_state_machine_as_test
from parrot.e2e.models import TargetConfig
from parrot.e2e.supervisor import AdapterResolver, E2ESupervisor
from parrot.e2e.targets.mcp import build_mcp_toolkit_adapter
```

### Existing Signatures to Use

Use `sdd/tasks/e2e/stateful-test-hypothesis.md` from decomposition. The existing E2E conftest skips before fixture setup and returns an adapter-aware factory. TASK-6946 supplies thread_runner(loop, timeout=10.0) and machine_settings(wire=True). TASK-6949 supplies make_working_memory_machine(driver_factory, run, namespaces). TASK-6951 supplies HttpDriver(session, base_url). See runner.py:186–193 for single-node selection and cli.py:420 for verdict emission.

- `packages/ai-parrot-server/tests/e2e/conftest.py:19` — `pytest_runtest_setup(item: pytest.Item) -> None`
- `packages/ai-parrot-server/tests/e2e/conftest.py:43` — `async e2e_supervisor_factory(e2e_worktree: Path) -> AsyncIterator[Callable[[AdapterResolver | None], E2ESupervisor]]`
- `packages/ai-parrot-server/tests/e2e/conftest.py:77` — `mcp_toolkit_config() -> TargetConfig`
- `packages/ai-parrot-server/tests/e2e/test_mcp_http.py:39` — `async test_http_cli_stays_alive_and_stops(e2e_supervisor_factory, mcp_toolkit_config: TargetConfig) -> None`
- `packages/ai-parrot-server/src/parrot/e2e/supervisor.py:286` — `E2ESupervisor`
- `packages/ai-parrot-server/src/parrot/e2e/supervisor.py:356` — `async E2ESupervisor.start(self, target_id: str, config: TargetConfig) -> RunState`
- `packages/ai-parrot-server/src/parrot/e2e/supervisor.py:629` — `async E2ESupervisor.stop(self, run_id: str) -> RunState`
- `packages/ai-parrot-server/src/parrot/e2e/models.py:160` — `TargetConfig`
- `packages/ai-parrot-server/src/parrot/e2e/models.py:351` — `RunState`
- `packages/ai-parrot-server/src/parrot/e2e/targets/mcp.py:485` — `build_mcp_toolkit_adapter() -> _MCPToolkitAdapter`
- `packages/ai-parrot-server/src/parrot/e2e/runner.py:377` — `_verdict_status(plan: E2EPlan, results: list[ScenarioResult], cleanup_results: dict[str, bool], source_unchanged: bool, interrupted_exit: int | None) -> tuple[str, int, bool]`
- `packages/ai-parrot-server/src/parrot/e2e/evidence.py:506` — `async verify_evidence(plan_path: Path, *, worktree: Path) -> VerificationResult`

### Does NOT Exist

No importable sibling _request, global reset operation or automatic required-node verdict for this optional scenario exists.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/tests/e2e/test_mcp_http_stateful.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/tests/e2e/conftest.py#pytest_runtest_setup",
    "sym:packages/ai-parrot-server/tests/e2e/conftest.py#e2e_supervisor_factory",
    "sym:packages/ai-parrot-server/tests/e2e/conftest.py#mcp_toolkit_config",
    "sym:packages/ai-parrot-server/tests/e2e/test_mcp_http.py#test_http_cli_stays_alive_and_stops",
    "sym:packages/ai-parrot-server/src/parrot/e2e/supervisor.py#E2ESupervisor",
    "sym:packages/ai-parrot-server/src/parrot/e2e/supervisor.py#E2ESupervisor.start",
    "sym:packages/ai-parrot-server/src/parrot/e2e/supervisor.py#E2ESupervisor.stop",
    "sym:packages/ai-parrot-server/src/parrot/e2e/models.py#TargetConfig",
    "sym:packages/ai-parrot-server/src/parrot/e2e/models.py#RunState",
    "sym:packages/ai-parrot-server/src/parrot/e2e/targets/mcp.py#build_mcp_toolkit_adapter",
    "sym:packages/ai-parrot-server/src/parrot/e2e/runner.py#_verdict_status",
    "sym:packages/ai-parrot-server/src/parrot/e2e/evidence.py#verify_evidence"
  ]
}
```

---

## Implementation Notes

Uses thread_runner from TASK-6946, make_working_memory_machine and the session fixture from TASK-6949, and HttpDriver from TASK-6951.

Use the activated shared environment with worktree sources first on PYTHONPATH. Before pytest, unset HYPOTHESIS_PROFILE and PARROT_TEST_E2E and export HYPOTHESIS_STORAGE_DIRECTORY="$(mktemp -d /tmp/parrot-stateful.XXXXXXXX)". Use fresh external storage for each run. Keep logs under `artifacts/logs/` and leave existing caches untouched.

---

## Implementation Blueprint

### Steps (in order)

1. Start one supervised target outside the example factory so replay never incurs another process launch. Initialize MCP before tool calls.
2. Create the bridge on the running pytest loop and dispatch Hypothesis to a worker because a blocking wait on the loop would deadlock.
3. Scan the entire run prefix after all examples including shrink and replay. Preserve the primary error through cleanup and always stop the target.
4. Run §4 both without and with opt-in to prove the skip boundary and the exact supervised result. Use the existing feature plan unchanged.

### `packages/ai-parrot-server/tests/e2e/test_mcp_http_stateful.py` (CREATE)

```python
"""Run the working-memory model over supervised loopback HTTP."""
from __future__ import annotations
import asyncio
from collections.abc import Callable
from itertools import count
from types import ModuleType
from uuid import uuid4
import aiohttp
import pytest
from hypothesis.stateful import run_state_machine_as_test
from parrot.e2e.models import TargetConfig
from parrot.e2e.supervisor import AdapterResolver, E2ESupervisor
from parrot.e2e.targets.mcp import build_mcp_toolkit_adapter

@pytest.mark.e2e
async def test_working_memory_machine_over_http(
    e2e_supervisor_factory: Callable[[AdapterResolver | None], E2ESupervisor],
    mcp_toolkit_config: TargetConfig,
    stateful_support: ModuleType,
    stateful_working_memory: ModuleType,
) -> None:
    """Run all examples over one child, checking cleanup even after failures."""
    adapter = build_mcp_toolkit_adapter()
    supervisor = e2e_supervisor_factory(lambda _kind: adapter)
    state = await supervisor.start("mcp-http", mcp_toolkit_config)
    try:
        assert state.status == "ready"
        endpoint = adapter._endpoints[state.run_id]
        base_url = f"http://{endpoint.host}:{endpoint.port}"
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
            # FILL IN: AC11 POST initialize with params {}, id 1 and verify HTTP and RPC success.
            wm = stateful_working_memory
            driver = wm.HttpDriver(session, base_url)
            prefix = f"wm_{uuid4().hex}_"
            run = stateful_support.thread_runner(asyncio.get_running_loop())
            machine = wm.make_working_memory_machine(lambda: driver, run, (f"{prefix}{i}_" for i in count()))
            # FILL IN: AC11 wrap execution in cleanup to check every run-prefixed key via await driver.keys().
            await asyncio.to_thread(
                run_state_machine_as_test, machine, settings=stateful_support.machine_settings(wire=True)
            )
    finally:
        # FILL IN: AC11 preserve primary failures when reporting teardown errors.
        final = await supervisor.stop(state.run_id)
        assert final.status == "stopped" and final.cleanup_complete is True
```

**Why**: The client and supervisor stay on the pytest loop. The synchronous machine only reaches that loop through the bounded bridge.

### FILL IN checklist

- [ ] `packages/ai-parrot-server/tests/e2e/test_mcp_http_stateful.py` — Add the single opt-in HTTP machine node with cleanup and leak checks. Check the constraints above against AC1, AC4, AC11, AC14.

---

## Acceptance Criteria

Covers: AC1, AC4, AC11, AC14

- [ ] Without opt-in the exact node skips once citing PARROT_TEST_E2E before startup. With opt-in one child serves every example.
- [ ] No generated key remains and session and target close on failure and success. No Flaky suppression.
- [ ] The §4 invocation yields exactly one matching passing result including every phase and exit code zero.
- [ ] Wire duration_s is at most 60 in gate mode. No checkout .hypothesis directory or persisted examples appear with external storage.

## Validation Commands

- `pytest -q -rs packages/ai-parrot-server/tests/e2e/test_mcp_http_stateful.py::test_working_memory_machine_over_http`
- `parrot e2e run --plan sdd/tasks/e2e/stateful-test-hypothesis.md`

---

## Test Specification

First run direct pytest with opt-in unset. Then use Bash pipefail and `PARROT_TEST_E2E=1 parrot e2e run --plan sdd/tasks/e2e/stateful-test-hypothesis.md | tee artifacts/logs/FEAT-1103-e2e.log` followed by `parrot e2e verify --plan sdd/tasks/e2e/stateful-test-hypothesis.md`. Execute the §4 JSON check against this invocation. Filter by mcp-http-working-memory-machine and the exact node, reject missing, duplicate, skipped or failed results, and require exit_code 0 plus setup_outcome, call_outcome, teardown_outcome and outcome all passed. Record duration_s. The scenario timeout of 120 s is separate from the performance limit.

### Generated feature plan reference

The §4 plan belongs to decomposition. Its validated frontmatter is included here for comparison across checkouts. Preserve the optional policy and the sole declared node.

```yaml
schema_version: 1
feature_id: FEAT-1103
spec_path: sdd/specs/stateful-test-hypothesis.spec.md
policy: optional
targets: {}
scenarios:
  - id: mcp-http-working-memory-machine
    tier: deterministic
    target_ids: []
    required: false
    node_ids:
      - packages/ai-parrot-server/tests/e2e/test_mcp_http_stateful.py::test_working_memory_machine_over_http
    timeout_s: 120
    assertions:
      - "A generated working-memory state machine agrees with its model on every step over the real HTTP MCP target"
run_timeout_s: 180
```

---

## Agent Instructions

Use the FEAT-1103 implementation worktree and check prerequisites in `sdd/tasks/index/stateful-test-hypothesis.json`. Reverify the contracts before editing. Complete every planning gap, run the focused checks and inspect the scoped diff. Use the SDD lifecycle to record validation evidence and finalize against the implementation commit.

---

## Completion Note

- Task: TASK-6952
- Feature: stateful-test-hypothesis
- Implementation SHA: f8c1b71467cc09aee2d1207a49109c5c6c3f8e1d
- Closed at (UTC): 2026-12-31T20:14:45+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| host_deferred | packages/ai-parrot-server/tests/e2e/test_mcp_http_stateful.py::test_working_memory_machine_over_http :: command=PARROT_TEST_E2E=1 pytest -q -rs packages/ai-parrot-server/tests/e2e/test_mcp_http_stateful.py::test_working_memory_machine_over_http :: prerequisite=permission to create local sockets |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 3 · Duration: 253s · Tokens: n/a |
