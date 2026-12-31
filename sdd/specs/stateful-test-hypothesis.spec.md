---
jira: NAV-11111
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-server]
tags: [testing, property-based, hypothesis, stateful, e2e]
e2e:
  policy: optional
  scenario_ids: [mcp-http-working-memory-machine]
docs:
  policy: required
  pages: [wiki/bots/testing/stateful-testing.md]
  api_modules: []
---

# Feature Specification: Model-Based Stateful Testing with Hypothesis State Machines

**Feature ID**: FEAT-1103
**Date**: 2026-12-31
**Author**: Jesus Lara
**Status**: draft
**Target version**: next minor

---

## 1. Motivation & Business Requirements

### Problem Statement

The repository uses Hypothesis only in its stateless form: four test modules, all `@given`.
The components where sequence bugs live are stateful objects and a live server, and they are
tested with single hand-written paths: `ToolManager`, `AgentRegistry`,
`WorkingMemoryToolkit`, the E2E run-state store, and the `mcp-toolkit` HTTP target, whose only
deterministic scenario performs one store → get → drop on one key.

Model-based stateful testing generates the sequences nobody wrote (drop twice, store over an
existing key, unregister then look up, clear then sync), checks after every step that the
system agrees with a trivial model, and shrinks a failure to a minimal program.

A probe on real code already showed the approach works and finds things: five machines pass
under gate settings (four in-process in about 6.5 s, one over HTTP in about 9.4 s), and
`AgentRegistry.unregister` was observed to leave a roost capability entry and a policy failure
record behind.

### Goals

- G1: A shared test-support helper with machine settings (gate and nightly) and two async
  bridges, available to every test tree without a new package.
- G2: In-process state machines for `ToolManager`, `AgentRegistry`, `WorkingMemoryToolkit` and
  the E2E run-state store, running in the default test run within seconds.
- G3: One working-memory model and rule set executed through two drivers: the Python object
  and the `mcp-toolkit` HTTP target.
- G4: The wire machine is an ordinary deterministic pytest node declared in the nightly E2E
  plan, with no plan-schema or runner change.
- G5: Gate runs are deterministic: derandomised, no example database, fixed budgets.
- G6: Known deviations found during research are recorded, not hidden: `_categories` has no
  writer; `unregister` leaves state behind.
- G7: One stated Hypothesis version across the lock and the dev requirements file.

### Non-Goals (explicitly out of scope)

- No production code changes under any `packages/*/src` tree. Defects found become separate
  fixes through the ledger.
- No change to the E2E plan schema, the runner, the supervisor or any target adapter.
- The four existing `@given` modules keep their own settings; no Hypothesis profile is
  registered or made the global default.
- `hypothesis` stays a dev dependency; no importable runtime test module (`parrot.testing`).
- No LLM calls and no network beyond loopback in any rule.
- In-process-only machines and nothing else was the first half of the chosen design, not an
  alternative; schema-driven fuzzing and tool-loop fuzzing were set aside in the proposal
  (`sdd/proposals/stateful-test-hypothesis.proposal.md` §3).
- Deferred: a nightly workflow step running the machines with the `nightly` settings —
  justified once the gate settings have run in CI and nightly sizes are chosen.
- Deferred: schema-driven API fuzzing of the `botmanager` target — justified once an audited
  OpenAPI document exists for the routes worth fuzzing.
- Deferred: generated tool-call programs driving the agent tool loop through a fake client —
  justified once the support helper and registry machines exist; needs its own exploration.
- Deferred: a supervisor lifecycle machine (start / stop / status) — justified if a lifecycle
  bug escapes the existing supervisor tests; each step costs a process spawn.
- Deferred: an `mcp-stdio` wire driver and a `botmanager` session machine — justified once the
  HTTP wire machine has a stable record in CI.
- Deferred: machines proposed by the `e2e-api-tester` agent — justified once reference
  machines exist for it to imitate.
- Deferred: DataFrame strategies for `WorkingMemoryToolkit.store` — `store` is excluded from
  the MCP surface, so both drivers cannot share it.
- Deferred: `ToolManager.clone` rules — justified once the lifecycle machine has landed; clone
  shares tool instances by reference and needs its own model.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:78046858fb7f8cc7d735f35cc4ed61ce9ca6e63e6339dd2343abbbe682fe4a76 evaluation_digest=sha256:da1c9c25115ae779746628cb1e7f7bf2d6b686a16af8453032815eb90c91eaeb rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Every machine is a `hypothesis.stateful.RuleBasedStateMachine` built by a factory function and
executed with `run_state_machine_as_test` from an ordinary pytest test, because rules cannot be
`async def` and cannot take fixtures. Each machine owns a plain `dict` (or `set`) model, and
`@invariant` methods compare the observable state of the system with the model after every
step.

Settings are never global. A helper function returns the settings object for a machine:
gate by default (`derandomize=True`, `database=None`, `deadline=None`, 100 examples, 30
steps), nightly when `HYPOTHESIS_PROFILE=nightly` (randomised, 500 examples, 50 steps). The
wire machine additionally suppresses the `too_slow` health check; no other machine does.

Async code is reached through one of two runners, each returning `run(coro) -> result` with a
per-call timeout:

- a machine-owned event loop, for in-process async objects in a synchronous test;
- a thread bridge, for a machine that needs the async, function-scoped supervisor fixture: the
  machine runs in `asyncio.to_thread(...)` and each rule schedules its coroutine onto the
  test's loop with `asyncio.run_coroutine_threadsafe(...)`.

`ToolManager`, `AgentRegistry` and the state store are synchronous and use no runner.

The working-memory machine is written once against a four-method driver protocol whose
methods return normalised outcomes, because the two transports disagree on a missing key: the
object raises `KeyError`, the MCP target returns `isError: true`. The in-process driver wraps a
`WorkingMemoryToolkit`; the HTTP driver calls `tools/call` on one supervised `mcp-toolkit`
child that serves every example of the run. Isolation between examples is a key prefix chosen
per example plus drops in `teardown()`; the listing invariant filters by that prefix.

The helper modules live under root `tests/` and are loaded by path through the root conftest's
existing loader, exposed as lazy session fixtures. Nothing imports Hypothesis at collection
time.

The wire machine enters the nightly CI plan as one optional deterministic scenario.

### Component Diagram

```
conftest.py (root) ── fixture ──→ tests/stateful_support.py          (settings, runners)
                  └─ fixture ──→ tests/stateful_working_memory.py   (protocol, model, machine)
                                        │                 │
          in-process driver ───────────┘                 └─────────── HTTP driver
   packages/ai-parrot/tests/tools/                   packages/ai-parrot-server/tests/e2e/
   working_memory/test_working_memory_stateful.py    test_mcp_http_stateful.py
                                                          │
                                         tests/e2e/plans/deterministic.md (one scenario)

packages/ai-parrot/tests/tools/test_toolmanager_stateful.py          (sync, no runner)
packages/ai-parrot/tests/registry/test_agent_registry_stateful.py    (sync, no runner)
packages/ai-parrot-server/tests/unit/e2e/test_state_stateful.py      (sync, no runner)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| root `conftest.py::_load_tests_helper` | uses | loads the two helper files by path under fixed module keys |
| `ToolManager` | exercises | read-only use of its public lifecycle methods |
| `AgentRegistry` | exercises | a fresh instance per example on a temporary directory |
| `WorkingMemoryToolkit` | exercises | in-process and through `mcp-toolkit` |
| `parrot.e2e.state` | exercises | on a temporary worktree |
| `e2e_supervisor_factory`, `mcp_toolkit_config` fixtures | uses | one target boot per wire test |
| `tests/e2e/plans/deterministic.md` | extends | one optional scenario |
| `requirements/requirements-dev.txt` | modifies | one pin |

### Data Models

```python
# tests/stateful_working_memory.py
MISSING: Final = object()          # sentinel returned by a driver for an absent key
# model of every working-memory machine: dict[str, Any] of un-prefixed key -> stored value
```

### New Public Interfaces

Test-only; see the Interface Skeletons in §3. No runtime interface is added.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: stateful test support | R7 | `_load_tests_helper` — verified: `conftest.py:35`. Nothing provides machine settings or bridges: Does NOT Exist `register_profile` / `load_profile` usage (query: `grep -rnE "register_profile\|load_profile" packages tests scripts conftest.py`) | G1, G5, AC1, AC2, AC3 | 1 helper file, 1 fixture | ~70 |
| M2: ToolManager machine | R7 | `ToolManager` — verified: `packages/ai-parrot/src/parrot/tools/manager.py:408`. No machine exists: Does NOT Exist `RuleBasedStateMachine` usage (query: `grep -rnE "RuleBasedStateMachine\|hypothesis\.stateful" packages tests scripts`) | G2, G6, AC5, AC6 | 1 test module | ~110 |
| M3: AgentRegistry machine | R7 | `AgentRegistry` — verified: `packages/ai-parrot/src/parrot/registry/registry.py:337`. No machine exists: Does NOT Exist `RuleBasedStateMachine` usage (query: `grep -rnE "RuleBasedStateMachine\|hypothesis\.stateful" packages tests scripts`) | G2, G6, AC7, AC8 | 1 test module | ~130 |
| M4: working-memory machine and in-process driver | R7 | `WorkingMemoryToolkit` — verified: `packages/ai-parrot/src/parrot/tools/working_memory/tool.py:47`. No shared helper package exists: Does NOT Exist `parrot.testing` (query: `ls packages/ai-parrot/src/parrot/testing`) | G2, G3, AC9, AC10 | 1 helper file, 1 fixture, 1 test module | ~170 |
| M5: HTTP driver and wire node | R7 | `e2e_supervisor_factory` — verified: `packages/ai-parrot-server/tests/e2e/conftest.py:43`. No reset tool exists on the target: Does NOT Exist `wm_reset` / `wm_clear` (query: `tools/list` against a running `mcp-toolkit` child, 13 tools) | G3, G4, AC11, AC12 | 1 test module, 1 plan scenario | ~120 |
| M6: E2E state-store machine | R7 | `write_state` — verified: `packages/ai-parrot-server/src/parrot/e2e/state.py:311`. No machine exists: Does NOT Exist `RuleBasedStateMachine` usage (query: `grep -rnE "RuleBasedStateMachine\|hypothesis\.stateful" packages tests scripts`) | G2, AC13 | 1 test module | ~110 |
| M7: Hypothesis pin alignment | R6 | `hypothesis==6.168.2` — verified: `requirements/requirements-dev.txt:6` | G7, AC16 | one line changed | ~1 |

Totals: 7 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 1 · new 6 · deferred 8 · est. new LOC 711

- This table is binding downstream. A task that needs a public symbol, a file or a dependency
  that is not here goes back to the spec.
- The new code of M2, M3, M5 and M6 is test code; it is counted because it is what the feature
  delivers.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | signatures, settings values, fixture name and module key fixed below | — |
| M2 | yes | rule set, model, invariants and tool construction fixed below | — |
| M3 | yes | rule set, factory pool, invariants and the strict-xfail split fixed below | — |
| M4 | yes | protocol, sentinel, machine factory signature, namespace scheme fixed below | — |
| M5 | yes | request shape, payload parsing, node id and plan scenario fixed below | — |
| M6 | yes | rule set, run-id pool, state builder inputs fixed below | — |
| M7 | yes | exact replacement line | — |

### Module 1: Stateful test support

- **Path**: `tests/stateful_support.py` (new), `tests/test_stateful_support.py` (new), root `conftest.py` (modified)
- **Responsibility**: machine settings and the two runners; a lazy session fixture exposing the module.
- **Depends on**: root `conftest.py::_load_tests_helper`
- **Interface Skeleton**:
  ```python
  # tests/stateful_support.py  (new)
  GATE_EXAMPLES: Final = 100
  GATE_STEPS: Final = 30
  NIGHTLY_EXAMPLES: Final = 500
  NIGHTLY_STEPS: Final = 50
  RUN_TIMEOUT_S: Final = 10.0
  PROFILE_ENV: Final = "HYPOTHESIS_PROFILE"

  Runner = Callable[[Coroutine[Any, Any, T]], T]

  def machine_settings(*, wire: bool = False) -> hypothesis.settings:
      """Return the settings every state machine passes to run_state_machine_as_test.

      Gate (default): derandomize=True, database=None, deadline=None,
      max_examples=GATE_EXAMPLES, stateful_step_count=GATE_STEPS.
      When os.environ[PROFILE_ENV] == "nightly": derandomize=False, database=None,
      deadline=None, max_examples=NIGHTLY_EXAMPLES, stateful_step_count=NIGHTLY_STEPS.
      wire=True adds suppress_health_check=[HealthCheck.too_slow] and nothing else.
      Never calls settings.register_profile or settings.load_profile.
      """

  @contextlib.contextmanager
  def own_loop_runner(timeout: float = RUN_TIMEOUT_S) -> Iterator[Runner]:
      """Yield run(coro) backed by a new event loop owned by this context.

      run() raises TimeoutError when the coroutine does not finish within `timeout`.
      The loop is closed on exit. For synchronous tests only.
      """

  def thread_runner(loop: asyncio.AbstractEventLoop, timeout: float = RUN_TIMEOUT_S) -> Runner:
      """Return run(coro) that schedules onto `loop` from another thread and blocks for the result.

      run() raises TimeoutError after `timeout` and cancels the scheduled future.
      The caller executes the machine with asyncio.to_thread from a coroutine running on `loop`.
      """
  ```
  ```python
  # conftest.py  (modifies conftest.py:100 — appended after the pytest_sessionstart assignment)
  @pytest.fixture(scope="session")
  def stateful_support() -> types.ModuleType:
      """Load tests/stateful_support.py on first use (module key "parrot_stateful_support")."""
      # uses _load_tests_helper  # verified: conftest.py:35
  ```

### Module 2: ToolManager machine

- **Path**: `packages/ai-parrot/tests/tools/test_toolmanager_stateful.py` (new)
- **Responsibility**: lifecycle sequences on `ToolManager` against a `dict[str, object]` model.
- **Depends on**: Module 1
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/tests/tools/test_toolmanager_stateful.py  (new)
  TOOL_NAMES: Final = ("a", "b", "c", "d")
  SYNC_ONLY_NAME: Final = "z"

  def make_toolmanager_machine() -> type[RuleBasedStateMachine]:
      """Build the machine class.

      Initial model: {name: get_tool(name) for name in list_tools()} read from a fresh
      ToolManager() — never assumed empty.            # ToolManager verified: manager.py:408
      Rules:
        register(name)        -> ToolManager.register(name=, description=, input_schema=, function=);
                                 insert-if-absent: the model changes only when name is absent.   # manager.py:1269
        add_tool(name)        -> ToolManager.add_tool(ToolDefinition(...)); upsert.              # manager.py:1053, :48
        unregister_tool(name) -> return value == (name in model).                                # manager.py:1671
        remove_tool(name)     -> returns None, never raises.                                     # manager.py:1684
        clear_tools()         -> model emptied.                                                  # manager.py:1678
        sync()                -> ToolManager.sync(other) where `other` holds SYNC_ONLY_NAME and
                                 one of TOOL_NAMES; only absent names are copied.                # manager.py:1019
      Invariants: len(tm) == len(model); set(list_tools()) == model.keys();
        get_tool(n) is model.get(n) for every known name; list_categories() == [].
      The list_categories invariant carries a comment citing the ledger issue id.
      """

  def test_toolmanager_machine(stateful_support) -> None:
      """Run the machine with stateful_support.machine_settings()."""
  ```

### Module 3: AgentRegistry machine

- **Path**: `packages/ai-parrot/tests/registry/test_agent_registry_stateful.py` (new)
- **Responsibility**: register / unregister sequences on a fresh registry per example; a second, strict-xfail machine that reproduces the leftover state.
- **Depends on**: Module 1
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/tests/registry/test_agent_registry_stateful.py  (new)
  AGENT_NAMES: Final = ("a", "b", "c", "d")
  ROOST_CAPABILITY: Final = "hr.people.read"

  class PlainBotA(AbstractBot): ...       # AbstractBot verified: bots/abstract.py:466; never instantiated
  class PlainBotB(AbstractBot): ...
  class PolicyBot(AbstractBot):
      """Declares one class-level policy rule."""
      policy_rules: ClassVar[list[dict[str, Any]]]

  def make_agent_registry_machine(tmp_root: Path, *, with_side_state: bool) -> type[RuleBasedStateMachine]:
      """Build the machine class.

      Each example constructs AgentRegistry(agents_dir=<new directory under tmp_root>);
      the module-level parrot.registry.agent_registry is never used.   # registry.py:376-383
      Rules:
        register(name, factory, replace) -> the model changes when replace or name is absent.  # registry.py:721
        unregister(name)                 -> return value == (name in model); never raises.      # registry.py:822
      Invariants: [m.name for m in list_agents()] == sorted(model);                            # registry.py:1671
        has(n) == (n in model); get_metadata(n) is None iff n not in model;                     # registry.py:819, :846
        get_metadata(n).factory is model[n].
      with_side_state=True adds PolicyBot to the factory pool, registers with
      roost=RoostAgentConfig(capabilities=[ROOST_CAPABILITY], categories=["hr"]) and adds:      # roost/directory.py:28
        for every name not in model: no entry of capability_registry.find_exact(ROOST_CAPABILITY)
        has metadata["agent_name"] == name, and agent_policy_ready(name) is True.              # registry.py:503, :1744
      """

  def test_agent_registry_machine(stateful_support, tmp_path: Path) -> None:
      """with_side_state=False; must pass."""

  @pytest.mark.xfail(strict=True, reason="<ledger issue id>: unregister leaves roost and policy state")
  def test_agent_registry_unregister_leaves_no_side_state(stateful_support, tmp_path: Path) -> None:
      """with_side_state=True; expected to fail until the defect is fixed."""
  ```

### Module 4: Working-memory machine and in-process driver

- **Path**: `tests/stateful_working_memory.py` (new), root `conftest.py` (modified), `packages/ai-parrot/tests/tools/working_memory/test_working_memory_stateful.py` (new)
- **Responsibility**: the driver protocol, the shared machine factory, the in-process driver, and the tests that run it in-process and against a deliberately faulty driver.
- **Depends on**: Module 1
- **Interface Skeleton**:
  ```python
  # tests/stateful_working_memory.py  (new)
  MISSING: Final = object()
  KEYS: Final = ("a", "b", "c", "d")

  class WorkingMemoryDriver(Protocol):
      """Operations of the working-memory toolkit with transport-independent outcomes."""
      async def store(self, key: str, value: dict[str, int]) -> None:
          """Store or replace `key`. Raises AssertionError when the system reports a failure."""
      async def drop(self, key: str) -> bool:
          """Return True when the system reported "dropped", False for "not_found"."""
      async def get(self, key: str) -> object:
          """Return the stored raw value, or MISSING when the system reports the key absent."""
      async def keys(self) -> set[str]:
          """Return every key currently listed by the system (all namespaces)."""

  class InProcessDriver:
      """WorkingMemoryDriver over one WorkingMemoryToolkit instance."""   # tool.py:47
      def __init__(self, toolkit: WorkingMemoryToolkit) -> None: ...
      # store -> store_result(key=, data=)                 # tool.py:374
      # drop  -> drop_stored(key=)["status"] == "dropped"  # tool.py:408
      # get   -> get_result(key=, include_raw=True)["raw_data"]; KeyError -> MISSING   # tool.py:425
      # keys  -> {e["key"] for e in list_stored()["entries"]}                           # tool.py:631

  def make_working_memory_machine(
      driver_factory: Callable[[], WorkingMemoryDriver],
      run: Callable[[Coroutine[Any, Any, T]], T],
      namespaces: Iterator[str],
  ) -> type[RuleBasedStateMachine]:
      """Build the machine class.

      Each example calls driver_factory() and takes next(namespaces) as its key prefix.
      Rules (key drawn from KEYS, value {"v": int}):
        store(key, value) -> model[key] = value
        drop(key)         -> result == (key in model); key removed from model
        get(key)          -> result == model.get(key, MISSING)
      Invariant: {k[len(ns):] for k in keys() if k.startswith(ns)} == model.keys().
      teardown(): drops every key still in the model.
      """
  ```
  ```python
  # conftest.py  (modifies conftest.py:100 — appended after the stateful_support fixture)
  @pytest.fixture(scope="session")
  def stateful_working_memory() -> types.ModuleType:
      """Load tests/stateful_working_memory.py on first use (module key "parrot_stateful_working_memory")."""
  ```
  ```python
  # packages/ai-parrot/tests/tools/working_memory/test_working_memory_stateful.py  (new)
  def test_working_memory_machine_in_process(stateful_support, stateful_working_memory) -> None:
      """Fresh toolkit per example, own_loop_runner, machine_settings()."""

  def test_working_memory_machine_detects_seeded_bug(stateful_support, stateful_working_memory) -> None:
      """A driver whose drop() leaves the key listed makes run_state_machine_as_test raise AssertionError."""
  ```

### Module 5: HTTP driver and wire node

- **Path**: `packages/ai-parrot-server/tests/e2e/test_mcp_http_stateful.py` (new), `packages/ai-parrot-server/tests/e2e/plans/deterministic.md` (modified)
- **Responsibility**: the HTTP implementation of the driver protocol and the single wire test node; one plan scenario.
- **Depends on**: Module 1, Module 4
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot-server/tests/e2e/test_mcp_http_stateful.py  (new)
  class HttpDriver:
      """WorkingMemoryDriver over tools/call on one mcp-toolkit HTTP endpoint."""
      def __init__(self, session: aiohttp.ClientSession, base_url: str) -> None: ...
      # POST {base_url}/mcp  {"jsonrpc": "2.0", "id": n, "method": "tools/call",
      #                       "params": {"name": <tool>, "arguments": {...}}}
      # outcome = json.loads(result["content"][0]["text"]) when result["isError"] is False;
      #           content[1] (a "Metadata:" block with a timestamp) is ignored.
      # store -> wm_store_result {key, data}; isError -> AssertionError
      # drop  -> wm_drop_stored {key}; outcome["status"] == "dropped"
      # get   -> wm_get_result {key, include_raw: true}; isError -> MISSING; else outcome["raw_data"]
      # keys  -> wm_list_stored {}; {e["key"] for e in outcome["entries"]}

  @pytest.mark.e2e
  async def test_working_memory_machine_over_http(
      e2e_supervisor_factory, mcp_toolkit_config: TargetConfig, stateful_support, stateful_working_memory
  ) -> None:
      """One supervised mcp-toolkit child serves every example.

      Starts the target as test_mcp_http.py does                      # tests/e2e/test_mcp_http.py:41-48
      (build_mcp_toolkit_adapter, supervisor.start("mcp-http", config), adapter._endpoints[run_id]),
      sends "initialize", runs the machine with
      asyncio.to_thread(run_state_machine_as_test, machine, settings=machine_settings(wire=True))
      and thread_runner(asyncio.get_running_loop()); afterwards asserts that keys() holds no key
      with a namespace prefix of this run, then stops the target and asserts
      status == "stopped" and cleanup_complete.
      """
  ```
  Plan scenario added before `run_timeout_s:` in `deterministic.md`:
  ```yaml
    - id: mcp-http-working-memory-machine
      tier: deterministic
      target_ids: []
      required: false
      node_ids:
        - packages/ai-parrot-server/tests/e2e/test_mcp_http_stateful.py::test_working_memory_machine_over_http
      timeout_s: 120
      assertions:
        - "A generated working-memory state machine agrees with its model on every step over the real HTTP MCP target"
  ```

### Module 6: E2E state-store machine

- **Path**: `packages/ai-parrot-server/tests/unit/e2e/test_state_stateful.py` (new)
- **Responsibility**: write / read / delete sequences on the run-state store over a temporary worktree.
- **Depends on**: Module 1
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot-server/tests/unit/e2e/test_state_stateful.py  (new)
  RUN_IDS: Final = ("a", "A", "a.b", "r-1", "r_2")

  def build_run_state(worktree: Path, run_id: str, owner_id: str) -> RunState:
      """Return a valid RunState for `worktree` (resolved path), with identities from
      state.capture_process_identity(os.getpid(), owned=True).        # state.py:491, models.py:351
      """

  def make_state_store_machine(tmp_root: Path) -> type[RuleBasedStateMachine]:
      """Build the machine class.

      Each example creates a new directory under tmp_root and uses its resolved path as worktree.
      Rules:
        write(run_id, owner)  -> write_state(state, worktree=); model[run_id] = state        # state.py:311
        read(run_id)          -> read_state returns model[run_id]; raises
                                 E2EConfigError when run_id is absent from the model         # state.py:268
        delete(run_id)        -> delete_state never raises; run_id removed from the model    # state.py:358
      Invariant: list_run_ids(worktree=) == sorted(model).                                  # state.py:374
      The repository's own sdd/state/e2e directory is never touched.
      """

  def test_state_store_machine(stateful_support, tmp_path: Path) -> None:
      """Run the machine with stateful_support.machine_settings()."""
  ```

### Module 7: Hypothesis pin alignment

- **Path**: `requirements/requirements-dev.txt` (modified)
- **Responsibility**: state the version the lock already resolves.
- **Depends on**: none
- **Interface Skeleton**:
  ```text
  # requirements/requirements-dev.txt:6
  hypothesis==6.170.15        # was hypothesis==6.168.2; uv.lock already resolves 6.170.15
  ```

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_machine_settings_gate_default` | M1 | env unset → derandomised, no database, no deadline, 100 × 30 |
| `test_machine_settings_nightly` | M1 | `HYPOTHESIS_PROFILE=nightly` → randomised, 500 × 50 |
| `test_machine_settings_wire_suppresses_only_too_slow` | M1 | `wire=True` adds exactly one suppressed health check |
| `test_own_loop_runner_returns_and_times_out` | M1 | result returned; a sleeping coroutine raises `TimeoutError`; loop closed on exit |
| `test_thread_runner_returns_and_times_out` | M1 | same, from a worker thread against the running loop |
| `test_toolmanager_machine` | M2 | machine passes under gate settings |
| `test_agent_registry_machine` | M3 | machine passes under gate settings |
| `test_agent_registry_unregister_leaves_no_side_state` | M3 | strict xfail reproducing the leftover state |
| `test_working_memory_machine_in_process` | M4 | machine passes through the in-process driver |
| `test_working_memory_machine_detects_seeded_bug` | M4 | faulty driver makes the machine fail |
| `test_state_store_machine` | M6 | machine passes on a temporary worktree |
| `test_working_memory_machine_over_http` | M5 | HTTP driver parses outcomes and the machine passes (needs `PARROT_TEST_E2E=1`) |

### Integration Tests

| Test | Description |
|---|---|
| `test_working_memory_machine_over_http` | M5: the same machine through the HTTP driver against a supervised `mcp-toolkit` child |
| `tests/sdd_scripts/test_e2e_ci_plans.py` | existing: the nightly plan still loads and its required node set is unchanged |

### Validation Contract

tests:
- tests/test_stateful_support.py
- packages/ai-parrot/tests/tools/test_toolmanager_stateful.py
- packages/ai-parrot/tests/registry/test_agent_registry_stateful.py
- packages/ai-parrot/tests/tools/working_memory/test_working_memory_stateful.py
- packages/ai-parrot-server/tests/unit/e2e/test_state_stateful.py
- packages/ai-parrot-server/tests/e2e/test_mcp_http_stateful.py
- tests/sdd_scripts/test_e2e_ci_plans.py
markers: none

### Test Data / Fixtures

```python
# fixtures used, all existing except the two added by M1 and M4
stateful_support            # root conftest (M1)
stateful_working_memory     # root conftest (M4)
tmp_path                    # pytest built-in
e2e_supervisor_factory      # packages/ai-parrot-server/tests/e2e/conftest.py:43
mcp_toolkit_config          # packages/ai-parrot-server/tests/e2e/conftest.py:77
```

A shrunk failing program printed by Hypothesis is committed as a plain regression test next to
the machine that produced it.

### E2E Scenarios

- **Policy**: `optional`
- **Required deterministic scenarios**: none.
- **Live / exploratory scenarios**: none.
- **Generated plan**: `sdd/tasks/e2e/stateful-test-hypothesis.md` is produced during task
  decomposition. The same scenario is also added to the nightly CI plan (Module 5).

| Scenario ID | Tier | Required | Target(s) | Notes |
|---|---|---|---|---|
| `mcp-http-working-memory-machine` | deterministic | no | none declared (the test owns its target) | one node: `test_working_memory_machine_over_http`; `timeout_s: 120` |

Validation commands:
```bash
pytest packages/ai-parrot-server/tests/unit/e2e/ -q
PARROT_TEST_E2E=1 parrot e2e run --plan sdd/tasks/e2e/stateful-test-hypothesis.md
parrot e2e verify --plan sdd/tasks/e2e/stateful-test-hypothesis.md
```

---

## 5. Acceptance Criteria

- [ ] **AC1** The session fixture `stateful_support` returns a module exposing `machine_settings`,
      `own_loop_runner` and `thread_runner`, and collecting the test suite does not import
      `hypothesis` from the root `conftest.py`.
- [ ] **AC2** `machine_settings()` returns derandomised settings with no database, no deadline, 100
      examples and 30 steps; with `HYPOTHESIS_PROFILE=nightly` it returns randomised settings with
      500 examples and 50 steps; `wire=True` suppresses only the `too_slow` health check.
- [ ] **AC3** Both runners return a coroutine's result and raise `TimeoutError` when it exceeds the
      runner timeout.
- [ ] **AC4** No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites
      and §7 External Dependencies (the §3 Necessity Ladder holds).
- [ ] **AC5** `test_toolmanager_machine` passes with rules for `register`, `add_tool`,
      `unregister_tool`, `remove_tool`, `clear_tools` and `sync`, and treats `register` as
      insert-if-absent and `add_tool` as upsert.
- [ ] **AC6** The ToolManager machine asserts `list_categories() == []` on every step, and a ledger
      issue recording that `ToolManager._categories` has no writer exists and is cited next to that
      invariant.
- [ ] **AC7** `test_agent_registry_machine` passes, builds a new `AgentRegistry` on a temporary
      directory for every example and never uses the module-level registry.
- [ ] **AC8** `test_agent_registry_unregister_leaves_no_side_state` is marked `xfail(strict=True)`
      with a ledger issue id in its reason, and that issue describes the roost capability entry and
      the policy failure record left by `unregister`.
- [ ] **AC9** `test_working_memory_machine_in_process` passes using the shared machine and the
      in-process driver, whose `get` returns `MISSING` for an absent key.
- [ ] **AC10** `test_working_memory_machine_detects_seeded_bug` shows the shared machine failing with
      an `AssertionError` against a driver whose `drop` leaves the key listed.
- [ ] **AC11** With `PARROT_TEST_E2E=1`, `test_working_memory_machine_over_http` passes against one
      supervised `mcp-toolkit` child that serves every example, leaves no namespaced key behind and
      stops the target cleanly; without the opt-in it is skipped.
- [ ] **AC12** `packages/ai-parrot-server/tests/e2e/plans/deterministic.md` declares the scenario
      `mcp-http-working-memory-machine` with `required: false`, `timeout_s: 120` and the wire node id,
      and `tests/sdd_scripts/test_e2e_ci_plans.py` passes.
- [ ] **AC13** `test_state_store_machine` passes on a temporary worktree and creates nothing under
      the repository's `sdd/state/e2e/`.
- [ ] **AC14** Running the four in-process machine test modules creates no `.hypothesis/` directory
      and takes at most 20 seconds in total; the wire node takes at most 60 seconds.
- [ ] **AC15** No file under any `packages/*/src` tree changes.
- [ ] **AC16** `requirements/requirements-dev.txt` pins `hypothesis==6.170.15`, the version in
      `uv.lock`.
- [ ] **AC17** `wiki/bots/testing/stateful-testing.md` exists and `parrot sdd techwiki check` passes.

---

## 6. Codebase Contract

Verified against `origin/dev` at `283f45fbc4`.

### Verified Imports

```python
from hypothesis import HealthCheck, settings, strategies as st            # installed 6.170.15 (uv.lock:6631)
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule, run_state_machine_as_test
from parrot.tools.manager import ToolManager, ToolDefinition              # manager.py:408, :48
from parrot.registry.registry import AgentRegistry                        # registry.py:337
from parrot.bots.abstract import AbstractBot                              # bots/abstract.py:466
from parrot.roost.directory import RoostAgentConfig                       # roost/directory.py:28
from parrot.tools.working_memory.tool import WorkingMemoryToolkit         # working_memory/tool.py:47
from parrot.e2e import state                                              # e2e/state.py
from parrot.e2e.errors import E2EConfigError                              # e2e/errors.py:75
from parrot.e2e.models import ProcessIdentity, RunState, TargetConfig     # e2e/models.py:351, :160
from parrot.e2e.supervisor import E2ESupervisor                           # e2e/supervisor.py:286
from parrot.e2e.targets.mcp import build_mcp_toolkit_adapter              # e2e/targets/mcp.py:485
```

All paths below are under `packages/ai-parrot/src/parrot/` or
`packages/ai-parrot-server/src/parrot/` as the import shows.

### Existing Class Signatures

```python
# packages/ai-parrot/src/parrot/tools/manager.py
@dataclass(slots=True)
class ToolDefinition:                                                     # :48
    # ToolDefinition(name: str, description: str, input_schema: Dict[str, Any], function: Callable,
    #                routing_meta=..., required_permissions=...)
class ToolManager(MCPToolManagerMixin):                                   # :408
    def sync(self, other_manager: "ToolManager") -> None: ...             # :1019  copies only absent names
    def add_tool(self, tool: Union[ToolDefinition, AbstractTool], name: Optional[str] = None) -> None: ...  # :1053  overwrites
    def register(self, tool=None, name=None, description=None, input_schema=None,
                 function=None, capability_registry=None) -> None: ...    # :1269  alias of register_tool (:1080);
                                                                          #        duplicate name: warns and returns;
                                                                          #        incomplete parameters: logs an error, adds nothing
    def get_tool(self, tool_name: str) -> Optional[Any]: ...              # :1629
    def list_categories(self) -> List[str]: ...                           # :1641  always [] (no writer of _categories, :456)
    def list_tools(self) -> List[str]: ...                                # :1649
    def unregister_tool(self, tool_name: str) -> bool: ...                # :1671
    def clear_tools(self) -> None: ...                                    # :1678
    def remove_tool(self, tool_name: str) -> None: ...                    # :1684  missing name: warning only
    def __len__(self) -> int: ...                                         # :1701
# observed: ToolManager() starts with 0 tools.

# packages/ai-parrot/src/parrot/registry/registry.py
class AgentRegistry:                                                      # :337
    def __init__(self, agents_dir: Optional[Path] = None, ...): ...       # :376  creates the directory, __init__.py, agents.yaml
    def has_agent_policy(self, name: str) -> bool: ...                    # :483
    def agent_policy_ready(self, name: str) -> bool: ...                  # :503  False while a policy source failure is recorded
    def register(self, name: str, factory: Type[AbstractBot], *, singleton=False, tags=None, priority=0,
                 dependencies=None, replace=False, at_startup=False, startup_config=None,
                 bot_config=None, roost: Optional[RoostAgentConfig] = None, **kwargs) -> None: ...  # :721
                 # existing name without replace: warns and returns; non-AbstractBot factory: ValueError
    def has(self, name: str) -> bool: ...                                 # :819
    def unregister(self, name: str) -> bool: ...                          # :822  pops metadata, nulls _instance; nothing else
    def get_metadata(self, name: str) -> Optional[BotMetadata]: ...       # :846
    def list_agents(self) -> List[BotMetadata]: ...                       # :1671  sorted by name
    @property
    def capability_registry(self) -> "CapabilityRegistry": ...            # :1744
# packages/ai-parrot/src/parrot/registry/capabilities/registry.py
class CapabilityRegistry:                                                 # :21
    def find_exact(self, query: str, *, resource_types=None, limit: int = 10) -> list[CapabilityEntry]: ...  # :264
    # entries registered for an agent carry metadata["agent_name"]
# observed: after register(..., roost=RoostAgentConfig(capabilities=["hr.people.read"], categories=["hr"]))
#   then unregister(name), find_exact("hr.people.read") still returns the agent's entry; after registering a
#   class with policy_rules on a registry with no evaluator and unregistering it, the name stays in the
#   policy failure record and agent_policy_ready(name) is False.

# packages/ai-parrot/src/parrot/tools/working_memory/tool.py
class WorkingMemoryToolkit(TaskMemoryToolsMixin, AbstractToolkit):        # :47  all constructor arguments optional
    async def store_result(self, key: str, data: Any, data_type: str = "auto", description: str = "",
                           metadata: Optional[dict] = None, turn_id: Optional[str] = None) -> dict: ...  # :374
                           # {"status": "stored", "summary": {...}}; replaces an existing key
    async def drop_stored(self, key: str) -> dict: ...                    # :408  {"status": "dropped"|"not_found", "key": key}
    async def get_result(self, key: str, max_length: int = 500, include_raw: bool = False, ...) -> dict: ...  # :425
                           # unknown key raises KeyError; include_raw=True adds "raw_data"
    async def list_stored(self, turn_id: Optional[str] = None) -> dict: ...  # :631  {"count", "session_id", "entries": [{"key": ...}]}

# packages/ai-parrot-server/src/parrot/e2e/state.py   (all synchronous)
def read_state(run_id: str, *, worktree: Path) -> RunState: ...           # :268  missing: E2EConfigError(reason_code="state_missing")
def write_state(state: RunState, *, worktree: Path) -> None: ...          # :311  state.worktree must equal str(worktree.resolve())
def delete_state(run_id: str, *, worktree: Path) -> None: ...             # :358  idempotent
def list_run_ids(*, worktree: Path) -> list[str]: ...                     # :374  sorted
def capture_process_identity(pid: int, *, owned: bool) -> ProcessIdentity: ...  # :491
# run ids must match ^[A-Za-z0-9][A-Za-z0-9_.-]*$ ; the worktree only has to be an existing directory (:117-137)

# packages/ai-parrot-server/src/parrot/e2e/models.py
class RunState(_E2EBaseModel):                                            # :351
    # required: feature_id, run_id, worktree, owner_id, controller_identity, supervisor_identity,
    #           process_identity, target_id, status, control_socket, started_at, deadline, log_path   (:376-392)
    # an existing construction to copy: packages/ai-parrot-server/tests/unit/e2e/test_state.py:63-78
class ScenarioSpec(_E2EBaseModel):                                        # :179  required: bool = False (:197)
```

MCP wire facts, observed against a running `mcp-toolkit` child: `tools/list` returns 13 tools
including `wm_store_result`, `wm_get_result`, `wm_drop_stored`, `wm_list_stored`; a successful
`tools/call` result has `isError: false` and `content[0].text` holding the tool's dict as JSON,
followed by a second text block starting with `Metadata:`; `wm_get_result` for an absent key
returns `isError: true`; `wm_get_result` accepts `include_raw: true` and then returns
`raw_data`.

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `stateful_support` fixture | `_load_tests_helper` | function call | `conftest.py:35` |
| `stateful_working_memory` fixture | `_load_tests_helper` | function call | `conftest.py:35` |
| wire test | `e2e_supervisor_factory` | fixture | `packages/ai-parrot-server/tests/e2e/conftest.py:43` |
| wire test | `mcp_toolkit_config` | fixture | `packages/ai-parrot-server/tests/e2e/conftest.py:77` |
| wire test | target start sequence | copied pattern | `packages/ai-parrot-server/tests/e2e/test_mcp_http.py:41-48` |
| wire test opt-in | `PARROT_TEST_E2E` | `pytest_runtest_setup` | `packages/ai-parrot-server/tests/e2e/conftest.py:16-29` |

### Does NOT Exist (Anti-Hallucination)

- ~~`RuleBasedStateMachine` / `hypothesis.stateful` usage~~ — none in `packages`, `tests`, `scripts`
- ~~`register_profile` / `load_profile` usage~~ — no Hypothesis profile is registered anywhere
- ~~`parrot.testing`~~ — no such package
- ~~`wm_reset` / `wm_clear`~~ — the toolkit has no reset tool; isolation is by key prefix
- ~~`async def` rules~~ — not supported by Hypothesis for asyncio
- ~~pytest fixtures as rule arguments~~ — not supported by Hypothesis
- ~~`AgentRegistry.has_policy`~~ — the methods are `has_agent_policy` and `agent_policy_ready`
- ~~`ToolManager.unregister` / `unregister_tools`~~ — removal is `unregister_tool`, `remove_tool`, `clear_tools`
- ~~`parrot.e2e.exceptions`~~ — the module is `parrot.e2e.errors`
- ~~importing `_request` or `_make_state` from other test modules~~ — test trees are not importable by name under `--import-mode=importlib`
- ~~a writer of `ToolManager._categories`~~ — none in any `packages/*/src` tree

### Edit Sites (Blueprint Anchors)

Verified against: `283f45fbc4`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `conftest.py` | MODIFY | `pytest_sessionstart = _load_tests_helper(  # noqa: F401 - registers the session hook` | `conftest.py:100` | 1 |
| `requirements/requirements-dev.txt` | MODIFY | `hypothesis==6.168.2` | `requirements-dev.txt:6` | 1 |
| `packages/ai-parrot-server/tests/e2e/plans/deterministic.md` | MODIFY | `run_timeout_s: 1800` | `deterministic.md:60` | 1 |
| `tests/stateful_support.py` | CREATE | — | — | — |
| `tests/test_stateful_support.py` | CREATE | — | — | — |
| `tests/stateful_working_memory.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/tools/test_toolmanager_stateful.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/registry/test_agent_registry_stateful.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/tools/working_memory/test_working_memory_stateful.py` | CREATE | — | — | — |
| `packages/ai-parrot-server/tests/e2e/test_mcp_http_stateful.py` | CREATE | — | — | — |
| `packages/ai-parrot-server/tests/unit/e2e/test_state_stateful.py` | CREATE | — | — | — |

The `conftest.py` fixtures go after the complete `pytest_sessionstart = ...` statement, which
spans lines 100-102.

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- Machine factory function returning the class; the test function calls
  `run_state_machine_as_test(machine, settings=stateful_support.machine_settings())`.
- Machines get helper modules through fixtures; they never import `tests.*` by name.
- A plain `def test_…` / `async def test_…` wrapper per machine, so each has one stable node id.
  Never expose `Machine.TestCase`.
- The initial model is read from the object after construction.
- Wire tests carry an explicit `@pytest.mark.e2e`, as `test_mcp_http.py:38` does.
- Strategies draw from small fixed pools (four names) so collisions are frequent.
- Google-style docstrings and type hints on every helper, as in the rest of the test support code.

### Known Risks / Gotchas

- **Hung coroutine**: every `run(...)` has a timeout, so a stuck call fails the step instead of
  deadlocking the thread bridge.
- **Flaky target under shrinking**: a Hypothesis `Flaky` report on the wire machine is a finding
  about the target; it is not suppressed.
- **Leaked keys**: one child serves all examples, so a key left behind breaks the next listing
  invariant. Namespace per example plus `teardown()` drops; the wire test asserts nothing is left.
- **Target death mid-run**: the supervisor's checks surface it and the node fails, as existing
  e2e nodes do.
- **Version sensitivity**: derandomised programs are stable per Hypothesis version. A bump
  changes them and the E2E evidence identity, which includes installed versions and `uv.lock`.
- **Green-cache blind spot**: the selector's cache digests the conftest chain and directly
  imported modules; the two helper files are loaded by path, so a change to them alone may not
  invalidate a cached green. The helpers' own unit test module is in the Validation Contract.
- **`AgentRegistry` constructor writes files**: every example needs its own directory under
  `tmp_path`; the default `agents/` directory of the checkout must never be used.
- **`fsync` per write** makes the state-store machine the slowest in-process machine (about 4 s
  locally); it is the first to reduce if the default run grows.
- **Moving target**: `manager.py` took 21 commits in 45 days; `/sdd-task` re-verifies anchors.
- **Rules never enabled**: review `--hypothesis-show-statistics` once per machine.
- **Measured locally only**: all timings come from one developer machine; the thread bridge ran
  under `asyncio.run`, not yet under pytest with the supervisor fixture.
- **`navconfig` changes the working directory on `import parrot`**: helpers use absolute paths.

### External Dependencies

| Package | Version | Reason |
|---|---|---|
| `hypothesis` | `==6.170.15` (dev) | state machines and shrinking; already declared in `packages/ai-parrot/pyproject.toml:901` and resolved in `uv.lock` |
| `aiohttp` | as installed | HTTP driver; already used by `tests/e2e/test_mcp_http.py` |

---

## Consequences

<!-- decision-audit: input_digest=sha256:78046858fb7f8cc7d735f35cc4ed61ce9ca6e63e6339dd2343abbbe682fe4a76 evaluation_digest=sha256:da1c9c25115ae779746628cb1e7f7bf2d6b686a16af8453032815eb90c91eaeb rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /tmp/claude-1000/s/548355617950/scratchpad/dev-clone/sdd/specs/stateful-test-hypothesis.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, server, skills, tools
- Unmapped tags: e2e, hypothesis, property-based, stateful, testing
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "auth",
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "server",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "e2e",
      "hypothesis",
      "property-based",
      "stateful",
      "testing"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/tmp/claude-1000/s/548355617950/scratchpad/dev-clone/sdd/specs/stateful-test-hypothesis.spec.md"
    }
  ],
  "evaluation_digest": "sha256:da1c9c25115ae779746628cb1e7f7bf2d6b686a16af8453032815eb90c91eaeb",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:78046858fb7f8cc7d735f35cc4ed61ce9ca6e63e6339dd2343abbbe682fe4a76",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Where does the support module live? — *Resolved in proposal*: a helper file under root
  `tests/`, loaded by path from the root conftest; no new workspace package.
- [x] Is `gate` the repo-wide default profile? — *Resolved in proposal*: no. Gate settings are
  passed explicitly to machines; existing `@given` modules are unchanged.
- [x] What does this feature do about `_categories`? — *Resolved in proposal*: characterise the
  current behaviour in the machine and open a ledger issue; no production change.
- [x] How does the wire machine enter the nightly plan? — *Resolved in proposal*: optional first
  (`required: false`) with its own `timeout_s`.
- [x] Which Hypothesis version is the reference? — *Resolved in proposal*: 6.170.15, the lock
  version; `requirements-dev.txt` is aligned to it.
- [x] Gate budgets — *Resolved in proposal*: 100 examples × 30 steps for all five machines; the
  wire scenario declares `timeout_s: 120`.
- [x] State left behind by `AgentRegistry.unregister` — *Resolved in proposal*: a candidate
  defect: ledger issue plus a machine rule with an expected-failure invariant. Reproduced during
  spec research for both the roost capability entry and the policy failure record.
- [x] Can agents with policy rules be isolated per example? — *Resolved in spec research*: yes.
  A fresh `AgentRegistry` has no evaluator, so a class with `policy_rules` only records a
  failure on that instance; nothing is loaded into a shared policy decision point.
- [x] Is `include_raw` available over the wire? — *Resolved in spec research*: yes,
  `wm_get_result` returns `raw_data` when asked.
- [ ] Does the thread bridge behave the same under pytest with the supervisor fixture and on the
  CI runner? — *Owner: implementer of Module 5*
- [ ] Sizes for the nightly settings (500 × 50 is a starting value) — *Owner: Jesus*, once the
  gate settings have run in CI.

---

## 9. Design Research Cross-Check

> Model: none · Status: skipped (the proposal's status is `review`, not `accepted`)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/bots/testing/stateful-testing.md` — create: how to write a state machine here (factory,
    model, invariants), the two bridges, the settings function and `HYPOTHESIS_PROFILE`, the driver
    protocol, how a wire machine enters an E2E plan, and how to commit a shrunk failure as a
    regression test. Sits next to `wiki/bots/testing/agentic-e2e.md`.
- **API modules**: none (test-only code).

---

## Worktree Strategy

- **Isolation**: one feature worktree; each task gets its own sub-worktree inside it.
- **Module dependency graph**:
  - M2 → M1, M3 → M1, M6 → M1: each uses the `stateful_support` fixture.
  - M4 → M1: uses `stateful_support` and edits the same `conftest.py` region.
  - M5 → M4: uses `make_working_memory_machine` and the driver protocol; M5 → M1.
  - M7 has no edge.
  - M2, M3, M6 and M4 have no edges between them and are expected to run concurrently after M1.
- **Shared files**: root `conftest.py` (M1, M4).
- **Exclusive resources**: none. M7 changes a requirements file, not the lock.
- **Cross-feature dependencies**: none must merge first. The companion UI-fuzzing exploration
  would share `packages/ai-parrot-server/tests/e2e/conftest.py`, which this feature does not edit.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-31 | Jesus Lara / Claude Code | Initial draft from the FEAT-1103 proposal |
