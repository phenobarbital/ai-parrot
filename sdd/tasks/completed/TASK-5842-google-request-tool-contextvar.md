# TASK-5842: Google client — bind request tools in the client-owned scope and dispatch through the manager

**Feature**: FEAT-931 — PandasAgent Latency Reduction & Optional DatasetManager Router
**Spec**: `sdd/specs/pandas-agent-latency-and-dataset-router.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-5841
**Assigned-to**: unassigned

---

## Context

Spec §2 "Enforced request-tool dispatch" (Module 1, G4). `GoogleGenAIClient` keeps per-call tools in a plain
instance dict (`self._request_tools`), so two concurrent `ask()` calls on one client overwrite each other, and
its `_execute_tool()` runs overlay tools with a direct `tool.execute()` that skips ToolManager enforcement.
This task moves all three entry points to the scope API from TASK-5841 and removes the direct-execute branch.

---

## Scope

- `ask()`, `ask_stream()` and `invoke()` bind a fresh overlay (empty for tool-less calls) with
  `bind_request_tools()` and reset it in `finally`; streaming keeps it bound through iteration.
- `_build_tools()` reads the overlay through `_current_request_tools()`.
- `_execute_tool()` keeps alias and computer-use translation, then delegates to `super()._execute_tool()`;
  the direct `tool.execute()` branch is deleted.
- No assignment to `self._request_tools` remains in the file.
- New `test_google_request_tools.py`: isolation and scope-lifecycle tests.

**NOT in scope**: the split-`invoke()` tool loop and the capability flag (TASK-5843); schema strategy and
prefix changes (TASK-5844).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | Scope binding on three entry points; enforced dispatch |
| `packages/ai-parrot-client-google/tests/unit/test_google_request_tools.py` | CREATE | Isolation + lifecycle tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.clients.google.client import GoogleGenAIClient  # verified: packages/ai-parrot-client-google/src/parrot/clients/google/client.py:124
from parrot.tools.abstract import AbstractTool, ToolResult  # verified: google/client.py:81
```

### Existing Signatures to Use
```python
# packages/ai-parrot-client-google/src/parrot/clients/google/client.py — 13 references to `_request_tools`
def _build_tools(self, tool_type: str, filter_names: Optional[List[str]] = None, *, model: Any = None): ...  # line 1647
    # line 1725: request_tools = getattr(self, "_request_tools", None) or {}
async def _execute_tool(self, tool_name: str, parameters: Dict[str, Any],
                        tool_context: Optional[Dict[str, Any]] = None) -> Any: ...  # line 2322
    # lines 2337-2351: alias translation (_sanitized_name_map) + _COMPUTER_USE_PREDEFINED_MAP — KEEP
    # lines 2353-2385: `request_tools = getattr(...)` + direct `await tool.execute(**merged)` — DELETE
    # line 2386: return await super()._execute_tool(tool_name, parameters, tool_context) — KEEP
async def ask(self, prompt: str, ..., tools=None, use_tools=None, ...) -> AIMessage: ...  # line 3691
    # line 3807: self._request_tools = {getattr(t, "name", None): t for t in (tools or []) if getattr(t, "name", None)}
    # line 4484: self._request_tools = {}   (NOT in a finally today)
async def ask_stream(self, ...): ...  # line 4611
    # line 4716: self._request_tools = {...}   line 5174: `finally: self._request_tools = {}`
async def invoke(self, prompt: str, *, ..., use_tools: bool = False, tools: Optional[list] = None, ...) -> InvokeResult: ...  # line 6311
    # lines 6379-6381: prev_request_tools = getattr(...); if tools: self._request_tools = {...}
    # lines 6495-6499: finally restoring prev_request_tools

# packages/ai-parrot/src/parrot/clients/base.py — after TASK-5841
def bind_request_tools(self, tools: Optional[Iterable[Any]]) -> Token: ...
def reset_request_tools(self, token: Token) -> None: ...
def request_tools_scope(self, tools: Optional[Iterable[Any]]): ...  # context manager
def _current_request_tools(self) -> Dict[str, Any]: ...
```

### Does NOT Exist
- ~~`GoogleGenAIClient._request_tools_var` defined on the Google class~~ — the ContextVar lives on `AbstractClient` (TASK-5841).
- ~~`GoogleGenAIClient.supports_enforced_request_tools = True`~~ — not in this task; set by TASK-5843.
- ~~a module-level ContextVar in `google/client.py`~~ — forbidden.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-client-google/src/parrot/clients/google/client.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-client-google/tests/unit/test_google_request_tools.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._build_tools",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._execute_tool",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient.ask",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient.ask_stream",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient.invoke",
    "sym:packages/ai-parrot/src/parrot/clients/base.py#AbstractClient._execute_tool"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `ask()` today clears the overlay only on the success path. Wrap the body so the reset runs in `finally`
  (exceptions and cancellation included).
- `ask_stream()` is an async generator: bind before the first `yield`, reset in the existing `finally`.
  `reset_request_tools()` already tolerates a cross-context close.
- Declaration building, the closed tool manifest, alias maps, lazy discovery and dispatch must all read the
  same overlay. Audit every per-call cache keyed by tool name (`_sanitized_name_map`, lazy-loading active
  names) so it cannot serve a tool from an earlier request.
- Error semantics change for overlay tools: they now return through `ToolResult` handling in
  `AbstractClient._execute_tool` (error → `ValueError`, `authorization_required` → the auth message).

---

## Implementation Blueprint

### Steps (in order)
1. Switch `_build_tools` to `_current_request_tools()` — *why*: declarations must match what dispatch can resolve.
2. Delete the direct-execute branch in `_execute_tool` — *why*: this is the enforcement bypass (`cd8434a8bd04`).
3. Bind/reset in `ask`, `ask_stream`, `invoke` — *why*: per-task isolation and restoration on every exit.
4. `grep -n '_request_tools' client.py` — *why*: no assignment to the instance dict may survive.
5. Write the tests.

### `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` (MODIFY)
```python
# occurrences: 2 (verified: grep -c -F 'request_tools = getattr(self, "_request_tools", None) or {}' packages/ai-parrot-client-google/src/parrot/clients/google/client.py)
# Disambiguation — first occurrence, client.py:1725, inside `_build_tools`, preceded by
#     declarations_by_category = defaultdict(list)
# REPLACE with:
            request_tools = self._current_request_tools()
# Second occurrence, client.py:2353, inside `_execute_tool`, preceded by
#     tool_name = mapped
# DELETE it together with the whole `if tool_name in request_tools:` block (client.py:2354-2385), leaving
# the method to end with the existing line:
        return await super()._execute_tool(tool_name, parameters, tool_context)
```
**Why**: the base method (TASK-5841) forwards the bound overlay to `ToolManager.execute_tool(request_tools=...)`,
so the Google override only needs its two name translations. Update the method docstring accordingly.
`_has_registered_tool(mapped)` — FILL IN: decide whether it must also see overlay tools; bounded by "alias/lazy
lookup agrees on request-visible tools" (spec §2).

```python
# occurrences: 1 (verified: grep -c -F '# Indexed by tool name; request-scoped tools win on collisions.' packages/ai-parrot-client-google/src/parrot/clients/google/client.py)
# In `ask()` — REPLACE the assignment below that comment (verified: client.py:3807) with:
        _request_tools_token = self.bind_request_tools(tools)
# FILL IN: wrap the remainder of ask() so `self.reset_request_tools(_request_tools_token)` runs in a
# `finally`; delete the success-path `self._request_tools = {}` at client.py:4484 — bounded by AC "restore
# scope on exceptions, cancellation".

# occurrences: 2 (verified: grep -c -F '# Per-call overlay' packages/ai-parrot-client-google/src/parrot/clients/google/client.py)
# Disambiguation: the `ask_stream()` one is the line that is EXACTLY `# Per-call overlay` (client.py:4715),
# preceded by `_use_tools = use_tools if use_tools is not None else getattr(self, "enable_tools", False)`;
# the other (client.py:3802, `# Per-call overlay of request-scoped tools. ...`) is the ask() comment handled above.
# In `ask_stream()` — REPLACE the assignment below it (verified: client.py:4716) with:
        _request_tools_token = self.bind_request_tools(tools)
# and REPLACE the body of the generator's final `finally:` (client.py:5173-5174, `self._request_tools = {}`) with:
            self.reset_request_tools(_request_tools_token)

# occurrences: 1 (verified: grep -c -F 'prev_request_tools = getattr(self, "_request_tools", None)' packages/ai-parrot-client-google/src/parrot/clients/google/client.py)
# In `invoke()` — REPLACE client.py:6379-6381 (`prev_request_tools = ...` and the `if tools:` assignment) with:
            _request_tools_token = self.bind_request_tools(tools if use_tools else None)
# and REPLACE the body of the matching `finally:` (client.py:6495-6499) with:
                self.reset_request_tools(_request_tools_token)
```
```python
# occurrences: 3 (verified: grep -c -F 'self._request_tools = {}' packages/ai-parrot-client-google/src/parrot/clients/google/client.py)
# All three (client.py:4484, 5174, 6497) are removed by the edits above. After editing, this must print 0:
#   grep -c -F 'self._request_tools =' packages/ai-parrot-client-google/src/parrot/clients/google/client.py
```
**Why**: `invoke()` binds an EMPTY overlay when `use_tools` is false, so a nested tool-less call (the
PandasAgent router classifier) cannot inherit an outer call's data tools.

### `packages/ai-parrot-client-google/tests/unit/test_google_request_tools.py` (CREATE)
```python
"""Request-tool isolation and scope lifecycle for GoogleGenAIClient (FEAT-931). Provider calls are mocked."""
from __future__ import annotations

import asyncio

import pytest

from parrot.clients.google.client import GoogleGenAIClient
from parrot.tools.abstract import AbstractTool

# FILL IN: `_mocked_client()` returning a GoogleGenAIClient whose SDK client is a mock (pattern:
# `_bare_client` in tests/unit/test_google_client_fixes.py and `_build_mocked_client` in
# packages/ai-parrot/tests/test_google_client.py), plus a spy AbstractTool factory with distinct names.


@pytest.mark.asyncio
async def test_request_tools_contextvar_isolation() -> None:
    """Two concurrent ask() calls (one with tools=[dm_tool], one without) see no cross-contamination in
    _build_tools() declarations or in _execute_tool() resolution."""
    # FILL IN


@pytest.mark.asyncio
async def test_request_tools_scope_lifecycle() -> None:
    """ask / ask_stream / invoke restore the previous scope on success, exception, cancellation and
    generator aclose(); nested calls across two clients do not leak; the persistent registry is unchanged."""
    # FILL IN


@pytest.mark.asyncio
async def test_empty_overlay_and_name_collision() -> None:
    """A tool-less call binds an empty overlay; a request tool shadows a registered tool of the same name."""
    # FILL IN


@pytest.mark.asyncio
async def test_overlay_tool_dispatches_through_tool_manager() -> None:
    """A request-only tool is executed via ToolManager.execute_tool(request_tools=...), never tool.execute() directly;
    a TOOL_CALL denial prevents it from running; a sanitized alias resolves to the overlay tool."""
    # FILL IN
```

### FILL IN checklist
- [ ] `ask()` — `try/finally` around the body after binding; remove the success-path clear
- [ ] `_execute_tool` — docstring + `_has_registered_tool` decision for overlay tools
- [ ] Cache audit — `_sanitized_name_map` and lazy-loading state cannot retain an earlier request's tools
- [ ] Test helpers and four test bodies

---

## Acceptance Criteria

- [ ] `grep -c -F 'self._request_tools =' packages/ai-parrot-client-google/src/parrot/clients/google/client.py` prints `0`
- [ ] No direct `tool.execute(` call remains in `GoogleGenAIClient._execute_tool`
- [ ] Concurrent and nested `ask()` / `ask_stream()` / `invoke()` calls do not leak request tools across tasks or clients, and restore scope on exceptions, cancellation and early stream closure
- [ ] Request-only tools are denied by configured ToolManager guards
- [ ] Existing Google unit suites still pass

---

## Validation Commands

- `pytest packages/ai-parrot-client-google/tests/unit/test_google_request_tools.py -q`
- `pytest packages/ai-parrot-client-google/tests/unit/test_google_client_fixes.py -q`

---

## Test Specification

See the CREATE block. Provider responses must be mocked; no credentials, no billable calls.

---

## Agent Instructions

1. Work in the feature worktree; never on `dev`. Confirm TASK-5841 is `done`.
2. Verify the Codebase Contract (line numbers may have shifted — re-locate by the quoted anchors), then mark `in-progress`.
3. Implement, complete every `FILL IN`, run the Validation Commands with
   `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-client-google/src`.
4. Commit only this task's files; close with `parrot sdd task close TASK-5842 pandas-agent-latency-and-dataset-router verified`.

---

## Completion Note


- Task: TASK-5842
- Feature: pandas-agent-latency-and-dataset-router
- Implementation SHA: 298e98851236dcc54f4e433bfc2cd08d2c93bace
- Closed at (UTC): 2026-12-01T22:14:17+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: n/a · Tokens: n/a |
