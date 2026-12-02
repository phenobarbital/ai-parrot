# TASK-5855: FEAT-931 leftovers — request-tool resolution, mismatch envelope, one request-options type

**Feature**: FEAT-931 — PandasAgent Latency Reduction & Optional DatasetManager Router
**Spec**: `sdd/specs/pandas-agent-latency-and-dataset-router.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-5854
**Assigned-to**: unassigned
**Discovered-from**: `issue:f3dd7d88c9b3`

---

## Context

Items 4 and 5 of the FEAT-931 review (`issue:2108c191e522`), re-filed as `issue:f3dd7d88c9b3` when TASK-5853 fixed
items 1-3:

- **(4a)** `ToolManager._prepare_request_tool` stamps `enable_redaction` and `_tool_output_pipeline` onto the
  request tool every time `_resolve_execution_tool` resolves it. `_execute_tool_impl` already stamps both fields for
  every `AbstractTool` it dispatches, request-only or persistent (manager.py, the "Redaction opt-in" / FEAT-396
  re-stamp right before the grant guard, under the FEAT-536 per-instance lock on the full-result path), so the
  request path writes the shared instance twice per call.
- **(4b)** a `request_tools` key that does not equal its tool's `name` raises `ValueError` from
  `_resolve_execution_tool`, outside the `ToolResult` envelope every other early exit (`not_found`, guard denials)
  uses.
- **(5)** `bots/data.py RoutedRequest` (pydantic) and `bots/base.py RequestToolPreparation` (dataclass) carry the
  same request-local fields; `PandasAgent._prepare_stream_request` copies one into the other.

---

## Scope

- (4a) `_prepare_request_tool` keeps `_warn_if_inert_grant` (ToolDefinition) and `_apply_execution_policy`, and no
  longer stamps `enable_redaction` / `_tool_output_pipeline`: the execute-time stamp covers request tools exactly as
  it covers persistent ones. Resolution alone no longer writes either field.
- (4b) `_execute_tool_impl` returns `ToolResult(success=False, status="error", error=<mismatch message>)` for a
  mismatched overlay key, before any guard or dispatch; the tool body never runs. `_validate_request_tools` keeps
  raising `ValueError` (its caller converts it).
- (5) `RoutedRequest` is removed. `PandasAgent._prepare_routed_request` returns `RequestToolPreparation`, storing
  the `DataToolRoute` member in `route` (a `str` Enum) and no longer taking `return_structured`; `ask()` derives the
  effective `return_structured` from the route (`False` on `CONVERSATIONAL` / `NON_DATA_TOOLS`, the caller's value
  otherwise, exactly as before); `_prepare_stream_request` returns the prepared object as is.
  `RequestToolPreparation.route`'s docstring says it may carry a `str` Enum.

**NOT in scope**: the per-instance stamping model itself — `_tool_output_pipeline`, `enable_redaction` and the
execution-policy executor living on the tool instance, shared by reference across `ToolManager.clone()` managers
(FEAT-396 / FEAT-536 design, covers persistent tools too). Re-filed as its own ledger issue.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/manager.py` | MODIFY | `_prepare_request_tool` without the duplicate stamp; mismatch → error envelope |
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | Drop `RoutedRequest`; return `RequestToolPreparation` |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | `RequestToolPreparation.route` docstring |
| `packages/ai-parrot/tests/tools/test_request_tool_enforcement.py` | MODIFY | Envelope + resolution-does-not-stamp tests |
| `packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py` | MODIFY | One prepared object for ask/stream |
| `packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py` | MODIFY | `_prepare_route` helper: drop `return_structured=` |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from .base import RequestToolPreparation, with_call_identity   # data.py:30
from parrot.tools.abstract import AbstractTool, ToolResult     # test_request_tool_enforcement.py
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/tools/manager.py (feature HEAD after TASK-5854)
def _resolve_execution_tool(self, tool_name, request_tools=None) -> Optional[Any]: ...
@staticmethod
def _validate_request_tools(request_tools: Mapping[str, Any]) -> Dict[str, Any]: ...   # raises ValueError
def _prepare_request_tool(self, tool: Any) -> None: ...
async def _execute_tool_impl(self, tool_name, parameters, permission_context=None, *, return_tool_result=False,
                        observation=None, request_tools=None) -> Any: ...
# not_found early return: ToolResult(success=False, status="not_found", error=..., result=None)

# packages/ai-parrot/src/parrot/bots/base.py
@dataclass
class RequestToolPreparation: use_tools: bool; structured_output=None; request_tools=None; prompt_addition=None; route=None

# packages/ai-parrot/src/parrot/bots/data.py
class DataToolRoute(str, Enum): CONVERSATIONAL / NON_DATA_TOOLS / DATA_ANALYSIS
async def _prepare_routed_request(self, question, *, client, rendered_history, output_mode, use_tools,
                                  structured_output, return_structured) -> RoutedRequest: ...
async def _prepare_stream_request(self, question, *, llm, rendered_history, output_mode, use_tools,
                                  structured_output, ctx=None) -> RequestToolPreparation: ...
```

### Does NOT Exist
- ~~`RequestToolPreparation.return_structured`~~ — not added; `ask()` derives it from the route.
- ~~another importer of `RoutedRequest`~~ — only `bots/data.py` uses it (workspace grep).

---

## Acceptance Criteria

- [ ] `_resolve_execution_tool` leaves a request tool's `enable_redaction` / `_tool_output_pipeline` untouched;
      executing it still applies the manager's flag and pipeline.
- [ ] A mismatched `request_tools` key yields an error `ToolResult` (default and `return_tool_result=True`), and
      the tool never executes.
- [ ] `RoutedRequest` is gone; `ask()` and `ask_stream()` share `RequestToolPreparation`; route-dependent
      `return_structured` behaviour is unchanged (existing router tests pass).
- [ ] `ruff check` reports nothing new on the changed files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/tools/test_request_tool_enforcement.py packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py -q`

---

## Test Specification

- `test_mismatched_request_tool_key_is_rejected` — now asserts an error envelope in both modes and zero executions.
- `test_request_tool_resolution_does_not_stamp_the_instance` — resolution leaves both fields untouched; the
  following execution stamps them.
- `test_prepare_routed_request_returns_request_tool_preparation` — every route yields a `RequestToolPreparation`;
  `_prepare_stream_request` returns that same object.

---

## Agent Instructions

1. Work in the feature worktree (or a baseline tree at its HEAD); never on `dev`.
2. Run the Validation Command with
   `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src:packages/ai-parrot-tools/src:packages/ai-parrot-client-google/src`
   (absolute paths).
3. Commit only this task's files; close with `scripts/sdd/close_task.sh TASK-5855 pandas-agent-latency-and-dataset-router verified`.

---

## Completion Note

Implemented by `/sdd-fix issue:9f6387f6dd77` (group with `issue:f3dd7d88c9b3`; Claude Opus 5.5, actor
`agent:sdd-fix:072bd41a`) in the same baseline tree, after TASK-5854; implementation commit e2022d21ae.

- (4a) `_prepare_request_tool` keeps `_warn_if_inert_grant` + `_apply_execution_policy` only; the execute-time
  stamp in `_execute_tool_impl` (both fields, every `AbstractTool`) is what applies redaction and the pipeline.
- (4b) `_execute_tool_impl` wraps `_resolve_execution_tool` and returns
  `ToolResult(success=False, status="error", ...)` for a mismatched key, passed through by `execute_tool` in both
  modes like `not_found`; docstrings of both methods say so.
- (5) `RoutedRequest` deleted; `_prepare_routed_request` returns `RequestToolPreparation` with `route` = the
  `DataToolRoute` member (or `None`); module constant `_PROSE_ROUTES` drives `ask()`'s
  `return_structured = return_structured and routed.route not in _PROSE_ROUTES`; `_prepare_stream_request` returns
  the prepared object directly. Existing router tests pin the per-route structured-output behaviour.
- Validation: `pytest packages/ai-parrot/tests/tools/test_request_tool_enforcement.py
  packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py
  packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py
  packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py -q` → 68 passed.
- Mutation check: with HEAD's `manager.py` and `data.py` restored, all 6 new/changed test cases fail (the mismatch
  test raises `ValueError` in both modes, resolution stamps `enable_redaction`, `_prepare_routed_request` still
  requires `return_structured`).
- `ruff check` clean; `black`: one pre-existing blank-line hunk each in `bots/base.py` and the enforcement test
  (same count at HEAD, outside changed lines).

**Completed by**: Claude Opus 5.5 (`/sdd-fix`)
**Date**: 2026-12-02
**Notes**: The per-instance stamping model (pipeline, redaction flag and executor stored on shared tool
instances; last writer wins across managers, default dispatch path unlocked) is FEAT-396/FEAT-536 design and
covers persistent tools too. Filed as `issue:63f442de9162`.

**Deviations from spec**: `packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py` added to the files
(its `_prepare_route` helper passed the removed `return_structured=`). The task text named `_execute_tool`; the
method is `_execute_tool_impl` (corrected above).
