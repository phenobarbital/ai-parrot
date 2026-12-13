# TASK-5902: Check each command of a sandboxed command list just before it runs

**Feature**: FEAT-939 — Sandbox Escapes — CommandSanitizer Path Checks (`~`, Glued Paths, Globs, Redirections) and ShellTool `work_dir` / `env`
**Spec**: `sdd/specs/security-command-sanitizer-fixes.spec.md` (rev 0.5, Module 9)
**Discovered-from**: `issue:679a24dbdb4f`
**Status**: done
**Priority**: critical
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-5899
**Assigned-to**: agent:sdd-fix:d668a899

---

## Context

In command-list mode (`_execute(command=[...])`) ShellTool builds and checks every action up front,
then runs them, so a symlink an earlier command creates is invisible to a later command's check. On
`305dfe0c67` (MODERATE and PERMISSIVE, `sandbox_dir=work/`, an archive holding `d -> <outside>`):
`command=['tar xf evil.tar', {'command': 'cat secret.txt', 'work_dir': 'd'}]` and
`command=['tar xf evil.tar', 'cat d/secret.txt']` print the outside secret. Plan mode already checks
each step just before it runs.

## Scope

- `_run_commands`, under a `sandbox_dir`: keep the up-front build (a refused command still stops the
  list before anything runs), then rebuild each action with `_make_action_from_cmdobj` right before it
  runs, so its `work_dir`, `env` and command are checked against the filesystem as it is then.
- A parallel list runs sequentially under a `sandbox_dir`; the result's `parallel` flag reports what
  actually happened.
- Without a `sandbox_dir`: unchanged.

**NOT in scope**: plan mode (already correct).

## Files to Create / Modify

| File | Action |
|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/shell_tool/tool.py` | MODIFY |
| `packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_confinement.py` | MODIFY |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
# nothing new
```

### Existing Signatures to Use

```python
# shell_tool/tool.py (305dfe0c67)
    async def _run_commands(self, *, command, parallel, ignore_errors, timeout, work_dir, pty, env, non_interactive) -> Dict[str, Any]:  # :142
    def _make_action_from_cmdobj(self, spec, default_timeout, base_work_dir, base_env, tool_level_pty, tool_level_non_interactive, tool_level_ignore_errors) -> BaseAction:  # :175
# shell_tool/security.py
    def _sandbox_root(self) -> Optional[Path]:  # :149
```

### Does NOT Exist

- nothing new is named.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-tools/src/parrot_tools/shell_tool/tool.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_confinement.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/src/parrot_tools/shell_tool/tool.py#ShellTool._run_commands"
  ]
}
```

## Implementation Notes

- A refusal at run time raises `CommandSecurityError`, as plan mode does.

## Implementation Blueprint

### Steps (in order)

1. `sandboxed = self._sandbox_root() is not None`.
2. Up-front `actions = [...]` unchanged.
3. `if parallel and len(actions) > 1 and not sandboxed:` gather; else loop, rebuilding each action
   from its `CommandObject` when `sandboxed`.

### FILL IN checklist

- [ ] Tests: both repros (planted with `os.symlink` by a first command) are refused; a parallel list
      under a sandbox reports `parallel: False`; no change without a sandbox.

## Acceptance Criteria

- [ ] Both repros of `issue:679a24dbdb4f` are refused; each fails on `305dfe0c67`.
- [ ] All Validation Commands pass; `ruff check` clean on the changed files.

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_confinement.py -q`
- `pytest packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_security.py -q`

## Test Specification

`TestCommandListRecheck` (ShellTool): see spec §4 "Rev 0.5 tests".

## Agent Instructions

Implemented directly in the `/sdd-fix` SDD lane (actor `agent:sdd-fix:d668a899`).

## Completion Note

**Completed**: 2026-12-02 by `agent:sdd-fix:d668a899` — code commit `00b57b4e8b`.

- `_run_commands`: `sandboxed = self._sandbox_root() is not None`; the up-front `actions` list is
  unchanged (a refused command stops the list before anything runs); under a sandbox each action is
  rebuilt from its `CommandObject` with `_make_action_from_cmdobj` right before it runs, which
  re-runs `confine_work_dir`, `assert_env_safe` and `assert_command_safe` against the filesystem as
  it is then. A refusal raises `CommandSecurityError`, as plan mode does (earlier results are not
  returned). `parallel` in the result is `parallel and not sandboxed`, so without a sandbox it is
  unchanged (also for a one-command list).
- Tests: `TestCommandListRecheck` (moderate + permissive: both repros via a `tar` archive holding
  `d -> <outside>`, sequential parallel list, up-front refusal) and `TestCommandListNoSandboxUnchanged`.
  With the old `_run_commands` put back on today's ShellTool, all four repro runs printed
  `OUTSIDE-SECRET`, so the re-check is what refuses them. Validation: 1011 passed across the
  shell-tool and sanitizer suites; `ruff`/`black` clean.
- Residual: the check and the run are still two steps. A command the policy lets run in the background
  (`&` at PERMISSIVE) could plant a link after the next command's check. Closing that needs OS
  containment, which the user ruled out for this feature.
