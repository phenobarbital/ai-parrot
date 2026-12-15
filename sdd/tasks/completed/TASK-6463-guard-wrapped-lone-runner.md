# TASK-6463: Recognise a wrapped lone runner command in guard_bash

**Feature**: FEAT-1029 — Test-scope guard recognises a wrapped lone runner command
**Spec**: `sdd/specs/test-scope-guard-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:23a424623807`

---

## Context

Implements spec §3 Module 1. `guard_bash` allows every command that contains a separator. Native `sdd-coder` seats
must start each Bash command with `cd <sub-worktree> &&`, so the guard never acts on them. This task makes a lone
runner command keep its decision when it is wrapped that way, and leaves every real compound alone.

---

## Scope

**Ladder**: R7 · reuses `_runner_for` (`guard.py:34`), `_task_plan` (`guard.py:48`), `shlex` · est. 50 LOC

- Add `_ACTIVATE_COMMANDS`, `_OUTPUT_FILTERS`, `_drop_stderr_merge` and `_lone_runner_argv` to `guard.py`.
- Call them from `guard_bash` and keep the activation prefix in the rewritten command.
- Add the unit tests and the hook integration test of spec §4.

**NOT in scope**: the wiki page (TASK-6464); `parrot_tools…hooks.evaluate_scope`; `timeout`/`rtk` launchers;
`native_task_cwd`; `_is_lone_runner_command`; `.claude/agents/sdd-coder.md`; changing any existing test.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/guard.py` | MODIFY | Two constants, two private helpers, `guard_bash` uses them |
| `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_guard.py` | MODIFY | Unit tests for wrapped and compound forms |
| `packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py` | MODIFY | One hook test with the real guard |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# guard.py already has all it needs
import shlex  # verified: packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/guard.py:5
from pathlib import Path  # verified: guard.py:7
from typing import Sequence  # verified: guard.py:8
# test_guard.py already imports these
from parrot.flows.dev_loop.test_scope.guard import VERDICT_ARGV, guard_argv, guard_bash  # verified: test_guard.py:9
# test_worktree_environment.py already imports these
import sys  # verified: test_worktree_environment.py:12
from types import SimpleNamespace  # verified: test_worktree_environment.py:13
from parrot.flows.dev_loop import worktree_environment as policy  # verified: test_worktree_environment.py:19
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/guard.py
VERDICT_ARGV: tuple[str, ...]  # line 21
_ALLOW_SEPARATORS: frozenset[str]  # line 22
def _runner_for(argv: Sequence[str], *, worktree: Path) -> RunnerAdapter | None:  # line 34
def _task_plan(worktree: Path) -> ScopePlan | None:  # line 48
def guard_bash(command: str, *, worktree: Path) -> tuple[GuardOutcome, str | None]:  # line 91

# packages/ai-parrot/tests/flows/dev_loop/test_scope/test_guard.py
def _plan(*argvs: tuple[str, ...]) -> ScopePlan:  # line 12
def with_plan(monkeypatch):  # line 24 — fixture; with_plan(plan) patches guard_mod._task_plan

# packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py
def _native_hook_worktrees(tmp_path: Path) -> tuple[Path, Path, Path]:  # returns (feature, task, main)

# packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py
def _load_guard_bash() -> Any:  # line 543 — imports the kernel as top-level `test_scope.guard`
```

### Does NOT Exist
- ~~`guard._lone_runner_argv`~~, ~~`guard._drop_stderr_merge`~~ — this task creates them.
- ~~`GuardOutcome(action="rewrite")`~~ from the kernel — only `allow`, `verdict` and `block` since FEAT-709.
- ~~`guard_bash(command, cwd=…)`~~ — the only keyword is `worktree`.
- `shlex` with `punctuation_chars=True` does not give `2>&1` as one token: it gives `2`, `>&`, `1`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/guard.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/test_scope/test_guard.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/guard.py#guard_bash",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/guard.py#_runner_for",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/guard.py#_task_plan"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `guard.py` runs inside hooks under a bare system Python: standard library and relative imports only, no logger.
- Fail open: anything not listed in spec §2 returns `allow` with no rewrite. Never widen the accepted forms.
- Keep the outer `try/except Exception` of `guard_bash`.

---

## Implementation Blueprint

### Steps (in order)
1. Add the constants and the two helpers — *why*: `guard_bash` stays a short pipeline of parse, peel, decide.
2. Wire them into `guard_bash` — *why*: this is the only behaviour change.
3. Add the tests without touching the existing ones — *why*: the existing compound tests pin goal G2.

### `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/guard.py` (MODIFY) — constants
```python
# occurrences: 1 (verified: grep -cF on the full anchor line)
# AFTER — insert below `_ALLOW_SEPARATORS: frozenset[str] = frozenset({"&&", "||", ";", "|"})` (verified: guard.py:22)
_ACTIVATE_COMMANDS: frozenset[str] = frozenset({"source", "."})
_OUTPUT_FILTERS: frozenset[str] = frozenset({"tail", "head"})
```

### `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/guard.py` (MODIFY) — helpers
```python
# occurrences: 1 (verified: grep -cF on the full anchor line)
# BEFORE — insert above `def guard_bash(command: str, *, worktree: Path) -> tuple[GuardOutcome, str | None]:` (verified: guard.py:91)
def _drop_stderr_merge(tokens: Sequence[str]) -> list[str]:
    """Remove each ``2>&1`` that ends the command or precedes a pipe; leave any other redirection in place."""
    kept: list[str] = []
    index = 0
    while index < len(tokens):
        following = tokens[index + 3 : index + 4]
        if list(tokens[index : index + 3]) == ["2", ">&", "1"] and (not following or following[0] == "|"):
            index += 3
            continue
        kept.append(tokens[index])
        index += 1
    return kept


def _lone_runner_argv(
    segments: Sequence[Sequence[str]], separators: Sequence[str], *, worktree: Path
) -> tuple[list[str], str] | None:
    """Peel the wrappers a native coder puts around one command.

    Accepts, in this order and each at most once: ``cd <worktree root> &&``, ``source <…>/bin/activate &&`` and a
    final ``| tail`` or ``| head``. A ``cd`` elsewhere would change what the operands mean, so it is not peeled.

    Args:
        segments: The command split at its separators.
        separators: The separators between the segments.
        worktree: The attempt's worktree root.

    Returns:
        The remaining argv and the activation prefix to keep in a rewrite (empty, or ``source <path> && ``),
        or None when the command is a real compound.
    """
    rest = [list(segment) for segment in segments]
    joints = list(separators)
    activation = ""
    if joints and joints[0] == "&&" and len(rest[0]) == 2 and rest[0][0] == "cd":
        target = Path(rest[0][1])
        if not target.is_absolute() or target.resolve() != worktree.resolve():
            return None
        rest.pop(0)
        joints.pop(0)
    if joints and joints[0] == "&&" and len(rest[0]) == 2 and rest[0][0] in _ACTIVATE_COMMANDS:
        script = rest[0][1]
        # A path the shell would expand (`~`, `$VAR`) cannot be re-quoted without changing it.
        if not script.endswith("bin/activate") or shlex.quote(script) != script:
            return None
        activation = f"{shlex.join(rest[0])} && "
        rest.pop(0)
        joints.pop(0)
    if joints == ["|"] and rest[1] and rest[1][0] in _OUTPUT_FILTERS:
        rest.pop()
        joints.pop()
    return None if joints else (rest[0], activation)
```
**Why this shape**: the order and the exact two-token checks are spec §2; relaxing any of them breaks goal G2. The
docstrings above show double backticks where this file does: keep Google style.

### `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/guard.py` (MODIFY) — guard_bash
```python
# Four one-line anchors, each with occurrences: 1 (verified: grep -cF)
# REPLACE the docstring (verified: guard.py:92)
    """Return a verdict command for one broad runner command, bare or wrapped; real compounds remain allowed."""

# REPLACE `            tokens = list(lexer)` (verified: guard.py:100)
            tokens = _drop_stderr_merge(list(lexer))

# REPLACE the three lines `if separators or len(segments) != 1:` / `return …` / `argv = segments[0]` (verified: guard.py:118-120)
        lone = _lone_runner_argv(segments, separators, worktree=worktree)
        if lone is None:
            return GuardOutcome(action="allow"), None
        argv, activation = lone

# REPLACE `        rewritten = f"cd {shlex.quote(str(worktree))} && {shlex.join(verdict_argv)}"` (verified: guard.py:132)
        # `select_tests.py` imports parrot, so the interpreter the coder activated must stay active.
        rewritten = f"cd {shlex.quote(str(worktree))} && {activation}{shlex.join(verdict_argv)}"
```
**Why**: the runner lookup, the broadness rule, the plan and the block message between those lines do not change.

### `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_guard.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF)
# BEFORE — insert above `def test_absolute_path_to_a_broad_directory_uses_verdict(tmp_path, with_plan):` (verified: test_guard.py:121)
# --- A lone runner wrapped the way native coders write it (issue:23a424623807) ---
_BROAD = "pytest packages/ai-parrot/tests"


@pytest.mark.parametrize(
    "template",
    [
        "cd {wt} && pytest",
        "cd {wt} && {broad}",
        "cd {wt} && source /venv/bin/activate && {broad} 2>&1 | tail -20",
        "cd {wt} && . .venv/bin/activate && PYTHONPATH=packages/ai-parrot/src {broad} -q | head -n 5",
        "source .venv/bin/activate && {broad}",
        "{broad} 2>&1",
    ],
)
def test_guard_bash_recognises_wrapped_lone_runner(tmp_path, with_plan, template):
    with_plan(_plan(("pytest", "a.py")))
    outcome, rewritten = guard_bash(template.format(wt=tmp_path, broad=_BROAD), worktree=tmp_path)
    assert outcome.action == "verdict"
    # The seat resends the rewritten text in auto mode: it must come back unchanged.
    assert guard_bash(rewritten, worktree=tmp_path) == (guard_mod.GuardOutcome(action="allow"), None)


@pytest.mark.parametrize(
    "template",
    [
        "cd {wt}/packages && pytest tests",
        "cd . && {broad}",
        "cd {wt}; pytest",
        "cd {wt} && {broad} && git status",
        "cd {wt} && {broad} || true",
        "cd {wt} && {broad} | grep x",
        "cd {wt} && {broad} | tail -5 && git status",
        "cd {wt} && {broad} > out.txt",
        "cd {wt} && source ~/venv/bin/activate && pytest",
        "cd {wt} && source ./setup.sh && pytest",
        "cd {wt} && git status",
        "cd {wt} && ",
        "{broad} | ",
    ],
)
def test_guard_bash_leaves_real_compounds_alone(tmp_path, with_plan, template):
    with_plan(_plan(("pytest", "a.py")))
    outcome, rewritten = guard_bash(template.format(wt=tmp_path, broad=_BROAD), worktree=tmp_path)
    assert outcome.action == "allow" and rewritten is None

# FILL IN: `test_guard_bash_blocks_wrapped_runner_with_empty_plan` — bounded by AC1 (`with_plan(_plan())`, action "block", no rewrite)
# FILL IN: `test_guard_bash_keeps_activation_in_verdict_command` — bounded by spec §2: exact text
#   `cd <wt> && source /venv/bin/activate && python scripts/sdd/select_tests.py --tier task --run --verdict --worktree <wt>`, no `tail`
# FILL IN: `test_guard_bash_allows_wrapped_narrow_command` — bounded by AC2 (`… && pytest packages/ai-parrot/tests/test_x.py 2>&1 | tail -5`)
```
**Why**: the fixed-point check of spec §4 is asserted on every recognised form instead of in a separate test.

### `packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF)
# BEFORE — insert above `def test_native_hook_prepends_degraded_banner_only_with_marker(…)` (verified: test_worktree_environment.py:940)
def test_native_hook_blocks_broad_pytest_behind_cd_prefix(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The real guard sees through the ``cd <task worktree> &&`` every native coder command starts with."""
    feature, task, _main = _native_hook_worktrees(tmp_path)
    # The hook loads the kernel as `test_scope.guard`, a different module object from `parrot.…test_scope.guard`.
    kernel = sys.modules[policy._load_guard_bash().__module__]
    monkeypatch.setattr(kernel, "_task_plan", lambda worktree: SimpleNamespace(invocations=()))
    # FILL IN: call `policy.hook_response` with cwd=feature, command `cd {task} && pytest` and backend="claude-native";
    #   assert permissionDecision "deny", `kernel.BLOCK_MESSAGE` in the reason and no "updatedInput" — bounded by AC4
```
**Why**: every other hook test replaces `_scope_guard`, so none of them would notice the guard going blind again.

### FILL IN checklist
- [ ] `test_guard.py::test_guard_bash_blocks_wrapped_runner_with_empty_plan` — AC1
- [ ] `test_guard.py::test_guard_bash_keeps_activation_in_verdict_command` — spec §2
- [ ] `test_guard.py::test_guard_bash_allows_wrapped_narrow_command` — AC2
- [ ] `test_worktree_environment.py::test_native_hook_blocks_broad_pytest_behind_cd_prefix` — AC4

---

## Acceptance Criteria

- [ ] AC1–AC6 and AC8 of the spec hold.
- [ ] The new tests fail against the old `guard.py` where they assert `verdict` or `block`.
- [ ] `test_guard_bash_compound_and_unparseable` and `test_guard_bash_allows_compound_broad_runner_commands` are unmodified and pass.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/test_scope/test_guard.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py -q`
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


- Task: TASK-6463
- Feature: test-scope-guard-fixes
- Implementation SHA: 79c35c637499d2fa53cc8fa5aca8d3d96d28e5e6
- Closed at (UTC): 2026-12-14T23:43:10+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: ~1m · Tokens: n/a |
