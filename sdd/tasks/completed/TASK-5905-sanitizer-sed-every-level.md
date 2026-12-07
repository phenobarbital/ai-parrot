# TASK-5905: Run the sed command checks at every level

**Feature**: FEAT-939 — Sandbox Escapes — CommandSanitizer Path Checks (`~`, Glued Paths, Globs, Redirections) and ShellTool `work_dir` / `env`
**Spec**: `sdd/specs/security-command-sanitizer-fixes.spec.md` (rev 0.6, Module 12)
**Discovered-from**: `issue:ecec1c099eb7`
**Status**: done
**Priority**: critical
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-5904
**Assigned-to**: agent:sdd-fix:34823831

---

## Context

On `308da65722`, without a `sandbox_dir`, `sed 's/x/id/e' f` and `sed '1e id' f` are ALLOWED at
`restrictive(allowed_commands={'sed'})` and at `moderate()`. GNU sed's `e` command and `s///e` flag
run a shell command, so allowlisting sed allows every command. The TASK-5901 reader refuses them only
under a `sandbox_dir`.

## Scope

- `_sed_script_problem(script, brackets, files=True)`: with `files=False`, the commands `r R w W` and
  the `s///w` flag are accepted and their file name (to the end of the line) is skipped; `e`, `s///e`,
  unknown commands and malformed scripts are still refused.
- `_sed_problem(args, files=True)`: forwards `files`; `-f`/`--file`, `-i`/`-I`/`-l` (GNU and BSD
  disagree on the script word) and unknown options are refused at every level. Reason wording without
  "under a sandbox_dir" when `files` is false.
- `_check_simple_command`: `_sed_problem(args, files=sandboxed)` at every level, like awk.
- Update `TestSandboxSedAwk.test_no_sandbox_unchanged`: `sed 'e id' f` is now DENIED without a
  sandbox (the point of this task); `sed '1r x' f` and `awk '{print > "o"}' f` stay ALLOWED.

**NOT in scope**: Layer 5 skipping the sed script word (TASK-5906).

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
_SED_FILE_COMMANDS = frozenset("rRwW")   # :1013
def _sed_text_end(script: str, index: int) -> int:   # :1157
def _sed_script_problem(script: str, brackets: str) -> Optional[str]:   # :1169
def _sed_problem(args: List["_ShellWord"]) -> Optional[str]:   # :1263
```

### Does NOT Exist

- A `files` parameter on the sed readers.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/security/command_sanitizer.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/test_command_sanitizer_core.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#_sed_script_problem",
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#_sed_problem",
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#CommandSanitizer._check_simple_command"
  ]
}
```

## Implementation Notes

- GNU sed reads a `r`/`w` file name, and the `s///w` file name, to the end of the line: `;` does not
  end it, so `1r x;e id` reads the file `x;e id`. Skipping to the newline matches that.

## Implementation Blueprint

1. `files` on both readers; the file commands and `w` flag skip to the end of the line when false.
2. `_check_simple_command` runs the sed reader at every level.
3. `TestSedEveryLevel`: `sed 's/x/id/e' f`, `sed '1e id' f`, `sed -f s.sed f` DENIED at RESTRICTIVE
   (sed allowlisted), MODERATE, PERMISSIVE without a sandbox; `sed '1r x' f`, `sed 's/a/b/w out' f`,
   `sed -n 's/a/b/p' f` ALLOWED there; `sed '1r x;e id' f` ALLOWED (one file name).

## Acceptance Criteria

- [ ] The issue's repros are DENIED at RESTRICTIVE (sed allowlisted) and MODERATE without a
      sandbox; each was ALLOWED on `308da65722`.
- [ ] All Validation Commands pass; `ruff check` clean on the changed files.

## Validation Commands

- `pytest packages/ai-parrot/tests/test_command_sanitizer_core.py -q`
- `pytest packages/ai-parrot-tools/tests/shell_tool/test_command_sanitizer.py -q`

## Test Specification

`TestSedEveryLevel` (core): see spec §4 "Rev 0.6 tests".

## Agent Instructions

Implemented directly in the `/sdd-fix` SDD lane (actor `agent:sdd-fix:34823831`).

## Completion Note

**Completed**: 2026-12-02 by `agent:sdd-fix:34823831` — code commit `5013a6d2e4`.

- `_sed_script_problem(script, brackets, files=True)`, `_sed_problem(args, files=True)`. With
  `files=False`, `r R w W` and the `s///w` flag are accepted and their file name is skipped to the end
  of the line (GNU reads it that way, so `1r x;e id` names the file `x;e id`); a command on the next
  line is still read. `e`, `s///e`, `-f`/`--file`, `-i`/`-I`/`-l`, unknown options and malformed
  scripts are refused at every level; without a sandbox the option reason drops "under a sandbox_dir".
- `_check_simple_command` runs both readers outside the `if sandboxed:` block with `files=sandboxed`.
- `TestSandboxSedAwk.test_no_sandbox_unchanged` no longer lists `sed 'e id' f` (now DENIED at every
  level, the point of this task); `sed '1r x' f` and `awk '{print > "o"}' f` stay there.
- Tests: `TestSedEveryLevel` (RESTRICTIVE with sed allowlisted, MODERATE, PERMISSIVE, no sandbox).
  The `1r x;e id` control runs at PERMISSIVE only (Layer 2 refuses `;` at the other levels).
- Validation: `test_command_sanitizer_core.py`, `test_command_sanitizer.py`, `test_sandbox.py`:
  750 passed; `ruff` and `black --check` clean.
