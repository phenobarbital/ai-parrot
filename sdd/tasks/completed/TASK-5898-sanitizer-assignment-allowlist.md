# TASK-5898: Check NAME=value assignments in the command string against the env allowlist

**Feature**: FEAT-939 — Sandbox Escapes — CommandSanitizer Path Checks (`~`, Glued Paths, Globs, Redirections) and ShellTool `work_dir` / `env`
**Spec**: `sdd/specs/security-command-sanitizer-fixes.spec.md` (rev 0.5, Module 5)
**Discovered-from**: `issue:cb66794dbfa5`
**Status**: done
**Priority**: critical
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-5897
**Assigned-to**: agent:sdd-fix:d668a899

---

## Context

Rev 0.2 refuses ShellTool's `env` argument outside `SecureShellMixin.allowed_env_keys` under a
`sandbox_dir`, but the command string still carries the same hijack. On `305dfe0c67`, with a
`sandbox_dir`: MODERATE and PERMISSIVE allow `env PATH=<sb>/bin ls`, `env HOME=<sb> git status`,
`env LD_PRELOAD=./x.so ls`; PERMISSIVE also allows `PATH=<sb>/bin ls` and `HOME=. git status`.

## Scope

Under a `sandbox_dir` only (rev 0.2 decision: no env allowlist without a sandbox):

- `CommandSanitizer.__init__(policy, env_assignment_allowed=None)`: an optional
  `Callable[[str, str], bool]`; `None` refuses every assignment.
- In `_check_simple_command`: each leading `NAME=value` assignment (also an assignment-only command,
  which sets a shell variable such as `PATH` for later commands), each `NAME=value` argument of
  `export`, `readonly`, `declare`, `typeset` and `local`, is checked; denied (0.8) when the hook refuses
  it or the value holds an expansion.
- `env NAME=value` operands are checked by TASK-5899's launcher parsing with the same helper
  (`_assignment_problem`); this task adds the helper and wires the shell forms.
- `SecureShellMixin.set_security_policy` passes `env_assignment_allowed=self.env_assignment_allowed`;
  the new method checks `allowed_env_keys` / `allowed_env_prefixes` and `env_value_allowed`.

**NOT in scope**: `read`, `printf -v`, `getopts` (filed as `issue:16bd7cc9020d`); no change without a
`sandbox_dir`.

## Files to Create / Modify

| File | Action |
|---|---|
| `packages/ai-parrot/src/parrot/security/command_sanitizer.py` | MODIFY |
| `packages/ai-parrot-tools/src/parrot_tools/shell_tool/security.py` | MODIFY |
| `packages/ai-parrot/tests/test_command_sanitizer_core.py` | MODIFY |
| `packages/ai-parrot-tools/tests/shell_tool/test_secure_shell_mixin.py` | MODIFY |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
# command_sanitizer.py: from typing import Dict, List, Optional, Set, Tuple (:36) — add Callable
# shell_tool/security.py: from parrot.security.command_sanitizer import CommandSanitizer, ... (:17)
```

### Existing Signatures to Use

```python
# command_sanitizer.py (after TASK-5897)
    def __init__(self, policy: SecurityPolicy) -> None:  # CommandSanitizer, 305dfe0c67:1166
    def sandbox_root(self) -> Optional[Path]:  # property, :1189
def _split_command_words(words) -> Tuple[List[_ShellWord], List[_ShellWord]]:  # TASK-5897
# shell_tool/security.py (305dfe0c67)
    allowed_env_keys: FrozenSet[str]  # :117
    allowed_env_prefixes: Tuple[str, ...] = ("LC_",)  # :139
    def set_security_policy(self, policy: SecurityPolicy) -> None:  # :141 — self._sanitizer = CommandSanitizer(policy)
    def env_value_allowed(self, key: str, value: object) -> bool:  # :226
```

### Does NOT Exist

- `CommandSanitizer.env_assignment_allowed`, `SecureShellMixin.env_assignment_allowed`,
  `_assignment_problem`, `_DECLARATION_COMMANDS`.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/security/command_sanitizer.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-tools/src/parrot_tools/shell_tool/security.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/test_command_sanitizer_core.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-tools/tests/shell_tool/test_secure_shell_mixin.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#CommandSanitizer._check_simple_command",
    "sym:packages/ai-parrot-tools/src/parrot_tools/shell_tool/security.py#SecureShellMixin.set_security_policy"
  ]
}
```

## Implementation Notes

- Single source of truth: the allowlist stays on `SecureShellMixin` (its documented extension
  point); the core sanitizer only calls the hook, so a subclass that widens `allowed_env_keys` or
  overrides `env_value_allowed` widens both the `env` argument and the command string.

## Implementation Blueprint

### Steps (in order)

1. `CommandSanitizer.__init__` stores `self.env_assignment_allowed`.
2. `_DECLARATION_COMMANDS = frozenset({"export", "readonly", "declare", "typeset", "local"})`.
3. `def _assignment_problem(self, text: str, expands: bool) -> Optional[str]` (sandbox only): split at
   the first `=`; refuse when `expands` or the hook is `None` or returns `False`.
4. `_check_simple_command`: check `assignments`; when the name is in `_DECLARATION_COMMANDS`, check its
   `NAME=value` arguments.
5. `SecureShellMixin.env_assignment_allowed(key, value)`; `set_security_policy` passes it.

### FILL IN checklist

- [ ] Tests at MODERATE and PERMISSIVE with a `sandbox_dir`; allowlisted `LC_ALL=C sort f` stays
      ALLOWED through `SecureShellMixin`; no change without a `sandbox_dir`.

## Acceptance Criteria

- [ ] Every repro of `issue:cb66794dbfa5` (shell forms here, `env` forms after TASK-5899) is DENIED with
      a `sandbox_dir`; each deny case fails on `305dfe0c67`.
- [ ] `LC_ALL=C sort f` and `TZ=UTC date` stay ALLOWED through `SecureShellMixin`.
- [ ] All Validation Commands pass; `ruff check` clean on the changed files.

## Validation Commands

- `pytest packages/ai-parrot/tests/test_command_sanitizer_core.py -q`
- `pytest packages/ai-parrot-tools/tests/shell_tool/test_secure_shell_mixin.py -q`
- `pytest packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_confinement.py -q`

## Test Specification

`TestSandboxAssignments` (core) and a mixin test for the allowlisted keys: see spec §4 "Rev 0.5 tests".

## Agent Instructions

Implemented directly in the `/sdd-fix` SDD lane (actor `agent:sdd-fix:d668a899`).

## Completion Note

**Completed**: 2026-12-02 by `agent:sdd-fix:d668a899` — code commit `8941769780`.

- `CommandSanitizer(policy, env_assignment_allowed=None)`; `_assignment_problem` refuses an
  assignment whose value holds an expansion or that the hook refuses (`None` refuses all).
- `_check_simple_command` checks leading assignments (also assignment-only commands) and the
  `NAME=value` arguments of `export`/`readonly`/`declare`/`typeset`/`local`, under a `sandbox_dir` only.
- `SecureShellMixin.env_assignment_allowed` = `allowed_env_keys` / `allowed_env_prefixes` +
  `env_value_allowed`; `set_security_policy` passes it.
- Tests: `TestSandboxAssignments` (core) and `TestCommandStringAssignments` (mixin). Every deny case
  was ALLOWED at PERMISSIVE with a sandbox on `305dfe0c67`. Suites: 788 passed. `ruff`/`black` clean.
- `issue:cb66794dbfa5` closes after TASK-5899, which checks the `env NAME=value` form with the same
  `_assignment_problem`.
