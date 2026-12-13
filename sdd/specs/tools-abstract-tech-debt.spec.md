---
type: feature
base_branch: dev
feature_id: FEAT-932
projects: [ai-parrot]
tags: [tools, guardrails, redaction, concurrency, ledger-fix]
discovered_from: issue:63f442de9162
docs:
  policy: none
  pages: []
  api_modules: []
---

# Feature Specification: tools-abstract tech debt — per-dispatch TOOL_OUTPUT guards on shared tool instances

**Feature ID**: FEAT-932
**Date**: 2026-12-02
**Author**: Jesus Lara (via /sdd-fix, Claude Code)
**Status**: approved
**Target version**: next ai-parrot patch

---

## 1. Motivation & Business Requirements

### Problem Statement

`ToolManager` writes its TOOL_OUTPUT guard state onto the `AbstractTool` *instance* at
dispatch time (`_execute_tool_impl`, `tools/manager.py:2152-2160`):

- `tool.enable_redaction = True` when the manager redacts (never reset to `False`);
- `tool._tool_output_pipeline = self._tool_output_pipeline` whenever they differ (including
  writing `None`).

`AbstractTool.execute()` then reads both back from `self` **after** awaiting the tool body
(`tools/abstract.py:1129-1131` success path, `1225-1227` error path), and the opt-in
complete-result path reads them from the instance again in
`_finish_abstract_tool_full_result()` (`manager.py:2667-2668`, `2712`).

Tool instances are shared by reference across managers: `ToolManager.clone()` copies `_tools`
by reference, and it is called per user by the Telegram wrapper
(`integrations/telegram/wrapper.py:1575`) and per request by FEAT-593 toolkit overrides
(`handlers/agent.py:1157`). When two managers dispatch one instance concurrently, the second
dispatch's stamp replaces the first's while the first is still awaiting its body, so the first
result is guarded by the other manager's pipeline. The redaction stamp only ever goes up, so one
redacting manager makes the instance redact for every manager afterwards. Ledger:
`issue:63f442de9162` (the remainder of `issue:f3dd7d88c9b3` item 4a after TASK-5855).

**Found while researching this spec — the issue's "no known live impact" premise is false.**
The issue assumed the sharing managers are clones of one agent's manager and so carry the same
pipeline. They do not: `ToolManager.clone()` (`manager.py:2855`) copies `_tool_call_pipeline`
(PA-10, `manager.py:2907`) but neither `enable_redaction` nor `_tool_output_pipeline`, and neither
clone caller sets them afterwards. The only writer is `AbstractBot.__init__`, on its own
`self.tool_manager` (`bots/abstract.py:475`, `865`). So today a per-session clone:

1. runs its own tool results without the bot's TOOL_OUTPUT guardrails (pipeline `None` → the
   default `SecretsGuardrail` only if the instance's redaction flag happens to be set, otherwise
   no scrubbing at all), and
2. writes `None` over the bot's pipeline on the shared instance, so the base manager's own
   concurrent calls lose it too until the base manager dispatches that tool again.

### Goals

- **G1 — per-dispatch guards.** Each `ToolManager` dispatch applies *its own* redaction flag and
  TOOL_OUTPUT pipeline to that call's result (success, error and `return_tool_result=True`
  voice/display paths). The dispatch writes nothing onto the tool instance.
- **G2 — clones keep the bot's TOOL_OUTPUT guards.** `ToolManager.clone()` carries
  `enable_redaction` and `_tool_output_pipeline` by reference, the same way PA-10 carries
  `_tool_call_pipeline`.
- **G3 — direct calls unchanged.** `tool.execute()` called outside a manager dispatch (MCP/A2A
  exposure, tests, toolkits calling a tool directly) keeps using the instance's own
  `enable_redaction` / `_tool_output_pipeline`, which registration still stamps.

### Non-Goals (explicitly out of scope)

- **Executor / execution-policy routing.** `_apply_execution_policy` → `ExecutionPolicy.apply_to_tool`
  stamps `tool.executor` (plus `remote_timeout_seconds` / `webhook_callback_url`) at registration
  only, first writer wins (it skips a tool that already has an executor), `clone()` does not carry
  `_execution_policy`, and `apply_to_tool` does not call `refuse_remote_executor`. That is a
  separate design problem (per-dispatch policy resolution, the tenant-bound gate) and is filed as
  its own ledger issue, discovered from this spec.
- Removing registration-time stamping in `add_tool()` / `register_tool()` — it stays as the
  direct-call default (G3).
- Removing FEAT-536's per-instance complete-result lock — it still serializes `_current_pctx`.
- `_current_pctx` instance state (documented, separate NOTE in `execute()`).

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:d9453de30650b01438617e584cff277088691aee53e3308aacc3fed6b4cb9661 evaluation_digest=sha256:91e262dd1d4288c37c67d622b6b3a1fb96b10039dd38d207714cc78ab7119330 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

A new task-local `ContextVar` in `tools/abstract.py`, `_TOOL_OUTPUT_GUARDS_VAR`, holds a
`ToolOutputGuards(enable_redaction, pipeline)` `NamedTuple` for the duration of one manager
dispatch. It follows the module's existing per-call ContextVars (`_CREDENTIAL_VAR`,
`_A2UI_SURFACE_STATE_VAR`).

- `tool_output_guards_scope(guards)` is a context manager that sets the var and resets it with
  its own token.
- `AbstractTool._output_guards()` returns the scoped value inside a dispatch, else the instance's
  own `ToolOutputGuards(self.enable_redaction, self._tool_output_pipeline)`.
- `AbstractTool.execute()` captures `_output_guards()` **once, before the body runs**, and uses
  that captured value on both the success and error scrub paths. Nothing is read from `self`
  after the await.
- `_has_tool_output_guardrails()` reads the effective pipeline.

On the manager side:

- `ToolManager._output_guards_for(tool)` computes what this manager applies to `tool`:
  `ToolOutputGuards(bool(self.enable_redaction or tool.enable_redaction), self._tool_output_pipeline)`.
- `_call_tool_execute()` gains a keyword `guards` argument and runs `tool.execute()` inside
  `tool_output_guards_scope(guards)`. `_observed()` awaits the call inline in the same task, so
  set and reset happen in one context.
- `_execute_tool_impl` drops the dispatch-time stamp block and passes
  `guards=self._output_guards_for(tool)`.
- `_finish_abstract_tool_full_result()` uses `self._output_guards_for(tool)` instead of the
  instance attributes.
- `clone()` copies `enable_redaction` and `_tool_output_pipeline` onto the new manager.

**Semantics, fixed here:**

- *Redaction* is the manager's flag OR the tool's own flag. A tool that opted in on its own, or
  was stamped at registration, is never scrubbed less than today. Cross-manager influence that
  remains is over-redaction only (the safe direction).
- *Pipeline* is exactly the dispatching manager's (`None` → the default `SecretsGuardrail`
  fallback), which is what the removed stamp wrote. Single-manager behavior is unchanged.
- *Nesting.* A tool body that calls another tool's `execute()` directly inherits the dispatching
  manager's guards: the work is done for that agent. A nested manager dispatch sets its own scope
  and restores the outer one on exit.

### Component Diagram
```
ToolManager._execute_tool_impl
   │  guards = self._output_guards_for(tool)          (no write to tool)
   └─→ _observed(... lambda: _call_tool_execute(tool, ..., guards=guards))
          └─→ with tool_output_guards_scope(guards):
                 └─→ AbstractTool.execute()
                        guards = self._output_guards()  ← captured before the body
                        await _execute(...)
                        scrub result/error/metadata with guards.pipeline / guards.enable_redaction
   └─→ _finish_abstract_tool_full_result(...)  → _apply_output_guards(*self._output_guards_for(tool), ...)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `AbstractTool.execute` | modifies | reads guards via `_output_guards()`, captured once |
| `AbstractTool._has_tool_output_guardrails` | modifies | effective pipeline, not `self._tool_output_pipeline` |
| `ToolManager._call_tool_execute` | modifies | new keyword `guards`; scopes `tool.execute()` |
| `ToolManager._execute_tool_impl` | modifies | stamp block removed; passes `guards` |
| `ToolManager._finish_abstract_tool_full_result` | modifies | uses `_output_guards_for(tool)` |
| `ToolManager.clone` | modifies | carries `enable_redaction`, `_tool_output_pipeline` |
| `AbstractBot.__init__` | unchanged | still stamps its own `self.tool_manager` |

### Data Models
```python
class ToolOutputGuards(NamedTuple):
    enable_redaction: bool
    pipeline: Optional[Any]  # a GuardrailPipeline, or None
```

### New Public Interfaces
```python
def current_tool_output_guards() -> Optional[ToolOutputGuards]: ...
@contextmanager
def tool_output_guards_scope(guards: ToolOutputGuards) -> Iterator[ToolOutputGuards]: ...
```

---

## 3. Module Breakdown

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: per-dispatch TOOL_OUTPUT guards | no | — | security-relevant output path; the comment/docstring rewrites in two large files need judgement |

### Module 1: per-dispatch TOOL_OUTPUT guards
- **Path**: `packages/ai-parrot/src/parrot/tools/abstract.py`, `packages/ai-parrot/src/parrot/tools/manager.py`
- **Responsibility**: G1, G2, G3.
- **Depends on**: existing modules only.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/tools/abstract.py  (modifies; new module-level names after _A2UI_SURFACE_STATE_VAR, ~line 100)
  class ToolOutputGuards(NamedTuple):
      """TOOL_OUTPUT guard settings one ToolManager dispatch applies to a tool's result."""
      enable_redaction: bool
      pipeline: Optional[Any]

  _TOOL_OUTPUT_GUARDS_VAR: ContextVar[Optional[ToolOutputGuards]]

  def current_tool_output_guards() -> Optional[ToolOutputGuards]:
      """The dispatching manager's guards for the running call, or None outside a dispatch."""

  @contextmanager
  def tool_output_guards_scope(guards: ToolOutputGuards) -> Iterator[ToolOutputGuards]:
      """Bind ``guards`` for the enclosed ``tool.execute()``; resets with its own token."""

  class AbstractTool:
      def _output_guards(self) -> ToolOutputGuards:
          """Scoped guards inside a dispatch, else this instance's own enable_redaction/_tool_output_pipeline."""

  # packages/ai-parrot/src/parrot/tools/manager.py  (modifies)
  class ToolManager:
      def _output_guards_for(self, tool: AbstractTool) -> ToolOutputGuards:
          """Manager flag OR tool flag; this manager's own TOOL_OUTPUT pipeline."""
      @staticmethod
      async def _call_tool_execute(
          tool: Any, exec_kwargs: Dict[str, Any], parameters: Dict[str, Any], approved: bool,
          *, guards: Optional[ToolOutputGuards] = None,
      ) -> Any:
          """``tool.execute(**exec_kwargs)`` under the approval token when confirmed, inside ``guards``' scope when given."""
  ```

---

## 4. Test Specification

### Unit Tests

New file `packages/ai-parrot/tests/tools/test_tool_output_guards_dispatch.py`:

| Test | Module | Description |
|---|---|---|
| `test_dispatch_does_not_stamp_shared_instance` | M1 | a manager dispatching an instance registered elsewhere leaves the instance's `_tool_output_pipeline` / `enable_redaction` as they were, and guards the result with its own pipeline |
| `test_concurrent_dispatch_uses_each_managers_pipeline` | M1 | two managers, one gated instance, overlapping default-mode calls: each result carries only its own manager's TRANSFORM tag (fails on the old code: the first call read the second's stamp) |
| `test_redaction_flag_does_not_leak_across_managers` | M1 | a redacting clone's dispatch does not make the base manager's later call redact (fails on the old code: the stamp stuck) |
| `test_clone_carries_tool_output_guards` | M1 | `clone()` copies `enable_redaction` and the pipeline by reference, and a clone dispatch applies the bot's pipeline (fails on the old code) |
| `test_full_result_mode_uses_dispatching_managers_guards` | M1 | `return_tool_result=True`: `voice_text` guarded by the dispatching manager's pipeline, not the one registration stamped on the instance |
| `test_direct_execute_uses_instance_defaults` | M1 | `tool.execute()` outside any dispatch uses the registration-stamped pipeline (G3) |
| `test_guards_scope_is_reset_after_dispatch` | M1 | `current_tool_output_guards()` is `None` after a dispatch returns and after a dispatch whose tool raises |
| `test_python_repl_redacts_per_dispatching_manager` | M1 | `PythonREPLTool._redact_execution_output` follows the dispatching manager's redaction flag, not the registration stamp, with a custom pipeline that has no `SecretsGuardrail` (review finding on the first implementation) |

### Integration Tests

| Test | Description |
|---|---|
| existing `tests/integration/test_guardrails_output.py` | per-bot TOOL_OUTPUT resolution through `bot.tool_manager.execute_tool`, plus the standalone-tool fallback |
| existing `tests/tools/test_toolmanager_full_result.py` | FEAT-536 voice/display guards and the shared-instance lock |

### Validation Contract

tests:
- packages/ai-parrot/tests/tools/test_tool_output_guards_dispatch.py
- packages/ai-parrot/tests/tools/test_request_tool_enforcement.py
- packages/ai-parrot/tests/tools/test_toolmanager_full_result.py
- packages/ai-parrot/tests/integration/test_guardrails_output.py
- packages/ai-parrot/tests/unit/test_guardrails_scan_tool_output.py
- packages/ai-parrot/tests/unit/test_guardrails_tool_call_hook.py
- packages/ai-parrot/tests/test_feat252_containment.py::TestLayer2OutputScrubber::test_scrubber_seam_in_execute
- packages/ai-parrot/tests/tools/test_host_toolkit_param_hook.py
- packages/ai-parrot/tests/tools/working_memory/task_memory/test_manager_observer.py
- packages/ai-parrot/tests/unit/test_tool_credential_seam.py
- packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py
markers: none

### Test Data / Fixtures

Reuse the patterns of `tests/tools/test_toolmanager_full_result.py`: `ToolManager(include_search_tool=False)`,
a `GuardrailPipeline()` filled with `.add(<Guardrail>)`, and TOOL_OUTPUT `Guardrail` subclasses that
TRANSFORM content (tagging it with the manager's name). A gated `AbstractTool` (an `asyncio.Event`
the test sets) makes two default-mode dispatches overlap inside `_execute`. Redaction uses the
`API_KEY=sk-1234abcdefghij` literal the default `SecretsGuardrail` scrubs
(`tests/integration/test_guardrails_output.py`).

---

## 5. Acceptance Criteria

- [ ] No `ToolManager` dispatch path writes `enable_redaction` or `_tool_output_pipeline` onto a tool instance
      (`add_tool` / `register_tool` registration stamping is unchanged).
- [ ] Concurrent default-mode dispatches of one instance through two managers each apply only their own manager's pipeline.
- [ ] A redacting manager's dispatch no longer makes another manager's later dispatch redact.
- [ ] `ToolManager.clone()` carries `enable_redaction` and `_tool_output_pipeline` by reference; a clone dispatch applies the bot's TOOL_OUTPUT pipeline.
- [ ] The `return_tool_result=True` voice/display guards use the dispatching manager's guards.
- [ ] Direct `tool.execute()` outside a dispatch behaves exactly as before.
- [ ] Every operand of the Validation Contract passes; the new tests fail against the pre-change `manager.py` / `abstract.py` where marked.
- [ ] The executor/execution-policy remainder is filed as its own ledger issue discovered from `spec:FEAT-932`.

---

## 6. Codebase Contract

Verified against `origin/dev` at `c2dbf1ab31` (code unchanged at `e224d07f54`).

### Verified Imports
```python
from contextvars import ContextVar  # abstract.py:7 (already imported)
from typing import TYPE_CHECKING, ClassVar, Dict, Any, Union, Optional, Type  # abstract.py:5 — add Iterator, NamedTuple
from .abstract import AbstractTool, ToolResult, _run_tool_output_guardrails  # manager.py:10 — add ToolOutputGuards, tool_output_guards_scope
from parrot.bots.guardrails.pipeline import GuardrailPipeline  # tests: pipeline.py:85, .add() at :116, .has_guardrails at :135
from parrot.bots.guardrails.base import Guardrail, GuardrailAction, GuardrailContext, GuardrailResult, GuardrailStage
```
`contextlib` is not imported by `abstract.py` yet: add `from contextlib import contextmanager`.

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/tools/abstract.py
_CREDENTIAL_VAR: ContextVar[Optional[Any]] = ContextVar("_parrot_credential", default=None)  # line 43
_A2UI_SURFACE_STATE_VAR: ContextVar[Optional[Any]] = ContextVar("_parrot_a2ui_surface_state", default=None)  # line 77
def current_a2ui_surface_state() -> Optional[Any]:  # line 80
async def _run_tool_output_guardrails(pipeline: Optional[Any], value: Any, tool_name: str) -> tuple[Any, dict[str, dict[str, Any]]]:  # line 144
class AbstractTool(ABC):
    enable_redaction: bool = False  # line 311
    _tool_output_pipeline: Optional[Any] = None  # line 318
    def _get_full_result_lock(self) -> asyncio.Lock:  # line 571 (docstring cites pipeline stamping)
    def _has_tool_output_guardrails(self) -> bool:  # line 896
    async def execute(self, *args, **kwargs) -> ToolResult:  # line 917
        # success scrub gate: line 1129 `if self.enable_redaction or self._has_tool_output_guardrails():`
        #   line 1131 `_pipeline = self._tool_output_pipeline`
        # error scrub gate: line 1225 (same condition), line 1227 reads self._tool_output_pipeline

# packages/ai-parrot/src/parrot/tools/manager.py
class ToolManager(MCPToolManagerMixin):
    enable_redaction: bool  # __init__, line 346
    _tool_output_pipeline: Optional[Any]  # __init__, line 356
    def add_tool(self, tool, name=None) -> None:  # line 831 — registration stamp, unchanged
    def register_tool(self, tool=None, name=None, ...) -> None:  # line 857 — registration stamp, unchanged
    @staticmethod
    async def _call_tool_execute(tool: Any, exec_kwargs: Dict[str, Any], parameters: Dict[str, Any], approved: bool) -> Any:  # line 1727
    async def _execute_tool_impl(self, tool_name, parameters, permission_context=None, *, return_tool_result=False, observation=None) -> Any:  # line 1875
        # dispatch stamp block: lines 2152-2160; _observed(... _call_tool_execute ...) at line 2212-2217
    async def _apply_output_guards(self, enable_redaction: bool, pipeline, tool_name, voice_text, display_data, meta):  # line 2460
    async def _finish_abstract_tool_full_result(self, tool_name, tool, tool_kind, result, permission_context) -> ToolResult:  # line 2566
        # reads tool.enable_redaction / tool._tool_output_pipeline at lines 2667-2668 and 2712
    def clone(self, *, include_search_tool: bool = False) -> "ToolManager":  # line 2855; PA-10 copy at line 2907
```

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `tool_output_guards_scope` | `AbstractTool.execute()` | ContextVar read in `_output_guards()` | `abstract.py:917` |
| `ToolManager._output_guards_for` | `_call_tool_execute`, `_finish_abstract_tool_full_result` | method call | `manager.py:1727`, `2566` |
| `ToolManager._observed` | `_call_tool_execute` | awaited inline, same task | `manager.py:1738` |

### Does NOT Exist (Anti-Hallucination)
- ~~`ToolOutputGuards`~~, ~~`tool_output_guards_scope`~~, ~~`current_tool_output_guards`~~, ~~`_TOOL_OUTPUT_GUARDS_VAR`~~ — created by this feature
- ~~`AbstractTool._output_guards()`~~, ~~`ToolManager._output_guards_for()`~~ — created by this feature
- ~~`ToolManager.clone()` copying `enable_redaction` / `_tool_output_pipeline` / `_execution_policy`~~ — it copies none of them today
- ~~`ExecutionPolicy.resolve_for_dispatch()`~~ — no per-dispatch executor resolution exists (non-goal)

### Edit Sites (Blueprint Anchors)

Verified against: `c2dbf1ab31`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/tools/abstract.py` | MODIFY | `_A2UI_SURFACE_STATE_VAR: ContextVar[Optional[Any]] = ContextVar("_parrot_a2ui_surface_state", default=None)` | `abstract.py:77` | 1 |
| `packages/ai-parrot/src/parrot/tools/abstract.py` | MODIFY | `    def _has_tool_output_guardrails(self) -> bool:` | `abstract.py:896` | 1 |
| `packages/ai-parrot/src/parrot/tools/abstract.py` | MODIFY | `            if self.enable_redaction or self._has_tool_output_guardrails():` | `abstract.py:1129`, `1225` | 2 (success / error path) |
| `packages/ai-parrot/src/parrot/tools/manager.py` | MODIFY | `    async def _call_tool_execute(` | `manager.py:1727` | 1 |
| `packages/ai-parrot/src/parrot/tools/manager.py` | MODIFY | `                if self.enable_redaction and not tool.enable_redaction:` | `manager.py:2154` | 1 |
| `packages/ai-parrot/src/parrot/tools/manager.py` | MODIFY | `                    lambda: self._call_tool_execute(tool, exec_kwargs, parameters, approved),` | `manager.py:2215` | 1 |
| `packages/ai-parrot/src/parrot/tools/manager.py` | MODIFY | `                    tool._tool_output_pipeline,` | `manager.py:2668` | 1 |
| `packages/ai-parrot/src/parrot/tools/manager.py` | MODIFY | `            tool.enable_redaction, tool._tool_output_pipeline, tool_name, result.voice_text, result.display_data, meta` | `manager.py:2712` | 1 |
| `packages/ai-parrot/src/parrot/tools/manager.py` | MODIFY | `        new_tm._tool_call_pipeline = self._tool_call_pipeline` | `manager.py:2907` | 1 |
| `packages/ai-parrot/src/parrot/tools/pythonrepl.py` | MODIFY | `        if not self.enable_redaction:` | `pythonrepl.py:558` | 1 (instance-flag reader inside `_execute`) |
| `packages/ai-parrot/tests/tools/test_request_tool_enforcement.py` | MODIFY | `    assert tool.enable_redaction is True` | `test_request_tool_enforcement.py:155`, `209` | 2 (FEAT-931 tests that pinned the dispatch stamp; merged after this spec) |
| `packages/ai-parrot/tests/tools/test_tool_output_guards_dispatch.py` | CREATE | — | — | — |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- The module's existing per-call ContextVars (`_CREDENTIAL_VAR`, `_A2UI_SURFACE_STATE_VAR`): module-level
  var, a public `current_*()` reader, set/reset with the token in a `try/finally`.
- Capture the effective guards before the tool body runs; never read guard state from `self` after an await.
- Keep the FEAT-536 full-result lock; rewrite its docstring and the manager comment so they no longer cite
  pipeline stamping as a reason (it still serializes `_current_pctx`).

### Known Risks / Gotchas
- **Same-context reset.** The scope must be entered in the task that awaits `tool.execute()`.
  `_observed()` awaits inline, so `_call_tool_execute` is the right place. A reset from another context raises `ValueError`.
- **Tests that pin stamping.** No test asserts that a dispatch stamps the instance. `test_guardrails_output.py`
  goes through `bot.tool_manager.execute_tool` (unchanged result) plus one direct-call fallback (G3).
- **FEAT-931 overlap.** The unmerged FEAT-931 branch edits `manager.py` at lines 503-545 and 1818-2000
  (request-scoped tools). This feature edits around 1727, 2140-2217, 2566-2720 and 2855-2935, so no hunk overlaps.
  Check with `git merge-tree` against the FEAT-931 branch before `/sdd-done`. FEAT-931's request tools
  dispatch through `_execute_tool_impl`, so they get per-dispatch guards with no extra change.

### External Dependencies
None.

---

## Decisions

```yaml
schema_version: 1
document_id: tools-abstract-tech-debt
entries:
  - id: per-dispatch-tool-output-guards
    statement: A ToolManager dispatch passes its TOOL_OUTPUT redaction flag and guardrail pipeline to AbstractTool.execute through a task-local scope and never writes them onto the tool instance.
    relation: constrains
    about: [tools]
    targets: [sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager._execute_tool_impl, sym:packages/ai-parrot/src/parrot/tools/abstract.py#AbstractTool.execute]
    contradicts: []
    supersedes: []
    rationale: Tool instances are shared by reference across managers (clone(), per-user sessions); instance state written per dispatch is read back after an await, so a concurrent dispatch through another manager replaced it (issue:63f442de9162).
    rejected_alternatives: [per-instance lock on every dispatch, passing the guards as underscore kwargs to execute(), removing registration-time stamping]
  - id: clone-carries-tool-output-guards
    statement: ToolManager.clone carries the owning bot's enable_redaction flag and TOOL_OUTPUT pipeline by reference, as it carries the TOOL_CALL pipeline.
    relation: requires
    about: [tools]
    targets: [sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.clone]
    contradicts: []
    supersedes: []
    rationale: Per-user session clones are the dispatch path for Telegram and FEAT-593 overrides; without the pipeline they ran tool results without the bot's TOOL_OUTPUT guardrails.
    rejected_alternatives: [callers of clone() re-stamping the guards themselves]
```

## Decision Waivers

## Consequences

<!-- decision-audit: input_digest=sha256:d9453de30650b01438617e584cff277088691aee53e3308aacc3fed6b4cb9661 evaluation_digest=sha256:91e262dd1d4288c37c67d622b6b3a1fb96b10039dd38d207714cc78ab7119330 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:tools-abstract-tech-debt#per-dispatch-tool-output-guards@1; scope: sym:packages/ai-parrot/src/parrot/tools/abstract.py#AbstractTool.execute; message: sym:packages/ai-parrot/src/parrot/tools/abstract.py#AbstractTool.execute impacts 36 dependent(s): sym:packages/ai-parrot-integrations/tests/voice/test_voice_demo_tools.py#TestVoiceDemoSlowToolIsBounded.test_slow_tool_actually_awaits_the_bounded_delay, sym:packages/ai-parrot-integrations/tests/voice/test_voice_demo_tools.py#TestVoiceDemoSlowToolIsBounded.test_zero_delay_never_calls_sleep, sym:packages/ai-parrot-integrations/tests/voice/test_voice_demo_tools.py#TestVoiceDemoToolReturnsSpeechAndDisplay.test_gemini_and_nova_bots_get_semantically_identical_output, sym:packages/ai-parrot-integrations/tests/voice/test_voice_demo_tools.py#TestVoiceDemoToolReturnsSpeechAndDisplay.test_missing_location_falls_back_to_generic_label, sym:packages/ai-parrot-integrations/tests/voice/test_voice_demo_tools.py#TestVoiceDemoToolReturnsSpeechAndDisplay.test_voice_demo_tool_returns_speech_and_display, sym:packages/ai-parrot-server/src/parrot/handlers/studio/testing/__init__.py#StudioToolExecuteHandler._run_tool, sym:packages/ai-parrot-server/src/parrot/handlers/studio/testing/__init__.py#StudioToolExecuteHandler.post, sym:packages/ai-parrot-server/tests/handlers/test_stream_cli_roundtrip.py#_FakeBot.ask_stream, sym:packages/ai-parrot-server/tests/handlers/test_stream_cli_roundtrip.py#test_server_mode_end_to_end, sym:packages/ai-parrot-server/tests/handlers/test_stream_tool_events.py#_FakeBot.ask_stream, sym:packages/ai-parrot-tools/src/parrot_tools/materialize_widget.py#MaterializeWidgetTool._execute, sym:packages/ai-parrot-tools/src/parrot_tools/materialize_widget.py#MaterializeWidgetTool._materialize, sym:packages/ai-parrot/tests/cli/test_session.py#_FakeBot.ask_stream, sym:packages/ai-parrot/tests/cli/test_session.py#test_runner_live_tool_events_scoped, sym:packages/ai-parrot/tests/integration/test_cli_connections_e2e.py#test_e2e_cli_login_connect_tool_call, sym:packages/ai-parrot/tests/integration/test_security_guardrails_e2e.py#test_tool_output_injection_e2e, sym:packages/ai-parrot/tests/tools/test_scope_enforcement.py#test_scope_error_is_structured_tool_result, sym:packages/ai-parrot/tests/tools/test_scope_enforcement.py#test_standalone_tool_refuses_before_side_effects, sym:packages/ai-parrot/tests/tools/test_scope_enforcement.py#test_standalone_tool_runs_inside_a_valid_scope, sym:packages/ai-parrot/tests/tools/test_scope_enforcement.py#test_toolkit_gate_runs_before_ensure_open_and_pre_execute, sym:packages/ai-parrot/tests/tools/test_server_managed_per_call.py#test_missing_scope_does_not_reach_the_method, sym:packages/ai-parrot/tests/tools/test_server_managed_per_call.py#test_server_managed_method_param_hidden_and_llm_value_dropped, sym:packages/ai-parrot/tests/tools/test_server_managed_per_call.py#test_standalone_tool_receives_scope_tenant, sym:packages/ai-parrot/tests/unit/events/lifecycle/test_turn_scope.py#test_real_tool_events_reach_scoped_global_subscriber, sym:packages/ai-parrot/tests/unit/test_tool_credential_seam.py#test_credential_is_reset_after_execute, sym:packages/ai-parrot/tests/unit/test_tool_credential_seam.py#test_credential_required_raised_on_miss, sym:packages/ai-parrot/tests/unit/test_tool_credential_seam.py#test_credentialed_tool_receives_credential_via_contextvar, sym:packages/ai-parrot/tests/unit/test_tool_credential_seam.py#test_fail_closed_no_identity, sym:packages/ai-parrot/tests/unit/test_tool_credential_seam.py#test_no_credential_tool_ignores_broker_kwargs, sym:packages/ai-parrot/tests/unit/test_tool_credential_seam.py#test_no_credential_tool_runs_unchanged, sym:packages/ai-parrot/tests/unit/test_tool_credential_seam.py#test_secret_not_in_tool_args, sym:packages/ai-parrot/tests/unit/test_tool_credential_seam.py#test_toolkit_tool_hit_executes_with_credential, sym:packages/ai-parrot/tests/unit/test_tool_credential_seam.py#test_toolkit_tool_miss_raises_credential_required_before_body, sym:packages/ai-parrot/tests/unit/tools/test_token_budget_propagation.py#TestToolPropagation.test_abstract_tool_execute_reraises_budget_error, sym:packages/ai-parrot/tests/unit/tools/test_token_budget_propagation.py#TestToolPropagation.test_authorization_required_still_escapes, sym:packages/ai-parrot/tests/unit/tools/test_token_budget_propagation.py#TestToolPropagation.test_plain_error_still_converted
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:tools-abstract-tech-debt#clone-carries-tool-output-guards@1; scope: sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.clone; message: sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.clone impacts 29 dependent(s): sym:packages/ai-parrot-integrations/src/parrot/integrations/telegram/wrapper.py#TelegramAgentWrapper._finalize_login_attempt, sym:packages/ai-parrot-integrations/src/parrot/integrations/telegram/wrapper.py#TelegramAgentWrapper._finish_authentication, sym:packages/ai-parrot-integrations/src/parrot/integrations/telegram/wrapper.py#TelegramAgentWrapper._initialize_user_context, sym:packages/ai-parrot-integrations/src/parrot/integrations/telegram/wrapper.py#TelegramAgentWrapper._resolve_agent_for_request, sym:packages/ai-parrot-integrations/src/parrot/integrations/telegram/wrapper.py#TelegramAgentWrapper.handle_web_app_data, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._apply_user_toolkit_overrides, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._post_with_agent, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._setup_agent_tools, sym:packages/ai-parrot-server/tests/studio/test_tooling_identity.py#test_apply_overrides_session_keys_use_ref, sym:packages/ai-parrot-server/tests/studio/test_tooling_identity.py#test_mcp_helper_session_key_matches_override_write_key, sym:packages/ai-parrot-server/tests/studio/test_tooling_integration.py#test_user_override_session_isolation, sym:packages/ai-parrot-server/tests/studio/test_two_tenant_identity.py#_hydrated_token, sym:packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py#test_changed_revision_rebuilds_session_manager, sym:packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py#test_current_marker_short_circuits_rebuild, sym:packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py#test_no_overrides_returns_existing_manager_unchanged, sym:packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py#test_replace_not_duplicate, sym:packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py#test_secret_refs_do_not_rebind_the_tooling_ref, sym:packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py#test_stale_override_key_is_ignored, sym:packages/ai-parrot-server/tests/unit/test_agenttalk_without_mongodb.py#test_toolkit_overrides_without_mongodb, sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot._build_prompt, sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot._toolless_prompt_builder, sym:packages/ai-parrot/src/parrot/bots/mixins/identity.py#IdentityMixin.__init__, sym:packages/ai-parrot/src/parrot/bots/mixins/identity.py#IdentityMixin._build_prompt, sym:packages/ai-parrot/src/parrot/bots/mixins/identity.py#IdentityMixin._configure_identity, sym:packages/ai-parrot/src/parrot/bots/mixins/identity.py#IdentityMixin._reload_identity, sym:packages/ai-parrot/tests/tools/test_host_toolkit_param_hook.py#test_phase_override_and_register_toolkit_and_clone, sym:packages/ai-parrot/tests/unit/bots/test_pandasagent_use_tools.py#test_toolless_builder_drops_tenant_skill_layers, sym:packages/ai-parrot/tests/unit/bots/test_pandasagent_use_tools.py#test_toolless_builder_is_a_clone, sym:packages/ai-parrot/tests/unit/tools/test_internal_tool_exclusion.py#test_recovery_tool_registered_and_hidden
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:tools-abstract-tech-debt#per-dispatch-tool-output-guards@1; scope: sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager._execute_tool_impl; message: sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager._execute_tool_impl impacts 84 dependent(s): sym:packages/ai-parrot-client-openai/src/parrot/clients/openai/codex_tool_bridge.py#CodexToolBridge.execute_mcp_tool, sym:packages/ai-parrot/src/parrot/clients/base.py#AbstractClient._execute_tool, sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.execute_tool, sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.execute_tool_call, sym:packages/ai-parrot/tests/auth/test_pending_auth.py#test_toolmanager_records_needs_auth, sym:packages/ai-parrot/tests/auth/test_retry_safety.py#test_toolmanager_marks_and_records, sym:packages/ai-parrot/tests/tools/compression/test_manager_integration.py#TestStagePlacement.test_after_tool_call_event_fields, sym:packages/ai-parrot/tests/tools/compression/test_manager_integration.py#TestStagePlacement.test_both_tool_routes, sym:packages/ai-parrot/tests/tools/compression/test_manager_integration.py#TestStagePlacement.test_extraction_sees_original, sym:packages/ai-parrot/tests/tools/compression/test_manager_integration.py#TestStagePlacement.test_kill_switch_restores_behavior, sym:packages/ai-parrot/tests/tools/compression/test_manager_integration.py#TestStagePlacement.test_result_metadata_receives_compression_fields_directly, sym:packages/ai-parrot/tests/tools/test_host_walk_enforcement.py#test_walked_standalone_write_approved_one_write_and_direct_refused, sym:packages/ai-parrot/tests/tools/test_host_walk_enforcement.py#test_walked_standalone_write_without_guard_zero_writes, sym:packages/ai-parrot/tests/tools/test_host_walk_enforcement.py#test_walked_toolkit_write_is_enforced, sym:packages/ai-parrot/tests/tools/test_host_write_confirmation.py#test_host_write_approved_executes_once, sym:packages/ai-parrot/tests/tools/test_host_write_confirmation.py#test_host_write_rejected_executes_zero, sym:packages/ai-parrot/tests/tools/test_host_write_confirmation.py#test_host_write_without_guard_zero_writes, sym:packages/ai-parrot/tests/tools/test_host_write_confirmation.py#test_standalone_host_write_approve_once_one_write, sym:packages/ai-parrot/tests/tools/test_host_write_confirmation.py#test_standalone_host_write_rejected_and_unguarded_zero, sym:packages/ai-parrot/tests/tools/test_request_tool_enforcement.py#test_approved_call_executes_once_with_same_envelope, sym:packages/ai-parrot/tests/tools/test_request_tool_enforcement.py#test_confirmation_denial_prevents_execution, sym:packages/ai-parrot/tests/tools/test_request_tool_enforcement.py#test_mismatched_request_tool_key_is_rejected, sym:packages/ai-parrot/tests/tools/test_request_tool_enforcement.py#test_request_tool_guardrail_denial_is_observed_as_not_executed, sym:packages/ai-parrot/tests/tools/test_request_tool_enforcement.py#test_request_tool_resolution_does_not_stamp_the_instance, sym:packages/ai-parrot/tests/tools/test_request_tool_enforcement.py#test_request_tool_resolver_denial_prevents_execution, sym:packages/ai-parrot/tests/tools/test_request_tool_enforcement.py#test_request_tool_wins_name_collision_and_empty_overlay_falls_through, sym:packages/ai-parrot/tests/tools/test_request_tool_enforcement.py#test_request_tools_do_not_mutate_registry, sym:packages/ai-parrot/tests/tools/test_request_tool_enforcement.py#test_tool_call_guardrail_denial_prevents_execution, sym:packages/ai-parrot/tests/tools/test_server_managed_per_call.py#test_tool_manager_path_drops_llm_value, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestDefaultResultContractUnchanged.test_abstracttool_default_returns_reduced_payload, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestDefaultResultContractUnchanged.test_error_tool_default_raises, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestDefaultResultContractUnchanged.test_resolver_denies_tooldef_default_unaffected, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestDefaultResultContractUnchanged.test_tooldefinition_default_returns_raw_value, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultErrorAndAuthStatuses.test_authorization_required_converted_to_toolresult, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultErrorAndAuthStatuses.test_confirmation_cancelled_returned_not_success, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultErrorAndAuthStatuses.test_error_status_returned_not_raised, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultErrorAndAuthStatuses.test_resolver_exception_propagates_full_mode, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultErrorAndAuthStatuses.test_unknown_tool_not_found, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultHooksOnceBeforeCompression.test_failed_operation_does_not_run_success_hooks, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultHooksOnceBeforeCompression.test_hook_observes_original_payload_once, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultHooksOnceBeforeCompression.test_sync_full_mode_function_does_not_block_event_loop, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultOutputFieldsObeyGuards.test_display_data_fail_closed_scrub_error_never_leaks_original, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultOutputFieldsObeyGuards.test_display_data_processing_exception_is_suppressed_not_leaked, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultOutputFieldsObeyGuards.test_display_data_scrub_removes_secret_key, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultOutputFieldsObeyGuards.test_display_data_suppressed_when_no_longer_a_dict, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultOutputFieldsObeyGuards.test_no_guard_configuration_leaves_fields_untouched, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultOutputFieldsObeyGuards.test_voice_text_block_uses_safe_placeholder, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultOutputFieldsObeyGuards.test_voice_text_flag_recorded_in_metadata, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultOutputFieldsObeyGuards.test_voice_text_transform, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultPreservesEnforcementOrder.test_grant_deny_skips_confirmation_and_execution, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultPreservesEnforcementOrder.test_grant_then_confirm_order_full_mode, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultPreservesEnforcementOrder.test_guardrail_blocks_before_dispatch, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultPreservesEnforcementOrder.test_resolver_allows_tooldef_full_mode, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultPreservesEnforcementOrder.test_resolver_denies_tooldef_full_mode, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultPreservesVoiceDisplayAndStatus.test_abstracttool_full_result, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultPreservesVoiceDisplayAndStatus.test_tooldefinition_full_result_does_not_interpret_dict_as_envelope, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultPreservesVoiceDisplayAndStatus.test_tooldefinition_full_result_preserves_returned_toolresult, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultPreservesVoiceDisplayAndStatus.test_tooldefinition_full_result_wraps_raw_value, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultPreservesVoiceDisplayAndStatus.test_toolkittool_full_result, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultSharedToolContextIsolation.test_cancellation_releases_lock_for_next_invocation, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultSharedToolContextIsolation.test_different_instances_run_concurrently, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultSharedToolContextIsolation.test_shared_instance_serializes_full_mode_calls, sym:packages/ai-parrot/tests/tools/working_memory/task_memory/test_manager_observer.py#test_branch_matrix_abstract_tool_success_and_error, sym:packages/ai-parrot/tests/tools/working_memory/task_memory/test_manager_observer.py#test_branch_matrix_full_result_definition_branch, sym:packages/ai-parrot/tests/tools/working_memory/task_memory/test_manager_observer.py#test_branch_matrix_full_result_mode_is_observed_once, sym:packages/ai-parrot/tests/tools/working_memory/task_memory/test_manager_observer.py#test_branch_matrix_tool_definition_success_and_failure, sym:packages/ai-parrot/tests/tools/working_memory/task_memory/test_manager_observer.py#test_branch_matrix_unknown_tool_never_starts, sym:packages/ai-parrot/tests/tools/working_memory/task_memory/test_manager_observer.py#test_disabled_clone_concurrent_dispatches_do_not_share_observation, sym:packages/ai-parrot/tests/tools/working_memory/task_memory/test_manager_observer.py#test_disabled_clone_does_not_inherit_the_observer, sym:packages/ai-parrot/tests/tools/working_memory/task_memory/test_manager_observer.py#test_disabled_clone_guard_behaviour_unchanged_when_disabled, sym:packages/ai-parrot/tests/tools/working_memory/task_memory/test_manager_observer.py#test_disabled_clone_no_observer_is_byte_identical, sym:packages/ai-parrot/tests/tools/working_memory/task_memory/test_manager_observer.py#test_guard_order_cancellation_is_not_swallowed, sym:packages/ai-parrot/tests/tools/working_memory/task_memory/test_manager_observer.py#test_guard_order_cancellation_releases_the_full_result_lock, sym:packages/ai-parrot/tests/tools/working_memory/task_memory/test_manager_observer.py#test_guard_order_denial_invokes_no_body_and_no_start, sym:packages/ai-parrot/tests/tools/working_memory/task_memory/test_manager_observer.py#test_guard_order_durable_failure_prevents_the_body, sym:packages/ai-parrot/tests/tools/working_memory/task_memory/test_manager_observer.py#test_guard_order_start_is_written_before_the_body_runs, sym:packages/ai-parrot/tests/unit/auth/test_pending_collector.py#test_toolmanager_records_needs_auth, sym:packages/ai-parrot/tests/unit/test_auth_required.py#TestToolManagerAuthRequired.test_auth_required_preserves_metadata, sym:packages/ai-parrot/tests/unit/test_auth_required.py#TestToolManagerAuthRequired.test_auth_required_to_tool_result, sym:packages/ai-parrot/tests/unit/test_auth_required.py#TestToolManagerAuthRequired.test_generic_exceptions_still_propagate, sym:packages/ai-parrot/tests/unit/test_tool_credential_seam.py#test_toolmanager_catches_credential_required, sym:tests/integration/oauth2/test_connections_isolation_matrix.py#test_credential_required_serialization, sym:tests/integration/oauth2/test_e2e_auth_envelope.py#test_authorization_required_roundtrip_both_signals, sym:tests/integration/oauth2/test_e2e_chat_partial_execution_auth.py#test_e2e_chat_partial_execution_auth

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, skills, tools
- Unmapped tags: concurrency, guardrails, ledger-fix, redaction
- Targets resolved: 3/3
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
    "targets_resolved": 3,
    "targets_total": 3,
    "unmapped_tags": [
      "concurrency",
      "guardrails",
      "ledger-fix",
      "redaction"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:91e262dd1d4288c37c67d622b6b3a1fb96b10039dd38d207714cc78ab7119330",
  "exit_code": 0,
  "findings": [
    {
      "blocking": false,
      "fingerprint": "sha256:12b0211eeab133db635d9c1b7b8820181eec5365ea1e97e4108ce2de96727c1f",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/tools/abstract.py#AbstractTool.execute impacts 36 dependent(s): sym:packages/ai-parrot-integrations/tests/voice/test_voice_demo_tools.py#TestVoiceDemoSlowToolIsBounded.test_slow_tool_actually_awaits_the_bounded_delay, sym:packages/ai-parrot-integrations/tests/voice/test_voice_demo_tools.py#TestVoiceDemoSlowToolIsBounded.test_zero_delay_never_calls_sleep, sym:packages/ai-parrot-integrations/tests/voice/test_voice_demo_tools.py#TestVoiceDemoToolReturnsSpeechAndDisplay.test_gemini_and_nova_bots_get_semantically_identical_output, sym:packages/ai-parrot-integrations/tests/voice/test_voice_demo_tools.py#TestVoiceDemoToolReturnsSpeechAndDisplay.test_missing_location_falls_back_to_generic_label, sym:packages/ai-parrot-integrations/tests/voice/test_voice_demo_tools.py#TestVoiceDemoToolReturnsSpeechAndDisplay.test_voice_demo_tool_returns_speech_and_display, sym:packages/ai-parrot-server/src/parrot/handlers/studio/testing/__init__.py#StudioToolExecuteHandler._run_tool, sym:packages/ai-parrot-server/src/parrot/handlers/studio/testing/__init__.py#StudioToolExecuteHandler.post, sym:packages/ai-parrot-server/tests/handlers/test_stream_cli_roundtrip.py#_FakeBot.ask_stream, sym:packages/ai-parrot-server/tests/handlers/test_stream_cli_roundtrip.py#test_server_mode_end_to_end, sym:packages/ai-parrot-server/tests/handlers/test_stream_tool_events.py#_FakeBot.ask_stream, sym:packages/ai-parrot-tools/src/parrot_tools/materialize_widget.py#MaterializeWidgetTool._execute, sym:packages/ai-parrot-tools/src/parrot_tools/materialize_widget.py#MaterializeWidgetTool._materialize, sym:packages/ai-parrot/tests/cli/test_session.py#_FakeBot.ask_stream, sym:packages/ai-parrot/tests/cli/test_session.py#test_runner_live_tool_events_scoped, sym:packages/ai-parrot/tests/integration/test_cli_connections_e2e.py#test_e2e_cli_login_connect_tool_call, sym:packages/ai-parrot/tests/integration/test_security_guardrails_e2e.py#test_tool_output_injection_e2e, sym:packages/ai-parrot/tests/tools/test_scope_enforcement.py#test_scope_error_is_structured_tool_result, sym:packages/ai-parrot/tests/tools/test_scope_enforcement.py#test_standalone_tool_refuses_before_side_effects, sym:packages/ai-parrot/tests/tools/test_scope_enforcement.py#test_standalone_tool_runs_inside_a_valid_scope, sym:packages/ai-parrot/tests/tools/test_scope_enforcement.py#test_toolkit_gate_runs_before_ensure_open_and_pre_execute, sym:packages/ai-parrot/tests/tools/test_server_managed_per_call.py#test_missing_scope_does_not_reach_the_method, sym:packages/ai-parrot/tests/tools/test_server_managed_per_call.py#test_server_managed_method_param_hidden_and_llm_value_dropped, sym:packages/ai-parrot/tests/tools/test_server_managed_per_call.py#test_standalone_tool_receives_scope_tenant, sym:packages/ai-parrot/tests/unit/events/lifecycle/test_turn_scope.py#test_real_tool_events_reach_scoped_global_subscriber, sym:packages/ai-parrot/tests/unit/test_tool_credential_seam.py#test_credential_is_reset_after_execute, sym:packages/ai-parrot/tests/unit/test_tool_credential_seam.py#test_credential_required_raised_on_miss, sym:packages/ai-parrot/tests/unit/test_tool_credential_seam.py#test_credentialed_tool_receives_credential_via_contextvar, sym:packages/ai-parrot/tests/unit/test_tool_credential_seam.py#test_fail_closed_no_identity, sym:packages/ai-parrot/tests/unit/test_tool_credential_seam.py#test_no_credential_tool_ignores_broker_kwargs, sym:packages/ai-parrot/tests/unit/test_tool_credential_seam.py#test_no_credential_tool_runs_unchanged, sym:packages/ai-parrot/tests/unit/test_tool_credential_seam.py#test_secret_not_in_tool_args, sym:packages/ai-parrot/tests/unit/test_tool_credential_seam.py#test_toolkit_tool_hit_executes_with_credential, sym:packages/ai-parrot/tests/unit/test_tool_credential_seam.py#test_toolkit_tool_miss_raises_credential_required_before_body, sym:packages/ai-parrot/tests/unit/tools/test_token_budget_propagation.py#TestToolPropagation.test_abstract_tool_execute_reraises_budget_error, sym:packages/ai-parrot/tests/unit/tools/test_token_budget_propagation.py#TestToolPropagation.test_authorization_required_still_escapes, sym:packages/ai-parrot/tests/unit/tools/test_token_budget_propagation.py#TestToolPropagation.test_plain_error_still_converted",
      "participants": [
        {
          "decision_id": "adr:spec:tools-abstract-tech-debt#per-dispatch-tool-output-guards",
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
      "fingerprint": "sha256:351885c88e27ec3fdaca09a86f371fdc66ece131edb86158d9b3fd71ec1e083a",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.clone impacts 29 dependent(s): sym:packages/ai-parrot-integrations/src/parrot/integrations/telegram/wrapper.py#TelegramAgentWrapper._finalize_login_attempt, sym:packages/ai-parrot-integrations/src/parrot/integrations/telegram/wrapper.py#TelegramAgentWrapper._finish_authentication, sym:packages/ai-parrot-integrations/src/parrot/integrations/telegram/wrapper.py#TelegramAgentWrapper._initialize_user_context, sym:packages/ai-parrot-integrations/src/parrot/integrations/telegram/wrapper.py#TelegramAgentWrapper._resolve_agent_for_request, sym:packages/ai-parrot-integrations/src/parrot/integrations/telegram/wrapper.py#TelegramAgentWrapper.handle_web_app_data, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._apply_user_toolkit_overrides, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._post_with_agent, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._setup_agent_tools, sym:packages/ai-parrot-server/tests/studio/test_tooling_identity.py#test_apply_overrides_session_keys_use_ref, sym:packages/ai-parrot-server/tests/studio/test_tooling_identity.py#test_mcp_helper_session_key_matches_override_write_key, sym:packages/ai-parrot-server/tests/studio/test_tooling_integration.py#test_user_override_session_isolation, sym:packages/ai-parrot-server/tests/studio/test_two_tenant_identity.py#_hydrated_token, sym:packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py#test_changed_revision_rebuilds_session_manager, sym:packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py#test_current_marker_short_circuits_rebuild, sym:packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py#test_no_overrides_returns_existing_manager_unchanged, sym:packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py#test_replace_not_duplicate, sym:packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py#test_secret_refs_do_not_rebind_the_tooling_ref, sym:packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py#test_stale_override_key_is_ignored, sym:packages/ai-parrot-server/tests/unit/test_agenttalk_without_mongodb.py#test_toolkit_overrides_without_mongodb, sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot._build_prompt, sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot._toolless_prompt_builder, sym:packages/ai-parrot/src/parrot/bots/mixins/identity.py#IdentityMixin.__init__, sym:packages/ai-parrot/src/parrot/bots/mixins/identity.py#IdentityMixin._build_prompt, sym:packages/ai-parrot/src/parrot/bots/mixins/identity.py#IdentityMixin._configure_identity, sym:packages/ai-parrot/src/parrot/bots/mixins/identity.py#IdentityMixin._reload_identity, sym:packages/ai-parrot/tests/tools/test_host_toolkit_param_hook.py#test_phase_override_and_register_toolkit_and_clone, sym:packages/ai-parrot/tests/unit/bots/test_pandasagent_use_tools.py#test_toolless_builder_drops_tenant_skill_layers, sym:packages/ai-parrot/tests/unit/bots/test_pandasagent_use_tools.py#test_toolless_builder_is_a_clone, sym:packages/ai-parrot/tests/unit/tools/test_internal_tool_exclusion.py#test_recovery_tool_registered_and_hidden",
      "participants": [
        {
          "decision_id": "adr:spec:tools-abstract-tech-debt#clone-carries-tool-output-guards",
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
      "fingerprint": "sha256:c89e6a324fed04c4bf499cb6e8c1ffc04ad7294cd687062e2864e52550a26949",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager._execute_tool_impl impacts 84 dependent(s): sym:packages/ai-parrot-client-openai/src/parrot/clients/openai/codex_tool_bridge.py#CodexToolBridge.execute_mcp_tool, sym:packages/ai-parrot/src/parrot/clients/base.py#AbstractClient._execute_tool, sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.execute_tool, sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.execute_tool_call, sym:packages/ai-parrot/tests/auth/test_pending_auth.py#test_toolmanager_records_needs_auth, sym:packages/ai-parrot/tests/auth/test_retry_safety.py#test_toolmanager_marks_and_records, sym:packages/ai-parrot/tests/tools/compression/test_manager_integration.py#TestStagePlacement.test_after_tool_call_event_fields, sym:packages/ai-parrot/tests/tools/compression/test_manager_integration.py#TestStagePlacement.test_both_tool_routes, sym:packages/ai-parrot/tests/tools/compression/test_manager_integration.py#TestStagePlacement.test_extraction_sees_original, sym:packages/ai-parrot/tests/tools/compression/test_manager_integration.py#TestStagePlacement.test_kill_switch_restores_behavior, sym:packages/ai-parrot/tests/tools/compression/test_manager_integration.py#TestStagePlacement.test_result_metadata_receives_compression_fields_directly, sym:packages/ai-parrot/tests/tools/test_host_walk_enforcement.py#test_walked_standalone_write_approved_one_write_and_direct_refused, sym:packages/ai-parrot/tests/tools/test_host_walk_enforcement.py#test_walked_standalone_write_without_guard_zero_writes, sym:packages/ai-parrot/tests/tools/test_host_walk_enforcement.py#test_walked_toolkit_write_is_enforced, sym:packages/ai-parrot/tests/tools/test_host_write_confirmation.py#test_host_write_approved_executes_once, sym:packages/ai-parrot/tests/tools/test_host_write_confirmation.py#test_host_write_rejected_executes_zero, sym:packages/ai-parrot/tests/tools/test_host_write_confirmation.py#test_host_write_without_guard_zero_writes, sym:packages/ai-parrot/tests/tools/test_host_write_confirmation.py#test_standalone_host_write_approve_once_one_write, sym:packages/ai-parrot/tests/tools/test_host_write_confirmation.py#test_standalone_host_write_rejected_and_unguarded_zero, sym:packages/ai-parrot/tests/tools/test_request_tool_enforcement.py#test_approved_call_executes_once_with_same_envelope, sym:packages/ai-parrot/tests/tools/test_request_tool_enforcement.py#test_confirmation_denial_prevents_execution, sym:packages/ai-parrot/tests/tools/test_request_tool_enforcement.py#test_mismatched_request_tool_key_is_rejected, sym:packages/ai-parrot/tests/tools/test_request_tool_enforcement.py#test_request_tool_guardrail_denial_is_observed_as_not_executed, sym:packages/ai-parrot/tests/tools/test_request_tool_enforcement.py#test_request_tool_resolution_does_not_stamp_the_instance, sym:packages/ai-parrot/tests/tools/test_request_tool_enforcement.py#test_request_tool_resolver_denial_prevents_execution, sym:packages/ai-parrot/tests/tools/test_request_tool_enforcement.py#test_request_tool_wins_name_collision_and_empty_overlay_falls_through, sym:packages/ai-parrot/tests/tools/test_request_tool_enforcement.py#test_request_tools_do_not_mutate_registry, sym:packages/ai-parrot/tests/tools/test_request_tool_enforcement.py#test_tool_call_guardrail_denial_prevents_execution, sym:packages/ai-parrot/tests/tools/test_server_managed_per_call.py#test_tool_manager_path_drops_llm_value, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestDefaultResultContractUnchanged.test_abstracttool_default_returns_reduced_payload, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestDefaultResultContractUnchanged.test_error_tool_default_raises, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestDefaultResultContractUnchanged.test_resolver_denies_tooldef_default_unaffected, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestDefaultResultContractUnchanged.test_tooldefinition_default_returns_raw_value, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultErrorAndAuthStatuses.test_authorization_required_converted_to_toolresult, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultErrorAndAuthStatuses.test_confirmation_cancelled_returned_not_success, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultErrorAndAuthStatuses.test_error_status_returned_not_raised, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultErrorAndAuthStatuses.test_resolver_exception_propagates_full_mode, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultErrorAndAuthStatuses.test_unknown_tool_not_found, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultHooksOnceBeforeCompression.test_failed_operation_does_not_run_success_hooks, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultHooksOnceBeforeCompression.test_hook_observes_original_payload_once, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultHooksOnceBeforeCompression.test_sync_full_mode_function_does_not_block_event_loop, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultOutputFieldsObeyGuards.test_display_data_fail_closed_scrub_error_never_leaks_original, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultOutputFieldsObeyGuards.test_display_data_processing_exception_is_suppressed_not_leaked, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultOutputFieldsObeyGuards.test_display_data_scrub_removes_secret_key, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultOutputFieldsObeyGuards.test_display_data_suppressed_when_no_longer_a_dict, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultOutputFieldsObeyGuards.test_no_guard_configuration_leaves_fields_untouched, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultOutputFieldsObeyGuards.test_voice_text_block_uses_safe_placeholder, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultOutputFieldsObeyGuards.test_voice_text_flag_recorded_in_metadata, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultOutputFieldsObeyGuards.test_voice_text_transform, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultPreservesEnforcementOrder.test_grant_deny_skips_confirmation_and_execution, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultPreservesEnforcementOrder.test_grant_then_confirm_order_full_mode, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultPreservesEnforcementOrder.test_guardrail_blocks_before_dispatch, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultPreservesEnforcementOrder.test_resolver_allows_tooldef_full_mode, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultPreservesEnforcementOrder.test_resolver_denies_tooldef_full_mode, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultPreservesVoiceDisplayAndStatus.test_abstracttool_full_result, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultPreservesVoiceDisplayAndStatus.test_tooldefinition_full_result_does_not_interpret_dict_as_envelope, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultPreservesVoiceDisplayAndStatus.test_tooldefinition_full_result_preserves_returned_toolresult, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultPreservesVoiceDisplayAndStatus.test_tooldefinition_full_result_wraps_raw_value, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultPreservesVoiceDisplayAndStatus.test_toolkittool_full_result, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultSharedToolContextIsolation.test_cancellation_releases_lock_for_next_invocation, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultSharedToolContextIsolation.test_different_instances_run_concurrently, sym:packages/ai-parrot/tests/tools/test_toolmanager_full_result.py#TestFullResultSharedToolContextIsolation.test_shared_instance_serializes_full_mode_calls, sym:packages/ai-parrot/tests/tools/working_memory/task_memory/test_manager_observer.py#test_branch_matrix_abstract_tool_success_and_error, sym:packages/ai-parrot/tests/tools/working_memory/task_memory/test_manager_observer.py#test_branch_matrix_full_result_definition_branch, sym:packages/ai-parrot/tests/tools/working_memory/task_memory/test_manager_observer.py#test_branch_matrix_full_result_mode_is_observed_once, sym:packages/ai-parrot/tests/tools/working_memory/task_memory/test_manager_observer.py#test_branch_matrix_tool_definition_success_and_failure, sym:packages/ai-parrot/tests/tools/working_memory/task_memory/test_manager_observer.py#test_branch_matrix_unknown_tool_never_starts, sym:packages/ai-parrot/tests/tools/working_memory/task_memory/test_manager_observer.py#test_disabled_clone_concurrent_dispatches_do_not_share_observation, sym:packages/ai-parrot/tests/tools/working_memory/task_memory/test_manager_observer.py#test_disabled_clone_does_not_inherit_the_observer, sym:packages/ai-parrot/tests/tools/working_memory/task_memory/test_manager_observer.py#test_disabled_clone_guard_behaviour_unchanged_when_disabled, sym:packages/ai-parrot/tests/tools/working_memory/task_memory/test_manager_observer.py#test_disabled_clone_no_observer_is_byte_identical, sym:packages/ai-parrot/tests/tools/working_memory/task_memory/test_manager_observer.py#test_guard_order_cancellation_is_not_swallowed, sym:packages/ai-parrot/tests/tools/working_memory/task_memory/test_manager_observer.py#test_guard_order_cancellation_releases_the_full_result_lock, sym:packages/ai-parrot/tests/tools/working_memory/task_memory/test_manager_observer.py#test_guard_order_denial_invokes_no_body_and_no_start, sym:packages/ai-parrot/tests/tools/working_memory/task_memory/test_manager_observer.py#test_guard_order_durable_failure_prevents_the_body, sym:packages/ai-parrot/tests/tools/working_memory/task_memory/test_manager_observer.py#test_guard_order_start_is_written_before_the_body_runs, sym:packages/ai-parrot/tests/unit/auth/test_pending_collector.py#test_toolmanager_records_needs_auth, sym:packages/ai-parrot/tests/unit/test_auth_required.py#TestToolManagerAuthRequired.test_auth_required_preserves_metadata, sym:packages/ai-parrot/tests/unit/test_auth_required.py#TestToolManagerAuthRequired.test_auth_required_to_tool_result, sym:packages/ai-parrot/tests/unit/test_auth_required.py#TestToolManagerAuthRequired.test_generic_exceptions_still_propagate, sym:packages/ai-parrot/tests/unit/test_tool_credential_seam.py#test_toolmanager_catches_credential_required, sym:tests/integration/oauth2/test_connections_isolation_matrix.py#test_credential_required_serialization, sym:tests/integration/oauth2/test_e2e_auth_envelope.py#test_authorization_required_roundtrip_both_signals, sym:tests/integration/oauth2/test_e2e_chat_partial_execution_auth.py#test_e2e_chat_partial_execution_auth",
      "participants": [
        {
          "decision_id": "adr:spec:tools-abstract-tech-debt#per-dispatch-tool-output-guards",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager._execute_tool_impl"
      ],
      "waived_by": null
    }
  ],
  "input_digest": "sha256:d9453de30650b01438617e584cff277088691aee53e3308aacc3fed6b4cb9661",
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
    "structural_revision": "sha256:2dd569cb41fbcfb0a756cd7657bd6bbe6be60b0956bc2642e1dcc4c42fb4c371",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

None. Decided while writing the spec:
- Redaction is manager OR tool (never less scrubbing than today); the pipeline is exactly the manager's.
- Registration stamping stays as the direct-call default; only the dispatch-time stamp goes.
- Executor routing is a follow-up issue, not this feature.

---

## 9. Design Research Cross-Check

Status: skipped (ledger-sourced `/sdd-fix` spec; no exploration document).

---

## 10. Documentation

- **Policy**: `none`. No user-facing API changes; the behavior is documented in the `clone()`,
  `_call_tool_execute()`, `_has_tool_output_guardrails()` and `execute()` docstrings.
- **Pages**: none.
- **API modules**: `parrot.tools.abstract`, `parrot.tools.manager`.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-02 | Jesus Lara (via /sdd-fix) | Initial spec from `issue:63f442de9162` |
