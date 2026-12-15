# TASK-6465: Codex scope hook denies the kernel's verdict action

**Feature**: FEAT-1030 — Codex scope hook denies the guard's verdict action
**Spec**: `sdd/specs/tool-optimizations-hooks-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:805da8dd182e`

---

## Context

Implements spec §3 Module 1. `evaluate_scope` (the codex PreToolUse scope guard) denies only the kernel actions
`rewrite` and `block`. Since FEAT-709 the kernel returns `verdict` for a broad runner command with a task plan, so the
codex seat runs the broad command unguarded. This task denies `verdict` too, quoting the verdict command
`guard_bash` already builds, and pins the hook to the real kernel with a contract test.

---

## Scope

**Ladder**: R6 · reuses the deny branch of `evaluate_scope` (`hooks.py:529`) and the command `guard_bash` returns
(`guard.py:190`) · est. 8 LOC

- Keep `guard_bash`'s second return value in `evaluate_scope` and deny `verdict` and `rewrite` with it.
- Update `evaluate_scope`'s docstring.
- Add the four unit tests and the real-kernel integration test of spec §4.

**NOT in scope**: the wiki page (TASK-6466); `test_scope/guard.py`; `worktree_environment.py`; `dispatchers/llm.py`;
`evaluate_read`/`evaluate_shell`/`render_output`/`main`; changing any existing test.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/tool_optimizations/hooks.py` | MODIFY | `evaluate_scope` denies `verdict` (and legacy `rewrite`) quoting the returned command |
| `packages/ai-parrot-tools/tests/tool_optimizations/test_hooks.py` | MODIFY | Four unit tests + one real-kernel test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# hooks.py already has all it needs — add no import (AC5)
import shlex  # verified: packages/ai-parrot-tools/src/parrot_tools/tool_optimizations/hooks.py:38
# test_hooks.py already imports these
import json  # verified: packages/ai-parrot-tools/tests/tool_optimizations/test_hooks.py:4
from parrot_tools.tool_optimizations import hooks as hooks_module  # verified: test_hooks.py:11
from parrot_tools.tool_optimizations.hooks import evaluate_scope  # verified: test_hooks.py:12-21
# used only inside the new integration test (lazy import, see blueprint)
from parrot.flows.dev_loop.test_scope import guard as guard_mod  # verified: packages/ai-parrot/tests/flows/dev_loop/test_scope/test_guard.py:7
from parrot.flows.dev_loop.test_scope.datatypes import Invocation, ScopePlan  # verified: test_guard.py:8
```

### Existing Signatures to Use
```python
# packages/ai-parrot-tools/src/parrot_tools/tool_optimizations/hooks.py
class GuardDecision:  # line 116 — deny: bool (129), reason: str (130), coverage: str (134)
def _load_scope_guard(cwd: Path) -> Optional[tuple[Any, Path]]:  # line 478 — (guard_bash, repo_root) or None
def evaluate_scope(command: str, cwd: Path) -> Optional[GuardDecision]:  # line 510

# packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/guard.py
class GuardOutcome:  # line 28 — action "allow" | "verdict" | "block" (31); argvs: tuple[tuple[str, ...], ...]; message: str
def _task_plan(worktree: Path) -> ScopePlan | None:  # line 50
def guard_bash(command: str, *, worktree: Path) -> tuple[GuardOutcome, str | None]:  # line 147
#   verdict → (GuardOutcome("verdict", (verdict_argv,), msg), "cd <wt> && [source …/bin/activate && ]python scripts/sdd/select_tests.py --tier task --run --verdict --worktree <wt>")  (line 190)

# packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/datatypes.py
class Invocation:  # line 23
class ScopePlan:  # line 48 — every field required: tier, invocations, escalated, core_hits, skipped_escalations, notes

# packages/ai-parrot-tools/tests/tool_optimizations/test_hooks.py
def workspace(tmp_path):  # fixture, line 25
def _run(payload, *, host="claude", cwd=None):  # line 34 — drives main(), returns stdout
def _bash_payload(command):  # line 49
class _Outcome:  # line 428 — stub: _Outcome(action, argvs=(), message="")
```

### Does NOT Exist
- ~~`GuardOutcome(action="rewrite")` from the current kernel~~ — only `allow`, `verdict`, `block` (`guard.py:31`).
- ~~`guard_bash(command, cwd=…)`~~ — the only keyword is `worktree`.
- ~~`ScopePlan(invocations=…)` with defaults~~ — every field is required; build it as `test_guard.py:12` `_plan` does.
- ~~`hooks.evaluate_verdict`~~ or any new helper — the change stays inside `evaluate_scope`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-tools/src/parrot_tools/tool_optimizations/hooks.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-tools/tests/tool_optimizations/test_hooks.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/src/parrot_tools/tool_optimizations/hooks.py#evaluate_scope",
    "sym:packages/ai-parrot-tools/src/parrot_tools/tool_optimizations/hooks.py#_load_scope_guard",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/guard.py#guard_bash",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/guard.py#_task_plan"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `hooks.py` is dependency-light: it loads the kernel by path and never imports `parrot`. Add no import.
- Keep the `try/except Exception` around `guard_bash`: a broken guard must never break the codex session.
- Keep `rewrite`: the hook runs from the main checkout's venv (`scripts/sdd/codex_hook.sh`), the kernel from the
  attempt worktree, so an older kernel can still answer `rewrite`.
- Run tests with `PYTHONPATH=packages/ai-parrot-tools/src:packages/ai-parrot/src` inside the worktree.

---

## Implementation Blueprint

### Steps (in order)
1. Rewrite the deny branch of `evaluate_scope` — *why*: it is the whole behaviour change (spec §2).
2. Update the docstring — *why*: it still names `rewrite` as the only scoped case.
3. Append the tests after the last test of the file — *why*: the existing three `test_scope_*` tests stay unmodified (AC3).

### `packages/ai-parrot-tools/src/parrot_tools/tool_optimizations/hooks.py` (MODIFY) — docstring
```python
# occurrences: 1 each (verified: grep -cF)
# REPLACE the summary line (verified: hooks.py:511)
    """Deny an over-broad pytest inside an sdd-coder attempt (FEAT-563, FEAT-1030).
# REPLACE the two lines (verified: hooks.py:518-519)
#         A denying decision whose reason is the scoped command (rewrite) or
#         the guard message (block); None when the guard is inactive or fails.
# with:
        A denying decision whose reason quotes the command to run instead (``verdict``, or ``rewrite`` from an
        older kernel) or the guard message (``block``); None when the guard is inactive, allows the command,
        or fails.
```

### `packages/ai-parrot-tools/src/parrot_tools/tool_optimizations/hooks.py` (MODIFY) — deny branch
```python
# occurrences: 1 (verified: grep -cF '        outcome, _rewritten = guard_bash(command, worktree=root)')
# REPLACE from `        outcome, _rewritten = guard_bash(command, worktree=root)` (verified: hooks.py:526)
# through the end of the `if outcome.action == "rewrite":` block (verified: hooks.py:529-535) with:
        outcome, rewritten = guard_bash(command, worktree=root)
    except Exception:  # noqa: BLE001
        return None
    # The kernel answers `verdict` since FEAT-709; `rewrite` can still come from an older kernel in the attempt worktree.
    if outcome.action in ("verdict", "rewrite"):
        if isinstance(rewritten, str) and rewritten:
            scoped = rewritten
        else:
            scoped = " && ".join(shlex.join(argv) for argv in outcome.argvs)
        return GuardDecision(
            deny=True,
            reason=f"{outcome.message} Run the scoped command instead: {scoped}",
            coverage="shell",
        )
# keep the `block` branch and the final `return None` exactly as they are (hooks.py:536-540)
```
**Why**: the returned command carries `cd <worktree>` and the activation `select_tests.py` needs (it imports
`parrot`); joining `argvs` alone would drop both. FEAT-1029 made `guard_bash` allow that exact text, so the seat's
resend passes the hook.

### `packages/ai-parrot-tools/tests/tool_optimizations/test_hooks.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'def test_scope_missing_kernel_is_silent(tmp_path):')
# AFTER — append below the end of `test_scope_missing_kernel_is_silent` (verified: test_hooks.py:457-459, end of file)


def test_scope_verdict_denies_with_verdict_command(workspace, monkeypatch):
    """issue:805da8dd182e — the kernel's ``verdict`` is denied for codex, quoting the verdict command."""
    verdict_command = f"cd {workspace} && python scripts/sdd/select_tests.py --tier task --run --verdict"

    def fake(command, *, worktree):
        return _Outcome("verdict", (("python", "scripts/sdd/select_tests.py"),), "uses the verdict"), verdict_command

    monkeypatch.setattr(hooks_module, "_load_scope_guard", lambda cwd: (fake, workspace))
    out = json.loads(_run(_bash_payload("pytest packages/ai-parrot/tests"), host="codex", cwd=workspace))
    output = out["hookSpecificOutput"]
    assert output["permissionDecision"] == "deny"
    assert verdict_command in output["permissionDecisionReason"]


def test_scope_real_kernel_verdict_is_denied(tmp_path, monkeypatch):
    """The hook and the real kernel agree on the action vocabulary (spec G4)."""
    # Lazy: the other tests of this module must not depend on importing the kernel through `parrot`.
    from parrot.flows.dev_loop.test_scope import guard as guard_mod
    from parrot.flows.dev_loop.test_scope.datatypes import Invocation, ScopePlan

    plan = ScopePlan(
        tier="task",
        invocations=(Invocation(distribution="a", argv=("pytest", "a.py"), targets=()),),
        escalated=(),
        core_hits=(),
        skipped_escalations=(),
        notes=(),
    )
    # Patch the same module object whose guard_bash the hook receives.
    monkeypatch.setattr(guard_mod, "_task_plan", lambda worktree: plan)
    monkeypatch.setattr(hooks_module, "_load_scope_guard", lambda cwd: (guard_mod.guard_bash, tmp_path))
    # FILL IN: decision = evaluate_scope("pytest packages/ai-parrot/tests", tmp_path); assert it denies and its reason
    #   contains "scripts/sdd/select_tests.py"; split the quoted command off after
    #   "Run the scoped command instead: " and assert evaluate_scope(quoted, tmp_path) is None — bounded by AC4

# FILL IN: `test_scope_verdict_without_command_joins_argvs` — stub returns (_Outcome("verdict", (("python", "x.py"),
#   ("pytest", "a.py")), "m"), None); assert the reason contains "python x.py && pytest a.py" — bounded by AC2
# FILL IN: `test_scope_block_denies_with_message` — stub returns (_Outcome("block", (), "no scoped tests"), None);
#   assert deny and reason == "no scoped tests" — bounded by AC3
# FILL IN: `test_scope_guard_error_is_silent` — stub raises RuntimeError; assert evaluate_scope(...) is None — bounded by AC3
```
**Why**: the existing `rewrite` test passes its own stub vocabulary, which is how the drift went unnoticed; the
real-kernel test is the one that fails if the kernel's actions change again.

### FILL IN checklist
- [ ] `test_scope_real_kernel_verdict_is_denied` assertions — AC4
- [ ] `test_scope_verdict_without_command_joins_argvs` — AC2
- [ ] `test_scope_block_denies_with_message` — AC3
- [ ] `test_scope_guard_error_is_silent` — AC3

---

## Acceptance Criteria

- [ ] AC1–AC6 and AC8 of the spec hold.
- [ ] `test_scope_verdict_denies_with_verdict_command` and `test_scope_real_kernel_verdict_is_denied` fail against the old
      `evaluate_scope`.
- [ ] `test_scope_rewrite_denies_with_scoped_command`, `test_scope_inactive_falls_back_to_read_guard` and
      `test_scope_missing_kernel_is_silent` are unmodified and pass.

---

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/tool_optimizations/test_hooks.py -q`

---

## Test Specification

The blueprint blocks above are the scaffold.

---

## Agent Instructions

Follow `sdd/templates/task.md` § Agent Instructions: work in the feature worktree, verify the contract, implement the
blueprint, run the Validation Commands, commit only the listed files and close the task.

---

## Completion Note



- Task: TASK-6465
- Feature: tool-optimizations-hooks-fixes
- Implementation SHA: e7f4dd49dd0e9d1b0091a8aa03c6b22b0462c6b3
- Closed at (UTC): 2026-12-15T01:05:04+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: glm · Backend: nova · Model: zai.glm-4.7-flash · Attempts: 1 · Duration: 52.5s · Tokens: 422874 in / 4301 out |
