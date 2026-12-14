# HOTFIX-native-sandbox-shell-prefix-1: short PYTHONPATH in the claude-native rewrite

**Feature**: native-sandbox-shell-prefix — stop the native sandbox hook from rewriting Bash calls under auto mode
**Spec**: `sdd/briefs/native-sandbox-shell-prefix.brief.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Root cause 1 of the brief. A sub-worktree command is rewritten with a ~10 KB literal `PYTHONPATH` that the agent must
echo back verbatim after an auto-mode refusal. This task alone makes the resend practical (~480 characters), also
where the prefix of task 2 is unavailable.

## Scope

- In `_wrap_bash`, `claude-native` branch: emit `PYTHONPATH` through `derived_pythonpath_assignment(<task root>)` and
  every other differing variable as a quoted `KEY=value`, as the `auto` branch does.
- Share one helper between the two branches instead of copying the loop.
- Update the tests that read the literal value, so they run the emitted command and check the resulting value.

**NOT in scope**: the shell prefix (task 2); the `bubblewrap` backend's `--setenv` literal; the AGY hook (FEAT-927).

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py` | MODIFY | shared assignment helper; short form in `claude-native` |
| `packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py` | MODIFY | value-based assertions; length and resend tests |

## Codebase Contract (Anti-Hallucination)

### Existing Signatures to Use (origin/dev @ cf9eab6789)

- `worktree_environment.py:524` — `def derived_pythonpath_assignment(root: Path) -> str`
- `worktree_environment.py:863` — `def _wrap_bash(command, cwd, tool_input, native, backend="") -> str`
- `worktree_environment.py:908` — `return shlex.join(["env", *(f"{key}={value}" …), *shell])` (the literal)
- `native_claude_sandbox.py:789` — `def native_command_environment(cwd, environ=None) -> dict[str, str]`
- `native_claude_sandbox.py:250` — `def _native_roots(cwd: Path) -> tuple[Path, Path, Path]` (index 0 is the root)

### Does NOT Exist

- `_environment_assignments` — this task creates it

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py#_wrap_bash",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py#derived_pythonpath_assignment",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py#native_command_environment"
  ]
}
```

## Acceptance Criteria

- [ ] With 30 packages, the rewrite of a sub-worktree command is under 1,000 characters longer than the command.
- [ ] Running the emitted command yields the same `PYTHONPATH` as `native_command_environment(<task cwd>)`,
      including the inherited session value.
- [ ] Resending the rewritten command produces no second rewrite.
- [ ] A plain command in the session worktree is still returned unchanged.

## Validation Commands

- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py -q`

## Test Specification

- `test_native_rewrite_stays_short_with_many_packages`
- `test_native_rewrite_sets_the_task_pythonpath` (executes the emitted command)
- the existing `test_native_hook_*` tests, adapted

## Agent Instructions

Read the brief first. Touch only the listed files. Work from a host session: these files are write-protected inside
the worker sandbox.

## Completion Note

Implemented from a host session (Opus 5.5). `_environment_assignments` is shared by the `claude-native` and `auto`
branches. Replaying the refused coder's own 201-character command gives a 485-character rewrite instead of 10,591, and
resending it produces no second rewrite. `test_worktree_environment.py`: 180 passed.
