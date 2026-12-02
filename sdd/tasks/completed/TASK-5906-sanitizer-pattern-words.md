# TASK-5906: Leave sed scripts, awk programs and grep patterns out of the path check

**Feature**: FEAT-939 — Sandbox Escapes — CommandSanitizer Path Checks (`~`, Glued Paths, Globs, Redirections) and ShellTool `work_dir` / `env`
**Spec**: `sdd/specs/security-command-sanitizer-fixes.spec.md` (rev 0.6, Module 13)
**Discovered-from**: `issue:7cde092900f9`
**Status**: done
**Priority**: minor
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-5905
**Assigned-to**: agent:sdd-fix:34823831

---

## Context

Under a `sandbox_dir` (MODERATE and PERMISSIVE), `sed '/re/d' f`, `sed '/start/,/end/{/x/d}' f`,
`awk '/x/ {print}' f`, `grep -E '/api/' f` and `grep -e /api/ f` are DENIED with "path '/re/d' resolves
outside sandbox": Layer 5 checks every word holding `/`, and these start with `/`.

## Scope

- Refactor the readers to report the words they read as program text: `_sed_problem` and
  `_awk_problem` keep their signatures; a helper returns the script words (sed: the `-e`/`--expression`
  words and, when read as a script, the first operand; awk: the program operand).
- `_grep_pattern_words(args)`: for `grep`/`egrep`/`fgrep`, the `-e`/`--regexp` words, else the first
  operand when no `-f`/`--file` is given. Returns nothing when an option is unknown, when an option
  follows the first operand (GNU permutes, POSIXLY_CORRECT does not), or on a long-option
  abbreviation.
- `_pattern_words(name, args)`: sed/awk words only when the reader finds no problem; grep words.
- `_sandbox_argument_words(command)`: per reading, group words by simple command, and leave out the
  pattern words of a simple command whose words match one of `_simple_commands(command)` (the Layer 4b
  view). `_UnclearCommandLine` → leave nothing out.

**NOT in scope**: launched forms (`timeout 5 sed '/re/d' f` stays path-checked); `awk -F/`.

## Files to Create / Modify

| File | Action |
|---|---|
| `packages/ai-parrot/src/parrot/security/command_sanitizer.py` | MODIFY |
| `packages/ai-parrot/tests/test_command_sanitizer_core.py` | MODIFY |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
# nothing new
```

### Existing Signatures to Use

```python
# command_sanitizer.py @ 308da65722
class _ShellWord:   # :1514 — text, unquoted, expands, is_path, command (compare=False)
def _shell_words(command: str, skip_comments: bool = False, for_commands: bool = False) -> List[_ShellWord]:   # :1583
def _sandbox_argument_words(command: str) -> List[_ShellWord]:   # :1759
def _simple_commands(command: str) -> List[List[_ShellWord]]:   # :1781
def _split_command_words(words: List[_ShellWord]) -> Tuple[List[_ShellWord], List[_ShellWord]]:   # :1825
```

### Does NOT Exist

- `_pattern_words`, `_grep_pattern_words`.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/security/command_sanitizer.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/test_command_sanitizer_core.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#_sandbox_argument_words",
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#_sed_problem",
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#_awk_problem"
  ]
}
```

## Implementation Notes

- A word is left out by position in its reading, never by value, so an identical word elsewhere in
  the line (a file operand `/re/d`) is still checked.
- The sed reader already refuses the commands that open files, so an accepted script opens none.

## Implementation Blueprint

1. Script-word helpers for sed and awk; `_grep_pattern_words`; `_pattern_words`.
2. `_sandbox_argument_words` leaves the pattern words out.
3. `TestSandboxPatternWords`: the issue's commands ALLOWED at MODERATE and PERMISSIVE with a sandbox;
   still DENIED: `sed '/re/d' /etc/passwd`, `grep -f /etc/x f`, `grep -e x /etc/passwd`,
   `grep /x/ /etc/passwd`, `grep x f /etc/passwd`, `grep -E /api/ f -e x` (option after operand),
   `sed -e p /re/d` (operand is a file), `sed '1r /etc/x' f`, `timeout 5 sed '/re/d' /etc/x`.

## Acceptance Criteria

- [ ] The issue's commands are ALLOWED under a `sandbox_dir` at MODERATE and PERMISSIVE; each was
      DENIED on `308da65722`.
- [ ] Every file operand and every unread word is still path-checked (the deny list above).
- [ ] All Validation Commands pass; `ruff check` clean on the changed files.

## Validation Commands

- `pytest packages/ai-parrot/tests/test_command_sanitizer_core.py -q`
- `pytest packages/ai-parrot-tools/tests/shell_tool/test_sandbox.py -q`

## Test Specification

`TestSandboxPatternWords` (core): see spec §4 "Rev 0.6 tests".

## Agent Instructions

Implemented directly in the `/sdd-fix` SDD lane (actor `agent:sdd-fix:34823831`).

## Completion Note

**Completed by**: Claude Opus 5.5 (/sdd-fix session, actor agent:sdd-fix)
**Date**: 2026-12-02
**Implementing commit**: 8d0528e55e9a33b1aed35aead4066e39f32b5efb
**Resolves**: issue:7cde092900f9 (for commands run directly)

- The sed and awk readers now return the word positions they read as program
  text (scripts, `-e`/`--expression` values, the awk program). A new grep
  pattern reader reports the pattern positions for grep/egrep/fgrep
  (`-e`, `-e<pat>`, `--regexp=`, or the first operand when no `-e`/`-f` is given).
- Layer 5 skips those positions only, by position and not by value: the same
  text used as a file elsewhere in the command is still checked
  (`sed '/re/d' f; cat /re/d` is denied).
- Still path-checked: file operands, `-f`/`--file`, sed `r`/`w` targets, any
  option after the first operand (`grep -E /api/ f -e x`), abbreviations the
  reader does not know (`--reg=`), and every launched form (`timeout 5 sed ...`).
- Known over-denial, recorded in a test: a launched sed/awk/grep still has its
  pattern words path-checked.
- Validation: 818 tests pass across the three sanitizer test files; ruff and
  black clean.
