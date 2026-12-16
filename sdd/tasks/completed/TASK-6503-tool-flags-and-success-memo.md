# TASK-6503: Tool trust flags and authorized success reuse in ToolManager

**Feature**: FEAT-1036 — Adaptive Tool Execution Efficiency
**Spec**: `sdd/specs/adaptive-tool-execution-efficiency.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6502
**Assigned-to**: unassigned

---

## Context

This task implements spec §2's third paragraph (exact successes in one request) and the tool-author half of
§2 "New Public Interfaces". Tool authors declare `read_only`, `deterministic` and `result_sufficient_for_answer`
on the server side, and only that declaration counts. ToolManager checks for reuse **after** grant and
confirmation checks and **before** execution. It records every trusted dispatch for the round coverage
decision, and invalidates the memo on a mutation. `AbstractClient._execute_tool` exposes the request's guard to
ToolManager for the duration of one dispatch.

M2 is marked *not delegation-eligible* (spec §3): the guarded dispatch must keep authorization and output
controls intact. Read the surrounding `_execute_tool_impl` code before editing.

---

## Scope

**Ladder**: R7 · reuses ToolLoopGuard.record_outcome (tool_loop_guard.py:182) and the dispatch in clients/base.py:1850 · est. 175 LOC (M2, shared with TASK-6502)

- Add the class attributes `read_only`, `deterministic` and `result_sufficient_for_answer` (all `False`) and `evidence_scope() -> str | None` (default `None`) to `AbstractTool`.
- Add `ToolManager._success_key(tool, arguments, scope) -> str | None`.
- In the `AbstractTool` branch of `ToolManager._execute_tool_impl`, after the confirmation guard:
  - on a memo hit, use the stored copy instead of executing;
  - on a qualifying success, store the result;
  - on a non-read-only execution, invalidate the memo;
  - record every dispatch for round coverage.
- In `AbstractClient._execute_tool`, bind the active efficiency guard around the `tool_manager.execute_tool` call.
- Append the M2 unit tests (`test_success_memo`, `test_unsafe_repeats`, `test_budget_and_batch`) to `test_tool_loop_guard.py`.

**NOT in scope**: the policy and memo storage (TASK-6502, done); bot binding (TASK-6504); Google round decisions (TASK-6506). Do not change `execute_tool`'s public signature.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/abstract.py` | MODIFY | Trust flags and `evidence_scope()` on AbstractTool |
| `packages/ai-parrot/src/parrot/tools/manager.py` | MODIFY | `_success_key`, memo hit/store/invalidate and round recording after permission checks |
| `packages/ai-parrot/src/parrot/clients/base.py` | MODIFY | Bind the active efficiency guard around the manager dispatch |
| `packages/ai-parrot/tests/clients/test_tool_loop_guard.py` | MODIFY | Memo, unsafe-repeat and batch tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.tools.abstract import AbstractTool, ToolResult  # verified: packages/ai-parrot/src/parrot/tools/abstract.py:423,392
from parrot.tools.manager import ToolManager  # verified: packages/ai-parrot/src/parrot/tools/manager.py:304
# From TASK-6502 (must be done first). Import LAZILY inside methods in manager.py: importing parrot.clients at
# module load runs parrot/clients/__init__.py -> clients/base.py -> tools/manager.py (circular).
from parrot.clients.tool_loop_guard import (  # created by TASK-6502
    canonical_call_signature,          # existing, tool_loop_guard.py:62
    _active_efficiency_guard,          # TASK-6502
    _bind_active_guard,                # TASK-6502
    _reset_active_guard,               # TASK-6502
)
import hashlib  # stdlib, for the opaque key
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/tools/abstract.py
class AbstractTool(EventEmitterMixin, ABC):  # line 423
    name: str = None
    return_direct: bool = False  # line 441 — separate direct-return flag; do NOT reuse for completion

# packages/ai-parrot/src/parrot/tools/manager.py
class ToolManager(MCPToolManagerMixin):  # line 304
    async def execute_tool(self, tool_name, parameters, permission_context=None, *, return_tool_result=False, request_tools=None) -> Any:  # line 1993
    async def _execute_tool_impl(self, tool_name, parameters, permission_context=None, *, return_tool_result=False, observation=None, request_tools=None) -> Any:  # line 2065
    # Inside the AbstractTool branch (lines ~2360-2420):
    #   execution_route = self._execution_route_for(tool)                       # 2361
    #   if self._grant_guard is not None: ... return ToolResult(status="forbidden")  # 2367-2387
    #   refusal, parameters, approved = await self._confirm_call(               # 2391
    #       tool, tool_name, tool_kind, parameters, permission_context          # 2392
    #   )
    #   if refusal is not None:
    #       return refusal
    #   # === End confirmation guard ===                                        # 2396
    #   exec_kwargs = dict(parameters) ...
    #   result = await self._observed(observation, tool_name, lambda: self._call_tool_execute(
    #       tool, exec_kwargs, parameters, approved, guards=output_guards, route=execution_route), gated=True)  # 2413
    #   if return_tool_result: return await self._finish_abstract_tool_full_result(...)
    #   if isinstance(result, ToolResult): ... forbidden / error handling ...
    self._resolver  # Layer 2 resolver; when set, AbstractTool.execute() runs the permission check INSIDE the tool body

# packages/ai-parrot/src/parrot/clients/base.py
class AbstractClient(EventEmitterMixin, ABC):  # line 356
    async def _execute_tool(self, tool_name, parameters, tool_context=None) -> Any:  # line 1850
    #   guard = self._current_tool_loop_guard()            # line 1873
    #   perm_ctx = getattr(self, "_permission_context", None)   # line 1899
    #   result = await self.tool_manager.execute_tool(...)      # lines 1902-1906 (two call forms)
    #   if guard is not None: guard.record_outcome(tool_name, parameters, result)  # 1907-1908
```

### Does NOT Exist
- ~~`AbstractTool.read_only` / `.deterministic` / `.result_sufficient_for_answer` / `.evidence_scope`~~: created here.
- ~~`ToolManager._success_key`~~: created here (spec skeleton).
- ~~`ToolManager.execute_tool(..., guard=...)`~~: never add a parameter. Use `_active_efficiency_guard()`.
- ~~`ToolResult.is_complete`~~ / ~~`ToolResult.trusted`~~: do not invent result fields. Trust comes from the server-side tool class only.
- ~~`permission_context.fingerprint()`~~: no such method. Build the authorization part of the key from `getattr(permission_context, "user_id", None)`, `getattr(permission_context, "tenant_id", None)` and `getattr(permission_context, "channel", None)` (`channel`/`user_id` are read the same way at manager.py:2410-2411).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/tools/abstract.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/tools/manager.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/clients/base.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/clients/test_tool_loop_guard.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/abstract.py#AbstractTool",
    "sym:packages/ai-parrot/src/parrot/tools/abstract.py#ToolResult",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager._execute_tool_impl",
    "sym:packages/ai-parrot/src/parrot/clients/base.py#AbstractClient._execute_tool",
    "sym:packages/ai-parrot/src/parrot/clients/tool_loop_guard.py#canonical_call_signature"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- **Reuse requires every condition:** an `AbstractTool` with `read_only and deterministic`; `evidence_scope()` returns a non-empty string; the active guard has efficiency state; `self._resolver is None`; and `output_guards` is falsy. When any condition fails, bypass the memo. *Why*: the Layer 2 resolver and output guards run inside `_call_tool_execute`/`tool.execute`, so a hit could skip them. The spec says that when authorization and output controls cannot both run on a hit, the memo is bypassed.
- Flags are read from the tool **class/instance** only. Never read them from `parameters` (AC3: model-provided flags never grant reuse).
- A hit still goes through the grant guard and confirmation guard, because they run before the hit check. It skips only `_observed`/execution. One tool response per requested call ID is preserved, because the client still returns one result per call.
- Concurrent identical calls in one batch: spec §7 says "use a single authorized dispatch even when different calls in a batch supply identical stable keys". Keep a per-key `asyncio.Lock`/in-flight future on the guard state if needed. If that cannot be done without editing `tool_loop_guard.py`, execute both and store once. Record the choice in the Completion Note.
- Keep the existing failure deduplication (`check_blocked`/`record_outcome`) untouched.

### References in Codebase
- `packages/ai-parrot/src/parrot/tools/manager.py:1876` `_call_tool_execute` — where output guards and approval scopes wrap execution.

---

## Implementation Blueprint

### Steps (in order)
1. Add the flags to `AbstractTool`. *Why*: ToolManager and the guard read them.
2. Add `_success_key` to ToolManager. *Why*: the key is opaque and computed only after the permission checks.
3. Insert the hit lookup after the confirmation guard, and the store/record/invalidate after `_observed`. *Why*: this is the only point where authorization has already passed and execution has not started yet.
4. Bind the active guard in `AbstractClient._execute_tool`. *Why*: it is the request-local handoff to the shared manager.
5. Write the tests and run the Validation Commands.

### `packages/ai-parrot/src/parrot/tools/abstract.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    return_direct: bool = False' packages/ai-parrot/src/parrot/tools/abstract.py)
# AFTER — insert below `    return_direct: bool = False` (verified: tools/abstract.py:441)
    # FEAT-1036: server-side trust declarations. Independent opt-ins; the model can never assert them.
    read_only: bool = False
    deterministic: bool = False
    result_sufficient_for_answer: bool = False

    def evidence_scope(self) -> Optional[str]:
        """Return a trusted, stable dataset/version identity for result reuse, or ``None`` to bypass reuse.

        Must exclude credentials and user data. The default ``None`` disables reuse for this tool.
        """
        return None
```
**Why**: the spec §3 M1 skeleton fixes these names. A method placed between class attributes is legal Python. If the class body orders methods elsewhere, move only `evidence_scope` next to the other public methods.

### `packages/ai-parrot/src/parrot/tools/manager.py` (MODIFY) — key
```python
# occurrences: 1 (verified: grep -c '    async def execute_tool(' packages/ai-parrot/src/parrot/tools/manager.py)
# BEFORE — insert directly above `    async def execute_tool(` (verified: tools/manager.py:1993)
    def _success_key(
        self, tool: AbstractTool, arguments: Mapping[str, Any], scope: Optional[str]
    ) -> Optional[str]:
        """After permission checks, return an opaque key or ``None`` for any uncertain or unsafe read."""
        from ..clients.tool_loop_guard import canonical_call_signature  # lazy: avoids clients<->tools cycle

        if not scope or not getattr(tool, "read_only", False) or not getattr(tool, "deterministic", False):
            return None
        # FILL IN: compute canonical_call_signature(tool.name, arguments); return None when arguments carry
        #          private context keys (names starting with "_") or json fails; return
        #          hashlib.sha256(f"{type(tool).__qualname__}|{tool.name}|{scope}|{signature}".encode()).hexdigest()
        #          — bounded by spec §2 (registered identity + canonical inputs + authorization scope + dataset version)
```

### `packages/ai-parrot/src/parrot/tools/manager.py` (MODIFY) — hit / store
```python
# occurrences: 1 (verified: grep -c '                    tool, tool_name, tool_kind, parameters, permission_context' tools/manager.py)
# AFTER — insert below this unique 4-line block (verified: tools/manager.py:2391-2396):
#                 refusal, parameters, approved = await self._confirm_call(
#                     tool, tool_name, tool_kind, parameters, permission_context
#                 )
#                 if refusal is not None:
#                     return refusal
                from ..clients.tool_loop_guard import _active_efficiency_guard  # lazy: avoids clients<->tools cycle

                _eff_guard = _active_efficiency_guard()
                _memo_key: Optional[str] = None
                _memo_hit: Optional[ToolResult] = None
                if _eff_guard is not None and self._resolver is None and not output_guards:
                    # FILL IN: scope = tool.evidence_scope() (exceptions -> None) joined with the authorization identity
                    #          (user_id / tenant_id / channel of permission_context); _memo_key = self._success_key(...);
                    #          _memo_hit = _eff_guard._memo_get(_memo_key) when the key is not None — bounded by AC3

# Then make the existing `result = await self._observed(...)` at tools/manager.py:2413 conditional:
#   if _memo_hit is not None: result = _memo_hit   (log debug "reused successful read for %s")
#   else: result = await self._observed(...)        (unchanged call)
# and directly after it (before `if return_tool_result:`):
                if _eff_guard is not None:
                    # FILL IN: if _memo_hit is None and _memo_key and isinstance(result, ToolResult): _eff_guard._memo_put(...);
                    #          if not getattr(tool, "read_only", False): _eff_guard._memo_invalidate();
                    #          _eff_guard._record_round_result(tool, result) — bounded by spec §2 (invalidate on mutation)
```
**Why**: the hit replaces only the execution step. Every post-processing step below it (`return_tool_result`, the forbidden/error handling and compression) still runs on the copy. `_observed` is skipped on a hit, which matches the FEAT-538 rule that no `tool_started` is recorded for a call that did not run.

### `packages/ai-parrot/src/parrot/clients/base.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '            perm_ctx = getattr(self, "_permission_context", None)' clients/base.py)
# AFTER — insert below that line (verified: clients/base.py:1899) and wrap the existing if/else that calls
#         self.tool_manager.execute_tool (lines 1900-1906) in try/finally:
            _active_token = None
            if guard is not None and guard._efficiency is not None:
                from .tool_loop_guard import _bind_active_guard  # module already imported by base (no cycle)

                _active_token = _bind_active_guard(guard)
            try:
                # FILL IN: move the existing request_tools_bound if/else dispatch here unchanged
            finally:
                if _active_token is not None:
                    from .tool_loop_guard import _reset_active_guard

                    _reset_active_guard(_active_token)
```
**Why**: the bind covers exactly one dispatch, so concurrent calls of one round each see the same guard and never a guard from another request (AC3).

### `packages/ai-parrot/tests/clients/test_tool_loop_guard.py` (MODIFY)
```python
# APPEND at end of file (after TASK-6502's tests):
# Add imports: from parrot.tools.abstract import AbstractTool ; from parrot.tools.manager import ToolManager ;
#              from parrot.clients.tool_loop_guard import ToolEfficiencyPolicy, _bind_active_guard, _reset_active_guard


@pytest.mark.asyncio
async def test_success_memo() -> None:
    """Same read and argument-order variants reuse one result; write, version, revocation invalidate."""
    # FILL IN: a read_only+deterministic tool with evidence_scope "v1" counting executions; two dispatches -> 1 run;
    #          scope "v2" -> rerun; a non-read-only tool dispatch -> memo cleared; different user_id -> rerun — AC3


@pytest.mark.asyncio
async def test_unsafe_repeats() -> None:
    """No reuse for scope None, resolver set, output guards, files, oversized, error, refusals, model flags."""
    # FILL IN: parameters={"read_only": True} must not enable reuse; existing failure dedup still blocks — AC3


@pytest.mark.asyncio
async def test_budget_and_batch() -> None:
    """Parallel calls form one round, keep call order, explicit stop precedence and cancellation."""
    # FILL IN: asyncio.gather of two dispatches under one guard -> two round records in order; CancelledError
    #          propagates and leaves no active guard bound — AC2
```

### FILL IN checklist
- [ ] `_success_key` body: bounded by spec §2 key definition
- [ ] hit lookup: scope + authorization identity; bounded by AC3
- [ ] store / invalidate / record after dispatch: bounded by spec §2
- [ ] client try/finally wrapping: existing dispatch unchanged
- [ ] three test bodies

---

## Acceptance Criteria

- [ ] Only authorized, deterministic, read-only, scoped exact repeats are reused (AC3).
- [ ] With no efficiency guard bound, `_execute_tool_impl` behaves byte-for-byte as before (AC1, AC6).
- [ ] Grant and confirmation guards still run on every dispatch, including a hit (AC2).
- [ ] `ruff check` is clean on the three source files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/clients/test_tool_loop_guard.py -q`

---

## Test Specification

Use a minimal `AbstractTool` subclass with an async `_execute` that counts calls and returns `ToolResult`. Register it on a fresh `ToolManager()`. Bind a `ToolLoopGuard` with `_attach_efficiency(ToolEfficiencyPolicy(), max_rounds=5, coverage=None)` via `_bind_active_guard` around `manager.execute_tool(...)`.

---

## Agent Instructions

1. Work in the feature worktree. Check that TASK-6502 is `done` in the per-spec index.
2. Verify the Codebase Contract (re-grep the anchors: the manager section moves often). Set `in-progress`.
3. Implement, complete the `FILL IN`s, and run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
4. Commit the listed files; `parrot sdd task close TASK-6503 adaptive-tool-execution-efficiency verified`; Completion Note.

---

## Completion Note


- Task: TASK-6503
- Feature: adaptive-tool-execution-efficiency
- Implementation SHA: 8b89a19ad8158896edb6e638f1ec4a0fea626f57
- Closed at (UTC): 2026-12-16T02:44:59+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 334.9s · Tokens: 3215669 in / 12740 out |
