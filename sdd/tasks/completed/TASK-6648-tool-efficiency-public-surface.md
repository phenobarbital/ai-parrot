# TASK-6648: Public tool-efficiency surface on ToolLoopGuard, disabled-guard warning, Google round-close helper

**Feature**: FEAT-1051 — google-client tech debt
**Spec**: `sdd/specs/google-client-tech-debt.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:026de0833e85`

---

## Context

Spec §1 P6 and §2 M2 (`issue:026de0833e85`, low). Code outside `clients/tool_loop_guard.py` reaches into private
members of `ToolLoopGuard` (`_efficiency`, `_attach_efficiency`, `_close_efficiency_round`, `_final_round_verdict`,
`_memo_*`, `_record_round_result`) and private module functions (`_bind_active_guard`, `_reset_active_guard`,
`_active_efficiency_guard`). This task makes that surface public, adds `has_efficiency`, logs once when an efficiency
policy meets a disabled guard (P6.1), records P6.4 / P6.5 in two docstrings, drops two needless function-local imports in
`clients/base.py` and folds Google's duplicated round-close block into one helper (P6.6). P6.2 needs no change.

TASK-6649 edits the same Google `client.py` afterwards and depends on this task.

---

## Scope

**Ladder**: R6 · reuses the existing `ToolLoopGuard` members (`tool_loop_guard.py:279-353`, `:493-512`) and
`GoogleGenAIClient._efficiency_stop` / `_disable_tool_calling_on_config` (google `client.py:2390-2410`) · est. ~35 LOC

- Rename, definition and every caller (whole word, no underscore alias left anywhere):

  | Old | New |
  |---|---|
  | `ToolLoopGuard._attach_efficiency` | `attach_efficiency` |
  | `ToolLoopGuard._close_efficiency_round` | `close_efficiency_round` |
  | `ToolLoopGuard._final_round_verdict` | `final_round_verdict` |
  | `ToolLoopGuard._memo_get` / `_memo_put` / `_memo_invalidate` | `memo_get` / `memo_put` / `memo_invalidate` |
  | `ToolLoopGuard._record_round_result` | `record_round_result` |
  | module `_bind_active_guard` / `_reset_active_guard` / `_active_efficiency_guard` | `bind_active_guard` / `reset_active_guard` / `active_efficiency_guard` |

- Add the read-only property `ToolLoopGuard.has_efficiency -> bool` (`True` when efficiency state is attached, whatever
  `enabled` says). Every `._efficiency is not None` / `getattr(..., "_efficiency", None) is not None` test outside the
  module uses it. `_efficiency`, `_EfficiencyState`, `_judge_round` and `_ACTIVE_EFFICIENCY_GUARD` stay private.
- `clients/base.py`: module-level import of `bind_active_guard, reset_active_guard` (line 70); delete both function-local
  imports in `_execute_tool`; use `guard.has_efficiency`. No behaviour change.
- `bots/abstract.py`: `_build_efficiency_guard` calls `attach_efficiency` and, when the built guard is not `enabled`, logs
  one WARNING per bot instance (flag `_tool_efficiency_disabled_warned`, read with `getattr(self, ..., False)`). The guard is
  still returned. `_tool_efficiency_prompt_kwargs`'s docstring records P6.4.
- `bots/data.py` (`PandasAgent.ask`): `_eff_guard.has_efficiency` and `_eff_guard.final_round_verdict()`.
- `tools/manager.py` (`ToolManager._execute_tool_impl`): the lazy import becomes `active_efficiency_guard` (still
  function-local, comment unchanged); `memo_get` / `memo_put` / `memo_invalidate` / `record_round_result`.
  `_success_key`'s docstring records P6.5.
- Google `client.py`: new `_close_efficiency_round_and_stop` helper; the ask loop (`_handle_multiturn_function_calls`,
  ~2862) and the stream loop (`_ask_stream_with_request_tools`, ~5483) call it.
- Tests follow the rename; `._efficiency is not None` assertions become `has_efficiency` (assertions that read
  `_efficiency.<field>` may stay). New tests: see Test Specification.

**NOT in scope**: the lazy imports in `tools/manager.py` (they break a real import cycle, P6.6); what
`_tool_efficiency_prompt_kwargs` discards (P6.4); `_run_invoke_tool_loop` and `_retry_delay_from_error` (TASK-6649); any
behaviour change on the efficiency path besides the one WARNING.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/clients/tool_loop_guard.py` | MODIFY | public rename + `has_efficiency` |
| `packages/ai-parrot/src/parrot/clients/base.py` | MODIFY | module-level import, drop 2 local imports, `has_efficiency` |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | `attach_efficiency`, one-time WARNING, P6.4 docstring |
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | `has_efficiency` / `final_round_verdict` |
| `packages/ai-parrot/src/parrot/tools/manager.py` | MODIFY | renamed calls, P6.5 docstring |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `_close_efficiency_round_and_stop` + 2 call sites |
| `packages/ai-parrot/tests/clients/test_tool_loop_guard.py` | MODIFY | rename (~102 lines) + `test_has_efficiency_tracks_attached_state` |
| `packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py` | MODIFY | rename + `test_disabled_guard_with_policy_warns_once` |
| `packages/ai-parrot-client-google/tests/unit/test_google_tool_loop_guard.py` | MODIFY | rename + `test_google_round_close_helper_*` |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# packages/ai-parrot/src/parrot/clients/base.py:70 (today)
from .tool_loop_guard import ToolLoopGuard, ToolLoopGuardConfig, tool_loop_guard_entry
# packages/ai-parrot-client-google/src/parrot/clients/google/client.py:62
from ..tool_loop_guard import ToolGuardDecision, ToolLoopGuard, take_round_decision
# packages/ai-parrot/tests/clients/test_tool_loop_guard.py:15-28 imports ToolEfficiencyPolicy, ToolLoopGuard,
#   ToolLoopGuardConfig, _active_efficiency_guard, _bind_active_guard, _reset_active_guard (rename the last three)
# packages/ai-parrot-client-google/tests/unit/test_google_tool_loop_guard.py:19
from parrot.clients.tool_loop_guard import ToolEfficiencyPolicy, ToolLoopGuard, ToolLoopGuardConfig
# packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py has no ToolLoopGuardConfig import: add
from parrot.clients.tool_loop_guard import ToolLoopGuardConfig
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/clients/tool_loop_guard.py
class ToolLoopGuard:
    self._efficiency: Optional[_EfficiencyState] = None                              # :168 (set in __init__)
    @property
    def enabled(self) -> bool: ...                                                    # :171
    def _attach_efficiency(self, policy: ToolEfficiencyPolicy, *, max_rounds: int,
                           coverage: Optional[Callable[[Sequence[Tuple[Any, ToolResult]]], bool]]) -> None: ...  # :279
    def _memo_get(self, key: str) -> Optional[ToolResult]: ...                       # :289
    def _memo_put(self, key: str, result: ToolResult) -> bool: ...                   # :298
    def _memo_invalidate(self) -> None: ...                                           # :323
    def _record_round_result(self, tool: Any, result: Any) -> None: ...              # :328
    def _close_efficiency_round(self, expected: Optional[int] = None) -> Tuple[bool, bool]: ...   # :333
    def _final_round_verdict(self) -> Tuple[bool, bool]: ...                          # :347 (calls _close_efficiency_round at :352)
def _bind_active_guard(guard: Optional[ToolLoopGuard]) -> Token: ...                 # :493
def _reset_active_guard(token: Token) -> None: ...                                    # :498
def _active_efficiency_guard() -> Optional[ToolLoopGuard]: ...                        # :509
# (the module has no __all__)

# packages/ai-parrot/src/parrot/clients/base.py — AbstractClient
async def _execute_tool(...)                                                          # :1881; local imports at :1935, :1947
def bind_tool_loop_guard(self, guard: Optional[ToolLoopGuard]) -> "Token": ...        # :1984
def reset_tool_loop_guard(self, token: "Token") -> None: ...                          # :1988
def _current_tool_loop_guard(self) -> Optional[ToolLoopGuard]: ...                    # :2002

# packages/ai-parrot/src/parrot/bots/abstract.py — AbstractBot (:473)
def _tool_efficiency_prompt_kwargs(self, use_tools: bool, kwargs: Dict[str, Any]) -> Dict[str, Any]: ...  # :2296
def _build_efficiency_guard(self, client, question, *, use_tools, caller_max_rounds=None) -> Optional[ToolLoopGuard]: ...  # :2315

# packages/ai-parrot/src/parrot/tools/manager.py — ToolManager (:305)
def _success_key(self, tool, arguments, scope) -> Optional[str]: ...                   # :2015 (docstring says "canonical validated inputs")
async def _execute_tool_impl(...)                                                       # :2111; efficiency block :2449-2512

# packages/ai-parrot-client-google/src/parrot/clients/google/client.py — GoogleGenAIClient (:112)
def _efficiency_stop(self, *, round_number: int, complete: bool, pending_required: bool) -> bool: ...  # :2390
@staticmethod
def _disable_tool_calling_on_config(config: Any) -> None: ...                           # :2401
```

### Does NOT Exist
- No `ToolLoopGuard.has_efficiency`; no public `attach_efficiency` / `close_efficiency_round` / `final_round_verdict` /
  `memo_*` / `record_round_result` / `bind_active_guard` / `reset_active_guard` / `active_efficiency_guard` yet.
- No `GoogleGenAIClient._close_efficiency_round_and_stop`; no `_tool_efficiency_disabled_warned` attribute.
- No test named `test_has_efficiency_tracks_attached_state`, `test_disabled_guard_with_policy_warns_once` or
  `test_google_round_close_helper_*`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/clients/tool_loop_guard.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/clients/base.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/bots/abstract.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/bots/data.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/tools/manager.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-client-google/src/parrot/clients/google/client.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/clients/test_tool_loop_guard.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-client-google/tests/unit/test_google_tool_loop_guard.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/clients/tool_loop_guard.py#ToolLoopGuard",
    "sym:packages/ai-parrot/src/parrot/clients/tool_loop_guard.py#ToolLoopGuard._attach_efficiency",
    "sym:packages/ai-parrot/src/parrot/clients/tool_loop_guard.py#ToolLoopGuard._close_efficiency_round",
    "sym:packages/ai-parrot/src/parrot/clients/tool_loop_guard.py#ToolLoopGuard._final_round_verdict",
    "sym:packages/ai-parrot/src/parrot/clients/tool_loop_guard.py#ToolLoopGuard._memo_get",
    "sym:packages/ai-parrot/src/parrot/clients/tool_loop_guard.py#ToolLoopGuard._memo_put",
    "sym:packages/ai-parrot/src/parrot/clients/tool_loop_guard.py#ToolLoopGuard._memo_invalidate",
    "sym:packages/ai-parrot/src/parrot/clients/tool_loop_guard.py#ToolLoopGuard._record_round_result",
    "sym:packages/ai-parrot/src/parrot/clients/tool_loop_guard.py#_bind_active_guard",
    "sym:packages/ai-parrot/src/parrot/clients/tool_loop_guard.py#_reset_active_guard",
    "sym:packages/ai-parrot/src/parrot/clients/tool_loop_guard.py#_active_efficiency_guard",
    "sym:packages/ai-parrot/src/parrot/clients/base.py#AbstractClient._execute_tool",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot._tool_efficiency_prompt_kwargs",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot._build_efficiency_guard",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent.ask",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager._success_key",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager._execute_tool_impl",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._efficiency_stop",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._disable_tool_calling_on_config",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._handle_multiturn_function_calls",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._ask_stream_with_request_tools"
  ]
}
```

---

## Implementation Notes

- `clients/base.py` is the client foundation: the spec (§7) records the approval for exactly these edits (import line, the
  two deleted local imports, `has_efficiency`). Change nothing else there.
- Rename mechanically, then prove it with grep. A whole-word rename of `_close_efficiency_round` must not touch the new
  helper `_close_efficiency_round_and_stop`: rename first, add the helper afterwards. `_memo_get` must not touch names such
  as `test_memo_get_...` (a word character precedes the underscore there).
  One safe form, per file: `sed -i -E 's/(^|[^A-Za-z0-9_])_(attach_efficiency|close_efficiency_round|final_round_verdict|memo_get|memo_put|memo_invalidate|record_round_result|bind_active_guard|reset_active_guard|active_efficiency_guard)\b/\1\2/g' <file>`,
  then review the diff.
- Re-sort the `test_tool_loop_guard.py` import list if `ruff check` flags it.
- The WARNING goes through `self.logger.warning(...)` (the test swaps `agent.logger` for a `MagicMock`; bot loggers may not
  propagate to `caplog`).

---

## Implementation Blueprint

### Steps (in order)
1. Rename in all nine files and add `has_efficiency` — *why*: one public surface (P6.3).
2. `clients/base.py` import cleanup — *why*: the local imports are needless (P6.6).
3. `bots/abstract.py` WARNING + docstrings in `abstract.py` / `manager.py` — *why*: P6.1, P6.4, P6.5.
4. Google helper and its two call sites — *why*: the block is duplicated (P6.6).
5. New tests, then the grep proof of AC1.

### `packages/ai-parrot/src/parrot/clients/tool_loop_guard.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    def config(self) -> ToolLoopGuardConfig:') — :176. INSERT before that @property:
    @property
    def has_efficiency(self) -> bool:
        """Return ``True`` when request-local efficiency state is attached (whatever ``enabled`` says)."""
        return self._efficiency is not None

# then the whole-word renames of the table above (definitions :279-352, :493-512)
```

### `packages/ai-parrot/src/parrot/clients/base.py` (MODIFY)
```python
# occurrences: 1 — :70 REPLACE with
from .tool_loop_guard import (
    ToolLoopGuard,
    ToolLoopGuardConfig,
    bind_active_guard,
    reset_active_guard,
    tool_loop_guard_entry,
)
# occurrences: 1 — :1935 DELETE the line "from .tool_loop_guard import _bind_active_guard  # module already ..." and the blank line after it
# :1937 becomes
            _active_token = bind_active_guard(guard if guard is not None and guard.has_efficiency else None)
# occurrences: 1 — :1947 DELETE "from .tool_loop_guard import _reset_active_guard" and the blank line after it; :1949 becomes
                reset_active_guard(_active_token)
```

### `packages/ai-parrot/src/parrot/bots/abstract.py` (MODIFY)
```python
# _tool_efficiency_prompt_kwargs (:2296) docstring — APPEND a paragraph:
        """...
        The pop also runs when the policy is off: it is the one intended difference from the FEAT-1036 AC1
        baseline, so a caller can never force the efficiency layer on (FEAT-1051 P6.4).
        """
# occurrences: 1 (verified: grep -c '        guard._attach_efficiency(') — :2332. REPLACE the call and its return with:
        guard.attach_efficiency(
            policy,
            max_rounds=ceiling,
            coverage=lambda records: self.tool_result_covers_request(question, records),
        )
        if not guard.enabled and not getattr(self, "_tool_efficiency_disabled_warned", False):
            self._tool_efficiency_disabled_warned = True
            self.logger.warning(
                "Tool efficiency policy of %r only shapes the prompt: the client's tool-loop guard is disabled.",
                self.name,
            )
        return guard
```

### `packages/ai-parrot/src/parrot/bots/data.py` (MODIFY)
```python
# occurrences: 1 — :2996
                    and _eff_guard.has_efficiency
# occurrences: 1 — :3001
                    _complete, _pending = _eff_guard.final_round_verdict()
```

### `packages/ai-parrot/src/parrot/tools/manager.py` (MODIFY)
```python
# _success_key (:2015) docstring — REPLACE "the canonical validated inputs" by "the canonical raw call arguments" and APPEND:
        The key is built from the raw parameters, not the schema-validated input: an equivalent call spelled
        differently only misses the memo, it never gets a wrong hit (FEAT-1051 P6.5).
# :2449  from ..clients.tool_loop_guard import active_efficiency_guard  # lazy: avoids clients<->tools cycle
# :2451  _eff_guard = active_efficiency_guard()
# :2473 / :2509 / :2511 / :2512  memo_get / memo_put / memo_invalidate / record_round_result
```

### `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` (MODIFY)
```python
# INSERT right after _disable_tool_calling_on_config (:2401-2409):
    def _close_efficiency_round_and_stop(
        self, guard: Optional[ToolLoopGuard], *, round_number: int, expected: int, config: Any
    ) -> None:
        """Close the guard's efficiency round; disable tool calls on the config when the guard says synthesize.

        A ``None`` guard or a guard without efficiency state is a no-op.
        """
        if guard is None or not guard.has_efficiency:
            return
        complete, pending = guard.close_efficiency_round(expected=expected)
        if self._efficiency_stop(round_number=round_number, complete=complete, pending_required=pending):
            self.logger.info(
                "Tool efficiency: round %d %s; disabling tool calls for one synthesis.",
                round_number,
                "covers the request" if complete else "reached the tool-round ceiling",
            )
            self._disable_tool_calling_on_config(config)

# occurrences: 1 (verified: grep -c '            if guard is not None and guard._efficiency is not None:') — :2862 (ask loop).
# REPLACE that if-block (:2862-2870) with:
            self._close_efficiency_round_and_stop(
                guard, round_number=iteration, expected=len(tool_call_objects), config=current_config
            )
# occurrences: 1 (verified: grep -c '                        if guard is not None and guard._efficiency is not None:') — :5483 (stream loop).
# REPLACE that if-block (:5483-5493) with:
                        self._close_efficiency_round_and_stop(
                            guard, round_number=iteration, expected=len(tool_call_objects), config=chat._config
                        )
```

### Tests (MODIFY)
```python
# test_tool_loop_guard.py: whole-word rename (~102 lines) + the new test below.
# test_pandasagent_dataset_router_stream.py :558, :653, :665  "._efficiency is not None" -> ".has_efficiency"; :591 record_round_result
# test_google_tool_loop_guard.py :616 attach_efficiency, :627 record_round_result; add "import inspect"
```

---

## Acceptance Criteria

- [ ] AC1 (spec AC5) `grep -rnE '\b_(attach_efficiency|close_efficiency_round|final_round_verdict|memo_get|memo_put|memo_invalidate|record_round_result|bind_active_guard|reset_active_guard|active_efficiency_guard)\b|\._efficiency is not None|"_efficiency", None\) is not None' packages/*/src packages/*/tests | grep -v 'src/parrot/clients/tool_loop_guard.py'`
      prints nothing, and the same name alternation (without the two `_efficiency` forms) finds nothing in
      `clients/tool_loop_guard.py`.
- [ ] AC2 (spec AC6) `ToolLoopGuard.has_efficiency` is `True` exactly when efficiency state is attached.
- [ ] AC3 (spec AC7) A bot whose efficiency policy meets a disabled client guard logs one WARNING per bot instance; the
      guard is still returned.
- [ ] AC4 (spec AC8) Google's ask and stream loops call `_close_efficiency_round_and_stop`; the duplicated blocks are gone.
- [ ] AC5 (spec AC9) `clients/base.py` imports `bind_active_guard` / `reset_active_guard` at module level and has no
      function-local import of them; the `_tool_efficiency_prompt_kwargs` and `_success_key` docstrings record P6.4 / P6.5.
- [ ] AC6 Every Validation Command passes; `ruff check` is clean on the nine files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/clients/test_tool_loop_guard.py -q`
- `pytest packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py -q`
- `pytest packages/ai-parrot-client-google/tests/unit/test_google_tool_loop_guard.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/clients/test_tool_loop_guard.py
def test_has_efficiency_tracks_attached_state() -> None:
    """False before attach_efficiency, True after; a disabled guard still reports attached state."""
    guard = ToolLoopGuard(ToolLoopGuardConfig())
    assert guard.has_efficiency is False
    guard.attach_efficiency(ToolEfficiencyPolicy(), max_rounds=2, coverage=None)
    assert guard.has_efficiency is True
    disabled = ToolLoopGuard(ToolLoopGuardConfig(enabled=False))
    disabled.attach_efficiency(ToolEfficiencyPolicy(), max_rounds=2, coverage=None)
    assert disabled.has_efficiency is True and disabled.enabled is False


# packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py
def test_disabled_guard_with_policy_warns_once() -> None:
    """Two guards built for a bot whose client guard is disabled: exactly one WARNING."""
    client = _AskRecordingClient()
    client._tool_loop_guard_config = ToolLoopGuardConfig(enabled=False)
    agent = _efficiency_agent(client, tool_efficiency=True)
    agent.logger = MagicMock()
    first = agent._build_efficiency_guard(client, "total sales by month", use_tools=True)
    second = agent._build_efficiency_guard(client, "total sales by month", use_tools=True)
    assert first is not None and second is not None
    assert first.has_efficiency and not first.enabled
    assert agent.logger.warning.call_count == 1


# packages/ai-parrot-client-google/tests/unit/test_google_tool_loop_guard.py
def test_google_round_close_helper_noop_without_state() -> None:
    """No guard, or a guard without efficiency state: the config keeps its tools."""
    client, _ = _client_with_search_results()
    config = _tool_config(types.FunctionCallingConfigMode.AUTO)
    client._close_efficiency_round_and_stop(None, round_number=1, expected=1, config=config)
    client._close_efficiency_round_and_stop(ToolLoopGuard(ToolLoopGuardConfig()), round_number=1, expected=1, config=config)
    assert config.tool_config.function_calling_config.mode == types.FunctionCallingConfigMode.AUTO


def test_google_round_close_helper_disables_on_complete_round() -> None:
    """A complete trusted round on the bound guard disables tool calls once."""
    client, _ = _client_with_search_results()
    guard = _efficiency_guard()
    guard.record_round_result(
        SimpleNamespace(result_sufficient_for_answer=True),
        ToolResult(result={"hits": [{"id": 1}]}, success=True, status="success"),
    )
    config = _tool_config(types.FunctionCallingConfigMode.AUTO)
    token = client.bind_tool_loop_guard(guard)
    try:
        client._close_efficiency_round_and_stop(guard, round_number=1, expected=1, config=config)
    finally:
        client.reset_tool_loop_guard(token)
    assert config.tool_config.function_calling_config.mode == types.FunctionCallingConfigMode.NONE


def test_google_round_close_helper_used_by_both_loops() -> None:
    """The ask and stream loops share the helper; the round close happens in one place."""
    source = inspect.getsource(GoogleGenAIClient)
    assert source.count("self._close_efficiency_round_and_stop(") == 2
    assert source.count(".close_efficiency_round(") == 1
```

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug google-client-tech-debt --feature-id FEAT-1051`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in
   `sdd/tasks/index/google-client-tech-debt.json`
4. **Verify the Codebase Contract** before writing ANY code; if anything changed, update the contract first
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint, complete every `# FILL IN:` marker, never change a
   signature or path the blueprint fixes
7. **Verify** all acceptance criteria — run the Validation Commands with `PYTHONPATH` naming every changed
   `packages/*/src`; collect client-package tests from their package directory (spec §4 Validation Notes)
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6648 google-client-tech-debt verified`
   (from a worktree: `scripts/sdd/close_task.sh`)
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6648
- Feature: google-client-tech-debt
- Implementation SHA: 380eba21924da782bfb2741c938d0f63900a2a6e
- Closed at (UTC): 2026-12-20T18:14:14+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: n/a · Tokens: n/a |
