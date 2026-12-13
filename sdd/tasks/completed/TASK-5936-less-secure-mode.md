# TASK-5936: Run every ShellTool command with LESSSECURE=1; refuse env -u LESSSECURE

**Feature**: FEAT-939 — Sandbox Escapes — CommandSanitizer Path Checks (`~`, Glued Paths, Globs, Redirections) and ShellTool `work_dir` / `env`
**Spec**: `sdd/specs/security-command-sanitizer-fixes.spec.md` (rev 0.9, Module 22)
**Discovered-from**: `issue:6bfbae368128`
**Status**: done
**Priority**: critical
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-5935
**Assigned-to**: agent:sdd-fix:821158fb

---

## Context

ShellTool writes a command's `stdin` lines to its PTY. `less f` with `pty: true` and
`stdin: ["!touch <marker>", "", "q"]` runs the shell command (verified on `30fc6b19e8`, less 590, at
MODERATE, where `less` is a default, and at PERMISSIVE, both with a `sandbox_dir`). The sanitizer never sees
the command. `less` also pipes to a command (`|`) and starts an editor (`v`). Its secure mode
(`LESSSECURE=1`) disables all of these, log files and `LESSOPEN`. Assigning or `unset`ting `LESSSECURE` is
already refused (rev 0.7, `LESS*` variables); `env -u LESSSECURE` is ALLOWED at MODERATE and PERMISSIVE.

## Scope

- `command_sanitizer.py`: `_SECURE_PAGER_VARIABLES = {"LESSSECURE": "1"}` and public
  `secure_pager_environment() -> Dict[str, str]`; in `CommandSanitizer._check_launched`, at every level, a
  launcher that unsets one of those variables is refused.
- `models.py`: `BaseAction._command_env()` adds `secure_pager_environment()` after the caller's variables
  whenever the action has a sanitizer (every level, with or without a `sandbox_dir`).
- Tests: `TestLessSecureMode` in `test_command_sanitizer_code_runners.py` and in
  `test_shell_tool_confinement.py`.

**NOT in scope**: `env -i` without a `sandbox_dir` (a rev 0.7 decision, pinned by
`test_unchanged_without_sandbox`); `more` (did not run `!cmd` when probed); `top`.

## Files to Create / Modify

| File | Action |
|---|---|
| `packages/ai-parrot/src/parrot/security/command_sanitizer.py` | MODIFY |
| `packages/ai-parrot-tools/src/parrot_tools/shell_tool/models.py` | MODIFY |
| `packages/ai-parrot/tests/security/test_command_sanitizer_code_runners.py` | MODIFY |
| `packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_confinement.py` | MODIFY |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
# models.py:13 — from parrot.security.command_sanitizer import git_config_problem, sandbox_git_environment
```

### Existing Signatures to Use

See spec §6 "Rev 0.9 contract": `CommandSanitizer._check_launched` (`command_sanitizer.py:4250`, the
`launched.unset` loop at `:4290`), `sandbox_git_environment()` (`:1985`), `BaseAction._command_env()`
(`models.py:274`).

### Does NOT Exist

`_SECURE_PAGER_VARIABLES`, `secure_pager_environment` (created here).

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/security/command_sanitizer.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-tools/src/parrot_tools/shell_tool/models.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/security/test_command_sanitizer_code_runners.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_confinement.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#CommandSanitizer._check_launched",
    "sym:packages/ai-parrot-tools/src/parrot_tools/shell_tool/models.py#BaseAction._command_env"
  ]
}
```

## Implementation Notes

The pin goes after the caller's variables, so a caller cannot replace it. Secure mode keeps `less` usable as
a pager (paging, search); only commands, pipes, the editor, log files and `LESSOPEN` go.

## Implementation Blueprint

1. Sanitizer: the variables, `secure_pager_environment()`, the `env -u` refusal at every level.
2. `_command_env`: add the pin when `self._sanitizer is not None`.
3. Tests per spec §4 "Rev 0.9 tests", including the mutation check.

## Acceptance Criteria

- [ ] `env -u LESSSECURE less f`, `env --unset=LESSSECURE git log`, `env -uLESSSECURE less f` and
      `env -u LC_ALL -u LESSSECURE less f` are DENIED at MODERATE and PERMISSIVE, with and without a
      `sandbox_dir`; `env -u LC_ALL less f` keeps its verdict.
- [ ] Through ShellTool, `less f` with `pty` and `stdin: ["!touch …", "", "q"]` does not run the command at
      MODERATE (with and without a `sandbox_dir`) or at PERMISSIVE with one, and the result is `ok`; with
      `secure_pager_environment` patched to return `{}` it runs (mutation check).
- [ ] Each deny case fails on `30fc6b19e8`; all Validation Commands pass; `ruff check` and `black --check`
      clean on the changed files.

## Validation Commands

- `pytest packages/ai-parrot/tests/security/test_command_sanitizer_code_runners.py -q`
- `pytest packages/ai-parrot/tests/security/test_command_sanitizer_exec_env.py -q`
- `pytest packages/ai-parrot/tests/test_command_sanitizer_core.py -q`
- `pytest packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_confinement.py -q`
- `pytest packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_security.py -q`

## Test Specification

`TestLessSecureMode` in both test files: see spec §4 "Rev 0.9 tests".

## Agent Instructions

Implemented directly in the `/sdd-fix` SDD lane (actor `agent:sdd-fix:821158fb`).

## Completion Note

**Closed**: 2026-12-03 by `agent:sdd-fix:821158fb` (verified). **Resolves**: `issue:6bfbae368128`.
**Commit**: `905aab2516`.

**Origin**: found while checking the rev 0.8 review's `less`/`more` claim. ShellTool passes a command's
`pty` and `stdin` from the agent's request (`tool.py:211-223`), and on `30fc6b19e8` `less f` with
`stdin: ["!touch …", "", "q"]` ran the command at MODERATE and PERMISSIVE with a `sandbox_dir`. Filed as
`issue:6bfbae368128` and claimed with this session's actor before fixing.

**Tests**: `TestLessSecureMode` in both test files and `test_secure_pager_environment`; all ten Validation
Contract files, 2954 passed, 11 skipped; ruff and black clean. Old-code check on `30fc6b19e8`: the three
ShellTool cases ran the command, and all 16 `env -u LESSSECURE` verdicts (4 commands x MODERATE/PERMISSIVE x
with/without a `sandbox_dir`) were ALLOWED.

**Deviation**: in secure mode `less` reads the rest of a refused `!` line as its own keys (`h` opens help), so
the test input ends with three `q` lines to leave both screens; the spec's "the result is `ok`" holds with it.

**Not re-filed**: the planned residual, `env -i less f` without a `sandbox_dir`, did not reproduce. `env -i`
also drops `SHELL`, assigning `SHELL` is refused since rev 0.7, and `less` did not run `!cmd` in four
variants (with `TERM=xterm`, with an extra Enter first). Spec Module 22 says so now. `more` did not run
`!cmd` when probed; `top` (inspect entries from a planted toprc) is unverified and recorded in the issue.
