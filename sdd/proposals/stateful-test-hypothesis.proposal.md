---
id: FEAT-1103
title: Model-based stateful testing with Hypothesis state machines (one model, two drivers)
slug: stateful-test-hypothesis
type: feature
mode: enrichment
status: review
source:
  kind: file
  jira_key: null
  jira_url: null
  fetched_at: 2026-12-31
  summary_oneline: Hypothesis state machines for registries and stores — one model, an in-process driver and an mcp-toolkit wire driver
overall_confidence: high
base_branch: dev
projects: [ai-parrot, ai-parrot-server]
tags: [testing, property-based, hypothesis, stateful, e2e]
research_state: .parrot/research/FEAT-1103/ (optional local audit)
created: 2026-12-31
updated: 2026-12-31
---

# FEAT-1103 — Model-based stateful testing with Hypothesis state machines

> **Mode**: enrichment
> **Confidence**: high
> **Source**: `file` (a local brainstorm document plus an inline operator note)
> **Audit**: `.parrot/research/FEAT-1103/` (optional local audit)

---

## 0. Origin

> Design a test model based on Hypothesis `RuleBasedStateMachine`. The chosen direction is
> "one model, two drivers": each machine is written against a small driver protocol and a
> trivial model (a `dict`); an in-process driver calls the Python object and a wire driver
> calls the FEAT-581 `mcp-toolkit` HTTP target. Wire machines enter the E2E gate as ordinary
> `tier: deterministic` nodes, with no schema or runner change. A spike on a **toy** system
> (pytest-asyncio 1.5.0, `asyncio_mode = auto`) showed synchronous rules driving async code
> through two bridge patterns, a byte-identical failure across two derandomised runs, and a
> seeded bug shrunk to two steps. No machine had been run against real `parrot` classes.
> Side finding, by reading only: `ToolManager._categories` is initialised, read, cleared and
> copied in `clone`, but never written, so `list_categories()` looks to be always empty.

**Initial signals** (extracted, not interpreted):
- Verbs: "design", "use" → additive.
- Named entities: Hypothesis, `RuleBasedStateMachine`, `ToolManager`, `AgentRegistry`,
  `WorkingMemoryToolkit`, the E2E state store, `mcp-toolkit`, `E2EPlan`.
- Components / labels: testing, property-based, stateful, e2e.
- Acceptance criteria provided: no (two proposed time budgets: ≤ 20 s in-process, ≤ 60 s wire).

Alternatives considered in the source and not taken here: in-process machines only (it is the
first half of this proposal), schema-driven API fuzzing, and a generated fake LLM driving the
tool loop. The last two are deferred in §3.

---

## 1. Synthesis Summary

The request is to add sequence-generating, model-checked tests for four stateful components —
`ToolManager`, `AgentRegistry`, `WorkingMemoryToolkit` and the E2E run-state store — and to run
the working-memory machine a second time over HTTP against the `mcp-toolkit` target. Research
on `dev` confirms the components and the E2E plan model as the source describes them, and a
runtime probe showed all five machines passing on real code under gate settings: four
in-process in about 6.5 s together, and the working-memory machine over HTTP in about 9.4 s
including target boot and stop. It also corrects the
source in ways that change the design: `ToolManager.register` is insert-if-absent while
`add_tool` overwrites; the two working-memory drivers disagree on a missing key (exception
in-process, error result over MCP); `AgentRegistry()` writes to disk and has a process-global
instance; the nightly CI gate reads a different plan file than the one the source names. The
recommendation is to proceed to `/sdd-spec`; the measurements the source asked for are
done and recorded below.

---

## 2. Codebase Findings

### 2.1 Localization

| # | Path | Symbol | Lines | Role | Evidence |
|---|------|--------|-------|------|----------|
| 1 | `packages/ai-parrot/src/parrot/tools/manager.py` | `ToolManager` | 408 | system under test; lifecycle registry of tools | F002, F015 |
| 2 | `packages/ai-parrot/src/parrot/tools/manager.py` | `register` / `register_tool` | 1269 / 1080 | insert-if-absent: warns and returns on a duplicate name | F002, F018 |
| 3 | `packages/ai-parrot/src/parrot/tools/manager.py` | `add_tool` | 1053 | upsert: overwrites unconditionally | F002 |
| 4 | `packages/ai-parrot/src/parrot/tools/manager.py` | `sync` | 1019 | copies only names absent in the receiver | F002, F018 |
| 5 | `packages/ai-parrot/src/parrot/tools/manager.py` | `get_tool`, `list_tools`, `unregister_tool`, `clear_tools`, `remove_tool`, `__len__` | 1629, 1649, 1671, 1678, 1684, 1701 | observation and removal operations; none raises on a missing name | F002, F018 |
| 6 | `packages/ai-parrot/src/parrot/tools/manager.py` | `_categories` / `list_categories` | 456, 1641-1647, 1681, 3378 | attribute with no writer; always-empty listing | F002, F018 |
| 7 | `packages/ai-parrot/src/parrot/tools/manager.py` | `clone` | 3293 | copies tools by reference, hooks, policy and `_categories` | F002 |
| 8 | `packages/ai-parrot/src/parrot/registry/registry.py` | `AgentRegistry` | 337 | system under test; constructor creates a directory and files | F003 |
| 9 | `packages/ai-parrot/src/parrot/registry/registry.py` | `register`, `has`, `unregister`, `get_metadata`, `list_agents`, `clear_registry` | 721, 819, 822, 846, 1671, 1866 | registry operations | F003 |
| 10 | `packages/ai-parrot/src/parrot/tools/working_memory/tool.py` | `WorkingMemoryToolkit` | 47 | system under test, in-process and over the wire | F004, F018 |
| 11 | `packages/ai-parrot/src/parrot/tools/working_memory/tool.py` | `store_result`, `drop_stored`, `get_result`, `list_stored` | 374, 408, 425, 631 | key/value operations the model mirrors | F004, F018 |
| 12 | `packages/ai-parrot-server/src/parrot/e2e/state.py` | `read_state`, `write_state`, `delete_state`, `list_run_ids` | 268, 311, 358, 374 | synchronous, file-backed run-state store | F005 |
| 13 | `packages/ai-parrot-server/src/parrot/e2e/state.py` | `_resolve_worktree` | 117-137 | accepts any existing directory as worktree | F018 |
| 14 | `packages/ai-parrot-server/src/parrot/e2e/targets/mcp.py` | `mcp-toolkit` adapter | — | serves one `WorkingMemoryToolkit`, unfiltered, from one child process per run | F006 |
| 15 | `packages/ai-parrot-server/tests/e2e/conftest.py` | `e2e_supervisor_factory`, `_OPT_IN_ENV` | 43, 16 | function-scoped async fixture; `PARROT_TEST_E2E` opt-in | F006, F016 |
| 16 | `packages/ai-parrot-server/tests/e2e/test_mcp_http.py` | `_request`, `test_http_cli_stays_alive_and_stops` | 13-84 | the only wire scenario today; JSON-RPC helper to reuse | F006 |
| 17 | `packages/ai-parrot-server/src/parrot/e2e/models.py` | `ScenarioSpec` | 179-198 | `tier`, `required` (default false), `node_ids`, `timeout_s` | F008 |
| 18 | `packages/ai-parrot-server/tests/e2e/plans/deterministic.md` | plan | — | the plan the nightly workflow runs | F008 |
| 19 | `.github/workflows/e2e.yml` | nightly job | 10, 94 | cron run of `parrot e2e run` on the plan above | F008 |
| 20 | `conftest.py` (repo root) | `_load_tests_helper` | 35-58 | loads helper files under root `tests/` by path with a fixed module key | F007 |
| 21 | `pytest.ini` | `asyncio_mode`, `addopts` | 3, 7 | `auto` mode; `--import-mode=importlib` | F007 |
| 22 | `packages/ai-parrot/pyproject.toml`, `requirements/requirements-dev.txt`, `uv.lock` | `hypothesis` | 901, 6, 6631 | `>=6.100`, `==6.168.2`, resolved `6.170.15` | F001 |
| 23 | `packages/ai-parrot/tests/flows/dev_loop/test_session_state_properties.py` | `action_sequences` | 243-245 | hand-rolled precursor (`st.lists` folded through a reducer) | F001, F017 |

### 2.2 Constraints Discovered

- **`register` and `add_tool` have different duplicate semantics.** `register` leaves an
  existing name untouched (and raises `ToolNameCollisionError` for a tool from a prefixed
  toolkit); `add_tool` replaces it.
  *Implication*: the model needs two rules; modelling `register` as upsert yields a false
  failure on the first duplicate.
  *Evidence*: F002
- **`register` swallows invalid input.** Called without `input_schema` it logs an error, adds
  nothing and returns `None`.
  *Implication*: generated tools must be complete definitions, and "nothing was added" is a
  legal outcome the model must predict rather than treat as an exception path.
  *Evidence*: F018
- **`_categories` has no writer.** No assignment exists in any `packages/*/src` tree and no
  commit ever added one to `manager.py`; an always-empty invariant held over 2,804 generated
  steps. The value is still published through `AbstractBot.list_tool_categories()` and
  `parrot/interfaces/tools.py:846`.
  *Implication*: the machine can only characterise current behaviour; the fate of the
  attribute is a separate decision.
  *Evidence*: F002, F018
- **The working-memory drivers disagree on a missing key.** In-process `get_result` raises
  `KeyError`; over MCP the same call comes back as an error result.
  *Implication*: the driver protocol returns normalised outcomes (found / missing / stored /
  dropped), never raw return values.
  *Evidence*: F004, F018
- **The wire surface is MCP-shaped and JSON-only.** Results arrive as `isError` plus a text
  rendering of the tool's dict; arguments cross JSON.
  The first content block is indented JSON of the tool's dict; a second block carries
  metadata with a timestamp; a missing key gives `isError: true` with an error string.
  *Implication*: the shared strategies generate JSON-representable values only; the wire
  driver parses the first block and ignores the second.
  *Evidence*: F006, F019
- **One child process serves a whole run, with no reset tool.** The toolkit exposes 13 tools,
  `wm_list_stored` among them, none of which clears the catalog.
  *Implication*: per-example isolation is a key namespace plus teardown drops; the "listing
  equals model keys" invariant must filter by that namespace. Probed: 100 examples left no
  entries behind.
  *Evidence*: F006, F018, F019
- **The supervisor fixture is async and function-scoped.**
  *Implication*: a wire machine runs inside one `async def` test through the thread bridge;
  one test is one boot serving every example.
  *Evidence*: F006, F016
- **`AgentRegistry()` has side effects and a global twin.** The constructor creates the agents
  directory, an `__init__.py` and `agents.yaml`; `parrot/registry/__init__.py:7` holds a
  module-level instance. `register` also mirrors to roost and collects policies, which
  `unregister` does not revert: `has_policy(name)` stays true and the capability index keeps
  the agent's entries (it is cleared only on `register(..., replace=True)`). Read, not executed.
  *Implication*: each example builds a fresh registry on a temporary directory and never
  touches the global one; factories come from a fixed pool of real `AbstractBot` subclasses.
  The leftover state is a candidate defect the machine should reproduce.
  *Evidence*: F003, F019
- **The state store is synchronous and durable.** Each write is temp file + `fsync` +
  `os.replace`; `read_state` on a missing id raises `E2EConfigError(state_missing)`;
  `delete_state` is idempotent; run ids must match `^[A-Za-z0-9][A-Za-z0-9_.-]*$`.
  *Implication*: no async bridge; it is the slowest in-process machine (4.1 s for 2,728 steps).
  *Evidence*: F005, F019
- **A plan node must be one stable pytest node.** Codified tiers need explicit node ids, each
  id belongs to exactly one scenario across a plan, and `timeout_s` defaults to 60.
  *Implication*: expose each wire machine as a plain `async def test_…` wrapper, and give its
  scenario an explicit `timeout_s` (120 chosen; measured run is about 9.4 s).
  *Evidence*: F008
- **CI runs the lock version on Python 3.12.** Derandomised output is stable per Hypothesis
  version, not across versions; E2E evidence identity includes installed distribution versions
  and `uv.lock`.
  *Implication*: a Hypothesis bump changes the generated programs and invalidates existing
  gate evidence; it is a deliberate change, not a routine one.
  *Evidence*: F001, F008, F017
- **No shared test-support package exists.** Thirty `packages/*/tests` trees run under
  `--import-mode=importlib`; the one cross-tree precedent is the root `conftest.py` loading
  files from root `tests/` by path.
  *Implication*: profiles and bridges follow that precedent; the Hypothesis import in the
  root conftest is guarded so collection does not depend on it.
  *Evidence*: F007
- **Test selection budgets.** The merge tier allows under two minutes and the feature tier
  under five.
  *Implication*: in-process machines must stay within seconds in the default run.
  *Evidence*: F017

### 2.3 Recent History (Relevant)

Last 45 days on `origin/dev`.

| Path | Commits | Theme | Relevance |
|------|---------|-------|-----------|
| `parrot/tools/manager.py` | 21 | dispatch guards, request-bound tools, execution policy | `f41a9ad03b` (per-call tools no longer registered) and `7b0ae9c75b` (`clone` carries policy) touch lifecycle-adjacent code |
| `parrot/registry/registry.py` | 10 | agent-policy enforcement | `08a71cdfeb` changed the instance path; policy bookkeeping is the new state `unregister` leaves behind |
| `parrot/tools/working_memory/` | 1 | dependency fix | API stable |
| `parrot/e2e/`, `tests/e2e/` | 10 | plan node-id matching (`9b5856124f`, `77f1ed2c7c`) | none on `state.py`, `supervisor.py`, `targets/mcp.py` or the e2e conftest |

`_categories`: `da08a39740` (2025-09-17) added the initialiser, the two readers and the clear;
`1efbc9c985` (2026-04-21) added the copy in `clone`. No commit wrote to it. Hypothesis: first
property suite in `9a05070520` (2026-07-22); one pin bump, 6.111.0 → 6.168.2. No branch or
open work competes with this feature; an unmerged dependabot branch proposes 6.170.24.

*Evidence*: F009–F014.

---

## 3. Probable Scope

### What's New

- **Test-support helper under root `tests/`** — Hypothesis settings (`gate`: derandomised, no
  database, no deadline, fixed example and step counts; `nightly`: randomised and larger,
  selected by `HYPOTHESIS_PROFILE`) and two runners, `own_loop_runner()` and
  `thread_runner(loop)`, each with a per-call timeout. Loaded by the root conftest through the
  existing by-path loader. *If not built*: every machine re-implements loop handling and
  settings, and gate determinism is a convention nobody enforces.
- **`ToolManagerMachine`** (in-process) — rules for `register`, `add_tool`, `unregister_tool`,
  `remove_tool`, `clear_tools`, `sync`; a `dict` model; invariants on `len`, `list_tools`,
  `get_tool` and the return value of `unregister_tool`; a characterisation invariant
  `list_categories() == []`. *If not built*: lifecycle sequences on the central tool registry
  stay covered by single hand-written paths.
- **`AgentRegistryMachine`** (in-process) — `register` with and without `replace`,
  `unregister`, `has`, `get_metadata`, `list_agents`, on a fresh registry per example over a
  temporary directory. Its factory pool includes agents with policy rules and roost
  capabilities, with an invariant that `unregister` leaves no policy or capability entry; that
  invariant is marked as an expected failure until the fix is decided. *If not built*: same gap
  for the agent registry, and the leftover-state defect stays unreproduced.
- **`WorkingMemoryMachine` with a driver protocol** — one set of rules and one model; an
  in-process driver and an `mcp-toolkit` HTTP driver that both return normalised outcomes;
  the wire driver namespaces keys per example and drops what it created. *If not built*: the
  only process-boundary check of the toolkit remains one store → get → drop on one key, and
  the "one model, two drivers" claim is untested.
- **`E2EStateStoreMachine`** (in-process, synchronous) — `write_state`, `read_state`,
  `delete_state`, `list_run_ids` on a temporary worktree. *If not built*: the persistence
  layer the gate depends on has no sequence coverage.
- **One wire scenario in the nightly plan** — a `tier: deterministic` scenario with
  `required: false` and an explicit `timeout_s`, pointing at the wire machine's node id.
  *If not built*: the wire machine exists but no gate ever runs it.
- **Two ledger issues** — one for `_categories` (no writer; delete or implement), one for the
  state `AgentRegistry.unregister` leaves behind. *If not built*: both findings live only in
  this document.

### What Changes

- **`conftest.py` (repo root)** — one guarded load of the support helper.  *Evidence*: F007
- **`requirements/requirements-dev.txt`** — `hypothesis` pin aligned with the lock, 6.170.15,
  the version all five probes ran on.  *Evidence*: F001, F018, F019
- **`packages/ai-parrot-server/tests/e2e/plans/deterministic.md`** — one added scenario.
  *Evidence*: F008
- **`packages/ai-parrot/tests/`, `packages/ai-parrot-server/tests/unit/e2e/`,
  `packages/ai-parrot-server/tests/e2e/`** — new test modules only.  *Evidence*: F007, F008
- **A wiki page next to `wiki/bots/testing/agentic-e2e.md`** — how to write a machine, the two
  bridges, the gate settings.  *Evidence*: F016

### What's Untouched (Non-Goals)

- No production code changes: `parrot.tools`, `parrot.registry` and `parrot.e2e` are read, not
  edited. Bugs a machine finds become separate fixes.
- No change to the E2E plan schema, the runner or the supervisor.
- The four existing `@given` modules keep their own settings; the gate settings apply to
  machines only.
- `hypothesis` stays a dev dependency; no importable runtime test module is added.
- No LLM calls and no network beyond loopback in any rule.
- Deferred: schema-driven API fuzzing of the `botmanager` target — justified once an audited
  OpenAPI document exists for the routes worth fuzzing.
- Deferred: generated tool-call programs driving the agent tool loop through a fake client —
  justified once the support helper and registry machines exist; needs its own exploration of
  the fake-client seam.
- Deferred: a supervisor lifecycle machine (start / stop / status) — justified if a lifecycle
  bug escapes the existing supervisor tests; each step costs a process spawn.
- Deferred: an `mcp-stdio` wire driver and a `botmanager` session machine — justified once the
  HTTP wire machine has measured latency and a stable record.
- Deferred: machines proposed by the `e2e-api-tester` agent — justified once reference
  machines exist for it to imitate.
- Deferred: DataFrame strategies for `WorkingMemoryToolkit.store` — `store` is excluded from
  the MCP surface, so it cannot be shared by both drivers.

### Patterns to Follow

- Machine factory closed over a driver and a runner, executed with
  `run_state_machine_as_test` from an ordinary test function, because rules cannot take pytest
  fixtures or be `async def`.  *Evidence*: F017, F018
- Machine-owned event loop for in-process async objects; thread bridge
  (`asyncio.to_thread` + `run_coroutine_threadsafe`) inside one `async def` test for anything
  that needs the supervisor fixture.  *Evidence*: F006, F018
- Initial model taken from the object after construction rather than assumed.  *Evidence*: F002
- Wire tests carry an explicit `@pytest.mark.e2e` and the `PARROT_TEST_E2E` opt-in, as the
  existing scenario does.  *Evidence*: F006, F016
- A shrunk failing program is committed as a plain regression test next to the machine.
  *Evidence*: F017

### Integration Risks

- **Wire path measured locally only.** A passing run took about 9.4 s; shrinking time after a
  real failure and CI-runner latency are unknown, and the bridge ran under `asyncio.run`, not
  under pytest with the supervisor fixture. Mitigation: the scenario starts optional with
  `timeout_s: 120`.  *Evidence*: F006, F008, F019
- **Shared catalog across examples.** A leaked key from one example breaks the next one's
  listing invariant and makes shrinking flaky. Mitigation: namespace filter plus teardown; a
  Hypothesis `Flaky` report is treated as a finding about the target.  *Evidence*: F006
- **`AgentRegistry` policy and roost rules.** The probe used plain dummy bot classes; agents
  with policy rules load them into the policy decision point, whose per-example isolation was
  not examined. Mitigation: settle isolation in the first registry task; keep the plain rule
  set if it cannot be isolated.  *Evidence*: F003, F010, F019
- **Moving target.** `manager.py` took 21 commits in 45 days; cited line numbers will drift
  again before `/sdd-task`. Mitigation: re-verify signatures at task time.  *Evidence*: F009
- **Version sensitivity.** A Hypothesis bump changes generated programs and E2E evidence
  identity. Mitigation: 6.170.15 is the reference; later bumps are deliberate changes.
  *Evidence*: F001, F014
- **Root conftest fragility.** It is long and import-order sensitive. Mitigation: guarded,
  side-effect-free load; no profile is made the global default.  *Evidence*: F007
- **`fsync` per step in the state-store machine.** Measured at 4.1 s locally; a slow CI disk
  could multiply it. Mitigation: it is the first machine to shrink if the default run grows.
  *Evidence*: F005, F019

---

## 4. Confidence Map

| ID | Claim | Evidence | Confidence | Reasoning |
|----|-------|----------|------------|-----------|
| C1 | The repo has no state machine and no settings profile today | F001 | high | grep over packages, tests, scripts and conftest returned nothing |
| C2 | The four in-process machines run on real classes under gate settings in about 6.5 s together | F018, F019 | high | executed: 2,804 / 2,789 / 3,005 / 2,728 steps, all passing |
| C3 | `register` is insert-if-absent and `add_tool` is upsert | F002 | high | direct read of both bodies |
| C4 | `_categories` has no writer in any source tree and never had one in `manager.py` | F002, F018 | high | static grep, pickaxe history and a runtime invariant agree; test trees and other modules' history were not searched |
| C5 | In-process and wire drivers differ on a missing key | F004, F018, F019 | high | `KeyError` in-process and `isError: true` over HTTP, both observed |
| C6 | `wm_list_stored` is served by `mcp-toolkit` and no reset tool exists | F006, F019 | high | `tools/list` over HTTP returned 13 tools |
| C7 | Wire machines need no plan schema change | F008 | high | `ScenarioSpec` fields read directly |
| C8 | The nightly gate reads `tests/e2e/plans/deterministic.md` | F008 | high | workflow command read directly |
| C9 | A wire machine fits in a 60 s scenario | F019 | high | 9.4 s including boot and stop, 6,360 calls, measured locally |
| C10 | `AgentRegistry` can be driven per example on a temporary directory at acceptable cost | F003, F019 | high | executed with plain bot classes: 3,005 steps in 0.93 s |
| C15 | `AgentRegistry.unregister` leaves policy and capability state behind | F003, F019 | medium | read in three places; not executed |
| C11 | The state-store machine needs no bridge and accepts a `tmp_path` worktree | F005, F018 | high | functions are synchronous; `_resolve_worktree` only requires an existing directory |
| C12 | The by-path helper loader is a workable home for profiles and bridges | F007 | medium | precedent exists for other helpers; not tried with Hypothesis |
| C13 | Derandomised gate runs are repeatable on CI | F001, F008 | medium | shown on a toy system with a different Hypothesis and Python version than CI uses |
| C14 | No competing work exists on this topic | F014 | high | remote branches and log searched |

Distribution: **12** high, **3** medium, **0** low.

The medium claims are the helper loader with Hypothesis (C12), repeatability on the CI
runner (C13) and the `unregister` leftover (C15). None of them decides whether the design
works; all runtime evidence is from one local machine.

---

## 5. Open Questions

### Resolved (during proposal phase)

- [x] **Where does the support module live?** — *Resolved*: a helper file under root `tests/`,
  loaded by path from the root conftest; no new workspace package.
  *Resolves claims*: C12
- [x] **Is `gate` the repo-wide default profile?** — *Resolved*: no. Gate settings are passed
  explicitly to machines; existing `@given` modules are unchanged.
  *Resolves claims*: C13
- [x] **What does this feature do about `_categories`?** — *Resolved*: characterise the
  current behaviour in the machine and open a ledger issue; no production change here.
  *Resolves claims*: C4
- [x] **How does the wire machine enter the nightly plan?** — *Resolved*: optional first
  (`required: false`) with its own `timeout_s`; promotion is a later one-line change.
  *Resolves claims*: C9
- [x] **Can sync rules drive real async parrot objects under `asyncio_mode = auto`?** —
  *Resolved*: yes, on real code for both bridges: the machine-owned loop (C2) and the
  thread bridge against the HTTP target (C9), the latter outside pytest.
- [x] **Construction cost per example** — *Resolved*: `ToolManager()` 0.25 ms,
  `WorkingMemoryToolkit()` 0.009 ms; one-off import 1.8 s.

- [x] **Which Hypothesis version is the reference?** — *Resolved*: 6.170.15, the lock
  version; `requirements-dev.txt` is aligned to it.
  *Resolves claims*: C13
- [x] **Wire spike gate** — *Resolved*: boot 1.9 s, machine 7.2 s (2,999 steps, 6,360 calls,
  0.77 ms per call), stop 0.3 s; payload is JSON in the first content block.
  *Resolves claims*: C5, C6, C9
- [x] **In-process spike gate (proposal ≤ 20 s)** — *Resolved*: about 6.5 s for the four
  machines.
  *Resolves claims*: C2, C10
- [x] **State left behind by `AgentRegistry.unregister`** — *Resolved*: treated as a candidate
  defect: ledger issue plus a machine rule with an expected-failure invariant.
  *Resolves claims*: C15
- [x] **Gate budgets** — *Resolved*: 100 examples × 30 steps for all five machines; the wire
  scenario declares `timeout_s: 120`.

### Unresolved (defer to spec / implementation)

- [ ] **Can agents with policy rules be isolated per example?** — *Owner*: implementer (first
  registry task)
  *Blocks claims*: C15
- [ ] **Does the thread bridge behave the same under pytest with the supervisor fixture, and
  on the CI runner?** — *Owner*: implementer (first wire task)
  *Blocks claims*: C13
- [ ] **Sizes for the `nightly` profile** — *Owner*: Jesus, once the gate profile has run in
  CI.

---

## 6. Recommended Next Step

**`/sdd-spec FEAT-1103`** — *Rationale*: the architectural choice is made, localisation is
verified on `dev`, and all five machines already ran on real code within budget.

### Alternatives

- **`/sdd-brainstorm FEAT-1103`** — only to open the deferred tool-loop fuzzing idea now
  instead of after the first machines land.

---

## 7. Research Audit

| Artifact | Path |
|----------|------|
| State checkpoints (optional local audit) | `.parrot/research/FEAT-1103/state.json` |
| Source (optional local audit) | `.parrot/research/FEAT-1103/source.md` |
| Research plan (optional local audit) | `.parrot/research/FEAT-1103/research_plan.json` |
| Findings (optional local audit) | `.parrot/research/FEAT-1103/findings/F001-*.md` … `F019-*.md` |
| Synthesis (optional local audit) | `.parrot/research/FEAT-1103/synthesis.json` |

**Budget consumed** (default profile, three parallel lanes):
- Files read: 17 / 40
- Grep calls: 24 / 25 (the codebase lane used 22 against its lane limit of 20)
- Git calls: 13 / 10 (over budget; the extra calls settled the `_categories` history)
- Wall time: about 262 s for the slowest lane / 300 s
- Truncated: **no**

**Deviations from the procedure**: the plan gate was shown but not blocked on; citations were
spot-checked inline with one batch of line-number lookups instead of probe agents; the
optional expert consultation was skipped; a runtime probe (F018) was added by the parent
outside the lanes, and a second one (F019) after the question round; 23 lane findings merged
into 17 canonical ones plus F018 and F019.

**Mode determination**: `auto` → resolved to `enrichment` (additive request with a chosen
option).

---

## 8. Provenance

| Field | Value |
|-------|-------|
| Generated by | `/sdd-proposal v1.0` |
| Synthesis prompt | `sdd/templates/synthesis.prompt.md v1.0` |
| Plan prompt | `sdd/templates/research_plan.prompt.md v1.0` |
| Schema versions | state=1.0, synthesis=1.0, research_plan=1.0 |
| Operator | Jesus Lara / Claude Code |
