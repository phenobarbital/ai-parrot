# TASK-5853: FEAT-931 review nits — request-tool reset fallback, router-timeout sentinel, empty finally blocks

**Feature**: FEAT-931 — PandasAgent Latency Reduction & Optional DatasetManager Router
**Spec**: `sdd/specs/pandas-agent-latency-and-dataset-router.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S (<1h)
**Depends-on**: TASK-5852
**Assigned-to**: unassigned
**Discovered-from**: `issue:2108c191e522`

---

## Context

Deferred minor findings from the FEAT-931 review (`issue:2108c191e522`). Items 1–3 are fixed here. Items 4
(`ToolManager._prepare_request_tool` mutating shared tool instances; the `request_tools` key/name mismatch
`ValueError` outside the ToolResult envelope) and 5 (`RoutedRequest` / `RequestToolPreparation` overlap) are design
changes in files this issue does not name, so they are re-filed as one new ledger issue.

---

## Scope

1. `AbstractClient.reset_request_tools()` — when `ContextVar.reset(token)` raises `ValueError` (token created in
   another Context), restore the overlay captured in `token.old_value` (`None` when it was `Token.MISSING`)
   instead of clearing it unconditionally to `None`.
2. `PandasAgent.__init__` — `dataset_router_timeout: Optional[float] = None`; `None` means the class attribute, so an
   explicit `3.0` now overrides a subclass's `dataset_router_timeout`.
3. `GoogleGenAIClient` — remove the two `finally: pass` blocks FEAT-931 left in `_ask_stream_with_request_tools`
   and `invoke()` (the `invoke()` body is dedented; no behaviour change).

**NOT in scope**: items 4 and 5 (re-filed); any other change to `clients/base.py`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/clients/base.py` | MODIFY | Cross-context reset restores the previous overlay |
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | `None` sentinel for `dataset_router_timeout` |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | Drop `finally: pass` ×2 |
| `packages/ai-parrot/tests/tools/test_request_tool_enforcement.py` | MODIFY | Cross-context reset tests |
| `packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py` | MODIFY | Timeout sentinel test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from contextvars import ContextVar, Token  # clients/base.py:3
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/clients/base.py
def _request_tools_contextvar(self) -> "ContextVar[Optional[Dict[str, Any]]]": ...
def bind_request_tools(self, tools: Optional[Iterable[Any]]) -> "Token": ...
def reset_request_tools(self, token: "Token") -> None: ...
def _current_request_tools(self) -> Dict[str, Any]: ...

# packages/ai-parrot/src/parrot/bots/data.py
dataset_router_timeout: float = 3.0            # PandasAgent class attribute
self._dataset_router_timeout: float            # read by _route_data_tools (timeout=...)
```

### Does NOT Exist
- ~~`Token.previous`~~ — the attribute is `Token.old_value`; the sentinel is `Token.MISSING`.

---

## Acceptance Criteria

- [ ] A cross-context `reset_request_tools(token)` leaves the outer overlay that was active when the token was
      created, and `None` when there was none.
- [ ] `PandasAgent(dataset_router_timeout=3.0)` on a subclass with `dataset_router_timeout = 5.0` uses 3.0; the
      default uses 5.0.
- [ ] No `finally:` block whose body is only `pass` remains in the Google client.
- [ ] Google client tests in the feature test contract still pass; `ruff check` reports nothing new.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/tools/test_request_tool_enforcement.py packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py packages/ai-parrot-client-google/tests/unit/test_google_request_tools.py packages/ai-parrot-client-google/tests/unit/test_google_client_fixes.py -q`

---

## Test Specification

- `test_reset_request_tools_cross_context_restores_previous_overlay`
- `test_reset_request_tools_cross_context_without_previous_overlay`
- `test_dataset_router_timeout_explicit_value_overrides_class_attribute`

---

## Agent Instructions

1. Work in the feature worktree (or a baseline tree at its HEAD); never on `dev`. TASK-5852 must be done.
2. Run the Validation Command with absolute
   `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src:packages/ai-parrot-tools/src:packages/ai-parrot-client-google/src`.
3. Commit only this task's files; close with `scripts/sdd/close_task.sh TASK-5853 pandas-agent-latency-and-dataset-router verified`.

---

## Completion Note

Implemented by `/sdd-fix issue:edfc35a915bf` (group with issue:2108c191e522; Claude Opus 5.5, actor
`agent:sdd-fix:9baee69f`) in a baseline tree on top of TASK-5852; implementation commit f4ac00b2c3.

- (1) `reset_request_tools`: the cross-context fallback restores `token.old_value` (`None` for `Token.MISSING`).
- (2) `dataset_router_timeout: Optional[float] = None`; `None` → class attribute.
- (3) Both `finally: pass` blocks removed from the Google client (`invoke()` body dedented; `git diff -w` shows only
  the removed `try:`/`finally:`/`pass` lines).
- Items (4) and (5) re-filed as `issue:f3dd7d88c9b3` (manager.py / bots/base.py design changes, outside this
  issue's files).
- Validation: the whole feature `test_contract` (8 files) plus `tests/auth/test_pbac.py` → 192 passed, 9 skipped
  (skips in `test_pbac.py`). Mutation check: with the pre-fix `clients/base.py` and `bots/data.py`,
  `test_reset_request_tools_cross_context_restores_previous_overlay` and
  `test_dataset_router_timeout_explicit_value_overrides_class_attribute` fail; the `Token.MISSING` test guards a
  naive `var.set(token.old_value)`.
- `ruff check`: the same 30 findings as HEAD on these five files (none new). `black --check`: the Google client and
  `test_request_tool_enforcement.py` were already unformatted at HEAD; same diff size after this change.

**Completed by**: Claude Opus 5.5 (`/sdd-fix`)
**Date**: 2026-12-02
**Notes**: `clients/base.py` is a discuss-first file; the change is confined to `reset_request_tools`, which
FEAT-931 (TASK-5841) added and which no released code uses yet.

**Deviations from spec**: none
