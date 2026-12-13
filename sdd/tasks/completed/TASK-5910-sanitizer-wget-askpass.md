# TASK-5910: Refuse the wget options that run a program or read wgetrc commands

**Feature**: FEAT-939 — Sandbox Escapes — CommandSanitizer Path Checks (`~`, Glued Paths, Globs, Redirections) and ShellTool `work_dir` / `env`
**Spec**: `sdd/specs/security-command-sanitizer-fixes.spec.md` (rev 0.7, Module 16)
**Discovered-from**: `issue:11d7e1d85efa`
**Status**: done
**Priority**: critical
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-5909
**Assigned-to**: agent:sdd-fix:8334684d

---

## Context

On `6fdf16340d`, `wget --use-askpass=id http://x` and `wget -e use_askpass=id http://x` are ALLOWED at
`SecurityPolicy.moderate()` (wget is a default) and under `moderate(sandbox_dir=…)` /
`permissive(sandbox_dir=…)`. wget 1.19+ runs the askpass program to read a password; `-e`/`--execute`
runs a wgetrc command, and `--config=FILE` reads wgetrc commands from a file.

## Scope

At every level, from `_exec_option_problem` (so launched forms count), risk 0.8:

- `--use-askpass` and its getopt abbreviations down to `--use-` (`--use` is ambiguous with `--user`);
- `--config` down to `--conf` (`--con` is ambiguous with `--connect-timeout`, `--content-*`, ...);
- an `-e`/`--execute` (down to `--exe`) value whose wgetrc command name is `use_askpass`, compared with
  case, `-`, `_` and blanks ignored: `-e CMD`, `-eCMD`, `-qe CMD`, `--execute=CMD`, `--exe CMD`.

The scan does not stop at `--`: an option's value may be `--` (`wget -O -- -e use_askpass=id`), and
wget reads the next word as an option again. A word after a real `--` that looks like these options is
over-denied, fail-closed.

**NOT in scope**: `WGETRC`/`SYSTEM_WGETRC` (TASK-5911), `~/.wgetrc` written without a `sandbox_dir`.

## Files to Create / Modify

| File | Action |
|---|---|
| `packages/ai-parrot/src/parrot/security/command_sanitizer.py` | MODIFY |
| `packages/ai-parrot/tests/security/test_command_sanitizer_exec_env.py` | CREATE |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
# nothing new
```

### Existing Signatures to Use

```python
# command_sanitizer.py @ 6fdf16340d
_EXEC_OPTIONS: Dict[str, _OptionTable] = {                       # :1266
def _exec_option_problem(name: str, args: List[str]) -> Optional[str]: ...   # :1481
```

### Does NOT Exist

- `_wget_exec_problem`, `_WGET_EXEC_LONG_OPTIONS`, `_WGET_EXEC_COMMANDS`.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/security/command_sanitizer.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/security/test_command_sanitizer_exec_env.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#_exec_option_problem"
  ]
}
```

## Implementation Notes

- Option prefixes checked against the installed wget's option list (`--use-askpass`, `--user`,
  `--user-agent`; `--config`, `--connect-timeout`, `--content-disposition`, `--content-on-error`,
  `--continue`, `--convert-*`; `--execute`, `--exclude-directories`, `--exclude-domains`).
- `--no-config` stays allowed: it only stops wget reading a config file.

## Implementation Blueprint

1. `_wget_exec_problem(args)` next to `_exec_option_problem`; `_exec_option_problem` calls it for `wget`.
2. `TestWgetExec` in the new test file: DENIED at MODERATE and PERMISSIVE with and without a
   `sandbox_dir`, and at RESTRICTIVE with `wget` allowlisted; ALLOWED controls.

## Acceptance Criteria

- [ ] `wget --use-askpass=id http://x`, `wget -e use_askpass=id http://x` (the issue's repros) and the
      glued, clustered, abbreviated and `-O --` forms are DENIED; each was ALLOWED on `6fdf16340d`.
- [ ] `wget -q http://x`, `wget -e robots=off -r http://x`, `wget --no-config http://x`,
      `wget --user=a http://x`, `wget --content-disposition http://x` stay ALLOWED.
- [ ] All Validation Commands pass; `ruff check` clean on the changed files.

## Validation Commands

- `pytest packages/ai-parrot/tests/security/test_command_sanitizer_exec_env.py -q`
- `pytest packages/ai-parrot/tests/test_command_sanitizer_core.py -q`

## Test Specification

`TestWgetExec` in `test_command_sanitizer_exec_env.py`: see spec §4 "Rev 0.7 tests".

## Agent Instructions

Implemented directly in the `/sdd-fix` SDD lane (actor `agent:sdd-fix:8334684d`).

## Completion Note

**Completed by**: Claude Opus 5.5 (/sdd-fix session, actor agent:sdd-fix:8334684d)
**Date**: 2026-12-02
**Implementing commit**: 4dd954e40b (rebased onto the TASK-5909 tip; first committed as ebfc57c1a0)
**Resolves**: issue:11d7e1d85efa

- `_wget_exec_problem(args)`, called from `_exec_option_problem` for `wget` (every level, launched forms
  included): `--use-askpass` down to `--use-`, `--config` down to `--conf`, and an `-e`/`--execute`
  (down to `--exe`) value whose wgetrc command name normalises to `useaskpass`. A short-option word is
  read from its first `e`; the rest of the word or the next word is the value, so a misread can only
  over-deny.
- The scan does not stop at `--` (`wget -O -- -e use_askpass=id` is refused).
- Tests: `TestWgetExec` in the new `tests/security/test_command_sanitizer_exec_env.py` (115 cases). Every
  deny case was ALLOWED on `6fdf16340d` at MODERATE/PERMISSIVE (with and without a `sandbox_dir`) and at
  RESTRICTIVE with `wget` allowlisted, checked by loading that commit's module; the exception is
  `timeout 5 wget …` at MODERATE, already DENIED there because `timeout` is not allowlisted (the test
  asserts the wget reason, so it still fails on that commit).
- Validation: the new file and `test_command_sanitizer_core.py` pass (1674 with the rest of
  `tests/security/`); ruff and black clean.
