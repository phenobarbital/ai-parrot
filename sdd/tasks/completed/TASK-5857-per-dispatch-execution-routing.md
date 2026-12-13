# TASK-5857: Per-dispatch execution-policy routing on shared tool instances; clone() carries the policy

**Feature**: FEAT-933 — executors policy fixes
**Spec**: `sdd/specs/executors-policy-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:3c281eae1bbd`

---

## Context

`issue:3c281eae1bbd` (major bug, split out of FEAT-932). Verified on `origin/dev` `7133aa2ae2`:

1. `ToolManager.clone()` (`manager.py:2962`) does not copy `_execution_policy`. FEAT-593 user toolkit overrides
   register replacement toolkits into a clone, and `_apply_execution_policy` (`manager.py:494`) returns early without
   a policy. An overridden toolkit therefore runs in-process even when the bot's policy routes it to docker, k8s or
   qworker.
2. `ExecutionPolicy.apply_to_tool()` (`policy.py:223`) stamps `tool.executor` (plus `remote_timeout_seconds` /
   `webhook_callback_url`) onto the shared instance at registration and skips any tool that already has an executor.
   The first matching manager decides routing for every manager, and the stamp looks like an explicit constructor
   `executor=`.
3. `apply_to_tool()` never applies the tenant-bound gate that the constructor path enforces
   (`execution_gates.refuse_remote_executor`), so a `"*"` or toolkit rule can route a tenant-bound tool remotely.

---

## Scope

- `tools/abstract.py`:
  - add `ToolExecutionRoute(NamedTuple)` (`executor`, `remote_timeout_seconds: int`, `webhook_callback_url: Optional[str]`),
    `_TOOL_EXECUTION_ROUTE_VAR` (holds `(tool, route)`) and `tool_execution_route_scope(tool, route)`, right after
    `tool_output_guards_scope`;
  - class attribute `AbstractTool._policy_route: Optional[ToolExecutionRoute] = None` (registration-time fallback, read
    only by direct calls);
  - `AbstractTool._execution_route()`: constructor executor › the dispatch decision bound for **this instance** ›
    `_policy_route`;
  - `execute()` captures `_route = self._execution_route()` once, right after `_guards_active`; the `auto_open` gate and the
    remote branch use `_route` (`_route.executor`, `_route.remote_timeout_seconds`, `_route.webhook_callback_url`).
- `tools/executors/policy.py`:
  - new `ExecutionPolicy.route_for(tool)`: match → tenant-bound skip (debug log) → `resolve()` → route with the spec's
    timeout/webhook overrides, falling back to the tool's own values; never mutates the tool;
  - `apply_to_tool(tool)` stores `route_for(tool)` in `tool._policy_route`. It returns `False` for a constructor
    executor, an already-stored route, no match, or a tenant-bound tool (warning that names the rule). It never writes
    `executor` / `remote_timeout_seconds` / `webhook_callback_url`;
  - module and class docstrings: no longer say registration-time stamping is how routing works.
- `tools/manager.py`:
  - import `ToolExecutionRoute`, `tool_execution_route_scope`;
  - `__init__`: `self._owns_execution_policy = False` (before the `set_execution_policy` call); `set_execution_policy` sets it
    `True`; docstrings of `set_execution_policy` / `_apply_execution_policy` describe the fallback stamp;
  - new `_execution_route_for(tool)` (log, never raise);
  - `close_executors()` closes only an owned policy;
  - `_call_tool_execute(..., *, guards=None, route=None)` always enters `tool_execution_route_scope(tool, route)`;
  - `_execute_tool_impl`: `execution_route = self._execution_route_for(tool)` next to `output_guards`, passed as `route=`;
  - `clone()`: `new_tm._execution_policy = self._execution_policy` (not owned) + docstring list entry.
- Tests: new `packages/ai-parrot/tests/tools/test_execution_policy_dispatch.py`; update the four stamping assertions in
  `tests/tools/executors/test_execution_policy.py`.

**NOT in scope**: the wiki page (TASK-5858); rule matching / `ExecutorSpec` / `build_executor`; fail-open on a broken rule;
`pythonpandas.py` / `semantic/bootstrap.py` (they now copy only constructor executors, as intended); FEAT-932 guard code;
`_prepare_request_tool` (keeps calling `_apply_execution_policy`).

---

## Files to Create / Modify

| File | Action |
|---|---|
| `packages/ai-parrot/src/parrot/tools/abstract.py` | MODIFY |
| `packages/ai-parrot/src/parrot/tools/executors/policy.py` | MODIFY |
| `packages/ai-parrot/src/parrot/tools/manager.py` | MODIFY |
| `tests/tools/executors/test_execution_policy.py` | MODIFY |
| `packages/ai-parrot/tests/tools/test_execution_policy_dispatch.py` | CREATE |

---

## Codebase Contract (Anti-Hallucination)

Verified against `origin/dev` `7133aa2ae2` (unchanged at `02dd67b62a`).

### Verified Imports
```python
from contextlib import contextmanager  # abstract.py:7
from contextvars import ContextVar  # abstract.py:8
from typing import TYPE_CHECKING, ClassVar, Dict, Any, Generator, NamedTuple, Union, Optional, Type  # abstract.py:5
# abstract.py has NO `from __future__ import annotations`: keep forward refs as strings ("AbstractTool", "AbstractToolExecutor")
from .abstract import (AbstractTool, ToolOutputGuards, ToolResult, _run_tool_output_guardrails, tool_output_guards_scope)  # manager.py:11-17
from .abstract import AbstractToolExecutor  # executors/policy.py:50 (that is parrot.tools.executors.abstract)
from ..abstract import ToolExecutionRoute  # NEW in executors/policy.py (parrot.tools.abstract; no runtime import of executors there)
from ..scope import is_tenant_bound  # NEW in executors/policy.py (scope.py:81)
# tests
from parrot.tools.abstract import AbstractTool, AbstractToolArgsSchema, ToolResult  # tests/tools/executors/_fixtures.py:14
from parrot.tools.executors.abstract import AbstractToolExecutor, ToolExecutionEnvelope  # executors/abstract.py
from parrot.tools.executors.policy import EXECUTOR_REGISTRY, ExecutionPolicy  # policy.py
from parrot.tools.manager import ToolManager
from parrot.tools.toolkit import AbstractToolkit
```

### Existing Signatures to Use
```python
# abstract.py
def tool_output_guards_scope(guards: ToolOutputGuards) -> Generator[ToolOutputGuards, None, None]:  # :135, last line :153
class AbstractTool(ABC):
    _tool_output_pipeline: Optional[Any] = None  # :381
    tenant_bound: ClassVar[bool] = False  # :409
    # __init__: self.executor (:464, constructor only), refuse_remote_executor (:465), self.webhook_callback_url (:466),
    #           self.remote_timeout_seconds: int (:467)
    def _output_guards(self) -> ToolOutputGuards:  # :960
    async def execute(self, *args, **kwargs) -> ToolResult:  # :998; _guards :1075, _guards_active :1076,
    #   auto_open gate :1087, remote branch :1152-1163 (build_envelope_from_tool(..., timeout_seconds=, webhook_callback_url=))

# executors/policy.py
class ExecutorSpec(BaseModel):  # :74 — remote_timeout_seconds: Optional[int] = None; webhook_callback_url: Optional[str] = None; instance
class ExecutionPolicy(BaseModel):  # :147 (class docstring :148-154)
    def match(self, tool: Any) -> Optional[Tuple[str, ExecutorSpec]]:  # :181
    def resolve(self, tool: Any) -> Optional[AbstractToolExecutor]:  # :207 — re-matches; caches built executors per rule key
    def apply_to_tool(self, tool: Any) -> bool:  # :223-249
    async def close(self) -> None:  # :253 — never closes live `instance` executors

# executors/abstract.py
class ToolExecutionEnvelope(BaseModel):  # timeout_seconds: int = 300 (:65); webhook_callback_url: Optional[str] (:66); arguments (:62)
def build_envelope_from_tool(tool, arguments, permission_context=None, trace_context=None, timeout_seconds=300,
                             webhook_callback_url=None) -> ToolExecutionEnvelope:  # :126

# manager.py
class ToolManager(MCPToolManagerMixin):
    def __init__(..., execution_policy: Optional[Any] = None, ...):  # :316; `self._execution_policy = None` :413, set_* :414-415
    @property execution_policy  # :471
    def set_execution_policy(self, policy: Any) -> None:  # :475; `self._execution_policy = policy` :489; loop :490-491
    def _apply_execution_policy(self, tool: Any) -> None:  # :494-511 (calls apply_to_tool at :505)
    async def close_executors(self) -> None:  # :550-556
    @staticmethod
    async def _call_tool_execute(tool, exec_kwargs, parameters, approved, *, guards=None) -> Any:  # :1791; guards scope :1817
    async def execute_tool(self, tool_name: str, parameters: Dict[str, Any], permission_context=None, *,
                           return_tool_result: bool = False, request_tools=None) -> Any:  # :1901
    # _execute_tool_impl: `elif isinstance(tool, AbstractTool):` :2243; `output_guards = ...` :2263; lambda :2318
    def register_tool(self, tool=None, name=None, ...) -> None:  # ~:901
    def register_toolkit(self, toolkit, **kwargs) -> List[AbstractTool]:  # :1238
    def clone(self, *, include_search_tool: bool = False) -> "ToolManager":  # :2962; carried-by-reference list :2990-2994; copy :3026

# scope.py
def is_tenant_bound(cls_or_instance: type | object) -> bool:  # :81 — ToolkitTool follows bound_method.__self__; reads `tenant_bound`
```

### Does NOT Exist
- ~~`ToolExecutionRoute`~~, ~~`tool_execution_route_scope`~~, ~~`_TOOL_EXECUTION_ROUTE_VAR`~~, ~~`AbstractTool._policy_route`~~,
  ~~`AbstractTool._execution_route`~~, ~~`ExecutionPolicy.route_for`~~, ~~`ToolManager._execution_route_for`~~,
  ~~`ToolManager._owns_execution_policy`~~ — created by this task
- ~~`current_tool_execution_route()`~~ — do not add a public reader
- ~~`ExecutionPolicy.resolve_for_dispatch()`~~ — never existed
- No `conftest.py` under `packages/ai-parrot/tests/tools/` provides executor fixtures — define them in the new test module

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/tools/abstract.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/tools/executors/policy.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/tools/manager.py", "action": "MODIFY"},
    {"path": "tests/tools/executors/test_execution_policy.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/tools/test_execution_policy_dispatch.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/abstract.py#AbstractTool.execute",
    "sym:packages/ai-parrot/src/parrot/tools/abstract.py#tool_output_guards_scope",
    "sym:packages/ai-parrot/src/parrot/tools/executors/policy.py#ExecutionPolicy.apply_to_tool",
    "sym:packages/ai-parrot/src/parrot/tools/executors/policy.py#ExecutionPolicy.resolve",
    "sym:packages/ai-parrot/src/parrot/tools/executors/policy.py#ExecutionPolicy.match",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.set_execution_policy",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager._apply_execution_policy",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.close_executors",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager._call_tool_execute",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.clone",
    "sym:packages/ai-parrot/src/parrot/tools/scope.py#is_tenant_bound"
  ]
}
```

---

## Implementation Notes

### Pattern to Follow
FEAT-932's `tool_output_guards_scope` (`abstract.py:121-153`) and its use in `_call_tool_execute` (`manager.py:1817`):
module-level ContextVar, `@contextmanager` that sets it and resets with its own token in `finally`, entered in the task that
awaits `tool.execute()`.

### Key Constraints
- Capture the route once, before the body; never read `self.executor` / `self.remote_timeout_seconds` /
  `self.webhook_callback_url` for routing after that point — because a shared instance can be touched by another manager.
- `_execution_route_for` and `_apply_execution_policy` log and never raise: a broken rule must not stop registration or a
  dispatch (spec non-goal: fail-open stays).
- Bind the route to the dispatched instance (`bound[0] is self`): a nested direct `execute()` of another tool must not
  inherit it.
- `black` line length 120; Google-style docstrings; `self.logger` in the manager, module `logger` in `policy.py`.

### References in Codebase
- `packages/ai-parrot/tests/tools/test_tool_output_guards_dispatch.py` — FEAT-932 test style for shared-instance dispatches
- `tests/tools/executors/test_tool_executor_dispatch.py` — recording executor fixture

---

## Implementation Blueprint

### Steps (in order)
1. `abstract.py`: add the route type, ContextVar and scope; `_policy_route`; `_execution_route()`; switch `execute()` to the
   captured `_route` — *why*: the tool reads only the route its caller decided (G2, G3, G5).
2. `policy.py`: add `route_for`, rewrite `apply_to_tool` on top of it, fix the docstrings — *why*: one resolver shared by
   registration and dispatch, with the tenant-bound skip in one place (G4).
3. `manager.py`: ownership flag, `_execution_route_for`, `close_executors`, `_call_tool_execute(route=)`, the dispatch call
   site, `clone()` — *why*: G1 + G2.
4. Update `tests/tools/executors/test_execution_policy.py`, write the new test file, run the Validation Commands, then do
   the mutation check (Agent Instructions) — *why*: the "fails on old code" tests must prove the bug.

### `packages/ai-parrot/src/parrot/tools/abstract.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c -x '        _TOOL_OUTPUT_GUARDS_VAR.reset(token)' abstract.py)
# AFTER — insert below `        _TOOL_OUTPUT_GUARDS_VAR.reset(token)` (verified: abstract.py:153)


class ToolExecutionRoute(NamedTuple):
    """Where one tool call runs: the remote executor and the envelope settings it receives.

    Attributes:
        executor: The executor the call is handed to.
        remote_timeout_seconds: The envelope's ``timeout_seconds``.
        webhook_callback_url: The envelope's ``webhook_callback_url``, or ``None``.
    """

    executor: "AbstractToolExecutor"
    remote_timeout_seconds: int
    webhook_callback_url: Optional[str]


# FEAT-933: per-dispatch execution routing. A ToolManager dispatch resolves the route from ITS
# execution policy and binds ``(tool, route)`` here around one ``tool.execute()``; a ``None``
# route means in-process. The binding names the dispatched instance, so a nested direct
# ``execute()`` of another tool inside the body does not inherit a route chosen for this one.
_TOOL_EXECUTION_ROUTE_VAR: ContextVar[Optional[tuple["AbstractTool", Optional[ToolExecutionRoute]]]] = ContextVar(
    "_parrot_tool_execution_route", default=None
)


@contextmanager
def tool_execution_route_scope(
    tool: "AbstractTool", route: Optional[ToolExecutionRoute]
) -> Generator[Optional[ToolExecutionRoute], None, None]:
    """Bind a dispatch's route decision for ``tool`` around the enclosed ``tool.execute()``.
    # FILL IN: Args/Yields sections like tool_output_guards_scope — bounded by Google-style docstrings
    """
    token = _TOOL_EXECUTION_ROUTE_VAR.set((tool, route))
    try:
        yield route
    finally:
        _TOOL_EXECUTION_ROUTE_VAR.reset(token)
```
```python
# occurrences: 1 (verified: grep -c -x '    _tool_output_pipeline: Optional[Any] = None' abstract.py)
# AFTER — insert below `    _tool_output_pipeline: Optional[Any] = None` (verified: abstract.py:381)
    # FEAT-933: the route ExecutionPolicy.apply_to_tool chose at registration. Only a direct
    # ``execute()`` outside any ToolManager dispatch reads it; a dispatch uses its own manager's
    # route. Never an explicit executor: ``self.executor`` holds only the constructor's ``executor=``.
    _policy_route: Optional["ToolExecutionRoute"] = None
```
```python
# occurrences: 1 (verified: grep -c -x '    def _output_guards(self) -> ToolOutputGuards:' abstract.py)
# BEFORE — insert above `    def _output_guards(self) -> ToolOutputGuards:` (verified: abstract.py:960)
    def _execution_route(self) -> Optional[ToolExecutionRoute]:
        """The route the current call takes (FEAT-933).
        # FILL IN: describe the order (constructor › dispatch decision for this instance › _policy_route) and Returns
        """
        if self.executor is not None:
            return ToolExecutionRoute(self.executor, int(self.remote_timeout_seconds), self.webhook_callback_url)
        bound = _TOOL_EXECUTION_ROUTE_VAR.get()
        if bound is not None and bound[0] is self:
            return bound[1]
        return self._policy_route

# AFTER `        _guards_active = _guards.enable_redaction or (...)` (abstract.py:1076; occurrences: 1)
        # FEAT-933: resolve the execution route ONCE, before the body runs (see _execution_route).
        _route = self._execution_route()
# REPLACE `            if self.auto_open and self.executor is None:` (:1087) with `            if self.auto_open and _route is None:`
#   and update the comment above it (:1081-1086) to name the route instead of `self.executor`
# REPLACE in the remote branch (:1152-1163): `self.executor is not None` → `_route is not None`,
#   `self.remote_timeout_seconds` → `_route.remote_timeout_seconds`, `self.webhook_callback_url` →
#   `_route.webhook_callback_url`, `await self.executor.execute(envelope)` → `await _route.executor.execute(envelope)`
```
**Why**: the instance stops being the carrier of policy routing; `execute()` asks `_execution_route()` once, which honours an
explicit constructor executor first and a direct call's registration fallback last.

### `packages/ai-parrot/src/parrot/tools/executors/policy.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c -x 'from .abstract import AbstractToolExecutor' executors/policy.py)
# AFTER — insert below `from .abstract import AbstractToolExecutor` (verified: policy.py:50)
from ..abstract import ToolExecutionRoute
from ..scope import is_tenant_bound

# REPLACE the whole `apply_to_tool` method (policy.py:223-249, anchor `    def apply_to_tool(self, tool: Any) -> bool:`,
# occurrences: 1) with route_for + apply_to_tool:
    def route_for(self, tool: Any) -> Optional[ToolExecutionRoute]:
        """Return the route for *tool*, or ``None`` when no rule applies to it (FEAT-933).
        # FILL IN: pure w.r.t. tool; tenant-bound skip (scope lives in-process — the predicate behind
        #          execution_gates.refuse_remote_executor); spec overrides; Args/Returns — bounded by spec G4
        """
        matched = self.match(tool)
        if matched is None:
            return None
        rule_key, spec = matched
        if is_tenant_bound(tool):
            logger.debug(
                "ExecutionPolicy: rule %r skipped for tenant-bound tool %r (runs in-process)",
                rule_key,
                getattr(tool, "name", tool),
            )
            return None
        timeout = spec.remote_timeout_seconds
        if timeout is None:
            timeout = getattr(tool, "remote_timeout_seconds", 300)
        webhook = spec.webhook_callback_url
        if webhook is None:
            webhook = getattr(tool, "webhook_callback_url", None)
        return ToolExecutionRoute(self.resolve(tool), int(timeout), webhook)

    def apply_to_tool(self, tool: Any) -> bool:
        """Store the policy's route for *tool* as its direct-call fallback (FEAT-933).
        # FILL IN: ToolManager calls this at registration; only direct execute() reads tool._policy_route;
        #          never writes executor/remote_timeout_seconds/webhook_callback_url; Returns — bounded by spec G5
        """
        if getattr(tool, "executor", None) is not None or getattr(tool, "_policy_route", None) is not None:
            return False
        matched = self.match(tool)
        if matched is None:
            return False
        if is_tenant_bound(tool):
            logger.warning(
                "ExecutionPolicy: rule %r not applied to tenant-bound tool %r: a tenant-bound tool never runs on a "
                "remote executor, it runs in-process",
                matched[0],
                getattr(tool, "name", tool),
            )
            return False
        route = self.route_for(tool)
        tool._policy_route = route
        logger.debug(
            "ExecutionPolicy: tool %r routed via rule %r → %s",
            getattr(tool, "name", tool),
            matched[0],
            type(route.executor).__name__,
        )
        return True
# FILL IN: module docstring (:37-38) and class docstring (:150-152): routing is resolved per dispatch by ToolManager;
#          apply_to_tool keeps only the direct-call fallback; tenant-bound tools are never routed
```
**Why**: `route_for` is the single resolver (registration and dispatch); `apply_to_tool` keeps its name and its "explicit
executor wins / first match wins" contract but no longer touches public instance attributes.

### `packages/ai-parrot/src/parrot/tools/manager.py` (MODIFY)
```python
# imports (manager.py:11-17, anchor `from .abstract import (`, occurrences: 1): add ToolExecutionRoute and
#   tool_execution_route_scope to the parenthesized list (keep alphabetical-ish order as written)

# AFTER `        self._execution_policy = None` (manager.py:413, occurrences: 1) — BEFORE the set_execution_policy call:
        # FEAT-933: only the manager that set the policy closes its executors (a clone shares it by reference)
        self._owns_execution_policy = False

# set_execution_policy (:475): AFTER `        self._execution_policy = policy` add `        self._owns_execution_policy = True`
# FILL IN: set_execution_policy + _apply_execution_policy docstrings — registration stores the direct-call fallback
#          (apply_to_tool); dispatches resolve per call (_execution_route_for)

# BEFORE `    async def close_executors(self) -> None:` (manager.py:550, occurrences: 1):
    def _execution_route_for(self, tool: Any) -> Optional[ToolExecutionRoute]:
        """This manager's execution route for one dispatch of *tool* (FEAT-933).
        # FILL IN: resolved per call, never read from the shared instance; None cases (no policy, non-AbstractTool,
        #          constructor executor, tenant-bound, failing rule — logged, never raised)
        """
        if self._execution_policy is None or not isinstance(tool, AbstractTool) or tool.executor is not None:
            return None
        try:
            return self._execution_policy.route_for(tool)
        except Exception as e:  # noqa: BLE001
            self.logger.error("Error resolving execution policy for tool %r: %s", getattr(tool, "name", tool), e)
            return None

# close_executors body: `if self._execution_policy is not None and self._owns_execution_policy:`; docstring: no-op on a clone

# _call_tool_execute (:1791): add keyword-only `route: Optional[ToolExecutionRoute] = None` after `guards`; body:
        with tool_execution_route_scope(tool, route):
            with tool_output_guards_scope(guards) if guards is not None else nullcontext():
                ...  # the existing approved / not-approved body, re-indented one level
# FILL IN: docstring Args entry for `route` (None = in-process for this dispatch)

# AFTER `                output_guards = self._output_guards_for(tool)` (:2263, occurrences: 1):
                # FEAT-933: likewise this manager's execution-policy route, resolved per call and bound to this
                # instance around `tool.execute()`; `None` runs it in-process, whatever another manager chose
                execution_route = self._execution_route_for(tool)
# REPLACE the lambda (:2318, occurrences: 1) with:
                    lambda: self._call_tool_execute(
                        tool, exec_kwargs, parameters, approved, guards=output_guards, route=execution_route
                    ),

# AFTER `        new_tm._tool_output_pipeline = self._tool_output_pipeline` (:3026, occurrences: 1):
        # FEAT-933: and for the execution policy — toolkits registered into the clone (FEAT-593 overrides) and every
        # dispatch through it follow the bot's routing; shared by reference, not owned (close_executors is a no-op here)
        new_tm._execution_policy = self._execution_policy
# FILL IN: clone() docstring "Carried by reference" list (:2990-2994): add ``_execution_policy`` (FEAT-933)
```
**Why**: the manager is the only place that knows which policy governs a dispatch, so it resolves the route and hands it to
the tool for that one call; the clone shares the bot's policy without taking over its lifecycle.

### `tests/tools/executors/test_execution_policy.py` (MODIFY)
```python
# occurrences: 1 each (verified: grep -c '^def test_apply_to_tool_sets_executor_and_overrides' etc.)
# test_apply_to_tool_sets_executor_and_overrides (:134): assert tool.executor is None,
#   type(tool._policy_route.executor).__name__ == "ClosableExecutor", tool._policy_route.remote_timeout_seconds == 42,
#   tool._policy_route.webhook_callback_url == "https://cb.example/hook", tool.remote_timeout_seconds == 300
# test_explicit_executor_wins_over_policy (:152): unchanged (add `assert tool._policy_route is None`)
# test_tool_manager_applies_policy_at_registration (:180): read the executor from tool._policy_route.executor;
#   direct `await tool.execute(msg="hi")` still returns "from-closable" (G5); close_executors closes it
# test_tool_manager_set_policy_applies_to_registered_tools (:200): tool._policy_route is None before, set after
# test_tool_manager_applies_policy_to_toolkits (:213): ids/types from t._policy_route.executor
```
**Why**: these tests pinned the old public-attribute stamp; the behavior they protect (registration routes direct calls,
one executor per rule, explicit wins) is kept.

### `packages/ai-parrot/tests/tools/test_execution_policy_dispatch.py` (CREATE)
```python
"""FEAT-933: execution-policy routing is resolved per dispatch, carried by clone(), and never reaches tenant-bound tools."""
from __future__ import annotations

import pytest
from pydantic import Field

from parrot.tools.abstract import AbstractTool, AbstractToolArgsSchema, ToolResult
from parrot.tools.executors.abstract import AbstractToolExecutor
from parrot.tools.executors.policy import ExecutionPolicy
from parrot.tools.manager import ToolManager
from parrot.tools.toolkit import AbstractToolkit


class _EchoArgs(AbstractToolArgsSchema):
    msg: str = Field(..., description="Message to echo back")


class _EchoTool(AbstractTool):
    """Echo tool: in-process result is ``echo:<msg>``."""

    name = "echo_tool"
    description = "Echo back a message."
    args_schema = _EchoArgs

    async def _execute(self, **kwargs) -> ToolResult:
        return ToolResult(success=True, status="success", result=f"echo:{kwargs.get('msg', '')}")


class _TenantEchoTool(_EchoTool):
    """Tenant-bound variant (never executed here: it would need a tool scope)."""

    name = "tenant_echo"
    tenant_bound = True


class _Recorder(AbstractToolExecutor):
    """Records envelopes; answers ``<tag>``."""

    def __init__(self, tag: str) -> None:
        self.tag, self.envelopes, self.closed = tag, [], False

    async def execute(self, envelope) -> ToolResult:
        self.envelopes.append(envelope)
        return ToolResult(status="success", result=self.tag)

    async def close(self) -> None:
        self.closed = True


def _policy(rules: dict) -> ExecutionPolicy:
    return ExecutionPolicy.model_validate({"rules": rules})

# FILL IN: a small AbstractToolkit (plain + tenant-bound subclass) for the toolkit tests
# FILL IN: the 12 tests of the Test Specification below — bounded by AC-1..AC-8; the result of
#          `ToolManager.execute_tool(name, params)` is the tool's `result` payload (check the return shape first)
```
**Why**: self-contained fixtures (no repo-root `tests.` import path) so the file runs under CI's package test job.

### FILL IN checklist
- [ ] `abstract.py::tool_execution_route_scope` / `_execution_route` docstrings — bounded by Google style
- [ ] `abstract.py::execute` comment above the `auto_open` gate — names the route, not `self.executor`
- [ ] `policy.py` module/class/method docstrings — bounded by spec G2/G4/G5
- [ ] `manager.py` docstrings (`set_execution_policy`, `_apply_execution_policy`, `_execution_route_for`, `close_executors`,
      `_call_tool_execute`, `clone`) — bounded by spec G1/G2
- [ ] new test module: toolkit fixtures + 12 tests — bounded by the Test Specification and AC-1..AC-8

---

## Acceptance Criteria

- [ ] AC-1: `clone()` carries `_execution_policy` by reference; a toolkit registered into a clone dispatches through the policy.
- [ ] AC-2: `close_executors()` on a clone leaves the shared policy open; the owner's closes it.
- [ ] AC-3: no `ToolManager` path writes `executor` / `remote_timeout_seconds` / `webhook_callback_url` onto a tool instance.
- [ ] AC-4: a dispatch uses only the dispatching manager's policy; a manager without a matching rule runs the tool in-process.
- [ ] AC-5: a constructor `executor=` wins in every path; a direct `execute()` outside a dispatch keeps the registration route.
- [ ] AC-6: the route binding is per instance and reset after every dispatch, including one whose tool raises.
- [ ] AC-7: the policy never routes a tenant-bound tool (dispatch and registration); registration logs a warning naming the rule.
- [ ] AC-8: tests marked "fails on old code" fail against `origin/dev`'s `abstract.py` / `policy.py` / `manager.py`.
- [ ] `ruff check` reports nothing new on the changed files; `black --check` adds no hunks beyond those at base.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/tools/test_execution_policy_dispatch.py -q`
- `pytest tests/tools/executors/test_execution_policy.py tests/tools/executors/test_tool_executor_dispatch.py tests/tools/executors/test_agent_tool_envelope.py tests/tools/executors/test_envelope.py -q`
- `pytest packages/ai-parrot/tests/tools/test_tool_connection_lifecycle.py packages/ai-parrot/tests/tools/test_tool_output_guards_dispatch.py packages/ai-parrot/tests/tools/test_toolmanager_full_result.py packages/ai-parrot/tests/tools/test_request_tool_enforcement.py -q`
- `pytest packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py -q`

Run from the worktree root with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src`.

---

## Test Specification

`packages/ai-parrot/tests/tools/test_execution_policy_dispatch.py`:

| Test | Fails on old code? | Asserts |
|---|---|---|
| `test_clone_carries_execution_policy` | yes | `clone().execution_policy is tm.execution_policy` |
| `test_override_toolkit_in_clone_is_routed` | yes | toolkit registered only into the clone → `clone.execute_tool` reaches the recorder |
| `test_clone_close_executors_leaves_shared_policy_open` | yes (old clone has no policy; assert the shared one is open after the clone closes, closed after the owner closes) | spy on `ExecutionPolicy.close` or a registry-built executor |
| `test_dispatch_uses_dispatching_managers_policy` | yes | one instance, managers A (→X) and B (→Y): each dispatch reaches its own recorder |
| `test_dispatch_through_manager_without_matching_rule_runs_in_process` | yes | stamped by A, dispatched by B (no policy): `echo:` result, X has no envelope |
| `test_policy_never_writes_public_routing_attributes` | yes | `tool.executor is None`, constructor timeout/webhook kept; envelope carries the rule's overrides |
| `test_constructor_executor_wins_over_dispatch_policy` | no (G3 guard) | `executor=mine` reaches `mine` through a manager routing it elsewhere |
| `test_direct_execute_uses_registration_fallback` | no (G5 guard) | direct `execute()` after registration in a policy manager reaches the policy's executor |
| `test_route_scope_is_bound_to_the_dispatched_instance` | n/a (new API) | inside `tool_execution_route_scope(other, route)`, `tool.execute()` runs in-process |
| `test_route_scope_is_reset_after_dispatch` | n/a (new API) | after B's dispatch (returning, and raising), a direct call uses A's fallback again |
| `test_tenant_bound_tool_is_never_routed` | yes | `"*"` rule: `route_for` None, `apply_to_tool` False + warning (`caplog`), `_execution_route_for` None |
| `test_tenant_bound_toolkit_tools_are_never_routed` | yes | toolkit-name rule over a tenant-bound toolkit: `route_for` None for its tools |

Import names that do not exist on old code (`tool_execution_route_scope`) inside the test that needs them, and guard
`route_for` / `_execution_route_for` calls the same way, so the rest of the file still collects for the mutation check.

---

## Agent Instructions

1. Work in the FEAT-933 worktree only; run tests from its root with the `PYTHONPATH` above.
2. Verify the Codebase Contract first (`grep -c` every anchor); stop and report drift.
3. Implement exactly the Scope; keep `_prepare_request_tool`, rule matching and fail-open behavior unchanged.
4. Mutation check: copy `origin/dev`'s `abstract.py` / `executors/policy.py` / `manager.py` over the worktree files
   temporarily, run the new test file, record which tests fail, and restore.
5. `ruff check` the changed files; `black --check` must not report hunks beyond those at base.
6. Commit code: `fix(executors-policy-fixes): TASK-5857 — per-dispatch execution-policy routing`.
7. Close with `scripts/sdd/close_task.sh TASK-5857 executors-policy-fixes verified`, fill in the Completion Note, commit the
   SDD state.

---

## Completion Note

**Completed by**: agent:sdd-fix:fda49a91 (Claude Code, Opus 5.5, `/sdd-fix issue:3c281eae1bbd`)
**Date**: 2026-12-02
**Implementing commit**: `7b0ae9c75b` on `feat-FEAT-933-executors-policy-fixes`

**Notes**:
- `parrot/tools/abstract.py`: new `ToolExecutionRoute` NamedTuple, `_TOOL_EXECUTION_ROUTE_VAR` + `tool_execution_route_scope(tool, route)` (binding names the dispatched instance), `AbstractTool._policy_route` fallback and `_execution_route()` (constructor `executor=` → bound dispatch route for this instance → `_policy_route`). `execute()` resolves the route once; the `auto_open` skip and the envelope's timeout/webhook now come from the route.
- `parrot/tools/executors/policy.py`: `route_for(tool)` (no writes; tenant-bound → `None`, debug log), `_executor_for()` shared with `resolve()`; `apply_to_tool()` stores only `tool._policy_route` (first policy wins, constructor executor left alone) and logs a WARNING naming the rule for a tenant-bound tool.
- `parrot/tools/manager.py`: `_owns_execution_policy` (set by `set_execution_policy`, False on a clone) gates `close_executors()`; `_execution_route_for(tool)` resolves per dispatch (errors logged, never raised); `_call_tool_execute(..., route=)` wraps `execute()` in `tool_execution_route_scope`; `clone()` copies `_execution_policy` by reference.
- Tests: new `packages/ai-parrot/tests/tools/test_execution_policy_dispatch.py` (12); the four registration-stamping assertions in `tests/tools/executors/test_execution_policy.py` now assert `_policy_route` and untouched public attributes.

**Validation** (worktree root, `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src`, import probe confirmed the worktree's `policy.py`):
- the four Validation Commands: 12 + 36 + 85 + 6 passed; all of `tests/tools/executors/` 69 passed.
- AC-8, run from a `parrot sdd worktree baseline` tree at `origin/dev` (`ec060b6314`): the 8 "yes" tests and the 2 new-API tests fail, the 2 guards (`test_constructor_executor_wins_over_dispatch_policy`, `test_direct_execute_uses_registration_fallback`) pass. Note: running the test file from the feature worktree with `PYTHONPATH` pointed at the baseline still imports the worktree's sources (the repo's pytest config wins), so the file must be copied into the baseline tree to test old code.
- `ruff check`: clean on all five files. `black --check`: `policy.py` (4 hunks) and `test_execution_policy.py` (3 hunks) have the same hunks at base; no new ones.

**Deviations from spec**: none
