# TASK-5840: ToolManager request-local tool lookup on the enforced path

**Feature**: FEAT-931 — PandasAgent Latency Reduction & Optional DatasetManager Router
**Spec**: `sdd/specs/pandas-agent-latency-and-dataset-router.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §2 "Enforced request-tool dispatch" (Module 1, ledger issue `cd8434a8bd04`). Today a tool passed per
call (`ask(tools=[...])`) is executed by the Google client with a direct `tool.execute()`, bypassing every
ToolManager guard. This task gives `ToolManager.execute_tool()` an optional request-local mapping so a
request-only tool runs through the SAME enforcement path as a registered one — without ever being registered.

---

## Scope

- Add keyword-only `request_tools: Optional[Mapping[str, Any]] = None` to `ToolManager.execute_tool()` and
  `ToolManager._execute_tool_impl()`; forward it from the public wrapper on both call sites.
- Resolve the tool from that mapping first, then the persistent registry. Validate that each mapping key equals
  its tool's `name`. An empty/`None` mapping means "no overlay".
- Give a request-only tool the registration-time policy a registered tool gets (redaction flag, TOOL_OUTPUT
  pipeline reference, execution policy) without writing to `self._tools`.
- Write manager-level tests in a new `test_request_tool_enforcement.py`.

**NOT in scope**: `AbstractClient` forwarding and the ContextVar (TASK-5841); any Google client change
(TASK-5842); cloning or swapping the manager per request (forbidden by the spec).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/manager.py` | MODIFY | `request_tools` parameter, resolution + policy helpers |
| `packages/ai-parrot/tests/tools/test_request_tool_enforcement.py` | CREATE | Manager-level enforcement parity tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.tools.manager import ToolManager, ToolDefinition  # verified: packages/ai-parrot/src/parrot/tools/manager.py:293,35
from parrot.tools.abstract import AbstractTool, ToolResult  # verified: imported at packages/ai-parrot/src/parrot/clients/base.py:55
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/tools/manager.py
from typing import Dict, List, Any, Optional, Set, Union, Callable, TYPE_CHECKING  # line 2 (no Mapping yet)

class ToolManager(MCPToolManagerMixin):  # line 293
    self._tool_output_pipeline: Optional[Any] = None  # line 356 (plain attribute)
    self._tool_call_pipeline: Optional[Any] = None    # line 365 (plain attribute; needs .has_guardrails and async .run())
    def set_resolver(self, resolver) -> None: ...            # line 447
    def _apply_execution_policy(self, tool: Any) -> None: ...  # line 487
    async def close_executors(self) -> None: ...             # line 506
    def set_grant_guard(self, guard) -> None: ...            # line 532
    def set_confirmation_guard(self, guard) -> None: ...     # line 559
    def add_tool(self, tool, name: Optional[str] = None) -> None: ...  # line 831 — stamps enable_redaction,
        # tool._tool_output_pipeline, calls _warn_if_inert_grant (ToolDefinition) and _apply_execution_policy
    def _warn_if_inert_grant(self, tool: ToolDefinition) -> None: ...  # line 1003
    def set_invocation_observer(self, observer: Optional[Any]) -> None: ...  # line 1669
    async def execute_tool(self, tool_name: str, parameters: Dict[str, Any],
                           permission_context: Optional["PermissionContext"] = None, *,
                           return_tool_result: bool = False) -> Any: ...  # line 1814
    async def _execute_tool_impl(self, tool_name: str, parameters: Dict[str, Any],
                                 permission_context: Optional["PermissionContext"] = None, *,
                                 return_tool_result: bool = False,
                                 observation: Optional["_Observation"] = None) -> Any: ...  # line 1875
    # inside _execute_tool_impl, the ONLY registry reads are lines 1931 and 1939:
    #   if tool_name not in self._tools:
    #       return ToolResult(success=False, status="not_found", error=f"Tool '{tool_name}' not found", result=None)
    #   ...
    #       tool = self._tools[tool_name]
```

### Does NOT Exist
- ~~`ToolManager.execute_tool(request_tools=...)`~~ — created by this task.
- ~~`ToolManager._resolve_execution_tool` / `_validate_request_tools` / `_prepare_request_tool`~~ — created by this task.
- ~~`ToolManager.set_tool_call_pipeline()`~~ — no setter; tests assign `manager._tool_call_pipeline` directly.
- ~~`ToolManager.clone_for_request()`~~ — never clone or swap the manager per request.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/tools/manager.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/tools/test_request_tool_enforcement.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.execute_tool",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager._execute_tool_impl",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.add_tool",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager._apply_execution_policy"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `self._tools` is never written by this path — assert it in tests (`dict(manager._tools)` before/after).
- After lookup, the body of `_execute_tool_impl` runs unchanged and exactly once: guardrail → grant →
  confirmation → resolver → broker → execution → output handling. Do not add a second dispatch branch.
- Existing callers pass no `request_tools`; their behaviour must be byte-for-byte unchanged.

### References in Codebase
- `packages/ai-parrot/tests/test_toolmanager_confirmation.py` — how to install a confirmation guard in tests.
- `packages/ai-parrot/tests/tools/test_toolmanager_full_result.py` — `return_tool_result=True` envelope assertions.

---

## Implementation Blueprint

### Steps (in order)
1. Add `Mapping` to the typing import — *why*: the new parameter is typed as a read-only mapping.
2. Add the three helpers after `_apply_execution_policy` — *why*: keep lookup, validation and policy stamping in one place.
3. Add `request_tools` to `execute_tool` and forward it on BOTH `_execute_tool_impl` calls — *why*: the observer branch must see the same overlay.
4. Replace the two registry reads in `_execute_tool_impl` with the resolved tool — *why*: every guard below then applies to request-only tools too.
5. Write the tests.

### `packages/ai-parrot/src/parrot/tools/manager.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c -F 'from typing import Dict, List, Any, Optional, Set, Union, Callable, TYPE_CHECKING' packages/ai-parrot/src/parrot/tools/manager.py)
# REPLACE that line (manager.py:2) with:
from typing import Dict, List, Any, Mapping, Optional, Set, Union, Callable, TYPE_CHECKING
```
```python
# occurrences: 1 (verified: grep -c -F 'async def close_executors(self) -> None:' packages/ai-parrot/src/parrot/tools/manager.py)
# BEFORE — insert above `async def close_executors(self) -> None:` (verified: manager.py:506)
    def _resolve_execution_tool(self, tool_name: str, request_tools: Optional[Mapping[str, Any]] = None) -> Optional[Any]:
        """Return the tool to dispatch: the request overlay first, then the persistent registry.

        Never mutates ``self._tools``. An empty or ``None`` overlay falls through to the registry.
        """
        if request_tools:
            overlay = self._validate_request_tools(request_tools)
            tool = overlay.get(tool_name)
            if tool is not None:
                self._prepare_request_tool(tool)
                return tool
        return self._tools.get(tool_name)

    @staticmethod
    def _validate_request_tools(request_tools: Mapping[str, Any]) -> Dict[str, Any]:
        """Return a copy of ``request_tools`` after checking every key equals its tool's ``name``."""
        for key, tool in request_tools.items():
            if getattr(tool, "name", None) != key:
                raise ValueError(f"request_tools key {key!r} does not match tool name {getattr(tool, 'name', None)!r}")
        return dict(request_tools)

    def _prepare_request_tool(self, tool: Any) -> None:
        """Give a request-only tool the policy ``add_tool()`` stamps on a registered one, without registering it."""
        # FILL IN: mirror add_tool() (manager.py:831) — AbstractTool: enable_redaction when self.enable_redaction,
        # tool._tool_output_pipeline = self._tool_output_pipeline; ToolDefinition: self._warn_if_inert_grant(tool);
        # both: self._apply_execution_policy(tool). Must be idempotent and must not touch self._tools —
        # bounded by spec §2 "Deferred tools must receive the policy configuration normally supplied during registration".
```
**Why this shape**: lookup order (overlay, then registry) and key validation are fixed by spec §2. The helper
returns `None` for an unknown name so the existing `not_found` early return keeps its exact text.

```python
# occurrences: 1 (verified: grep -c -F 'async def execute_tool(' packages/ai-parrot/src/parrot/tools/manager.py)
# In `async def execute_tool(` (verified: manager.py:1814): add after `return_tool_result: bool = False,`
        request_tools: Optional[Mapping[str, Any]] = None,
# and add `request_tools=request_tools,` to both calls:
# occurrences: 1 (verified: grep -c -F 'return await self._execute_tool_impl(' packages/ai-parrot/src/parrot/tools/manager.py)
# occurrences: 1 (verified: grep -c -F 'result = await self._execute_tool_impl(' packages/ai-parrot/src/parrot/tools/manager.py)
```
```python
# occurrences: 1 (verified: grep -c -F 'async def _execute_tool_impl(' packages/ai-parrot/src/parrot/tools/manager.py)
# In `async def _execute_tool_impl(` (verified: manager.py:1875): add after `observation: Optional["_Observation"] = None,`
        request_tools: Optional[Mapping[str, Any]] = None,
# occurrences: 2 (verified: grep -c -F 'if tool_name not in self._tools:' packages/ai-parrot/src/parrot/tools/manager.py)
# Disambiguation: edit ONLY the occurrence at manager.py:1931, the one followed by
#     return ToolResult(success=False, status="not_found", error=f"Tool '{tool_name}' not found", result=None)
# (the other, at manager.py:825, belongs to a different method — do not touch it). Replace the `if` line with:
        resolved_tool = self._resolve_execution_tool(tool_name, request_tools)
        if resolved_tool is None:
# occurrences: 1 (verified: grep -c -F 'tool = self._tools[tool_name]' packages/ai-parrot/src/parrot/tools/manager.py)
# REPLACE `tool = self._tools[tool_name]` (verified: manager.py:1939) with:
            tool = resolved_tool
```
**Why**: these are the only two registry reads in the method, so swapping them routes a request-only tool
through every guard below with no other edit. Document the new parameter in both docstrings.

### `packages/ai-parrot/tests/tools/test_request_tool_enforcement.py` (CREATE)
```python
"""Request-only tools run through the same ToolManager enforcement as registered tools (FEAT-931)."""
from __future__ import annotations

import pytest

from parrot.tools.manager import ToolManager, ToolDefinition
from parrot.tools.abstract import AbstractTool, ToolResult

# FILL IN: a minimal AbstractTool subclass with an execution spy (call counter), and a helper that returns
# (manager, tool, kwargs) for the two parametrized placements: "persistent" (manager.add_tool(tool), no overlay)
# and "request_only" (not registered, request_tools={tool.name: tool}) — bounded by spec §4
# `test_request_tools_enforcement_parity`.


@pytest.mark.asyncio
@pytest.mark.parametrize("placement", ["persistent", "request_only"])
async def test_tool_call_guardrail_denial_prevents_execution(placement: str) -> None:
    """A blocking TOOL_CALL pipeline returns status=forbidden and the tool body never runs."""
    # FILL IN — bounded by manager.py:1953-1990 (pipeline needs .has_guardrails and async .run())


@pytest.mark.asyncio
@pytest.mark.parametrize("placement", ["persistent", "request_only"])
async def test_confirmation_denial_prevents_execution(placement: str) -> None:
    """A denying ConfirmationGuard prevents execution for both placements."""
    # FILL IN — pattern: packages/ai-parrot/tests/test_toolmanager_confirmation.py


@pytest.mark.asyncio
@pytest.mark.parametrize("placement", ["persistent", "request_only"])
async def test_approved_call_executes_once_with_same_envelope(placement: str) -> None:
    """Approval executes exactly once; return_tool_result=True yields the same envelope for both placements."""
    # FILL IN


@pytest.mark.asyncio
async def test_request_tools_do_not_mutate_registry() -> None:
    """dict(manager._tools) is identical before and after a request-only dispatch."""
    # FILL IN


@pytest.mark.asyncio
async def test_request_tool_wins_name_collision_and_empty_overlay_falls_through() -> None:
    """Overlay wins over a registered tool of the same name; {} and None use the registry."""
    # FILL IN


@pytest.mark.asyncio
async def test_mismatched_request_tool_key_is_rejected() -> None:
    """A mapping key that differs from tool.name raises ValueError."""
    # FILL IN
```
**Why this shape**: TASK-5841 appends client-level cases to this same file, so keep the helper importable at module level.

### FILL IN checklist
- [ ] `manager.py::ToolManager._prepare_request_tool` — mirror `add_tool()` stamping; idempotent; no registry write
- [ ] Docstrings of `execute_tool` / `_execute_tool_impl` — document `request_tools`
- [ ] `test_request_tool_enforcement.py` — helper + six test bodies; also cover resolver denial and observer `not_executed` for the request-only placement if the fixtures allow it

---

## Acceptance Criteria

- [ ] `execute_tool(..., request_tools={name: tool})` runs a non-registered tool through guardrail, grant, confirmation, resolver and output handling
- [ ] A configured denial prevents the request-only tool's callable from running
- [ ] `self._tools` is unchanged after any request-only dispatch
- [ ] Calls without `request_tools` behave exactly as before (existing ToolManager suites still pass)
- [ ] `ruff check packages/ai-parrot/src/parrot/tools/manager.py packages/ai-parrot/tests/tools/test_request_tool_enforcement.py` is clean

---

## Validation Commands

- `pytest packages/ai-parrot/tests/tools/test_request_tool_enforcement.py -q`

---

## Test Specification

See the CREATE block above; every listed test must exist and pass. No provider calls.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug pandas-agent-latency-and-dataset-router --feature-id FEAT-931`), never on `dev`.
2. Verify the Codebase Contract against the source before editing; fix the contract first if it is stale.
3. Mark the task `in-progress` in `sdd/tasks/index/pandas-agent-latency-and-dataset-router.json` and commit only that file.
4. Implement from the blueprint, complete every `FILL IN`, run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
5. Commit only this task's files; close with `parrot sdd task close TASK-5840 pandas-agent-latency-and-dataset-router verified`.

---

## Completion Note


- Task: TASK-5840
- Feature: pandas-agent-latency-and-dataset-router
- Implementation SHA: 889a1f141a37da8b6743f7df991aaf23cfea599c
- Closed at (UTC): 2026-12-01T21:48:45+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: n/a · Tokens: n/a |
