# TASK-5859: Policy routing review follow-ups — fail-safe fallback, session paths, dispatch-bound binding

**Feature**: FEAT-933 — executors policy fixes
**Spec**: `sdd/specs/executors-policy-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5857, TASK-5858
**Assigned-to**: unassigned
**Discovered-from**: `issue:3c281eae1bbd`

---

## Context

The adversarial review (`codex`, 2026-12-02) of TASK-5857/5858 raised three findings, all verified against the code:

1. **Override toolkits in an existing session manager skip the bot's policy.** `_apply_user_toolkit_overrides`
   (`handlers/agent.py`) clones the bot's manager only when the session has none. A session manager built by a PATCH
   tool configuration (`UserObjectsHandler.configure_tool_manager`) or OAuth hydration (`_hydrate_oauth_toolkits`) is a
   fresh `ToolManager(debug=True)` with no policy, so a user override registered into it runs in-process. That is the
   unmet remainder of the issue's requirement (1).
2. **A task spawned by the tool body keeps the dispatch's route after the dispatch ends.** `asyncio.create_task()`
   copies the route ContextVar; resetting the parent's token does not clear the child's copy, so a later direct call of
   the same instance from that task still uses the expired dispatch decision instead of the registration fallback (G5).
3. **PythonPandas session clones lose policy routing (regression on this branch).** `create_session_clone()` copies the
   public `executor` only. With the route now in `_policy_route`, the clone has none; the request path swaps a PATCH
   session's policy-less manager in as `agent.tool_manager` and inserts the clone into it, so its dispatch binds `None`
   and runs in-process where `origin/dev` ran it in the sandbox.

The root of 1 and 3 is the spec's G2/AC-4 choice that a dispatch through a manager with no matching rule (or no policy)
runs the tool **in-process**. Real session managers are fresh and policy-less, so "no opinion" became "unsandboxed".
This task makes that fail-safe: a manager whose policy matches uses its own route (issue (2) stays fixed); otherwise the
tool keeps its registration route.

---

## Scope

- `ToolManager._execution_route_for(tool)`: the policy's `route_for(tool)` when this manager's policy **matches** the tool
  (`None` for a tenant-bound tool); otherwise — no policy, no matching rule, or a rule that raises (logged) — the tool's
  registration fallback `tool._policy_route`. `None` for a non-`AbstractTool` or a constructor `executor=` (unchanged).
- `tool_execution_route_scope` binds a small mutable binding (tool, route, active); exiting the scope clears `active`
  before resetting the token, and `AbstractTool._execution_route()` honours only an active binding for `self`.
- `PythonPandasTool.create_session_clone()` copies `_policy_route` to the clone.
- `AgentTalk._apply_user_toolkit_overrides()`: when the session manager it registers into has no policy of its own and the
  bot's manager has one, apply the bot's policy (`ExecutionPolicy.apply_to_tool`) to the override toolkit's tools, so the
  route lands as their fallback.
- Docstrings/comments in `abstract.py`, `policy.py`, `manager.py` that say the fallback is read only by direct calls.
- Spec: G2, G5, a new G6, Overview item 3, the test table, AC-4 (+ new ACs), Open Questions, Revision History 0.2.
- Wiki: the `## ExecutionPolicy` paragraph (TASK-5858) stops saying a manager with no matching rule runs in-process.

**NOT in scope**: making PATCH/OAuth session managers adopt the bot's policy for their own tools (behaviour unchanged);
the FEAT-932 guards ContextVar (same child-task shape, separate concern); the shared-agent `agent.tool_manager` swap race
(pre-existing; at worst it misses the bot policy, never applies a wrong one).

---

## Files to Create / Modify

| File | Action |
|---|---|
| `packages/ai-parrot/src/parrot/tools/abstract.py` | MODIFY |
| `packages/ai-parrot/src/parrot/tools/manager.py` | MODIFY |
| `packages/ai-parrot/src/parrot/tools/executors/policy.py` | MODIFY (docstrings only) |
| `packages/ai-parrot/src/parrot/tools/pythonpandas.py` | MODIFY |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY |
| `packages/ai-parrot/tests/tools/test_execution_policy_dispatch.py` | MODIFY |
| `packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py` | MODIFY |
| `sdd/specs/executors-policy-fixes.spec.md` | MODIFY |
| `wiki/flows/executors/docker-executor.md` | MODIFY |

---

## Codebase Contract (Anti-Hallucination)

Verified on `feat-FEAT-933-executors-policy-fixes` at `a0d3ccb365`.

### Verified Imports
```python
from parrot.tools.abstract import ToolExecutionRoute, tool_execution_route_scope, _TOOL_EXECUTION_ROUTE_VAR  # abstract.py:156,174,180
from parrot.tools.manager import ToolManager, get_toolkit_owner   # used by handlers/agent.py and the override tests
from parrot.tools.pythonpandas import PythonPandasTool           # create_session_clone at pythonpandas.py:~215
```

### Existing Signatures to Use
```python
ExecutionPolicy.match(tool) -> Optional[Tuple[str, ExecutorSpec]]       # policy.py
ExecutionPolicy.route_for(tool) -> Optional[ToolExecutionRoute]         # policy.py:238 (None: no match or tenant-bound)
ExecutionPolicy.apply_to_tool(tool) -> bool                             # policy.py (stores tool._policy_route)
ToolManager.execution_policy  # property -> Optional[ExecutionPolicy]
ToolManager._execution_route_for(self, tool) -> Optional[ToolExecutionRoute]   # manager.py:564
ToolManager.build_toolkit(cls, slug, params) / register_toolkit(toolkit) / list_tools() / get_tool(name)
PythonPandasTool.create_session_clone(self, dataset_manager=None) -> PythonPandasTool  # AbstractTool.__init__(clone, ..., executor=getattr(self, "executor", None), ...)
AgentTalk._apply_user_toolkit_overrides(self, agent, request_session, tool_manager) -> Optional[ToolManager]  # handlers/agent.py:1134
```

### Does NOT Exist
- ~~`ToolManager.share_execution_policy()`~~, ~~`AbstractTool.policy_route`~~ (public) — do not invent
- ~~an execution-policy attribute on the bot~~ — the bot's policy lives only in its `ToolManager` (`bots/abstract.py:473`)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/tools/abstract.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/tools/manager.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/tools/executors/policy.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/tools/pythonpandas.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/src/parrot/handlers/agent.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/tools/test_execution_policy_dispatch.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py", "action": "MODIFY"},
    {"path": "sdd/specs/executors-policy-fixes.spec.md", "action": "MODIFY"},
    {"path": "wiki/flows/executors/docker-executor.md", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "parrot.tools.manager.ToolManager._execution_route_for",
    "parrot.tools.abstract.tool_execution_route_scope",
    "parrot.tools.abstract.AbstractTool._execution_route",
    "parrot.tools.pythonpandas.PythonPandasTool.create_session_clone",
    "parrot.handlers.agent.AgentTalk._apply_user_toolkit_overrides"
  ]
}
```

---

## Implementation Notes

- Fail-safe means: no manager's *lack* of a rule may move a tool registered under a sandbox rule to in-process. A manager
  whose policy *matches* still decides (issue (2)); a tenant-bound match still means in-process (G4).
- On a rule error at dispatch, fall back to `tool._policy_route` (registration already logged and skipped a broken rule,
  so the fallback is `None` there and behaviour equals a failed registration).
- The override fix applies the policy only to the override toolkit's tools (`get_toolkit_owner(tool) is toolkit`), and only
  when `base.execution_policy is None`; a clone-based base already carries the policy.

---

## Acceptance Criteria

- [ ] AC-1: a dispatch through a manager whose policy matches the tool uses that manager's route.
- [ ] AC-2: a dispatch through a manager with no policy, or no matching rule, uses the tool's registration route; a tool
      never registered under a policy still runs in-process.
- [ ] AC-3: a task spawned inside a dispatch that calls the same instance after the dispatch returned uses the
      registration route, not the dispatch's.
- [ ] AC-4: `create_session_clone()` carries `_policy_route`; the clone dispatched through a policy-less manager reaches the
      policy's executor.
- [ ] AC-5: an override registered into an existing policy-less session manager dispatches through the bot's policy
      executor; with no bot policy it stays in-process.
- [ ] AC-6: the tests for AC-2..AC-5 fail on `a0d3ccb365` (AC-5's on its handler code).
- [ ] The spec and wiki no longer state that a manager with no matching rule runs the tool in-process;
      `parrot sdd techwiki check --spec sdd/specs/executors-policy-fixes.spec.md --root .` prints `Docs: required — ok`.
- [ ] `ruff check` clean on the changed files; `black --check` adds no hunks beyond those at base.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/tools/test_execution_policy_dispatch.py -q`
- `pytest tests/tools/executors/ -q`
- `pytest packages/ai-parrot/tests/tools/test_tool_connection_lifecycle.py packages/ai-parrot/tests/tools/test_tool_output_guards_dispatch.py packages/ai-parrot/tests/tools/test_toolmanager_full_result.py packages/ai-parrot/tests/tools/test_request_tool_enforcement.py -q`
- `pytest packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py -q`
- `pytest packages/ai-parrot/tests/test_pythonpandas_integration.py -q`

Run from the worktree root with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src`.

---

## Test Specification

| Test | File | Fails on `a0d3ccb365`? | Asserts |
|---|---|---|---|
| `test_dispatch_through_manager_without_matching_rule_keeps_registration_route` | dispatch | yes | A (→X) registers, B (no policy) and C (non-matching rule) dispatch: both reach X |
| `test_unregistered_tool_through_policyless_manager_runs_in_process` | dispatch | no (guard) | no policy anywhere: `echo:` result |
| `test_route_scope_is_reset_after_dispatch` (reworked) | dispatch | no (guard) | B (→Y) dispatch reaches Y; after it, and after a raising dispatch, the var is `None` and a direct call reaches X |
| `test_spawned_task_after_dispatch_uses_registration_route` | dispatch | yes | B (→Y) dispatch spawns a task that calls the instance after B returns: reaches X |
| `test_pandas_session_clone_carries_policy_route` | dispatch | yes | clone `_policy_route is` source's; via a policy-less manager it reaches X |
| `test_override_in_existing_session_manager_follows_bot_policy` | overrides | yes | bot policy `{"_Kit": X}`, existing `ToolManager()` session: override dispatch reaches X |
| `test_override_in_existing_session_manager_without_bot_policy_runs_in_process` | overrides | no (guard) | no bot policy: override returns `userhello` |

---

## Agent Instructions

1. Work in the FEAT-933 worktree only.
2. Implement the Scope, then run the Validation Commands and the AC-6 baseline check from a baseline tree (copy the test
   files into it; running from the feature worktree imports the worktree's sources).
3. Commit: `fix(executors-policy-fixes): TASK-5859 — <title>`; close with `scripts/sdd/close_task.sh TASK-5859
   executors-policy-fixes verified`, fill in the Completion Note (with the CONFIRM/REJECT triage), commit the SDD state.

---

## Completion Note

**Completed by**: agent:sdd-fix:fda49a91 (Claude Code, Opus 5.5, `/sdd-fix issue:3c281eae1bbd`)
**Date**: 2026-12-02
**Implementing commit**: `bc195f2e7c` on `feat-FEAT-933-executors-policy-fixes`

**Reviewer triage** (`codex exec --sandbox read-only`, neutral brief: issue text + spec + diff range + question):
- Finding 1 (override into an existing PATCH/OAuth session manager runs in-process) — **CONFIRM**. Verified in
  `user_objects.py` (`configure_tool_manager`, `_hydrate_oauth_toolkits` build `ToolManager(debug=True)` with no
  policy) and `_apply_user_toolkit_overrides` (reuses that manager). Fixed: the bot's policy route is applied as the
  override tools' fallback when the session manager has no policy.
- Finding 2 (a task spawned by the body keeps the dispatch's route after it returns) — **CONFIRM** (minor). ContextVar
  copies survive the parent's token reset. Fixed: `_ToolRouteBinding.active` is cleared on scope exit.
- Finding 3 (PythonPandas session clone loses policy routing; regression on this branch) — **CONFIRM**. The request
  path swaps a PATCH session's policy-less manager in as `agent.tool_manager` and inserts the unregistered clone, so
  the 0.1 rule bound `None`. Fixed: `create_session_clone()` copies `_policy_route`, and (root cause of 1 and 3) a
  manager with no policy / no matching rule now keeps the registration route instead of forcing in-process.
- Reviewer evidence: its reproducers were not re-run as-is; each scenario is pinned by a new test that fails on
  `a0d3ccb365` (below). Its "138 passed, 1 setup error" run is consistent with its read-only sandbox (no writable
  temp dir); the same suites pass here.

**Notes**:
- `manager.py` `_execution_route_for`: `route_for()` only when this manager's policy `match()`es (tenant-bound → `None`);
  otherwise, and on a rule error (logged), `tool._policy_route`.
- `abstract.py`: `_ToolRouteBinding(tool, route, active)`; `tool_execution_route_scope` deactivates it in `finally`
  before the token reset; `_execution_route()` honours only an active binding for `self`.
- `pythonpandas.py`: one line in `create_session_clone()`. `handlers/agent.py`: `bot_policy` read via
  `getattr(agent.tool_manager, "execution_policy", None)` next to the existing `agent.tool_manager.clone()` (same
  source; under the pre-existing shared-agent swap race it can only miss the policy, never apply a wrong one).
- Docstrings in `abstract.py` / `policy.py` / `manager.py`, spec 0.2 (G2, G5, new G6, Non-Goals, Overview 1.2/3, test
  table, AC, Open Questions, Revision History) and the wiki paragraph now describe the fail-safe rule. The spec's
  Decisions block is unchanged (its statements still hold), so the decision gate was not re-run.

**Validation** (worktree root, `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src`, import probe confirmed
the worktree's `abstract.py` and `handlers/agent.py`):
- Validation Commands: 15 + 69 + 85 + 8 + 24 passed; also `repl_worker/test_callsites.py`, `repl_worker/test_inprocess.py`,
  `handlers/test_agent_uploads.py`: 59 passed.
- AC-6 from a `parrot sdd worktree baseline` tree at `a0d3ccb365` (test files copied in): the 4 "yes" tests fail
  (`..._keeps_registration_route`, `test_spawned_task_after_dispatch_uses_registration_route`,
  `test_pandas_session_clone_carries_policy_route`, `test_override_in_existing_session_manager_follows_bot_policy`);
  the 3 guards and every earlier test pass.
- `ruff check` clean; `black --check` hunk counts unchanged vs HEAD (`policy.py` 4, override test 1, others 0).
- `parrot sdd techwiki check` → `Docs: required — ok`; `cache_test_contract --check` → no drift.

**Deviations from spec**: the spec itself was revised to 0.2 by this task (fail-safe rule replaces 0.1's G2/AC-4
"no matching rule runs in-process"); the change is recorded in the spec's Open Questions and Revision History.
