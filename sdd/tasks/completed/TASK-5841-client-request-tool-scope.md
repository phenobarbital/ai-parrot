# TASK-5841: AbstractClient client-owned request-tool scope and enforced forwarding

**Feature**: FEAT-931 — PandasAgent Latency Reduction & Optional DatasetManager Router
**Spec**: `sdd/specs/pandas-agent-latency-and-dataset-router.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5840
**Assigned-to**: unassigned

---

## Context

Spec §2 "Enforced request-tool dispatch" and Module 1 (ledger issues `cd8434a8bd04`, `338233bd0d18`).
`AbstractClient` owns the request-tool lookup: a ContextVar per client instance holds the current call's
overlay, `_execute_tool()` forwards exactly that overlay to `ToolManager.execute_tool(request_tools=...)`
(TASK-5840), and `_tool_param_names()` uses the same lookup. A class-level capability flag lets bots refuse
router opt-in on providers that have not migrated.

> `clients/base.py` is a protected file (`.agent/CONTEXT.md`). This task is the explicit authorization to
> modify it, limited to the edits below.

---

## Scope

- Add `supports_enforced_request_tools: bool = False` to `AbstractClient`.
- Add a per-instance ContextVar plus `bind_request_tools()`, `reset_request_tools()`,
  `_current_request_tools()` and the `request_tools_scope()` context manager.
- `_execute_tool()` forwards the current overlay to the manager; `_tool_param_names()` resolves from the
  overlay first, then the registry.
- Append client-level tests to `test_request_tool_enforcement.py`.

**NOT in scope**: Google client edits (TASK-5842); setting the flag to `True` anywhere (TASK-5843);
changing any provider other than through the shared base behaviour.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/clients/base.py` | MODIFY | Capability flag, request-tool scope API, forwarding |
| `packages/ai-parrot/tests/tools/test_request_tool_enforcement.py` | MODIFY | Client-level scope + forwarding tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from contextvars import ContextVar, Token  # stdlib — NOT yet imported in clients/base.py
from contextlib import contextmanager      # stdlib — check the existing imports before adding
from parrot.clients.base import AbstractClient  # verified: packages/ai-parrot/src/parrot/clients/base.py:297
from parrot.tools.abstract import AbstractTool, ToolResult  # verified: clients/base.py:55
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/clients/base.py
class AbstractClient(EventEmitterMixin, ABC):  # line 297
    supports_tool_loop: bool = True  # line 328
    _lightweight_model: Optional[str] = None  # line 355
    async def _execute_tool(self, tool_name: str, parameters: Dict[str, Any],
                            tool_context: Optional[Dict[str, Any]] = None) -> Any: ...  # line 1704
        # line 1745: result = await self.tool_manager.execute_tool(tool_name, merged, permission_context=perm_ctx)
    def _tool_param_names(self, tool_name: str) -> Optional[set]: ...  # line 1761
        # line 1773: tool = self.tool_manager._tools.get(tool_name) if hasattr(self, "tool_manager") else None
        # line 1779: request_tools = getattr(self, "_request_tools", None) or {}

# packages/ai-parrot/src/parrot/tools/manager.py — after TASK-5840
async def execute_tool(self, tool_name, parameters, permission_context=None, *,
                       return_tool_result: bool = False,
                       request_tools: Optional[Mapping[str, Any]] = None) -> Any: ...
```

### Does NOT Exist
- ~~`AbstractClient.supports_enforced_request_tools`~~ / ~~`_request_tools_var`~~ / ~~`bind_request_tools`~~ — created by this task.
- ~~a module-level `_REQUEST_TOOLS` ContextVar~~ — forbidden: the variable is owned by the client instance.
- ~~`AbstractClient.__init__` creating the ContextVar~~ — some tests build clients with `__new__`; create it lazily.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/clients/base.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/tools/test_request_tool_enforcement.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/clients/base.py#AbstractClient._execute_tool",
    "sym:packages/ai-parrot/src/parrot/clients/base.py#AbstractClient._tool_param_names",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.execute_tool"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- One ContextVar per client instance, created lazily; two clients in the same task never share an overlay.
- A bound scope — even an empty mapping — is authoritative. The legacy instance dict `self._request_tools`
  is consulted ONLY when no scope is bound (variable value `None`), so non-migrated providers keep working.
- Pass the overlay to the manager only when a scope is bound; otherwise call it exactly as today.

---

## Implementation Blueprint

### Steps (in order)
1. Add the stdlib imports — *why*: `ContextVar`/`Token` are not imported yet.
2. Add the capability flag next to `supports_tool_loop` — *why*: bots read it from the class before any call.
3. Add the scope API above `_tool_param_names` — *why*: both dispatch and introspection use it.
4. Forward the overlay in `_execute_tool` and re-order the lookup in `_tool_param_names`.
5. Append the tests.

### `packages/ai-parrot/src/parrot/clients/base.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c -F 'supports_tool_loop: bool = True' packages/ai-parrot/src/parrot/clients/base.py)
# AFTER — insert below `supports_tool_loop: bool = True` (verified: clients/base.py:328)

    # FEAT-931: True only on clients whose ask()/ask_stream()/invoke() bind per-call tools in the
    # client-owned ContextVar AND dispatch them through ToolManager enforcement. Bots that inject
    # request-only tools (PandasAgent dataset_router) refuse clients that leave this False.
    supports_enforced_request_tools: bool = False
```
```python
# occurrences: 1 (verified: grep -c -F 'def _tool_param_names(self, tool_name: str) -> Optional[set]:' packages/ai-parrot/src/parrot/clients/base.py)
# BEFORE — insert above `def _tool_param_names(self, tool_name: str) -> Optional[set]:` (verified: clients/base.py:1761)
    def _request_tools_contextvar(self) -> "ContextVar[Optional[Dict[str, Any]]]":
        """Return this instance's request-tool ContextVar, creating it on first use."""
        var = self.__dict__.get("_request_tools_var")
        if var is None:
            var = ContextVar(f"parrot_request_tools_{id(self)}", default=None)
            self.__dict__["_request_tools_var"] = var
        return var

    def bind_request_tools(self, tools: Optional[Iterable[Any]]) -> "Token":
        """Bind a FRESH overlay for the current call (empty when ``tools`` is falsy) and return its token."""
        mapping = {getattr(t, "name", None): t for t in (tools or []) if getattr(t, "name", None)}
        return self._request_tools_contextvar().set(mapping)

    def reset_request_tools(self, token: "Token") -> None:
        """Restore the overlay that was active before ``bind_request_tools``."""
        # FILL IN: var.reset(token); on ValueError (token created in another Context — an async generator
        # closed from a different task) fall back to var.set(None) and log at debug — bounded by spec §2
        # "resets on exhaustion, exceptions, cancellation, and aclose()".

    @contextmanager
    def request_tools_scope(self, tools: Optional[Iterable[Any]]) -> Iterator[Dict[str, Any]]:
        """Bind ``tools`` for the duration of the ``with`` block; nested scopes restore the outer mapping."""
        token = self.bind_request_tools(tools)
        try:
            yield self._current_request_tools()
        finally:
            self.reset_request_tools(token)

    def _request_tools_bound(self) -> bool:
        """Whether a request-tool scope is active in the current context."""
        return self._request_tools_contextvar().get() is not None

    def _current_request_tools(self) -> Dict[str, Any]:
        """Return the overlay visible to the current call.

        A bound scope (even empty) is authoritative. Without one, fall back to the legacy
        ``self._request_tools`` instance dict so non-migrated providers behave as before.
        """
        bound = self._request_tools_contextvar().get()
        if bound is not None:
            return bound
        return getattr(self, "_request_tools", None) or {}
```
**Why this shape**: lazy creation survives clients built with `__new__`; `bind`/`reset` exist separately
because a streaming generator cannot wrap its whole body in a `with` it may never leave normally.
`Iterable`/`Iterator` must be in the typing import — FILL IN if missing.

```python
# occurrences: 1 (verified: grep -c -F 'result = await self.tool_manager.execute_tool(tool_name, merged, permission_context=perm_ctx)' packages/ai-parrot/src/parrot/clients/base.py)
# REPLACE that line (verified: clients/base.py:1745) with:
            if self._request_tools_bound():
                result = await self.tool_manager.execute_tool(
                    tool_name, merged, permission_context=perm_ctx, request_tools=self._current_request_tools()
                )
            else:
                result = await self.tool_manager.execute_tool(tool_name, merged, permission_context=perm_ctx)
```
```python
# occurrences: 1 (verified: grep -c -F 'tool = self.tool_manager._tools.get(tool_name) if hasattr(self, "tool_manager") else None' packages/ai-parrot/src/parrot/clients/base.py)
# occurrences: 1 (verified: grep -c -F 'request_tools = getattr(self, "_request_tools", None) or {}' packages/ai-parrot/src/parrot/clients/base.py)
# In `_tool_param_names` (clients/base.py:1773-1780): invert the order — look in the overlay FIRST:
        tool = self._current_request_tools().get(tool_name)
        if tool is None:
            tool = self.tool_manager._tools.get(tool_name) if hasattr(self, "tool_manager") else None
# and delete the old `if tool is None:` block that read `getattr(self, "_request_tools", None)`.
```
**Why**: the overlay wins on a name collision in the manager (TASK-5840), so parameter introspection must
describe the same tool that will actually run.

### `packages/ai-parrot/tests/tools/test_request_tool_enforcement.py` (MODIFY)
```python
# AFTER — append at end of file (file created by TASK-5840)
# FILL IN: a minimal concrete AbstractClient test double (or a MagicMock-backed subclass) with a real ToolManager.


def test_capability_defaults_to_false() -> None:
    """AbstractClient.supports_enforced_request_tools is False unless a provider opts in."""
    # FILL IN


@pytest.mark.asyncio
async def test_client_forwards_overlay_to_manager_enforcement() -> None:
    """Inside request_tools_scope, _execute_tool runs a request-only tool via ToolManager; a denial blocks it."""
    # FILL IN


@pytest.mark.asyncio
async def test_scope_is_isolated_per_task_and_per_client() -> None:
    """Two concurrent tasks and two clients in one task never see each other's overlay; nesting restores the outer one."""
    # FILL IN


def test_empty_scope_does_not_inherit_legacy_dict() -> None:
    """A bound empty scope hides self._request_tools; with no scope the legacy dict is still visible."""
    # FILL IN


def test_tool_param_names_prefers_overlay() -> None:
    """_tool_param_names resolves the overlay tool before a registered tool of the same name."""
    # FILL IN
```

### FILL IN checklist
- [ ] `clients/base.py` imports — `ContextVar`, `Token`, `contextmanager`, `Iterable`, `Iterator`
- [ ] `AbstractClient.reset_request_tools` — reset with cross-context fallback
- [ ] Five test bodies + the client test double

---

## Acceptance Criteria

- [ ] `AbstractClient.supports_enforced_request_tools` exists and is `False`
- [ ] A request-only tool dispatched inside a scope reaches `ToolManager.execute_tool(request_tools=...)`; a denial prevents execution
- [ ] Scopes are isolated across tasks and across client instances; nested scopes restore the outer mapping
- [ ] Without a bound scope, behaviour is unchanged (legacy `_request_tools` dict still honoured)
- [ ] `ruff check packages/ai-parrot/src/parrot/clients/base.py` is clean

---

## Validation Commands

- `pytest packages/ai-parrot/tests/tools/test_request_tool_enforcement.py -q`

---

## Test Specification

See the MODIFY block above. No provider calls.

---

## Agent Instructions

1. Work in the feature worktree; never on `dev`. Confirm TASK-5840 is `done` in the per-spec index.
2. Verify the Codebase Contract, then mark the task `in-progress` and commit only the index.
3. Implement from the blueprint, complete every `FILL IN`, run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
4. Commit only this task's files; close with `parrot sdd task close TASK-5841 pandas-agent-latency-and-dataset-router verified`.

---

## Completion Note


- Task: TASK-5841
- Feature: pandas-agent-latency-and-dataset-router
- Implementation SHA: 6e39ba82f59b49e1b5e01869d2d2a0d0ff11b187
- Closed at (UTC): 2026-12-01T21:56:06+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: n/a · Tokens: n/a |
