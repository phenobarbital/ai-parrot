# TASK-5856: Per-dispatch TOOL_OUTPUT guards on shared tool instances; clone() carries the bot's guards

**Feature**: FEAT-932 — tools-abstract tech debt
**Spec**: `sdd/specs/tools-abstract-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:63f442de9162`

---

## Context

`ToolManager._execute_tool_impl` stamps its redaction flag and TOOL_OUTPUT pipeline onto the tool
**instance** before dispatch (`manager.py:2152-2160`). `AbstractTool.execute()` reads them back from
`self` after awaiting the body (`abstract.py:1129-1131`, `1225-1227`), and the complete-result path
reads them from the instance again (`manager.py:2667-2668`, `2712`). Instances are shared by
reference across managers (`ToolManager.clone()`), so a concurrent dispatch through another manager
replaces the stamp mid-call. The redaction stamp never goes back down.

`clone()` also drops both settings. It copies `_tool_call_pipeline` (PA-10) but not
`enable_redaction` / `_tool_output_pipeline`, and its two callers (Telegram wrapper, FEAT-593
overrides in `handlers/agent.py`) never set them. So a session clone runs results without the bot's
TOOL_OUTPUT guardrails, and writes `None` over the bot's pipeline on the shared instance.

---

## Scope

- `tools/abstract.py`:
  - add `ToolOutputGuards(NamedTuple)` (`enable_redaction: bool`, `pipeline: Optional[Any]`), the
    `_TOOL_OUTPUT_GUARDS_VAR` ContextVar, `current_tool_output_guards()` and the
    `tool_output_guards_scope(guards)` context manager (set, then reset with its own token in
    `finally`), next to `_A2UI_SURFACE_STATE_VAR`;
  - `AbstractTool._output_guards()`: the scoped value inside a dispatch, else
    `ToolOutputGuards(self.enable_redaction, self._tool_output_pipeline)`;
  - `_has_tool_output_guardrails()` reads `self._output_guards().pipeline`;
  - `execute()` captures `_guards = self._output_guards()` once, before the `try` that runs the body,
    and the success and error scrub gates use `_guards.enable_redaction` / `_guards.pipeline` instead
    of `self.enable_redaction` / `self._tool_output_pipeline`;
  - `_get_full_result_lock` docstring: the lock still serializes `_current_pctx`; it no longer protects
    pipeline stamping.
- `tools/manager.py`:
  - `_output_guards_for(tool)` returns
    `ToolOutputGuards(bool(self.enable_redaction or tool.enable_redaction), self._tool_output_pipeline)`;
  - `_call_tool_execute(..., *, guards=None)` runs `tool.execute(**exec_kwargs)` inside
    `tool_output_guards_scope(guards)` when `guards` is given (approval token behavior unchanged);
  - `_execute_tool_impl`: delete the dispatch-time stamp block (2152-2160), pass
    `guards=self._output_guards_for(tool)` to `_call_tool_execute`, and update the full-result lock
    comment;
  - `_finish_abstract_tool_full_result`: both `_apply_output_guards(...)` calls use
    `self._output_guards_for(tool)`; update the docstring gate wording;
  - `clone()`: copy `enable_redaction` and `_tool_output_pipeline` next to the PA-10
    `_tool_call_pipeline` copy, and list them in the docstring.
- New tests in `packages/ai-parrot/tests/tools/test_tool_output_guards_dispatch.py`.
- File the executor/execution-policy remainder as its own ledger issue
  (`--discovered-from spec:FEAT-932`).

**NOT in scope**: registration-time stamping in `add_tool` / `register_tool` (kept: direct-call
default), executor routing (`_apply_execution_policy`, `ExecutionPolicy`), the FEAT-536 lock itself,
`_current_pctx`.

---

## Files to Create / Modify

| File | Action |
|---|---|
| `packages/ai-parrot/src/parrot/tools/abstract.py` | MODIFY |
| `packages/ai-parrot/src/parrot/tools/manager.py` | MODIFY |
| `packages/ai-parrot/src/parrot/tools/pythonrepl.py` | MODIFY |
| `packages/ai-parrot/tests/tools/test_request_tool_enforcement.py` | MODIFY |
| `packages/ai-parrot/tests/tools/test_tool_output_guards_dispatch.py` | CREATE |

---

## Codebase Contract (Anti-Hallucination)

Verified against `origin/dev` `c2dbf1ab31` (tools/ unchanged at `1b9690bff6`).

### Verified Imports
```python
from contextvars import ContextVar  # abstract.py:7
from typing import TYPE_CHECKING, ClassVar, Dict, Any, Union, Optional, Type  # abstract.py:5 (add Iterator, NamedTuple)
from .abstract import AbstractTool, ToolResult, _run_tool_output_guardrails  # manager.py:10
from parrot.bots.guardrails.pipeline import GuardrailPipeline  # pipeline.py:85; .add() :116; .has_guardrails :135
from parrot.bots.guardrails.base import Guardrail, GuardrailAction, GuardrailContext, GuardrailResult, GuardrailStage
```
`abstract.py` does not import `contextlib`: add `from contextlib import contextmanager`.

### Existing Signatures to Use
```python
# abstract.py
_A2UI_SURFACE_STATE_VAR: ContextVar[Optional[Any]] = ContextVar("_parrot_a2ui_surface_state", default=None)  # :77
def current_a2ui_surface_state() -> Optional[Any]:  # :80
async def _run_tool_output_guardrails(pipeline, value, tool_name) -> tuple[Any, dict]:  # :144
class AbstractTool(ABC):
    enable_redaction: bool = False  # :311
    _tool_output_pipeline: Optional[Any] = None  # :318
    def _get_full_result_lock(self) -> asyncio.Lock:  # :571
    def _has_tool_output_guardrails(self) -> bool:  # :896
    async def execute(self, *args, **kwargs) -> ToolResult:  # :917 (gates at :1129 and :1225)

# manager.py
class ToolManager(MCPToolManagerMixin):
    @staticmethod
    async def _call_tool_execute(tool, exec_kwargs, parameters, approved) -> Any:  # :1727
    async def _observed(self, observation, tool_name, call, *, sync=False, gated=False) -> Any:  # :1738 — awaits call() inline
    async def _execute_tool_impl(...):  # :1875; stamp block :2152-2160; _call_tool_execute lambda :2215
    async def _apply_output_guards(self, enable_redaction, pipeline, tool_name, voice_text, display_data, meta):  # :2460
    async def _finish_abstract_tool_full_result(self, tool_name, tool, tool_kind, result, permission_context):  # :2566; :2667-2668, :2712
    def clone(self, *, include_search_tool: bool = False) -> "ToolManager":  # :2855; PA-10 copy :2907
```

### Does NOT Exist
- ~~`ToolOutputGuards`~~, ~~`tool_output_guards_scope`~~, ~~`current_tool_output_guards`~~, ~~`AbstractTool._output_guards`~~,
  ~~`ToolManager._output_guards_for`~~ — created by this task
- ~~`clone()` copying `enable_redaction` / `_tool_output_pipeline` / `_execution_policy`~~ — none today

---

## Acceptance Criteria

- [ ] No dispatch path writes `enable_redaction` / `_tool_output_pipeline` onto a tool instance.
- [ ] Concurrent default-mode dispatches of one instance via two managers each apply only their own pipeline.
- [ ] A redacting manager's dispatch does not make another manager's later dispatch redact.
- [ ] `clone()` carries both settings by reference; a clone dispatch applies the bot's pipeline.
- [ ] `return_tool_result=True` voice/display guards use the dispatching manager's guards.
- [ ] Direct `tool.execute()` outside a dispatch is unchanged.
- [ ] `current_tool_output_guards()` is `None` after every dispatch, including one whose tool raises.
- [ ] No tool body reads the guard attributes off the instance during a dispatch: `PythonREPLTool`'s own
      redaction follows the dispatching manager's flag.
- [ ] FEAT-931's request-tool tests (merged after this task was filed) assert the per-call guards, not a stamp.
- [ ] The new tests marked "fails on old code" fail against the pre-change `abstract.py` / `manager.py`.
- [ ] Executor remainder filed as a ledger issue discovered from `spec:FEAT-932`.
- [ ] `ruff check` reports nothing new on the changed files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/tools/test_tool_output_guards_dispatch.py packages/ai-parrot/tests/tools/test_request_tool_enforcement.py`
- `pytest packages/ai-parrot/tests/tools/test_toolmanager_full_result.py packages/ai-parrot/tests/integration/test_guardrails_output.py packages/ai-parrot/tests/unit/test_guardrails_scan_tool_output.py packages/ai-parrot/tests/unit/test_guardrails_tool_call_hook.py packages/ai-parrot/tests/test_feat252_containment.py::TestLayer2OutputScrubber::test_scrubber_seam_in_execute packages/ai-parrot/tests/tools/test_host_toolkit_param_hook.py`
- `pytest packages/ai-parrot/tests/tools/working_memory/task_memory/test_manager_observer.py packages/ai-parrot/tests/unit/test_tool_credential_seam.py packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py`

Run from the worktree with `PYTHONPATH=<wt>/packages/ai-parrot/src:<wt>/packages/ai-parrot-server/src`.

---

## Test Specification

`packages/ai-parrot/tests/tools/test_tool_output_guards_dispatch.py`:

| Test | Fails on old code? | Asserts |
|---|---|---|
| `test_dispatch_does_not_stamp_shared_instance` | yes | instance attrs unchanged after another manager's dispatch; that manager's pipeline applied |
| `test_concurrent_dispatch_uses_each_managers_pipeline` | yes | overlapping gated calls via two managers: each result carries only its own TRANSFORM tag |
| `test_redaction_flag_does_not_leak_across_managers` | yes | redacting clone's dispatch, then base dispatch: base result unredacted |
| `test_clone_carries_tool_output_guards` | yes | clone has the same flag/pipeline objects; clone dispatch applies the pipeline |
| `test_full_result_mode_uses_dispatching_managers_guards` | no (guards the finisher change) | `voice_text` guarded by the dispatcher's pipeline, not the registration stamp |
| `test_direct_execute_uses_instance_defaults` | no (G3 guard) | direct `tool.execute()` applies the registration-stamped pipeline |
| `test_guards_scope_is_reset_after_dispatch` | n/a (new API) | `current_tool_output_guards()` is `None` after success and after a raising tool |
| `test_python_repl_redacts_per_dispatching_manager` | yes (old code: the base manager's output comes back redacted; first FEAT-932 commit: the clone's REPL output leaks) | REPL redaction follows the dispatching manager under a custom pipeline without `SecretsGuardrail` |

Import new names (`current_tool_output_guards`) inside the test that needs them, so the other tests
still collect against the old code for the mutation check.

---

## Agent Instructions

1. Work in the FEAT-932 worktree only; run tests with the `PYTHONPATH` above.
2. Implement exactly the Scope; keep the registration stamp and the FEAT-536 lock.
3. Mutation check: copy the pre-change `abstract.py` / `manager.py` over the worktree files temporarily,
   run the new test file, record which tests fail, and restore.
4. `ruff check` the changed files; `black --check` must not report new hunks beyond those at base.
5. Commit code: `fix(tools-abstract-tech-debt): TASK-5856 — per-dispatch TOOL_OUTPUT guards`.
6. Close with `scripts/sdd/close_task.sh`, fill in the Completion Note, commit the SDD state.

---

## Completion Note

**Status**: done (verified) — 2026-12-02. Resolves `issue:63f442de9162` (output-guard part; executor part filed separately).

**Commits** (branch `feat-FEAT-932-tools-abstract-tech-debt`):
- `b863ea6cc6` — per-dispatch TOOL_OUTPUT guards.
- `efb25c94b5` — merge of `origin/dev` after FEAT-931 landed (PR #2217).
- `fdf4cad85d` — FEAT-931's two request-tool tests pinned the dispatch stamp; they now assert the guards the
  call saw (`current_tool_output_guards()`) and that the instance stays untouched.
- `6e4b56e0f0` — `PythonREPLTool._redact_execution_output` reads `self._output_guards()` instead of
  `self.enable_redaction` (codex review finding, see below).

**What changed**
- `abstract.py`: `ToolOutputGuards(enable_redaction, pipeline)`, the `_TOOL_OUTPUT_GUARDS_VAR` ContextVar,
  `tool_output_guards_scope()` and `current_tool_output_guards()`. `AbstractTool._output_guards()` returns the
  bound guards inside a dispatch and the instance's own attributes otherwise. `execute()` captures the guards
  once, before the tool body, and uses that capture on the success and error paths;
  `_has_tool_output_guardrails()` checks the effective pipeline.
- `manager.py`: `_call_tool_execute` binds `_output_guards_for(tool)` around `tool.execute()`; the dispatch-time
  stamp of `enable_redaction` / `_tool_output_pipeline` is gone; the `return_tool_result=True` finisher guards
  `voice_text` / `display_data` with the dispatching manager's guards; `clone()` copies both settings by
  reference. Registration-time stamping (`add_tool` / `register_tool`) is kept as the direct-call default.
- `pythonrepl.py`: the REPL's own scrub follows the dispatching manager. In-process mode runs `_execute_code`
  on a thread (`run_in_executor` does not carry the ContextVar), so its inner scrub still reads the instance
  flag; its success string comes back through the host-side `_execute`, which scrubs it with the bound guards.

**Validation**
- Cached contract (11 operands): 162 passed. Merged tree plus the FEAT-931 dataset-router / AgentTalk suites:
  209 passed.
- Mutation check of `test_tool_output_guards_dispatch.py` against `origin/dev`'s `abstract.py` / `manager.py`
  / `pythonrepl.py`: 7 failed, 1 passed. The pass is `test_direct_execute_uses_instance_defaults`, the G3
  guard, which must pass on both. `test_full_result_mode_uses_dispatching_managers_guards` (marked "no") also
  fails on the old code. `test_python_repl_redacts_per_dispatching_manager` fails on `b863ea6cc6` with the
  exact leak codex reported (`API_KEY=sk-1234abcdefghij|custom`).
- Pre-existing, identical on the main checkout's code: `test_feat252_containment.py` 3 failed + 3 errors and
  `test_pythonrepl_security.py` 1 failed + 10 errors, all `output_dir escapes allowed directories` (those files
  build the REPL without patching `STATIC_DIR`).
- `ruff check`: nothing new (the four findings in `pythonrepl.py` exist at `origin/dev`). `black --check`: no
  hunks beyond those at `origin/dev`.

**Review (codex 0.172.0, on `b863ea6cc6`)**
- P1 "Python REPL still reads the instance redaction flag" — CONFIRM. Verified at `pythonrepl.py:558`; fixed in
  `6e4b56e0f0` with a regression test. No other findings.

**Follow-ups**
- `issue:3c281eae1bbd` (major bug): execution-policy routing (`_executor`) is still stamped onto shared
  instances and dropped by `clone()`, so FEAT-593 override clones skip the bot's sandbox rules.
- `issue:b84eabb5dc40` (group sibling) released: a DuplicateSlugRule false positive, not an `abstract.py` defect.

