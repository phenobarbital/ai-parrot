---
title: Stateful testing with Hypothesis
summary: Build a model, check generated sequences and reproduce a failing step in AI-Parrot.
---

# Stateful testing with Hypothesis

## Purpose

Stateful tests generate random sequences of operations against a real component and compare
every observation with a small plain-Python model. Use them when a bug depends on the order of
calls (store, then drop, then list) and not on a single input.

The machinery is test-only. It is made of `tests/stateful_support.py` (settings and async
bridges), `tests/stateful_working_memory.py` (the shared working-memory model and its two
drivers) and one `*_stateful.py` module per component. No runtime `parrot.*` package is added.

A machine is a `hypothesis.stateful.RuleBasedStateMachine` with this shape:

- A factory such as `make_toolmanager_machine()` returns a **class**, so every generated example
  starts a fresh component. The working-memory factory also receives a driver factory and a
  namespace iterator.
- Each `@rule` applies one operation to the real component and updates the model.
- Each `@invariant` runs after every step and compares the component's public observations with
  the model. The ToolManager machine checks sizes, names, object identity and categories. The
  registry machine checks the sorted listing, `has()` and metadata factory identity.
- The working-memory machine defines `teardown()`, which drops the example's remaining keys and
  asserts its namespace is empty. The ToolManager, registry and state-store machines do not
  define one.

## Public API

Fixtures, both session-scoped. Each is bound by the same three conftests (see below):

- `stateful_support` returns the already-loaded `parrot_stateful_support` module
  (`tests/stateful_support.py`).
- `stateful_working_memory` loads `tests/stateful_working_memory.py` on first use.

The three fixture roots are:

- the repository-root `conftest.py`;
- `packages/ai-parrot/conftest.py`, for core-only runs;
- `packages/ai-parrot-server/tests/conftest.py`, for server unit and E2E runs.

Loading the helper and its fixture definitions does not import Hypothesis. The import happens
inside `machine_settings()`.

In `tests/stateful_support.py`:

- `machine_settings(*, wire=False)` returns the Hypothesis settings for a machine.
- `own_loop_runner(timeout=10.0)` is a context manager. It yields `run(coro)` on a new event loop
  that it closes on exit.
- `thread_runner(loop, timeout=10.0)` returns `run(coro)` for a worker thread that schedules
  coroutines on an already running loop.

In `tests/stateful_working_memory.py`:

- `make_working_memory_machine(driver_factory, run, namespaces)` builds the shared machine.
- `InProcessDriver(toolkit)` and `HttpDriver(session, base_url)` both expose `store`, `drop`,
  `get` and `keys`.
- `MISSING` is the sentinel that `get` returns for verified absence.

Other machine factories, which take no bridge because their rules are synchronous:
`make_toolmanager_machine()`, `make_agent_registry_machine(tmp_root)` and
`make_state_store_machine(tmp_root)`.

No generated reference pages exist for these names. The helpers are test-only.

## Configuration & Parameters

`machine_settings()` picks the profile from the `HYPOTHESIS_PROFILE` environment variable.
Only the exact value `nightly` selects the nightly budget. Any other value, including `ci` or
`NIGHTLY`, keeps the gate budget.

| Setting | Gate (default) | Nightly (`HYPOTHESIS_PROFILE=nightly`) |
|---|---|---|
| `derandomize` | `True` | `False` |
| `max_examples` | 100 | 500 |
| `stateful_step_count` | 30 | 50 |
| `database` | `None` | `None` |
| `deadline` | `None` | `None` |
| `suppress_health_check` (`wire=False`) | nothing | nothing |
| `suppress_health_check` (`wire=True`) | `HealthCheck.too_slow` | `HealthCheck.too_slow` |

Notes:

- No Hypothesis profile is registered or loaded. Health-check suppression is set explicitly on
  every call. With `CI=true`, Hypothesis's own CI profile suppresses `too_slow` by default, but
  non-wire settings still suppress nothing, and the `wire=True` settings suppress only
  `too_slow`. A fresh pytest process started with `CI=true` checks this.
- `HYPOTHESIS_STORAGE_DIRECTORY` is Hypothesis's storage variable. Validation runs set it to a
  new directory outside the checkout. `database=None` stops examples being persisted, but a
  constants cache may still be written. The validation procedure checks that no `.hypothesis/`
  directory appears in the checkout.
- Time budgets from the spec: the four in-process modules together should finish within 20
  seconds, and the wire node within 60 seconds. Measured durations are machine-specific and are
  not recorded on this page.
- `PARROT_TEST_E2E=1` opts in to the wire node. Without it, the server E2E conftest skips the
  node before any target starts (`packages/ai-parrot-server/tests/e2e/conftest.py`).
- The bridge timeout is per operation. `RUN_TIMEOUT_S` is 10 seconds.

## Usage Examples

A synchronous machine, with the in-process bridge. This is the shape of the verified
working-memory test in `packages/ai-parrot/tests/tools/working_memory/test_working_memory_stateful.py`:

```python
from itertools import count

from hypothesis.stateful import run_state_machine_as_test

from parrot.tools.working_memory.tool import WorkingMemoryToolkit


def test_working_memory_machine_in_process(stateful_support, stateful_working_memory) -> None:
    wm = stateful_working_memory
    with stateful_support.own_loop_runner() as run:
        machine = wm.make_working_memory_machine(
            lambda: wm.InProcessDriver(WorkingMemoryToolkit()),
            run,
            (f"wm_run_{i}_" for i in count()),
        )
        run_state_machine_as_test(machine, settings=stateful_support.machine_settings())
```

The driver factory runs once per example, so each example gets a new toolkit. The namespace
iterator gives each example its own key prefix.

A machine whose rules are already synchronous needs no bridge. This is the verified ToolManager
test in `packages/ai-parrot/tests/tools/test_toolmanager_stateful.py`, where
`make_toolmanager_machine` is defined in the same module:

```python
from hypothesis.stateful import run_state_machine_as_test


def test_toolmanager_machine(stateful_support) -> None:
    run_state_machine_as_test(make_toolmanager_machine(), settings=stateful_support.machine_settings())
```

Run the offline tests with explicit node IDs. Inside a worktree, prefix each touched package
source root with `PYTHONPATH`, because a bare `pytest` imports the main checkout:

```bash
PYTHONPATH=packages/ai-parrot/src pytest -q tests/test_stateful_support.py tests/test_stateful_working_memory.py
```

The HTTP driver's outcome tests run offline. `test_http_driver_outcomes` in
`tests/test_stateful_working_memory.py` feeds controlled JSON-RPC envelopes to the driver and
needs no server.

The wire node, `test_working_memory_machine_over_http`, runs the same machine through
`HttpDriver` against one supervised `mcp-toolkit` child. The plan
`sdd/tasks/e2e/stateful-test-hypothesis.md` declares it as scenario
`mcp-http-working-memory-machine`. The scenario is optional, with a 120-second timeout. The same
scenario is declared in `packages/ai-parrot-server/tests/e2e/plans/deterministic.md`, and
`tests/sdd_scripts/test_e2e_ci_plans.py` checks its properties.

The overall verdict is not enough to accept the result. An optional scenario can fail while
the verdict reads `PASS`. Read the JSON verdict that `parrot e2e run` emits and require exactly
one result for the scenario ID and the node ID, with `exit_code` equal to 0 and
`setup_outcome`, `call_outcome`, `teardown_outcome` and `outcome` all equal to `passed`. Missing,
duplicate, skipped or failed results are failures. The spec's validation section has the full
command sequence.

## Gotchas

- **Prefix isolation.** Each example writes only under its own prefix. The in-process machine
  uses `wm_run_<n>_`. The wire machine uses `wm_<uuid>_<n>_`. `check_listing` counts only keys
  under that prefix. The machine asserts at construction that its namespace is empty. `teardown`
  drops the model's remaining keys and asserts the namespace is empty. The wire test also checks
  for leftover keys under the run prefix after every run, including failed runs. A leak check
  that itself fails is attached as a note to the primary error.
- **Strict absence.** `get` returns `MISSING` only for the exact diagnostic for the same key. The
  in-process driver matches a `KeyError` with the text `'<key>' not found. Available: [...]`.
  The HTTP driver matches the `wm_get_result` tool error with the same key. Any other `KeyError`
  is re-raised. A wrong key, a malformed available list, or an unrelated tool error becomes a
  failure. A backend error therefore cannot look like a missing key.
- **Malformed responses fail with the call name.** The HTTP driver checks, in order: HTTP status
  200, JSON-RPC version 2.0, that the response ID equals the request ID, that there is no
  `error`, that `result` is an object with boolean `isError`, that the first content block is
  text with JSON that decodes to an object. `store` requires status `stored`. `drop` requires the
  echoed key and status `dropped` or `not_found`. The offline tests cover each rejection. A new
  rejection needs a new offline case.
- **Timeouts.** Both bridges raise `TimeoutError` after `timeout` seconds. `thread_runner` also
  cancels the scheduled coroutine. Never call a `thread_runner` `run` function from the loop
  thread, because it blocks that thread. The wire test therefore runs
  `run_state_machine_as_test` through `asyncio.to_thread`.
- **Known production gaps are pinned, not hidden.**
  - ToolManager: `list_categories() == []` is checked after every step. It cites
    `issue:5e6c872c1cef`, which records that `ToolManager._categories` has no writer. When a
    writer lands, this invariant fails. Update the invariant and its citation in the same change.
  - Registry: two directed tests, `test_unregister_removes_roost_entry` and
    `test_unregister_clears_policy_failure`, are strict xfails. Each raises only its own private
    exception (`_StaleRoostEntry` or `_StalePolicyFailure`) and cites `issue:6f13e42a0e90`.
    Fixture errors and ordinary assertions still fail. Fixing either leak produces a strict XPASS,
    which fails the run until the marker is removed. The registry machine does not model roost or
    policy state. It checks only the listing, `has()` and factory identity.
- **Commit a shrunk failure as a directed test.** Copy the steps that Hypothesis prints for a
  failure into a plain test next to the machine. `test_working_memory_machine_detects_seeded_bug`
  shows the pattern. It runs the rules directly against a toolkit whose `drop_stored` reports
  success without deleting, and it matches the `^Working-memory listing mismatch:` assertion
  specifically. An unrelated failure cannot satisfy it.
- **The wire node needs local resources.** It needs loopback sockets and a supervised
  `mcp-toolkit` child. Without `PARROT_TEST_E2E=1` it skips before any startup. In a sandbox
  that denies local sockets, the node cannot start. Report that as an environment blocker, not
  as a pass.

## Related

- [Agentic end-to-end testing](agentic-e2e.md) covers supervision, the `parrot e2e` CLI and the
  evidence that the wire node's plan produces.
