# TASK-5903: Denylist `source` and `.` so every quoting form is refused

**Feature**: FEAT-939 — Sandbox Escapes — CommandSanitizer Path Checks (`~`, Glued Paths, Globs, Redirections) and ShellTool `work_dir` / `env`
**Spec**: `sdd/specs/security-command-sanitizer-fixes.spec.md` (rev 0.6, Module 10)
**Discovered-from**: `issue:5a16bd2cd057`
**Status**: done
**Priority**: minor
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-5901, TASK-5902
**Assigned-to**: agent:sdd-fix:34823831

---

## Context

On `308da65722`, `. ./x.sh` and `source x.sh` are denied only by the Layer 2 raw-string pattern
"source/dot command". `"source" x.sh`, `'.' x.sh` and `\. x.sh` pass at PERMISSIVE, with and without a
`sandbox_dir`: quote removal yields `source` / `.`, and Layer 4b checks names against
`denied_commands`, which holds neither. The script then runs in the calling shell, unseen.

## Scope

- Add `"source"` and `"."` to `_DEFAULT_DENIED_COMMANDS` (with the shells and interpreters).
- Tests: the three quoted forms DENIED at PERMISSIVE (with and without a sandbox) and MODERATE;
  `./x.sh`, `ls .`, `cat ./f` keep their verdicts.

**NOT in scope**: a PERMISSIVE policy built with a custom `denied_commands` (the caller's set is used
as given).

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
_DEFAULT_DENIED_COMMANDS: Set[str] = {   # :172
def _check_command_access(self, base_cmd: str) -> Tuple[List[str], float]:   # :2322
```

### Does NOT Exist

- A `source` or `.` entry in `_DEFAULT_DENIED_COMMANDS`.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/security/command_sanitizer.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/test_command_sanitizer_core.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#_DEFAULT_DENIED_COMMANDS"
  ]
}
```

## Implementation Notes

- `os.path.basename(".")` is `"."`, so Layer 3 and Layer 4b both see the name; `./x.sh` has the name
  `x.sh` and is unaffected.

## Implementation Blueprint

1. Add the two names to `_DEFAULT_DENIED_COMMANDS`.
2. `TestSourceDot` in `test_command_sanitizer_core.py`.

## Acceptance Criteria

- [ ] `"source" x.sh`, `'.' x.sh`, `\. x.sh` DENIED at PERMISSIVE (with and without a `sandbox_dir`)
      and at MODERATE; each was ALLOWED at PERMISSIVE on `308da65722`.
- [ ] All Validation Commands pass; `ruff check` clean on the changed files.

## Validation Commands

- `pytest packages/ai-parrot/tests/test_command_sanitizer_core.py -q`
- `pytest packages/ai-parrot-tools/tests/shell_tool/test_command_sanitizer.py -q`

## Test Specification

`TestSourceDot` (core): see spec §4 "Rev 0.6 tests".

## Agent Instructions

Implemented directly in the `/sdd-fix` SDD lane (actor `agent:sdd-fix:34823831`).

## Completion Note

**Completed**: 2026-12-02 by `agent:sdd-fix:34823831` — code commit `fb1fe3be44`.

- `source` and `.` added to `_DEFAULT_DENIED_COMMANDS` (after the interpreters). Layer 4b checks the
  name after quote removal, so `"source" x.sh`, `'.' x.sh` and `\. x.sh` are refused ("is explicitly
  denied"); `./x.sh`, `ls .`, `cat ./f` and `echo source` keep their verdicts.
- Tests: `TestSourceDot` (27 cases). Validation: `test_command_sanitizer_core.py` +
  `test_command_sanitizer.py` 619 passed; `ruff` and `black --check` clean.
