# TASK-5935: PERMISSIVE under a sandbox_dir also denies the code runners, launchers and multiplexers rev 0.8 missed

**Feature**: FEAT-939 — Sandbox Escapes — CommandSanitizer Path Checks (`~`, Glued Paths, Globs, Redirections) and ShellTool `work_dir` / `env`
**Spec**: `sdd/specs/security-command-sanitizer-fixes.spec.md` (rev 0.9, Module 21)
**Discovered-from**: `issue:96ae06853ba1`
**Status**: done
**Priority**: critical
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-5934
**Assigned-to**: agent:sdd-fix:821158fb

---

## Context

The rev 0.8 review (an adversarial subagent, verified by hand on `30fc6b19e8`) found that PERMISSIVE with a
`sandbox_dir` still allows programs that run code the argument checks never see: `cargo`, `go`, `java`,
`tclsh`, `rake`, `sqlite3`, `emacs`, `m4`, `tmux`, `gcc` and more. Probing the base denylist found three
installed launchers it misses, each a full escape through ShellTool: `setarch x86_64 sh -c 'touch <outside>'`,
`fakeroot sh -c …` and `dbus-run-session sh -c …` wrote outside the sandbox.

## Scope

- `command_sanitizer.py`: add to `_SANDBOX_PERMISSIVE_DENIED` every name of spec Module 21 (interpreters and
  REPLs, clients with a shell escape, toolchains and build or package runners with their versioned compiler
  names, launchers that run their argument, terminal multiplexers), grouped with a comment per group.
- Tests: `TestPermissiveSandboxMoreRunners` in `test_command_sanitizer_code_runners.py`; `TestSandboxLaunchers`
  in `test_shell_tool_confinement.py`.

**NOT in scope**: OS containment; MODERATE or RESTRICTIVE (allowlists; none of the names is a default);
PERMISSIVE without a `sandbox_dir`; `less`, `more`, `patch` (`less` is TASK-5936; `more` did not run `!cmd`
when probed; `patch` runs `ed` only for validated ed-style diffs).

## Files to Create / Modify

| File | Action |
|---|---|
| `packages/ai-parrot/src/parrot/security/command_sanitizer.py` | MODIFY |
| `packages/ai-parrot/tests/security/test_command_sanitizer_code_runners.py` | MODIFY |
| `packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_confinement.py` | MODIFY |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
# test_command_sanitizer_code_runners.py imports CommandSanitizer, CommandVerdict, SecurityPolicy
# test_shell_tool_confinement.py: CommandSecurityError, SecurityPolicy, ShellTool (:19); layout fixture (:41)
```

### Existing Signatures to Use

See spec §6 "Rev 0.9 contract": `_SANDBOX_PERMISSIVE_DENIED` (`command_sanitizer.py:801`), applied by
`SecurityPolicy.permissive()` (`:679`) under a `sandbox_dir`, the caller's set included and not mutated.

### Does NOT Exist

A second denylist for these names: they go into `_SANDBOX_PERMISSIVE_DENIED`.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/security/command_sanitizer.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/security/test_command_sanitizer_code_runners.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_confinement.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#_SANDBOX_PERMISSIVE_DENIED"
  ]
}
```

## Implementation Notes

The denylist matches the exact basename, so versioned compiler names are generated as the versioned Python
names are (`gcc-<N>`, `g++-<N>`, `clang-<N>`, `clang++-<N>`).

## Implementation Blueprint

1. Extend `_SANDBOX_PERMISSIVE_DENIED`, one commented group per category of spec Module 21.
2. Sanitizer tests: every added name DENIED at PERMISSIVE with a `sandbox_dir`, ALLOWED without one.
3. ShellTool test: the three launchers raise `CommandSecurityError` and write nothing outside the sandbox.

## Acceptance Criteria

- [ ] Every Module 21 name is DENIED at PERMISSIVE with a `sandbox_dir` and ALLOWED without one.
- [ ] Through ShellTool at PERMISSIVE with a `sandbox_dir`, `setarch x86_64 sh -c …`, `fakeroot sh -c …` and
      `dbus-run-session sh -c …` raise `CommandSecurityError` and write nothing outside the sandbox.
- [ ] Each deny case fails on `30fc6b19e8`; all Validation Commands pass; `ruff check` and `black --check`
      clean on the changed files.

## Validation Commands

- `pytest packages/ai-parrot/tests/security/test_command_sanitizer_code_runners.py -q`
- `pytest packages/ai-parrot/tests/test_command_sanitizer_core.py -q`
- `pytest packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_confinement.py -q`

## Test Specification

`TestPermissiveSandboxMoreRunners` (`test_command_sanitizer_code_runners.py`), `TestSandboxLaunchers`
(`test_shell_tool_confinement.py`): see spec §4 "Rev 0.9 tests".

## Agent Instructions

Implemented directly in the `/sdd-fix` SDD lane (actor `agent:sdd-fix:821158fb`).

## Completion Note

**Closed**: 2026-12-03 by `agent:sdd-fix:821158fb` (verified). **Resolves**, with TASK-5933:
`issue:96ae06853ba1`. **Commit**: `e12ed220c9`.

**Origin**: review of rev 0.8 (adversarial Claude subagent). Its list was re-checked by hand on `30fc6b19e8`:
`cargo`, `go`, `java`, `tclsh`, `rake`, `sqlite3`, `emacs`, `m4`, `tmux` and `gcc` were ALLOWED at PERMISSIVE
with a `sandbox_dir`. Probing the base denylist found three more installed launchers it misses; through
ShellTool `setarch x86_64 sh -c …`, `fakeroot sh -c …` and `dbus-run-session sh -c …` wrote outside the
sandbox. Not adopted from the review: `less` (fixed by TASK-5936 instead), `more` (did not run `!cmd` when
probed) and `patch` (runs `ed` only for validated ed-style diffs).

**Tests**: `TestPermissiveSandboxMoreRunners` (201 cases) and `TestSandboxLaunchers` (3, none skipped here);
TASK-5935's three Validation Commands, 2103 passed. Old-code check on `30fc6b19e8`: every deny case fails
except `chroot`, `nsenter` and `runuser`, which the base denylist already refused; they are listed anyway
because a caller's own `denied_commands` replaces the base list and still receives the sandbox names.

**Notes**: a denylist is never complete (spec Module 21); this is not OS containment.
