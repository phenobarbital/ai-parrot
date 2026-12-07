# TASK-5897: Run Layers 3 and 4 on every simple command of the line

**Feature**: FEAT-939 — Sandbox Escapes — CommandSanitizer Path Checks (`~`, Glued Paths, Globs, Redirections) and ShellTool `work_dir` / `env`
**Spec**: `sdd/specs/security-command-sanitizer-fixes.spec.md` (rev 0.5, Module 4)
**Discovered-from**: `issue:41a3a446883b`
**Status**: done
**Priority**: critical
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5880
**Assigned-to**: agent:sdd-fix:d668a899

---

## Context

`CommandSanitizer.validate` runs Layer 3 (allow/deny list) on `shlex.split(raw)[0]` and on pipe
segments, and Layer 4 (`command_rules`) on the first command only. Every later simple command is
skipped, at every level and with or without a `sandbox_dir`. On `305dfe0c67`:
MODERATE allows `ls & bash -c '…'` and `ls<newline>bash -c '…'` (`bash` is denied), `ls & find . -delete`;
PERMISSIVE allows `ls; bash -c '…'`, `ls && find . -delete`, `true || python3 -c 'import os'`.
Every rule rev 0.5 adds (`sed`/`awk`, `env`, launchers, `cd`) would be bypassed the same way, so this
task comes first.

## Scope

- `_ShellWord.command`: the index of the simple command a word belongs to (not part of equality).
- `_shell_words(..., for_commands=True)`: a control operator run (anything not in
  `_REDIRECTION_OPERATORS`) or an unquoted newline starts the next command; the body of an unquoted
  plain here-document is skipped like a quoted one; a body that cannot be delimited raises
  `_UnclearCommandLine`.
- `_simple_commands`, `_is_assignment`, `_split_command_words` helpers.
- Layer 4b in `validate`: `_check_simple_commands` / `_check_simple_command` run Layer 3 and the
  command rule on each command after leading reserved words and assignments; a command name holding an
  expansion or an unquoted `* ? [ {` is denied (0.8); an unclear line is denied (0.8).

**NOT in scope**: launchers (TASK-5899), assignment allowlist (TASK-5898), `cd` (TASK-5900),
`sed`/`awk` (TASK-5901). Layer 5 word selection is unchanged.

## Files to Create / Modify

| File | Action |
|---|---|
| `packages/ai-parrot/src/parrot/security/command_sanitizer.py` | MODIFY |
| `packages/ai-parrot/tests/test_command_sanitizer_core.py` | MODIFY (append `TestEveryCommandChecked`) |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
# command_sanitizer.py (305dfe0c67): re (:31), shlex (:32), dataclass/field (:33), Path (:35),
#   Dict/List/Optional/Set/Tuple (:36)
```

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/security/command_sanitizer.py (305dfe0c67)
class _ShellWord:  # :710 frozen dataclass: text, unquoted, expands=False, is_path=False
def _shell_words(command: str, skip_comments: bool = False) -> List[_ShellWord]:  # :774
def _skip_heredoc_bodies(command: str, start: int, pending: List[Tuple[str, bool]]) -> int:  # :748
def _sandbox_argument_words(command: str) -> List[_ShellWord]:  # :931
    def _extract_base_command(self, token: str) -> str:  # :1352
    def _check_command_access(self, base_cmd: str) -> Tuple[List[str], float]:  # :1409
    def _check_command_rule(self, rule: CommandRule, args: List[str], raw_command: str) -> Tuple[List[str], float]:  # :1471
```

### Does NOT Exist

- `_simple_commands`, `_UnclearCommandLine`, `_split_command_words`, `_is_assignment`,
  `_REDIRECTION_OPERATORS`, `_LEADING_RESERVED_WORDS`, `CommandSanitizer._check_simple_commands`.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/security/command_sanitizer.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/test_command_sanitizer_core.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#CommandSanitizer.validate",
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#_shell_words"
  ]
}
```

## Implementation Notes

- Fail closed in both directions that matter: a mis-split must create *more* commands, never hide one.
  A quote inside an unquoted here-document body would swallow the lines after it, so for command
  splitting the body is skipped by lines, and a body that cannot be delimited denies the whole line.
- Keep the existing Layer 3/4 path for the first command; Layer 4b adds reasons only when not already
  present, so existing reason lists do not grow duplicates.

## Implementation Blueprint

### Steps (in order)

1. Constants `_REDIRECTION_OPERATORS`, `_LEADING_RESERVED_WORDS`, `_ASSIGNMENT`, `_NAME_PATTERN_CHARS`
   and `class _UnclearCommandLine(ValueError)` below `_DEV_NULL`.
2. `_ShellWord`: `command: int = field(default=0, compare=False)`.
3. `_shell_words`: `for_commands` parameter, `command_index` counter (operator run not in
   `_REDIRECTION_OPERATORS` → `+= 1`; unquoted newline → `+= 1`), unquoted plain delimiters pending when
   `for_commands`, `_UnclearCommandLine` for a non-plain delimiter or an undelimitable body.
4. `_simple_commands`, `_is_assignment`, `_split_command_words` after `_sandbox_argument_words`.
5. Layer 4b block after Layer 4 in `validate`; `_check_simple_commands` / `_check_simple_command`
   after `_check_command_rule`.

```python
# validate(), after Layer 4
        simple_reasons, simple_risk = self._check_simple_commands(raw)
        if simple_reasons:
            reasons.extend(reason for reason in simple_reasons if reason not in reasons)
            risk_score = max(risk_score, simple_risk)
```

### FILL IN checklist

- [ ] Tests: deny cases at both levels with and without `sandbox_dir`, PERMISSIVE-only deny cases,
      ALLOWED controls, undelimitable here-documents.

## Acceptance Criteria

- [ ] Every repro in `issue:41a3a446883b` is DENIED; every deny case fails on `305dfe0c67`.
- [ ] Pipes, `2>/dev/null`, `2>&1`, multi-line scripts, comment lines and here-documents stay ALLOWED.
- [ ] All Validation Commands pass; `ruff check` clean on both files.

## Validation Commands

- `pytest packages/ai-parrot/tests/test_command_sanitizer_core.py -q`
- `pytest packages/ai-parrot-tools/tests/shell_tool/test_command_sanitizer.py -q`
- `pytest packages/ai-parrot-tools/tests/shell_tool/test_sandbox.py -q`

## Test Specification

`TestEveryCommandChecked` in `test_command_sanitizer_core.py`: see the spec §4 "Rev 0.5 tests".

## Agent Instructions

Implemented directly in the `/sdd-fix` SDD lane (actor `agent:sdd-fix:d668a899`) in the FEAT-939
worktree.

## Completion Note

**Completed**: 2026-12-02 by `agent:sdd-fix:d668a899` — code commit `bfbaad6e4e`.

- Layer 4b (`_check_simple_commands` / `_check_simple_command`) runs `_check_command_access` and the
  command rule on every simple command; `_ShellWord.command` (compare=False) carries the command index;
  `_shell_words(for_commands=True)` skips unquoted plain here-document bodies by lines and raises
  `_UnclearCommandLine` for a body it cannot delimit.
- Also denied: a command name holding an expansion (`$X -c …`) or an unquoted `* ? [ {`
  (`/bin/ba?h`, `/bin/{bash,true}`) — the same "check the command that runs" rule.
- Tests: `TestEveryCommandChecked` (58 cases). All 44 deny expectations are missed by the sanitizer at
  `305dfe0c67` (validate()-only probe on a scratch copy of the module). Full sanitizer + `shell_tool`
  suites: 763 passed. `ruff check` and `black --check` clean on both files.
- Known over-denial (fail closed): a here-document whose `<<` line holds a comment or `((`, or whose
  delimiter is not plain (`<<'E O F'`), denies the line.
