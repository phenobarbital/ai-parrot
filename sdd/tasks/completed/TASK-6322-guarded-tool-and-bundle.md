# TASK-6322: Guarded tools I — PolicyGuardedTool and OntologyToolBundle

**Feature**: FEAT-1007 — OntologyAgent declarativo
**Spec**: `sdd/specs/declarative-ontology-agent.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 4 (first half; TASK-6323 adds the builder to the same file). The example's
`PolicyGuardedTool` (agents/ontology_agent_support/tools.py:71) and `OntologyToolBundle` (:116) move
to core **with the review corrections** of spec rev 0.7 (§9 rows 2 and 3, Decision
`governed-tools-per-turn`):

- the wrapper must keep every framework gate of the inner tool (permissions, credential broker,
  confirmation metadata, server-managed/tenant parameters, tool-output guard) and refuse write tools
  and remote execution routes, because a remote executor would bypass the local guard;
- the bundle must release resources through `ToolManager.cleanup_toolkits()` on the managers that
  own the **original** `ToolkitTool`s (the example's loop never called `_close`), and must finish
  releasing before a turn cancellation propagates (the example's bare `asyncio.shield` returned
  early).

M4 is **not delegation-eligible** (spec §3): guard composition and gate preservation are
security-relevant. Do not copy the example's classes unchanged (spec §7 Patterns).

---

## Scope

**Ladder**: R3 · adapts `PolicyGuardedTool` / `OntologyToolBundle` (agents/ontology_agent_support/tools.py:71, :116); reuses `AbstractTool` (tools/abstract.py:423), `ToolManager.cleanup_toolkits` (tools/manager.py:3184), `effective_access` (tools/toolkit.py:221) · est. ~330 LOC for all of M4 (this half ~170)

- Create `packages/ai-parrot/src/parrot/knowledge/ontology/guarded_tools.py` with: the `Guard`
  type alias, `SourceUnavailable`, `PolicyGuardedTool`, `OntologyToolBundle`.
- Create `packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py` with the wrapper and
  bundle tests listed below.

**NOT in scope**: `ToolBuildRequest`, `ToolkitFactory`, `GuardFactory`, `OntologyToolBuilder` and
the declarative guard builders (TASK-6323 appends them to the same two files); any agent wiring.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/ontology/guarded_tools.py` | CREATE | `Guard`, `SourceUnavailable`, `PolicyGuardedTool`, `OntologyToolBundle` |
| `packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py` | CREATE | wrapper and bundle tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.tools.abstract import AbstractTool                     # tools/abstract.py:423
from parrot.tools.toolkit import AbstractToolkit, ToolkitTool, effective_access  # toolkit.py:232, :39, :221
from parrot.tools.manager import ToolManager                       # tools/manager.py:303
```

### Existing Signatures to Use
```python
# tools/abstract.py
class AbstractTool(EventEmitterMixin, ABC):                        # :423
    name: str = None; description: str = None
    args_schema: Type[BaseModel] = AbstractToolArgsSchema          # :440
    return_direct: bool = False
    routing_meta: Dict = None                                      # :442 — per instance in __init__ (:561-562)
    credential_provider: Optional[str] = None                      # :447
    enable_redaction: bool = False                                 # :454
    _tool_output_pipeline: Optional[Any] = None                    # :463 — tool-output guard config
    def __init__(self, name=None, description=None, output_dir=None, base_url=None, static_dir=None,
                 routing_meta=None, executor=None, webhook_callback_url=None,
                 remote_timeout_seconds: int = 300, **kwargs)      # :524; sets self.executor (:566)
    @property
    def _current_pctx(self) -> Optional[Any]                       # :511 (setter :516)
    async def _execute(self, **kwargs) -> Any                      # :771 (abstract)
    def _execution_route(self) -> Optional[ToolExecutionRoute]     # :1062 — executor, else bound dispatch route, else _policy_route
    async def execute(self, *args, **kwargs) -> ToolResult         # :1120 — permission/credential/schema/events/normalization
# tools/execution_gates.py:155 reads getattr(tool, "_required_permissions", set())
# tools/execution_gates.py:35  server_param_owner(tool) uses tool.bound_method.__self__  -> keep bound_method

# tools/toolkit.py
class ToolkitTool(AbstractTool):                                   # :39; self.bound_method (:57)
    async def _execute(self, **kwargs) -> Any                      # :144 — _ensure_open, _pre_execute/_post_execute hooks
def effective_access(cls: type, method_name: str) -> Optional[str] # :221 — "read" | "write" | None
class AbstractToolkit:                                             # :232
    async def cleanup(self) -> None                                # :427 — optional no-op, does NOT call _close
    async def _close(self) -> None                                 # :451 — resets _opened
# _generate_tools sets tool._method_name (:636) and tool._from_prefixed_toolkit (:637)
# _create_tool_from_method copies _required_permissions (:735-736), credential_provider (:740),
#   routing_meta["requires_confirmation"] (:747-749) and routing_meta["access"] (:752-754)

# tools/manager.py
class ToolManager(MCPToolManagerMixin):                            # :303
    def __init__(self, logger=None, debug=False, include_search_tool: bool = False, resolver=None, execution_policy=None)  # :313
    def add_tool(self, tool, name=None) -> None                    # :931
    async def cleanup_toolkits(self) -> None                       # :3184 — finds parents via ToolkitTool.bound_method.__self__
    #   (:3213), calls _close when _opened and force-resets _opened (:3230-3240), then cleanup()/stop()
```

### Does NOT Exist
- ~~`PolicyGuardedTool` / `OntologyToolBundle` in core~~ — only in `agents/ontology_agent_support/tools.py` today; this task creates the core versions (do not import the example's)
- ~~`AbstractTool.access`~~ as a guaranteed attribute — read it with `getattr(inner, "access", None)`
- ~~`AbstractTool._required_permissions`~~ as a class attribute — it exists only on tools whose method was decorated; copy with `getattr`/`hasattr`
- ~~`input_schema`~~ on core tools — copy only `if hasattr(inner, "input_schema")`
- ~~a toolkit `close()` method~~ — do not call `cleanup()`/`close()` yourself; `cleanup_toolkits()` owns the lifecycle

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/ontology/guarded_tools.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/abstract.py#AbstractTool",
    "sym:packages/ai-parrot/src/parrot/tools/abstract.py#AbstractTool.execute",
    "sym:packages/ai-parrot/src/parrot/tools/abstract.py#AbstractTool._execution_route",
    "sym:packages/ai-parrot/src/parrot/tools/toolkit.py#ToolkitTool",
    "sym:packages/ai-parrot/src/parrot/tools/toolkit.py#effective_access",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.cleanup_toolkits"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `AbstractTool.execute` runs once — on the wrapper. `_execute` runs the ontology guards, then
  `await inner._execute(**kwargs)`; never call `inner.execute` (double gates, double events).
- Every guard runs **before** the inner tool (AC8). A guard raises `PermissionError` (deny) or
  `ValueError` (malformed argument).
- Write detection: reject when any of `getattr(inner, "access", None)`, `inner.routing_meta.get("access")`
  or `effective_access(type(owner), inner._method_name)` (owner = `inner.bound_method.__self__`) is
  `"write"`. Never relabel a write as read.
- Remote routes: reject at construction when `inner.executor is not None` (or the inner tool's
  `_execution_route()` is not `None`); the wrapper's `_execution_route` raises `ValueError` for any
  non-`None` route — this hook already runs before execution inside `AbstractTool.execute`.
- `OntologyToolBundle.cleanup` — strong reference to one cleanup task; `asyncio.shield` it; if the
  caller is cancelled while awaiting, keep awaiting the **same** task (also across repeated
  cancellation) until release attempts finish, then re-raise `CancelledError`. Ordinary per-manager
  errors are logged (type name) and isolated; every manager is attempted; concurrent callers join
  the same task; nothing is closed twice; resource references are cleared after cleanup finishes.

---

## Implementation Blueprint

### Steps (in order)
1. Write the module below — *why*: the four symbols are fixed by the spec skeleton.
2. Fill the metadata copy in `PolicyGuardedTool.__init__` — *why*: AC37 gate preservation.
3. Fill `_execute` with pctx forwarding and `finally` reset — *why*: task-local identity reaches the inner tool only for this call.
4. Fill `OntologyToolBundle.cleanup` cancellation protocol — *why*: AC13.
5. Write the tests — real `AbstractToolkit` subclasses with `auto_open`/`_close` and a `ToolManager` — *why*: AC37 must be proven through `execute()`/`ToolManager`, not only `_execute`.

### `packages/ai-parrot/src/parrot/knowledge/ontology/guarded_tools.py` (CREATE)
```python
"""Request-local, policy-guarded tools for governed ontology agents (FEAT-1007 M4)."""

from __future__ import annotations

import asyncio
import copy
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from parrot.tools.abstract import AbstractTool
from parrot.tools.toolkit import AbstractToolkit, effective_access
from parrot.tools.manager import ToolManager

logger = logging.getLogger(__name__)

Guard = Callable[[dict[str, Any]], None]
"""Raises PermissionError to deny a call, ValueError for a malformed argument."""


class SourceUnavailable(RuntimeError):
    """Raised by a toolkit factory; ``str(exc)`` is a safe, user-visible reason."""


class PolicyGuardedTool(AbstractTool):
    """Wrap a local read-only tool; run ontology guards before it; keep its framework gates."""

    def __init__(self, inner: AbstractTool, guards: Sequence[Guard] = (), *, policy_note: str | None = None) -> None:
        """Copy the inner tool's identity and gate metadata; append ``Ontology policy: <note>``.

        Raises:
            ValueError: When the inner tool is a known write tool or has a remote execution route.
        """
        description = inner.description or f"Tool: {inner.name}"
        if policy_note:
            description = f"{description}\n\nOntology policy: {policy_note}"
        super().__init__(name=inner.name, description=description)
        # FILL IN: write-access rejection (Key Constraints) — AC37
        # FILL IN: remote-route rejection at construction (Key Constraints) — AC37
        self._inner = inner
        self._guards = tuple(guards)
        self.args_schema = inner.args_schema
        if hasattr(inner, "input_schema"):
            self.input_schema = inner.input_schema
        self.return_direct = getattr(inner, "return_direct", False)
        # FILL IN: copy bound_method, _method_name, _from_prefixed_toolkit, _required_permissions
        #          (when present), credential_provider, enable_redaction, _tool_output_pipeline, and an
        #          independent copy.deepcopy(inner.routing_meta or {}) — AC37
        #          (`bound_method` lets server_param_owner find the toolkit owner)

    def get_schema(self) -> dict[str, Any]:
        """Inner schema with this wrapper's name and policy-annotated description."""
        schema = dict(self._inner.get_schema())
        schema["name"] = self.name
        schema["description"] = self.description
        return schema

    def _execution_route(self) -> Any:
        """Delegate to super; raise ValueError for any non-None route (local-only execution)."""
        route = super()._execution_route()
        if route is not None:
            raise ValueError(f"Tool {self.name!r} is ontology-guarded and must execute in-process")
        return route

    async def _execute(self, **kwargs: Any) -> Any:
        """Run every guard, then the inner tool with this call's permission context."""
        for guard in self._guards:
            guard(kwargs)
        # FILL IN: forward self._current_pctx to self._inner._current_pctx; await self._inner._execute(**kwargs);
        #          reset the inner context to None in finally — bounded by spec M4 skeleton
        raise NotImplementedError


@dataclass
class OntologyToolBundle:
    """Tools of one turn plus the resources that own them."""

    tools: list[AbstractTool] = field(default_factory=list)
    toolkits: list[AbstractToolkit] = field(default_factory=list)
    local_managers: list[ToolManager] = field(default_factory=list)
    source_status: dict[str, str] = field(default_factory=dict)   # group -> 'available' | 'overview_only' | 'unavailable: <reason>'
    authorized_tool_names: list[str] = field(default_factory=list)
    _cleanup_task: asyncio.Task[None] | None = field(default=None, init=False, repr=False)

    async def cleanup(self) -> None:
        """Idempotently release every distinct owning manager via ``cleanup_toolkits()``.

        Cancellation of the caller propagates only after release attempts finish.
        """
        if self._cleanup_task is None:
            self._cleanup_task = asyncio.get_running_loop().create_task(self._release())
        task = self._cleanup_task
        # FILL IN: await asyncio.shield(task); on CancelledError keep awaiting the same task in a loop
        #          (repeat on further cancellation), then re-raise CancelledError — AC13
        raise NotImplementedError

    async def _release(self) -> None:
        """Run cleanup_toolkits() once per distinct manager; log and isolate ordinary errors."""
        # FILL IN: dedupe managers by id(); for each: try await manager.cleanup_toolkits()
        #          except Exception: logger.warning("...%s", type(exc).__name__); finally clear
        #          tools/toolkits/local_managers lists — AC13
        raise NotImplementedError
```
**Why this shape**: constructor and `_execution_route` signatures are fixed by the spec skeleton.
`_cleanup_task` / `_release` are private. The bundle no longer calls `toolkit.cleanup()` / `close()`
directly: `cleanup_toolkits()` already calls `_close` (resetting `_opened`) and then `cleanup()`,
and the builder (TASK-6323) guarantees each toolkit has exactly one owning manager.

### `packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py` (CREATE)
```python
"""FEAT-1007 M4: guarded tools (wrapper and bundle; the builder tests are added by TASK-6323)."""

from __future__ import annotations

import asyncio

import pytest

from parrot.knowledge.ontology.guarded_tools import OntologyToolBundle, PolicyGuardedTool, SourceUnavailable
from parrot.tools.manager import ToolManager
from parrot.tools.toolkit import AbstractToolkit


class _RecordingToolkit(AbstractToolkit):
    """Read-only toolkit double: records calls; auto_open with a counting _close."""
    # FILL IN: two async read methods (e.g. lookup(name: str), rows(max_results: int | None = None)),
    #          auto_open = True, _open/_close counters, a no-op inherited cleanup()


def test_guarded_tool_keeps_name_and_schema() -> None: ...                         # FILL IN
async def test_guarded_tool_preserves_execution_gates() -> None: ...                # FILL IN: through execute()/ToolManager: required permissions, credential_provider, confirmation meta, server-managed params, output guard
def test_guarded_tool_rejects_write_and_remote_execution() -> None: ...             # FILL IN: write access, executor at construction, later bound remote route
async def test_guard_denial_happens_before_inner_tool() -> None: ...                # FILL IN: AC8
async def test_bundle_cleanup_survives_errors_and_cancel() -> None: ...             # FILL IN
async def test_bundle_cleanup_uses_original_toolkit_tools() -> None: ...            # FILL IN: _close called and _opened reset with inherited no-op cleanup
async def test_bundle_cleanup_repeated_cancellation_and_idempotence() -> None: ...  # FILL IN: cancel twice during cleanup; one task completes; no double close
```

### FILL IN checklist
- [ ] write/remote rejection and metadata copy in `PolicyGuardedTool.__init__`; bounded by AC37
- [ ] `PolicyGuardedTool._execute` pctx forwarding; bounded by spec M4 skeleton
- [ ] `OntologyToolBundle.cleanup` / `_release`; bounded by AC13
- [ ] `_RecordingToolkit` and seven tests with real bodies

---

## Acceptance Criteria

- [ ] AC8: every guard denial happens before the inner tool runs.
- [ ] AC13 (bundle half): resources are released through owning ToolManagers on success, failure and cancellation, including lazy `_close`; cancellation propagates only after all release attempts finish, even if it arrives during cleanup.
- [ ] AC37: guarded wrappers retain permission, credential, confirmation, tenant/server-parameter and output-guard contracts; known write tools and remote execution routes are rejected before execution.
- [ ] AC21: `guarded_tools.py` imports neither `sqlite_store` nor `graph_store`.
- [ ] `ruff check` clean.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py -q`

---

## Test Specification

See the CREATE block above (spec §4, M4 wrapper and bundle rows).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug declarative-ontology-agent --feature-id FEAT-1007`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in `sdd/tasks/index/declarative-ontology-agent.json`
4. **Verify the Codebase Contract** before writing any code; update it first if anything moved
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that index file
6. **Implement** from the Implementation Blueprint; complete every `# FILL IN:`; never change a fixed signature or path
7. **Verify** all acceptance criteria — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the files this task lists
9. **Close the task** with `parrot sdd task close TASK-6322 declarative-ontology-agent verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6322
- Feature: declarative-ontology-agent
- Implementation SHA: fedf2455dab8ac322587d5f2770e197f75c9f89c
- Closed at (UTC): 2026-12-10T23:57:35+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 469s · Tokens: n/a |
