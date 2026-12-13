---
type: feature
base_branch: dev
feature_id: FEAT-933
projects: [ai-parrot]
tags: [tools, executors, execution-policy, concurrency, tenancy, ledger-fix]
discovered_from: issue:3c281eae1bbd
docs:
  policy: required
  pages:
    - wiki/flows/executors/docker-executor.md
  api_modules: [parrot.tools.executors.policy, parrot.tools.manager, parrot.tools.abstract]
---

# Feature Specification: executors policy fixes — per-dispatch execution-policy routing on shared tool instances

**Feature ID**: FEAT-933
**Date**: 2026-12-02
**Author**: Jesus Lara (via /sdd-fix, Claude Code)
**Status**: approved
**Target version**: next ai-parrot patch

---

## 1. Motivation & Business Requirements

### Problem Statement

An `ExecutionPolicy` (`parrot/tools/executors/policy.py`) routes tools to a remote executor (`docker`, `k8s`,
`qworker`, `local`) by tool name, toolkit name or wildcard. A bot passes it to its `ToolManager`
(`bots/abstract.py:473`). Verified on `origin/dev` at `7133aa2ae2` (FEAT-932 merged), three defects remain.
FEAT-932 split them out as `issue:3c281eae1bbd`.

1. **`ToolManager.clone()` drops the policy.** `clone()` (`tools/manager.py:2962`) copies the TOOL_CALL and
   TOOL_OUTPUT guards but not `_execution_policy`. FEAT-593 user toolkit overrides
   (`ai-parrot-server` `handlers/agent.py` `_apply_user_toolkit_overrides`) register a replacement toolkit into
   `agent.tool_manager.clone()` through `register_toolkit` → `register_tool` → `_apply_execution_policy`
   (`manager.py:494`). That method returns early when no policy is set, so an overridden toolkit runs
   **in-process** even when the bot's policy routes that toolkit to a sandbox.
2. **Routing is stamped onto the shared instance.** `ExecutionPolicy.apply_to_tool()` (`policy.py:223`) writes
   `tool.executor`, plus `remote_timeout_seconds` / `webhook_callback_url` when the rule sets them, onto the
   tool **instance**, once, at registration. It skips any tool that already has an executor
   (`policy.py:232`). Tool instances are shared by reference across managers (`clone()`, per-user sessions),
   so the first manager whose policy matches decides the routing for every manager. Once stamped, the routing
   is also indistinguishable from an explicit constructor `executor=`. `pythonpandas.py:243` and
   `ai-parrot-semantic` `bootstrap.py:172` copy it into new tools as if it were one.
3. **The policy path skips the tenant-bound gate.** The constructor path refuses a remote executor for a
   tenant-bound tool (`AbstractTool.__init__` → `execution_gates.refuse_remote_executor`, `abstract.py:465`;
   toolkits via `checked_executor`, `toolkit.py:379`): the tool scope lives in this process only.
   `apply_to_tool()` never checks it. A `"*"` rule, a toolkit rule or a wildcard routes a tenant-bound tool to
   a remote worker that has no tenant scope.

### Goals

- **G1** — `ToolManager.clone()` carries the owning manager's `ExecutionPolicy` by reference. A clone never
  closes it: `close_executors()` closes only a policy its manager owns (set through `set_execution_policy`).
- **G2** — Inside a `ToolManager` dispatch, the dispatching manager's policy decides the tool's route, resolved
  per call. The decision reaches `AbstractTool.execute()` through a task-local scope bound to that one tool
  instance. A dispatch never writes `executor`, `remote_timeout_seconds` or `webhook_callback_url` onto the
  instance. A dispatch through a manager with no policy, or whose policy has no rule for the tool, keeps the
  tool's registration-time route (G5): a manager's lack of a rule never moves a sandboxed tool in-process
  (revised in 0.2). The binding ends with the dispatch: a task the body spawns copies the context but stops
  seeing the binding once the dispatch returns.
- **G3** — An explicit constructor `executor=` (tool or toolkit) still wins over any policy, in a dispatch and
  outside one.
- **G4** — The policy never routes a tenant-bound tool (`parrot.tools.scope.is_tenant_bound`, the predicate
  behind `refuse_remote_executor`). The matched rule is skipped and the tool runs in-process. The skip is logged
  at registration as a warning and at dispatch at debug level.
- **G5** — A direct `tool.execute()` call outside any dispatch keeps today's routing, as FEAT-932 kept its
  guards for direct calls (Gemini Live `clients/google/live.py:284`, the ontology `tool_dispatcher.py:363` and
  the MCP `adapter.py:176` call `tool.execute()` on tools taken from a `ToolManager`). Registration still
  applies the policy, but stores the route in a private fallback (`AbstractTool._policy_route`) that a direct
  call, and a dispatch through a manager with no rule for the tool, read. It is never visible as
  `tool.executor`. A copy of a registered tool that is swapped into a manager without registration
  (`PythonPandasTool.create_session_clone`) carries it.
- **G6** — A FEAT-593 user override registered into an **existing** session manager that has no policy of its
  own (PATCH tool configuration, OAuth hydration) gets the bot's policy route as its fallback, so it follows the
  bot's sandbox rules too. The session manager's other tools are unchanged (added in 0.2).

### Non-Goals (explicitly out of scope)

- Rule syntax, matching precedence, `ExecutorSpec`, `build_executor` and the executor registry are unchanged.
- Fail-open on a broken rule is unchanged: when an executor cannot be built, the error is logged and the tool
  runs in-process at registration (today); at dispatch the tool falls back to its registration route, which is
  `None` for that rule. Failing closed is a separate decision.
- Routing direct `tool.execute()` callers through a `ToolManager`.
- `semantic/bootstrap.py` (and `AbstractToolkit` building its tools) keep copying `executor=`: they run in
  `get_tools()`, before registration, so there is no policy route to carry. `pythonpandas.py` also copies
  `_policy_route` (G5, revised in 0.2): its session clone is created after registration and swapped in unregistered.
- Making PATCH / OAuth session managers adopt the bot's policy for their own tools (only override toolkits, G6).
- The FEAT-932 TOOL_OUTPUT guard handling is unchanged.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:42d8c70958242299b9543e76377164e85166c6eadeac8509b51d7fe7d99e25e1 evaluation_digest=sha256:3b4e54860ca60a07d0a560f0d94298183bf87db6efa3ac7f00f60dc2fd7d757c rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

This mirrors FEAT-932's per-dispatch TOOL_OUTPUT guards (`ToolOutputGuards` / `tool_output_guards_scope`,
`abstract.py:99-153`), with one difference: the route is bound to the dispatched instance. A nested direct
`execute()` of another tool inside the body must not inherit a route the policy chose for a different tool.

1. `abstract.py` gains `ToolExecutionRoute(executor, remote_timeout_seconds, webhook_callback_url)`, a
   ContextVar holding `(tool, route)`, and `tool_execution_route_scope(tool, route)`.
   `AbstractTool._execution_route()` returns the effective route, in this order:
   1. the constructor executor, when `self.executor is not None` (G3);
   2. the decision bound for **this instance** by a dispatch that is still running: a route, or `None` for
      in-process (G2);
   3. `self._policy_route`, the registration-time fallback for direct calls (G5).

   `execute()` captures it once, before the body. The `auto_open` gate and the remote branch use the captured
   route instead of `self.executor` / `self.remote_timeout_seconds` / `self.webhook_callback_url`.
2. `ExecutionPolicy.route_for(tool)` is the pure resolver. It matches, skips tenant-bound tools (G4) and
   resolves the cached per-rule executor. A spec's `remote_timeout_seconds` / `webhook_callback_url` override
   the tool's own values, as today. It never mutates the tool. `apply_to_tool(tool)` now stores
   `route_for(tool)` in `tool._policy_route`. It still skips a tool with a constructor executor or a route
   already stamped (first match wins, as today), and logs a warning when a matched rule is skipped for a
   tenant-bound tool.
3. `ToolManager._execution_route_for(tool)` resolves the route for one dispatch: `route_for(tool)` when this
   manager's policy matches the tool (`None` for a tenant-bound tool), otherwise the tool's `_policy_route`
   (no policy, no matching rule, or a rule that raises — logged). It returns `None` for a non-`AbstractTool`
   and when the tool has a constructor executor (revised in 0.2; 0.1 returned `None` without a match). `_execute_tool_impl` computes it next to `output_guards`, and
   `_call_tool_execute(..., route=...)` **always** enters `tool_execution_route_scope(tool, route)` around
   the awaited `tool.execute()`, so `None` explicitly means in-process for this dispatch.
4. `clone()` sets `new_tm._execution_policy = self._execution_policy`. `ToolManager` gains
   `_owns_execution_policy`: `False` in `__init__`, `True` in `set_execution_policy`. `close_executors()`
   closes the policy only when it is owned.

### Component Diagram
```
ToolManager._execute_tool_impl ──→ _execution_route_for(tool) ──→ ExecutionPolicy.route_for(tool)
        │                                                              (match → tenant-bound skip → resolve)
        └──→ _call_tool_execute(..., route) ──→ tool_execution_route_scope(tool, route)
                                                     └──→ AbstractTool.execute()
                                                            └──→ _execution_route():
                                                                 constructor executor › bound route for self › _policy_route
ToolManager.register_tool / add_tool / set_execution_policy ──→ _apply_execution_policy ──→ apply_to_tool
                                                                 (stamps tool._policy_route: direct-call fallback only)
ToolManager.clone() ──→ shares _execution_policy (not owned) ──→ close_executors() is a no-op on the clone
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `AbstractTool.execute()` | modifies | route captured once; remote branch and `auto_open` gate read it |
| `ExecutionPolicy.apply_to_tool()` | modifies | stamps `_policy_route` instead of public attributes; tenant-bound skip |
| `ToolManager._call_tool_execute()` | extends | new keyword-only `route`; route scope always entered |
| `ToolManager.clone()` / `close_executors()` | modifies | policy shared by reference; only the owner closes it |
| `parrot.tools.scope.is_tenant_bound` | uses | the predicate behind `refuse_remote_executor` (ToolkitTool follows its toolkit) |

### Data Models
```python
class ToolExecutionRoute(NamedTuple):
    executor: "AbstractToolExecutor"
    remote_timeout_seconds: int
    webhook_callback_url: Optional[str]
```

### New Public Interfaces
```python
# parrot.tools.abstract
class ToolExecutionRoute(NamedTuple): ...
def tool_execution_route_scope(tool: "AbstractTool", route: Optional[ToolExecutionRoute]) -> Generator[...]: ...
# parrot.tools.executors.policy
class ExecutionPolicy:
    def route_for(self, tool: Any) -> Optional[ToolExecutionRoute]: ...
```

---

## 3. Module Breakdown

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: per-dispatch execution routing | no | — | security-relevant routing (sandbox and tenant scope) across three coupled files; docstring and comment rewrites need judgement |

### Module 1: per-dispatch execution routing
- **Path**: `packages/ai-parrot/src/parrot/tools/abstract.py`, `packages/ai-parrot/src/parrot/tools/executors/policy.py`,
  `packages/ai-parrot/src/parrot/tools/manager.py`, plus the stale paragraph in `wiki/flows/executors/docker-executor.md`.
- **Responsibility**: G1–G5.
- **Depends on**: existing modules only.
- **Interface Skeleton** *(signatures + docstrings only)*:
  ```python
  # packages/ai-parrot/src/parrot/tools/abstract.py  (modifies; new names after tool_output_guards_scope, ~line 153)
  class ToolExecutionRoute(NamedTuple):
      """Where one tool call runs: the remote executor and the envelope settings it receives."""
      executor: "AbstractToolExecutor"
      remote_timeout_seconds: int
      webhook_callback_url: Optional[str]

  _TOOL_EXECUTION_ROUTE_VAR: ContextVar[Optional[tuple["AbstractTool", Optional[ToolExecutionRoute]]]]

  @contextmanager
  def tool_execution_route_scope(
      tool: "AbstractTool", route: Optional[ToolExecutionRoute]
  ) -> Generator[Optional[ToolExecutionRoute], None, None]:
      """Bind a dispatch's route decision for ``tool`` (``None`` = in-process); resets with its own token."""

  class AbstractTool:
      _policy_route: Optional[ToolExecutionRoute] = None  # class attribute, after _tool_output_pipeline (~line 381)

      def _execution_route(self) -> Optional[ToolExecutionRoute]:
          """Constructor executor, else the dispatch decision bound for this instance, else ``_policy_route``."""

  # packages/ai-parrot/src/parrot/tools/executors/policy.py  (modifies)
  class ExecutionPolicy(BaseModel):
      def route_for(self, tool: Any) -> Optional[ToolExecutionRoute]:
          """The route for ``tool``, or None: no rule matches, or the tool is tenant-bound (rule skipped).
          Never mutates ``tool``; instantiates (and caches) the matched rule's executor."""

      def apply_to_tool(self, tool: Any) -> bool:
          """Store ``route_for(tool)`` as ``tool._policy_route`` (direct-call fallback). Returns False for a
          constructor executor, an already-stamped route, no match, or a tenant-bound tool (warning logged)."""

  # packages/ai-parrot/src/parrot/tools/manager.py  (modifies)
  class ToolManager:
      _owns_execution_policy: bool  # __init__ False; set_execution_policy True

      def _execution_route_for(self, tool: Any) -> Optional[ToolExecutionRoute]:
          """This manager's route for one dispatch; None without a policy, for a non-AbstractTool, a constructor
          executor, or a failing rule (logged, never raised)."""

      @staticmethod
      async def _call_tool_execute(
          tool: Any, exec_kwargs: Dict[str, Any], parameters: Dict[str, Any], approved: bool,
          *, guards: Optional[ToolOutputGuards] = None, route: Optional[ToolExecutionRoute] = None,
      ) -> Any:
          """... always inside ``tool_execution_route_scope(tool, route)`` (and the guards scope when given)."""

      async def close_executors(self) -> None:
          """Close the policy's executors — only when this manager owns the policy (a clone does not)."""
  ```

---

## 4. Test Specification

### Unit Tests

New file `packages/ai-parrot/tests/tools/test_execution_policy_dispatch.py` (self-contained fixtures: an
`AbstractTool` subclass defined in the module, a recording `AbstractToolExecutor` passed as a live-instance
spec, a small `AbstractToolkit`):

| Test | Module | Description |
|---|---|---|
| `test_clone_carries_execution_policy` | M1 | `clone().execution_policy is tm.execution_policy` (fails on the old code) |
| `test_override_toolkit_in_clone_is_routed` | M1 | a toolkit registered only into the clone (the FEAT-593 path) dispatches through the policy's executor via `clone.execute_tool` (fails on the old code: in-process) |
| `test_clone_close_executors_leaves_shared_policy_open` | M1 | `clone.close_executors()` does not close the policy; the owner's `close_executors()` does |
| `test_dispatch_uses_dispatching_managers_policy` | M1 | one instance registered in managers A (rule → executor X) and B (rule → executor Y): A's dispatch reaches X, B's reaches Y (fails on the old code: both X) |
| `test_dispatch_through_manager_without_matching_rule_keeps_registration_route` | M1 | the instance stamped by A (→X), dispatched by B with no policy and by C with a non-matching rule: both reach X (0.2) |
| `test_unregistered_tool_through_policyless_manager_runs_in_process` | M1 | no policy anywhere: in-process (0.2) |
| `test_spawned_task_after_dispatch_uses_registration_route` | M1 | a task the body spawned calls the instance after the dispatch returned: registration route (0.2) |
| `test_pandas_session_clone_carries_policy_route` | M1 | `create_session_clone()` carries `_policy_route`; via a policy-less manager the clone reaches X (0.2) |
| `test_override_in_existing_session_manager_follows_bot_policy` | M1 | an override into an existing policy-less session manager dispatches through the bot policy's executor (0.2) |
| `test_policy_never_writes_public_routing_attributes` | M1 | after registration and dispatch, `tool.executor is None` and `remote_timeout_seconds` / `webhook_callback_url` are the constructor values; the rule's overrides travel in the envelope (`timeout_seconds`, `webhook_callback_url`) |
| `test_constructor_executor_wins_over_dispatch_policy` | M1 | a tool built with `executor=mine` reaches `mine` through a manager whose policy routes it elsewhere |
| `test_direct_execute_uses_registration_fallback` | M1 | a direct `tool.execute()` after registration in a policy manager is routed through the policy's executor (G5) |
| `test_route_scope_is_bound_to_the_dispatched_instance` | M1 | inside `tool_execution_route_scope(other_tool, route)`, `tool.execute()` ignores the route bound for `other_tool` |
| `test_route_scope_is_reset_after_dispatch` | M1 | after a dispatch that returns and after one whose tool raises, a direct call uses the fallback again |
| `test_tenant_bound_tool_is_never_routed` | M1 | a `tenant_bound = True` tool under a `"*"` rule: `route_for` is None, `apply_to_tool` is False with a warning (`caplog`), `ToolManager._execution_route_for` is None |
| `test_tenant_bound_toolkit_tools_are_never_routed` | M1 | the generated tools of a tenant-bound toolkit under a toolkit-name rule: `route_for` is None |

The existing `tests/tools/executors/test_execution_policy.py` pins the old stamping. Update
`test_apply_to_tool_sets_executor_and_overrides` (now: `tool._policy_route` carries the executor and the
overrides; public attributes unchanged), `test_tool_manager_applies_policy_at_registration`,
`test_tool_manager_set_policy_applies_to_registered_tools` and `test_tool_manager_applies_policy_to_toolkits`
(they read `tool._policy_route.executor` instead of `tool.executor`). `test_explicit_executor_wins_over_policy`
stays as is.

### Integration Tests

| Test | Description |
|---|---|
| existing `packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py` | FEAT-593 override flow over `clone()` |
| existing `tests/tools/executors/test_tool_executor_dispatch.py` | constructor-executor envelope dispatch, unchanged contract |
| existing `packages/ai-parrot/tests/tools/test_tool_connection_lifecycle.py` | `auto_open` skipped for a remote executor |

### Validation Contract

tests:
- packages/ai-parrot/tests/tools/test_execution_policy_dispatch.py
- tests/tools/executors/test_execution_policy.py
- tests/tools/executors/test_tool_executor_dispatch.py
- tests/tools/executors/test_agent_tool_envelope.py
- tests/tools/executors/test_envelope.py
- packages/ai-parrot/tests/tools/test_tool_connection_lifecycle.py
- packages/ai-parrot/tests/tools/test_tool_output_guards_dispatch.py
- packages/ai-parrot/tests/tools/test_toolmanager_full_result.py
- packages/ai-parrot/tests/tools/test_request_tool_enforcement.py
- packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py
markers: none

### Test Data / Fixtures

Follow `tests/tools/executors/_fixtures.py` and `test_tool_executor_dispatch.py`: a recording executor
(`execute(envelope)` appends the envelope and returns `ToolResult(status="success", result=<tag>)`, `close()`
sets `closed`), passed to the policy as a live instance (`ExecutionPolicy.model_validate({"rules": {...}})`).
The policy does not close live instances, so the close-ownership test registers a built spec through
`monkeypatch.setitem(EXECUTOR_REGISTRY, ...)`, or spies on `ExecutionPolicy.close`. Managers are
`ToolManager(include_search_tool=False)`. A tenant-bound tool is an `AbstractTool` subclass with
`tenant_bound = True` (`abstract.py:409`). Tests never execute it, because it would need a tool scope.

---

## 5. Acceptance Criteria

- [ ] `ToolManager.clone()` carries `_execution_policy` by reference; a toolkit registered into a clone dispatches through the bot's policy.
- [ ] `close_executors()` on a clone does not close the shared policy; the owning manager's does.
- [ ] No `ToolManager` path writes `executor`, `remote_timeout_seconds` or `webhook_callback_url` onto a tool instance.
- [ ] A dispatch through a manager whose policy matches the tool uses that manager's route; one with no policy or no matching rule keeps the tool's registration route, and a tool never registered under a policy runs in-process.
- [ ] A task spawned inside a dispatch that calls the same instance after the dispatch returned uses the registration route.
- [ ] `PythonPandasTool.create_session_clone()` carries the registration route; an override registered into an existing policy-less session manager follows the bot's policy.
- [ ] A constructor `executor=` wins over every policy; a direct `execute()` outside a dispatch keeps today's routing via `_policy_route`.
- [ ] The policy never routes a tenant-bound tool (dispatch and registration); a warning names the skipped rule at registration.
- [ ] `wiki/flows/executors/docker-executor.md` no longer says the policy is applied at registration; it describes per-dispatch routing, the clone behavior and the tenant-bound skip.
- [ ] Every Validation Contract operand passes; the new tests marked "fails on the old code" fail against `7133aa2ae2`.

---

## 6. Codebase Contract

Verified against `origin/dev` at `7133aa2ae2` (FEAT-932 merged).

### Verified Imports
```python
from contextlib import contextmanager  # abstract.py:7 (already imported)
from contextvars import ContextVar  # abstract.py:8 (already imported)
from typing import TYPE_CHECKING, ClassVar, Dict, Any, Generator, NamedTuple, Union, Optional, Type  # abstract.py:5
from .abstract import AbstractTool, ToolOutputGuards, ToolResult, _run_tool_output_guardrails, tool_output_guards_scope  # manager.py:11-17 — add ToolExecutionRoute, tool_execution_route_scope
from .abstract import AbstractToolExecutor  # executors/policy.py:50 (executors/abstract.py)
from ..abstract import ToolExecutionRoute  # NEW in executors/policy.py — parrot.tools.abstract imports executors only under TYPE_CHECKING, no cycle
from ..scope import is_tenant_bound  # NEW in executors/policy.py — scope.py:81; imports only typing/uuid/parrot.utils.helpers
from parrot.tools.executors.policy import EXECUTOR_REGISTRY, ExecutionPolicy  # tests
from parrot.tools.executors.abstract import AbstractToolExecutor, ToolExecutionEnvelope  # tests; envelope fields timeout_seconds / webhook_callback_url (executors/abstract.py:65-66)
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/tools/abstract.py
class ToolOutputGuards(NamedTuple):  # line 99
_TOOL_OUTPUT_GUARDS_VAR: ContextVar[Optional[ToolOutputGuards]]  # line 121
def tool_output_guards_scope(guards: ToolOutputGuards) -> Generator[ToolOutputGuards, None, None]:  # line 135, ends line 153
class AbstractTool(ABC):
    _tool_output_pipeline: Optional[Any] = None  # line 381
    tenant_bound: ClassVar[bool] = False  # line 409
    def __init__(..., executor: Optional["AbstractToolExecutor"] = None, webhook_callback_url: Optional[str] = None,
                 remote_timeout_seconds: int = 300, ...):  # lines 430-432; self.executor line 464, refuse_remote_executor line 465
    def _output_guards(self) -> ToolOutputGuards:  # line 960
    async def execute(self, *args, **kwargs) -> ToolResult:  # line 998
        # line 1075 `_guards = self._output_guards()`; line 1087 auto_open gate; lines 1152-1163 remote branch

# packages/ai-parrot/src/parrot/tools/executors/policy.py
class ExecutionPolicy(BaseModel):  # line 147
    rules: Dict[str, ExecutorSpec]
    _instances: Dict[str, AbstractToolExecutor]  # PrivateAttr
    def match(self, tool: Any) -> Optional[Tuple[str, ExecutorSpec]]:  # line 181
    def resolve(self, tool: Any) -> Optional[AbstractToolExecutor]:  # line 207 (re-matches; caches per rule key)
    def apply_to_tool(self, tool: Any) -> bool:  # line 223
    async def close(self) -> None:  # line 253 (never closes live instances)
class ExecutorSpec(BaseModel):  # line 74 — remote_timeout_seconds: Optional, webhook_callback_url: Optional, instance

# packages/ai-parrot/src/parrot/tools/manager.py
class ToolManager(MCPToolManagerMixin):
    _execution_policy  # __init__, line 413
    def set_execution_policy(self, policy: Any) -> None:  # line 475 (loops self._tools at line 490)
    def _apply_execution_policy(self, tool: Any) -> None:  # line 494 (calls apply_to_tool at line 505; logs, never raises)
    def _prepare_request_tool(self, tool: Any) -> None:  # FEAT-931 request tools — calls _apply_execution_policy, unchanged
    async def close_executors(self) -> None:  # line 550
    def _output_guards_for(self, tool: AbstractTool) -> ToolOutputGuards:  # line 1770
    @staticmethod
    async def _call_tool_execute(tool, exec_kwargs, parameters, approved, *, guards=None) -> Any:  # line 1791; guards scope at line 1817
    async def execute_tool(self, tool_name: str, parameters: Dict[str, Any], permission_context=None, *,
                           return_tool_result: bool = False, request_tools=None) -> Any:  # line 1901
        # _execute_tool_impl: `output_guards = self._output_guards_for(tool)` line 2263; single dispatch site line 2318
    def clone(self, *, include_search_tool: bool = False) -> "ToolManager":  # line 2962; FEAT-932 copies at lines 3025-3026

# packages/ai-parrot/src/parrot/tools/scope.py
def is_tenant_bound(cls_or_instance: type | object) -> bool:  # line 81 — a ToolkitTool follows bound_method.__self__
# packages/ai-parrot/src/parrot/tools/execution_gates.py
def refuse_remote_executor(tool: object, executor: object) -> None:  # line 29 — TypeError when tenant-bound
```

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `tool_execution_route_scope` | `AbstractTool.execute()` | ContextVar read in `_execution_route()` | `abstract.py:998` |
| `ToolManager._execution_route_for` | `ExecutionPolicy.route_for` | method call per dispatch | `manager.py:2263` (next to `output_guards`) |
| `_call_tool_execute(route=...)` | `_observed` lambda | keyword argument | `manager.py:2318` |
| `ExecutionPolicy.apply_to_tool` | `ToolManager._apply_execution_policy` | unchanged call | `manager.py:505` |

### Does NOT Exist (Anti-Hallucination)
- ~~`ToolExecutionRoute`~~, ~~`tool_execution_route_scope`~~, ~~`_TOOL_EXECUTION_ROUTE_VAR`~~, ~~`AbstractTool._policy_route`~~, ~~`AbstractTool._execution_route()`~~ — created by this feature
- ~~`ExecutionPolicy.route_for()`~~, ~~`ToolManager._execution_route_for()`~~, ~~`ToolManager._owns_execution_policy`~~ — created by this feature
- ~~`ExecutionPolicy.resolve_for_dispatch()`~~ — never existed; use `route_for`
- ~~`current_tool_execution_route()`~~ — no public reader is added (FEAT-932's `current_tool_output_guards()` has no counterpart here)
- No test file under `packages/*/tests` covers `ExecutionPolicy` today; the only policy tests are the repo-root `tests/tools/executors/` suite, which CI skips (`ci.yml:351` `--ignore=tests/tools`)

### Edit Sites (Blueprint Anchors)

Verified against: `7133aa2ae2`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/tools/abstract.py` | MODIFY | `        _TOOL_OUTPUT_GUARDS_VAR.reset(token)` | `abstract.py:153` (end of `tool_output_guards_scope`) | 1 |
| `packages/ai-parrot/src/parrot/tools/abstract.py` | MODIFY | `    _tool_output_pipeline: Optional[Any] = None` | `abstract.py:381` | 1 |
| `packages/ai-parrot/src/parrot/tools/abstract.py` | MODIFY | `    def _output_guards(self) -> ToolOutputGuards:` | `abstract.py:960` | 1 |
| `packages/ai-parrot/src/parrot/tools/abstract.py` | MODIFY | `        _guards = self._output_guards()` | `abstract.py:1075` | 1 |
| `packages/ai-parrot/src/parrot/tools/abstract.py` | MODIFY | `            if self.auto_open and self.executor is None:` | `abstract.py:1087` | 1 |
| `packages/ai-parrot/src/parrot/tools/abstract.py` | MODIFY | `                if self.executor is not None and not args:` | `abstract.py:1152` (through `raw_result = await self.executor.execute(envelope)`, line 1163) | 1 |
| `packages/ai-parrot/src/parrot/tools/executors/policy.py` | MODIFY | `from .abstract import AbstractToolExecutor` | `policy.py:50` | 1 |
| `packages/ai-parrot/src/parrot/tools/executors/policy.py` | MODIFY | `    def apply_to_tool(self, tool: Any) -> bool:` | `policy.py:223` (body to line 249; class docstring line 150-152 and module docstring line 37-38 cite registration stamping) | 1 |
| `packages/ai-parrot/src/parrot/tools/manager.py` | MODIFY | `from .abstract import (` | `manager.py:11` | 1 |
| `packages/ai-parrot/src/parrot/tools/manager.py` | MODIFY | `        self._execution_policy = None` | `manager.py:413` | 1 |
| `packages/ai-parrot/src/parrot/tools/manager.py` | MODIFY | `    def set_execution_policy(self, policy: Any) -> None:` | `manager.py:475` | 1 |
| `packages/ai-parrot/src/parrot/tools/manager.py` | MODIFY | `    async def close_executors(self) -> None:` | `manager.py:550` | 1 |
| `packages/ai-parrot/src/parrot/tools/manager.py` | MODIFY | `    async def _call_tool_execute(` | `manager.py:1791` | 1 |
| `packages/ai-parrot/src/parrot/tools/manager.py` | MODIFY | `                output_guards = self._output_guards_for(tool)` | `manager.py:2263` | 1 |
| `packages/ai-parrot/src/parrot/tools/manager.py` | MODIFY | `                    lambda: self._call_tool_execute(tool, exec_kwargs, parameters, approved, guards=output_guards),` | `manager.py:2318` | 1 |
| `packages/ai-parrot/src/parrot/tools/manager.py` | MODIFY | `        new_tm._tool_output_pipeline = self._tool_output_pipeline` | `manager.py:3026` (and the "Carried by reference" docstring list at line 2991-2994) | 1 |
| `tests/tools/executors/test_execution_policy.py` | MODIFY | `def test_apply_to_tool_sets_executor_and_overrides(monkeypatch):` | `test_execution_policy.py:134` (plus the three ToolManager tests at lines 180, 200, 213) | 1 |
| `packages/ai-parrot/tests/tools/test_execution_policy_dispatch.py` | CREATE | — | — | — |
| `wiki/flows/executors/docker-executor.md` | MODIFY | `` rule shares it (one warm container, not N). The policy is applied by `` | `docker-executor.md` (`## ExecutionPolicy` section) | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- FEAT-932's `tool_output_guards_scope`: module-level ContextVar, a `@contextmanager` that sets and resets with
  its own token in `try/finally`, entered in `_call_tool_execute`, the task that awaits `tool.execute()`.
- Capture the effective route once, before the tool body. Never read routing state from `self` after an await.
- `_apply_execution_policy` keeps its "log, never raise" contract; `_execution_route_for` follows it.

### Known Risks / Gotchas
- **Same-context reset.** Enter the route scope in `_call_tool_execute`, not around `_observed`'s lambda creation:
  `_observed` awaits the lambda inline, so the scope opens and closes in the awaiting task.
- **Positional `args`.** The remote branch only fires `if <route> is not None and not args` (unchanged), so a call
  with positional arguments runs in-process. Binding the route to the dispatched instance keeps a nested
  direct call inside that body from inheriting it.
- **Executor build moves to the first call.** For a tool registered before its rule's executor is built, the build
  now also happens at the first dispatch (`resolve` caches per rule). A failure logs at every dispatch until one
  succeeds, which is the existing fail-open behavior.
- **Repo-root tests.** `tests/tools/executors/` imports `tests.tools.executors._fixtures` by registry path. Run it
  from the worktree root (`PYTHONPATH=packages/ai-parrot/src pytest tests/tools/executors/ -q`).

### External Dependencies
None.

---

## Decisions

```yaml
schema_version: 1
document_id: executors-policy-fixes
entries:
  - id: per-dispatch-execution-routing
    statement: A ToolManager dispatch resolves the tool's executor route from its own ExecutionPolicy per call and passes it to AbstractTool.execute through a task-local scope bound to that tool instance, never through the instance's executor, remote_timeout_seconds or webhook_callback_url attributes.
    relation: constrains
    about: [tools]
    targets: [sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager._call_tool_execute, sym:packages/ai-parrot/src/parrot/tools/abstract.py#AbstractTool.execute, sym:packages/ai-parrot/src/parrot/tools/executors/policy.py#ExecutionPolicy.apply_to_tool]
    contradicts: []
    supersedes: []
    rationale: Tool instances are shared by reference across managers; a routing stamped at registration let the first matching manager decide for every manager and masqueraded as an explicit constructor executor (issue:3c281eae1bbd).
    rejected_alternatives: [keep stamping tool.executor and re-stamp per dispatch, pass the route as an underscore kwarg to execute(), drop the registration-time fallback for direct calls]
  - id: clone-carries-execution-policy
    statement: ToolManager.clone carries the owning manager's ExecutionPolicy by reference, and only the manager that set the policy closes its executors.
    relation: requires
    about: [tools]
    targets: [sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.clone, sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.close_executors]
    contradicts: []
    supersedes: []
    rationale: FEAT-593 override toolkits are registered into a clone; without the policy they ran in-process despite the bot's sandbox rules, and a clone closing pooled executors would break the bot's other sessions.
    rejected_alternatives: [deep-copying the policy per clone, callers of clone() re-applying the policy]
  - id: policy-never-routes-tenant-bound-tools
    statement: An ExecutionPolicy rule never routes a tenant-bound tool to an executor; the rule is skipped and the tool runs in-process.
    relation: forbids
    about: [tools]
    targets: [sym:packages/ai-parrot/src/parrot/tools/executors/policy.py#ExecutionPolicy.apply_to_tool]
    contradicts: []
    supersedes: []
    rationale: The tool scope of a tenant-bound tool lives only in this process (execution_gates.refuse_remote_executor enforces it on the constructor path); wildcard and toolkit rules must not break such tools, so the policy path skips instead of raising.
    rejected_alternatives: [raising TypeError from the policy path, refusing the call with an error ToolResult]
```

## Decision Waivers

## Consequences

<!-- decision-audit: input_digest=sha256:42d8c70958242299b9543e76377164e85166c6eadeac8509b51d7fe7d99e25e1 evaluation_digest=sha256:3b4e54860ca60a07d0a560f0d94298183bf87db6efa3ac7f00f60dc2fd7d757c rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:executors-policy-fixes#per-dispatch-execution-routing@1; scope: sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager._call_tool_execute; message: sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager._call_tool_execute impacts 2 dependent(s): sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager._execute_tool_impl, sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.execute_tool
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:executors-policy-fixes#per-dispatch-execution-routing@1; scope: sym:packages/ai-parrot/src/parrot/tools/abstract.py#AbstractTool.execute; message: sym:packages/ai-parrot/src/parrot/tools/abstract.py#AbstractTool.execute impacts 51 dependent(s): sym:packages/ai-parrot-integrations/tests/voice/test_voice_demo_tools.py#TestVoiceDemoSlowToolIsBounded.test_slow_tool_actually_awaits_the_bounded_delay, sym:packages/ai-parrot-integrations/tests/voice/test_voice_demo_tools.py#TestVoiceDemoSlowToolIsBounded.test_zero_delay_never_calls_sleep, sym:packages/ai-parrot-integrations/tests/voice/test_voice_demo_tools.py#TestVoiceDemoToolReturnsSpeechAndDisplay.test_gemini_and_nova_bots_get_semantically_identical_output, sym:packages/ai-parrot-integrations/tests/voice/test_voice_demo_tools.py#TestVoiceDemoToolReturnsSpeechAndDisplay.test_missing_location_falls_back_to_generic_label, sym:packages/ai-parrot-integrations/tests/voice/test_voice_demo_tools.py#TestVoiceDemoToolReturnsSpeechAndDisplay.test_voice_demo_tool_returns_speech_and_display, sym:packages/ai-parrot-server/src/parrot/handlers/studio/testing/__init__.py#StudioToolExecuteHandler._run_tool, sym:packages/ai-parrot-server/src/parrot/handlers/studio/testing/__init__.py#StudioToolExecuteHandler.post, sym:packages/ai-parrot-server/tests/handlers/test_stream_cli_roundtrip.py#_FakeBot.ask_stream, sym:packages/ai-parrot-server/tests/handlers/test_stream_cli_roundtrip.py#test_server_mode_end_to_end, sym:packages/ai-parrot-server/tests/handlers/test_stream_tool_events.py#_FakeBot.ask_stream, sym:packages/ai-parrot-tools/src/parrot_tools/materialize_widget.py#MaterializeWidgetTool._execute, sym:packages/ai-parrot-tools/src/parrot_tools/materialize_widget.py#MaterializeWidgetTool._materialize, sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager._execute_tool_impl, sym:packages/ai-parrot/tests/cli/test_session.py#_FakeBot.ask_stream, sym:packages/ai-parrot/tests/cli/test_session.py#test_runner_live_tool_events_scoped, sym:packages/ai-parrot/tests/integration/test_cli_connections_e2e.py#test_e2e_cli_login_connect_tool_call, sym:packages/ai-parrot/tests/integration/test_security_guardrails_e2e.py#test_tool_output_injection_e2e, sym:packages/ai-parrot/tests/repl_worker/test_integration.py#TestE2E.test_e2e_long_groupby_completes_under_observation, sym:packages/ai-parrot/tests/repl_worker/test_integration.py#TestE2E.test_e2e_memory_restart_preserves_envelope_contract, sym:packages/ai-parrot/tests/repl_worker/test_integration.py#TestE2E.test_e2e_runaway_loop_keeps_namespace, sym:packages/ai-parrot/tests/repl_worker/test_integration.py#TestExecuteContract.test_execute_contract_invariant, sym:packages/ai-parrot/tests/repl_worker/test_integration.py#TestExecuteContract.test_gate_rejection_never_starts_worker, sym:packages/ai-parrot/tests/repl_worker/test_integration.py#TestExecuteContract.test_no_inprocess_fallback, sym:packages/ai-parrot/tests/repl_worker/test_integration.py#TestStateAndIsolation.test_reset_environment_restarts_worker, sym:packages/ai-parrot/tests/repl_worker/test_integration.py#TestStateAndIsolation.test_session_isolation, sym:packages/ai-parrot/tests/repl_worker/test_integration.py#TestStateAndIsolation.test_state_persists_across_calls, sym:packages/ai-parrot/tests/repl_worker/test_integration.py#test_execute_error_dict_never_blank, sym:packages/ai-parrot/tests/repl_worker/test_memory_guardrails.py#TestE2EMemoryBomb.test_e2e_memory_bomb_kills_worker_not_host, sym:packages/ai-parrot/tests/test_pythonrepl_executor.py#TestDedicatedExecutor.test_return_contract_unchanged, sym:packages/ai-parrot/tests/test_pythonrepl_executor.py#TestDedicatedExecutor.test_worker_io_uses_dedicated_executor_end_to_end, sym:packages/ai-parrot/tests/tools/test_scope_enforcement.py#test_scope_error_is_structured_tool_result, sym:packages/ai-parrot/tests/tools/test_scope_enforcement.py#test_standalone_tool_refuses_before_side_effects, sym:packages/ai-parrot/tests/tools/test_scope_enforcement.py#test_standalone_tool_runs_inside_a_valid_scope, sym:packages/ai-parrot/tests/tools/test_scope_enforcement.py#test_toolkit_gate_runs_before_ensure_open_and_pre_execute, sym:packages/ai-parrot/tests/tools/test_server_managed_per_call.py#test_missing_scope_does_not_reach_the_method, sym:packages/ai-parrot/tests/tools/test_server_managed_per_call.py#test_server_managed_method_param_hidden_and_llm_value_dropped, sym:packages/ai-parrot/tests/tools/test_server_managed_per_call.py#test_standalone_tool_receives_scope_tenant, sym:packages/ai-parrot/tests/tools/test_tool_output_guards_dispatch.py#test_direct_execute_uses_instance_defaults, sym:packages/ai-parrot/tests/unit/events/lifecycle/test_turn_scope.py#test_real_tool_events_reach_scoped_global_subscriber, sym:packages/ai-parrot/tests/unit/test_tool_credential_seam.py#test_credential_is_reset_after_execute, sym:packages/ai-parrot/tests/unit/test_tool_credential_seam.py#test_credential_required_raised_on_miss, sym:packages/ai-parrot/tests/unit/test_tool_credential_seam.py#test_credentialed_tool_receives_credential_via_contextvar, sym:packages/ai-parrot/tests/unit/test_tool_credential_seam.py#test_fail_closed_no_identity, sym:packages/ai-parrot/tests/unit/test_tool_credential_seam.py#test_no_credential_tool_ignores_broker_kwargs, sym:packages/ai-parrot/tests/unit/test_tool_credential_seam.py#test_no_credential_tool_runs_unchanged, sym:packages/ai-parrot/tests/unit/test_tool_credential_seam.py#test_secret_not_in_tool_args, sym:packages/ai-parrot/tests/unit/test_tool_credential_seam.py#test_toolkit_tool_hit_executes_with_credential, sym:packages/ai-parrot/tests/unit/test_tool_credential_seam.py#test_toolkit_tool_miss_raises_credential_required_before_body, sym:packages/ai-parrot/tests/unit/tools/test_token_budget_propagation.py#TestToolPropagation.test_abstract_tool_execute_reraises_budget_error, sym:packages/ai-parrot/tests/unit/tools/test_token_budget_propagation.py#TestToolPropagation.test_authorization_required_still_escapes, sym:packages/ai-parrot/tests/unit/tools/test_token_budget_propagation.py#TestToolPropagation.test_plain_error_still_converted; inferred: sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager._call_tool_execute, sym:packages/ai-parrot/src/parrot/tools/pythonrepl.py#PythonREPLTool._execute
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:executors-policy-fixes#clone-carries-execution-policy@1; scope: sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.close_executors; message: sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.close_executors impacts 2 dependent(s): sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.__aexit__, sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.cleanup
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:executors-policy-fixes#clone-carries-execution-policy@1; scope: sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.clone; message: sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.clone impacts 29 dependent(s): sym:packages/ai-parrot-integrations/src/parrot/integrations/telegram/wrapper.py#TelegramAgentWrapper._finalize_login_attempt, sym:packages/ai-parrot-integrations/src/parrot/integrations/telegram/wrapper.py#TelegramAgentWrapper._finish_authentication, sym:packages/ai-parrot-integrations/src/parrot/integrations/telegram/wrapper.py#TelegramAgentWrapper._initialize_user_context, sym:packages/ai-parrot-integrations/src/parrot/integrations/telegram/wrapper.py#TelegramAgentWrapper._resolve_agent_for_request, sym:packages/ai-parrot-integrations/src/parrot/integrations/telegram/wrapper.py#TelegramAgentWrapper.handle_web_app_data, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._apply_user_toolkit_overrides, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._post_with_agent, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._setup_agent_tools, sym:packages/ai-parrot-server/tests/studio/test_tooling_identity.py#test_apply_overrides_session_keys_use_ref, sym:packages/ai-parrot-server/tests/studio/test_tooling_identity.py#test_mcp_helper_session_key_matches_override_write_key, sym:packages/ai-parrot-server/tests/studio/test_tooling_integration.py#test_user_override_session_isolation, sym:packages/ai-parrot-server/tests/studio/test_two_tenant_identity.py#_hydrated_token, sym:packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py#test_changed_revision_rebuilds_session_manager, sym:packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py#test_current_marker_short_circuits_rebuild, sym:packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py#test_no_overrides_returns_existing_manager_unchanged, sym:packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py#test_replace_not_duplicate, sym:packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py#test_secret_refs_do_not_rebind_the_tooling_ref, sym:packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py#test_stale_override_key_is_ignored, sym:packages/ai-parrot-server/tests/unit/test_agenttalk_without_mongodb.py#test_toolkit_overrides_without_mongodb, sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot._build_prompt, sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot._toolless_prompt_builder, sym:packages/ai-parrot/src/parrot/bots/mixins/identity.py#IdentityMixin.__init__, sym:packages/ai-parrot/src/parrot/bots/mixins/identity.py#IdentityMixin._build_prompt, sym:packages/ai-parrot/src/parrot/bots/mixins/identity.py#IdentityMixin._configure_identity, sym:packages/ai-parrot/src/parrot/bots/mixins/identity.py#IdentityMixin._reload_identity, sym:packages/ai-parrot/tests/tools/test_host_toolkit_param_hook.py#test_phase_override_and_register_toolkit_and_clone, sym:packages/ai-parrot/tests/unit/bots/test_pandasagent_use_tools.py#test_toolless_builder_drops_tenant_skill_layers, sym:packages/ai-parrot/tests/unit/bots/test_pandasagent_use_tools.py#test_toolless_builder_is_a_clone, sym:packages/ai-parrot/tests/unit/tools/test_internal_tool_exclusion.py#test_recovery_tool_registered_and_hidden
- `potential-conflict` [advisory]; waived_by: not recorded; participants: adr:spec:executors-policy-fixes#per-dispatch-execution-routing@1, adr:spec:executors-policy-fixes#policy-never-routes-tenant-bound-tools@1; scope: sym:packages/ai-parrot/src/parrot/tools/executors/policy.py#ExecutionPolicy.apply_to_tool; message: adr:spec:executors-policy-fixes#per-dispatch-execution-routing (constrains) and adr:spec:executors-policy-fixes#policy-never-routes-tenant-bound-tools (forbids) govern overlapping scope

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, skills, tools
- Unmapped tags: concurrency, execution-policy, executors, ledger-fix, tenancy
- Targets resolved: 5/5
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
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "skills",
      "tools"
    ],
    "targets_resolved": 5,
    "targets_total": 5,
    "unmapped_tags": [
      "concurrency",
      "execution-policy",
      "executors",
      "ledger-fix",
      "tenancy"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:3b4e54860ca60a07d0a560f0d94298183bf87db6efa3ac7f00f60dc2fd7d757c",
  "exit_code": 0,
  "findings": [
    {
      "blocking": false,
      "fingerprint": "sha256:13f0294e17b0ad4116964071c62eecabf3e55e7664844023b040cdca50d916c0",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager._call_tool_execute impacts 2 dependent(s): sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager._execute_tool_impl, sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.execute_tool",
      "participants": [
        {
          "decision_id": "adr:spec:executors-policy-fixes#per-dispatch-execution-routing",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager._call_tool_execute"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:568493ffae1ecbffa1406db8ac4837d844f075caf3adb6f43fb83194ac1e85e1",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/tools/abstract.py#AbstractTool.execute impacts 51 dependent(s): sym:packages/ai-parrot-integrations/tests/voice/test_voice_demo_tools.py#TestVoiceDemoSlowToolIsBounded.test_slow_tool_actually_awaits_the_bounded_delay, sym:packages/ai-parrot-integrations/tests/voice/test_voice_demo_tools.py#TestVoiceDemoSlowToolIsBounded.test_zero_delay_never_calls_sleep, sym:packages/ai-parrot-integrations/tests/voice/test_voice_demo_tools.py#TestVoiceDemoToolReturnsSpeechAndDisplay.test_gemini_and_nova_bots_get_semantically_identical_output, sym:packages/ai-parrot-integrations/tests/voice/test_voice_demo_tools.py#TestVoiceDemoToolReturnsSpeechAndDisplay.test_missing_location_falls_back_to_generic_label, sym:packages/ai-parrot-integrations/tests/voice/test_voice_demo_tools.py#TestVoiceDemoToolReturnsSpeechAndDisplay.test_voice_demo_tool_returns_speech_and_display, sym:packages/ai-parrot-server/src/parrot/handlers/studio/testing/__init__.py#StudioToolExecuteHandler._run_tool, sym:packages/ai-parrot-server/src/parrot/handlers/studio/testing/__init__.py#StudioToolExecuteHandler.post, sym:packages/ai-parrot-server/tests/handlers/test_stream_cli_roundtrip.py#_FakeBot.ask_stream, sym:packages/ai-parrot-server/tests/handlers/test_stream_cli_roundtrip.py#test_server_mode_end_to_end, sym:packages/ai-parrot-server/tests/handlers/test_stream_tool_events.py#_FakeBot.ask_stream, sym:packages/ai-parrot-tools/src/parrot_tools/materialize_widget.py#MaterializeWidgetTool._execute, sym:packages/ai-parrot-tools/src/parrot_tools/materialize_widget.py#MaterializeWidgetTool._materialize, sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager._execute_tool_impl, sym:packages/ai-parrot/tests/cli/test_session.py#_FakeBot.ask_stream, sym:packages/ai-parrot/tests/cli/test_session.py#test_runner_live_tool_events_scoped, sym:packages/ai-parrot/tests/integration/test_cli_connections_e2e.py#test_e2e_cli_login_connect_tool_call, sym:packages/ai-parrot/tests/integration/test_security_guardrails_e2e.py#test_tool_output_injection_e2e, sym:packages/ai-parrot/tests/repl_worker/test_integration.py#TestE2E.test_e2e_long_groupby_completes_under_observation, sym:packages/ai-parrot/tests/repl_worker/test_integration.py#TestE2E.test_e2e_memory_restart_preserves_envelope_contract, sym:packages/ai-parrot/tests/repl_worker/test_integration.py#TestE2E.test_e2e_runaway_loop_keeps_namespace, sym:packages/ai-parrot/tests/repl_worker/test_integration.py#TestExecuteContract.test_execute_contract_invariant, sym:packages/ai-parrot/tests/repl_worker/test_integration.py#TestExecuteContract.test_gate_rejection_never_starts_worker, sym:packages/ai-parrot/tests/repl_worker/test_integration.py#TestExecuteContract.test_no_inprocess_fallback, sym:packages/ai-parrot/tests/repl_worker/test_integration.py#TestStateAndIsolation.test_reset_environment_restarts_worker, sym:packages/ai-parrot/tests/repl_worker/test_integration.py#TestStateAndIsolation.test_session_isolation, sym:packages/ai-parrot/tests/repl_worker/test_integration.py#TestStateAndIsolation.test_state_persists_across_calls, sym:packages/ai-parrot/tests/repl_worker/test_integration.py#test_execute_error_dict_never_blank, sym:packages/ai-parrot/tests/repl_worker/test_memory_guardrails.py#TestE2EMemoryBomb.test_e2e_memory_bomb_kills_worker_not_host, sym:packages/ai-parrot/tests/test_pythonrepl_executor.py#TestDedicatedExecutor.test_return_contract_unchanged, sym:packages/ai-parrot/tests/test_pythonrepl_executor.py#TestDedicatedExecutor.test_worker_io_uses_dedicated_executor_end_to_end, sym:packages/ai-parrot/tests/tools/test_scope_enforcement.py#test_scope_error_is_structured_tool_result, sym:packages/ai-parrot/tests/tools/test_scope_enforcement.py#test_standalone_tool_refuses_before_side_effects, sym:packages/ai-parrot/tests/tools/test_scope_enforcement.py#test_standalone_tool_runs_inside_a_valid_scope, sym:packages/ai-parrot/tests/tools/test_scope_enforcement.py#test_toolkit_gate_runs_before_ensure_open_and_pre_execute, sym:packages/ai-parrot/tests/tools/test_server_managed_per_call.py#test_missing_scope_does_not_reach_the_method, sym:packages/ai-parrot/tests/tools/test_server_managed_per_call.py#test_server_managed_method_param_hidden_and_llm_value_dropped, sym:packages/ai-parrot/tests/tools/test_server_managed_per_call.py#test_standalone_tool_receives_scope_tenant, sym:packages/ai-parrot/tests/tools/test_tool_output_guards_dispatch.py#test_direct_execute_uses_instance_defaults, sym:packages/ai-parrot/tests/unit/events/lifecycle/test_turn_scope.py#test_real_tool_events_reach_scoped_global_subscriber, sym:packages/ai-parrot/tests/unit/test_tool_credential_seam.py#test_credential_is_reset_after_execute, sym:packages/ai-parrot/tests/unit/test_tool_credential_seam.py#test_credential_required_raised_on_miss, sym:packages/ai-parrot/tests/unit/test_tool_credential_seam.py#test_credentialed_tool_receives_credential_via_contextvar, sym:packages/ai-parrot/tests/unit/test_tool_credential_seam.py#test_fail_closed_no_identity, sym:packages/ai-parrot/tests/unit/test_tool_credential_seam.py#test_no_credential_tool_ignores_broker_kwargs, sym:packages/ai-parrot/tests/unit/test_tool_credential_seam.py#test_no_credential_tool_runs_unchanged, sym:packages/ai-parrot/tests/unit/test_tool_credential_seam.py#test_secret_not_in_tool_args, sym:packages/ai-parrot/tests/unit/test_tool_credential_seam.py#test_toolkit_tool_hit_executes_with_credential, sym:packages/ai-parrot/tests/unit/test_tool_credential_seam.py#test_toolkit_tool_miss_raises_credential_required_before_body, sym:packages/ai-parrot/tests/unit/tools/test_token_budget_propagation.py#TestToolPropagation.test_abstract_tool_execute_reraises_budget_error, sym:packages/ai-parrot/tests/unit/tools/test_token_budget_propagation.py#TestToolPropagation.test_authorization_required_still_escapes, sym:packages/ai-parrot/tests/unit/tools/test_token_budget_propagation.py#TestToolPropagation.test_plain_error_still_converted; inferred: sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager._call_tool_execute, sym:packages/ai-parrot/src/parrot/tools/pythonrepl.py#PythonREPLTool._execute",
      "participants": [
        {
          "decision_id": "adr:spec:executors-policy-fixes#per-dispatch-execution-routing",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/tools/abstract.py#AbstractTool.execute"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:67bd3f17dbe0520c5181baebae67addc5a71c941ac9cb35927270a1097dec366",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.close_executors impacts 2 dependent(s): sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.__aexit__, sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.cleanup",
      "participants": [
        {
          "decision_id": "adr:spec:executors-policy-fixes#clone-carries-execution-policy",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.close_executors"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:c1cb3bfcde661c9e7228e7f45f851b4a92554a32a4b9c4906c80c9e914f70e77",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.clone impacts 29 dependent(s): sym:packages/ai-parrot-integrations/src/parrot/integrations/telegram/wrapper.py#TelegramAgentWrapper._finalize_login_attempt, sym:packages/ai-parrot-integrations/src/parrot/integrations/telegram/wrapper.py#TelegramAgentWrapper._finish_authentication, sym:packages/ai-parrot-integrations/src/parrot/integrations/telegram/wrapper.py#TelegramAgentWrapper._initialize_user_context, sym:packages/ai-parrot-integrations/src/parrot/integrations/telegram/wrapper.py#TelegramAgentWrapper._resolve_agent_for_request, sym:packages/ai-parrot-integrations/src/parrot/integrations/telegram/wrapper.py#TelegramAgentWrapper.handle_web_app_data, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._apply_user_toolkit_overrides, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._post_with_agent, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._setup_agent_tools, sym:packages/ai-parrot-server/tests/studio/test_tooling_identity.py#test_apply_overrides_session_keys_use_ref, sym:packages/ai-parrot-server/tests/studio/test_tooling_identity.py#test_mcp_helper_session_key_matches_override_write_key, sym:packages/ai-parrot-server/tests/studio/test_tooling_integration.py#test_user_override_session_isolation, sym:packages/ai-parrot-server/tests/studio/test_two_tenant_identity.py#_hydrated_token, sym:packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py#test_changed_revision_rebuilds_session_manager, sym:packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py#test_current_marker_short_circuits_rebuild, sym:packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py#test_no_overrides_returns_existing_manager_unchanged, sym:packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py#test_replace_not_duplicate, sym:packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py#test_secret_refs_do_not_rebind_the_tooling_ref, sym:packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py#test_stale_override_key_is_ignored, sym:packages/ai-parrot-server/tests/unit/test_agenttalk_without_mongodb.py#test_toolkit_overrides_without_mongodb, sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot._build_prompt, sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot._toolless_prompt_builder, sym:packages/ai-parrot/src/parrot/bots/mixins/identity.py#IdentityMixin.__init__, sym:packages/ai-parrot/src/parrot/bots/mixins/identity.py#IdentityMixin._build_prompt, sym:packages/ai-parrot/src/parrot/bots/mixins/identity.py#IdentityMixin._configure_identity, sym:packages/ai-parrot/src/parrot/bots/mixins/identity.py#IdentityMixin._reload_identity, sym:packages/ai-parrot/tests/tools/test_host_toolkit_param_hook.py#test_phase_override_and_register_toolkit_and_clone, sym:packages/ai-parrot/tests/unit/bots/test_pandasagent_use_tools.py#test_toolless_builder_drops_tenant_skill_layers, sym:packages/ai-parrot/tests/unit/bots/test_pandasagent_use_tools.py#test_toolless_builder_is_a_clone, sym:packages/ai-parrot/tests/unit/tools/test_internal_tool_exclusion.py#test_recovery_tool_registered_and_hidden",
      "participants": [
        {
          "decision_id": "adr:spec:executors-policy-fixes#clone-carries-execution-policy",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.clone"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:2faf242848e599771a560e079b4a876ec793502d89fabdd5d73d89374e77861b",
      "kind": "potential-conflict",
      "message": "adr:spec:executors-policy-fixes#per-dispatch-execution-routing (constrains) and adr:spec:executors-policy-fixes#policy-never-routes-tenant-bound-tools (forbids) govern overlapping scope",
      "participants": [
        {
          "decision_id": "adr:spec:executors-policy-fixes#per-dispatch-execution-routing",
          "revision": 1
        },
        {
          "decision_id": "adr:spec:executors-policy-fixes#policy-never-routes-tenant-bound-tools",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/tools/executors/policy.py#ExecutionPolicy.apply_to_tool"
      ],
      "waived_by": null
    }
  ],
  "input_digest": "sha256:42d8c70958242299b9543e76377164e85166c6eadeac8509b51d7fe7d99e25e1",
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
    "structural_revision": "sha256:82cbc1421467d87ad0f8aa96e5c33c305d20fbc71dda955ba83eb9ce368d2e5c",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

None. Decided while writing the spec:
- ~~A dispatch through a manager whose policy does not match runs the tool in-process~~ — revised in 0.2 after the
  adversarial review: real session managers (PATCH tool configuration, OAuth hydration) are fresh and policy-less,
  so that rule moved sandboxed tools (the PythonPandas session clone, override toolkits) in-process. A manager
  whose policy matches decides; otherwise the tool keeps its registration route (fail-safe).
- Direct `execute()` calls keep the registration-time route (first matching manager), as FEAT-932 kept its guards.
- Tenant-bound tools are skipped by the policy rather than refused (decision `policy-never-routes-tenant-bound-tools`).

---

## 9. Design Research Cross-Check

Status: skipped (ledger-sourced `/sdd-fix` spec; no exploration document).

---

## 10. Documentation

- **Policy**: `required`.
- **Pages**:
  - `wiki/flows/executors/docker-executor.md` — update: the `## ExecutionPolicy` section says the policy is applied by
    `ToolManager` at registration; describe per-dispatch routing, the direct-call fallback, `clone()` sharing
    the policy (only the owner closes it) and the tenant-bound skip.
- **API modules**: `parrot.tools.executors.policy`, `parrot.tools.manager`, `parrot.tools.abstract`.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-02 | Jesus Lara (via /sdd-fix) | Initial spec from `issue:3c281eae1bbd` |
| 0.2 | 2026-12-02 | Jesus Lara (via /sdd-fix) | codex review (TASK-5859): no matching rule keeps the registration route (fail-safe) instead of in-process; dispatch-bound binding; G6 overrides in existing session managers; pandas session clones carry the route |
