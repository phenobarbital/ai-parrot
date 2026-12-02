# TASK-5904: Run the awk command checks at every level; RESTRICTIVE carries the default rules

**Feature**: FEAT-939 — Sandbox Escapes — CommandSanitizer Path Checks (`~`, Glued Paths, Globs, Redirections) and ShellTool `work_dir` / `env`
**Spec**: `sdd/specs/security-command-sanitizer-fixes.spec.md` (rev 0.6, Module 11)
**Discovered-from**: `issue:bdef9404cd5a`
**Status**: done
**Priority**: critical
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-5903
**Assigned-to**: agent:sdd-fix:34823831

---

## Context

On `308da65722`, without a `sandbox_dir`:

- `SecurityPolicy.restrictive(allowed_commands={'awk'})` allows `awk 'BEGIN{system("id")}'`: RESTRICTIVE
  has no command rules, so allowlisting awk allows every command.
- `SecurityPolicy.moderate()` (awk is a default) allows `awk 'BEGIN{system\<newline>("id")}'` (the rule
  pattern reads the raw string; awk joins backslash-newline) and `awk 'BEGIN{print "id" | "sh"}'`.

The TASK-5901 reader refuses all of these, but runs only under a `sandbox_dir`.

## Scope

- `_awk_program_problem(program, brackets="", files=True)`: with `files=False`, skip the
  `print`/`printf` `>`/`>>` check and the name `ARGV`; keep `system`, `getline`, `|` (not `||`), `|&`,
  `@` and the backslash/unterminated checks.
- `_awk_problem(args, files=True)`: with `files=False`, accept the file-writing options `-d`, `-o`,
  `-p` (value glued, rest of the cluster) and `--dump-variables`, `--pretty-print`, `--profile`
  (optional `=value`); still refuse `-f`/`-e`/`-E`/`-i`/`-l`, their long forms and any unknown option.
  The reason strings keep their `awk option '<opt>' is not allowed` stem; the "under a sandbox_dir"
  wording is only used when `files` is true.
- `_check_simple_command`: run `_awk_problem(args, files=sandboxed)` at every level (out of the
  `if sandboxed:` block), risk 0.8.
- `SecurityPolicy.restrictive()`: when `command_rules is None`, use
  `{name: replace(rule, risk_base=0.0) for name, rule in _default_command_rules().items() if name in allowed}`
  (`dataclasses.replace`); explicit `command_rules` (including `{}`) are used as given.
- Docstrings: `_awk_problem`, `_awk_program_problem`, `restrictive()`, the Layer 5 note.

**NOT in scope**: sed (TASK-5905); Layer 5 skipping the awk program word (TASK-5906).

## Files to Create / Modify

| File | Action |
|---|---|
| `packages/ai-parrot/src/parrot/security/command_sanitizer.py` | MODIFY |
| `packages/ai-parrot/tests/test_command_sanitizer_core.py` | MODIFY |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from dataclasses import dataclass, field   # command_sanitizer.py:33 — add `replace`
```

### Existing Signatures to Use

```python
# command_sanitizer.py @ 308da65722
def _default_command_rules() -> Dict[str, CommandRule]:   # :354
    def restrictive(cls, allowed_commands=None, sandbox_dir=None, command_rules=None) -> "SecurityPolicy":   # :522
            command_rules=command_rules or {},   # :546
def _awk_program_problem(program: str, brackets: str = "") -> Optional[str]:   # :1366
def _awk_problem(args: List["_ShellWord"]) -> Optional[str]:   # :1460
    def _check_simple_command(self, words, depth=0, base=None, total=1) -> Tuple[List[str], float]:   # :2451
            elif name in _AWK_NAMES:   # :2534 (inside `if sandboxed:`)
```

### Does NOT Exist

- A `files` parameter on the awk readers; `replace` imported from `dataclasses`.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/security/command_sanitizer.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/test_command_sanitizer_core.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#_awk_problem",
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#_awk_program_problem",
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#SecurityPolicy.restrictive",
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#CommandSanitizer._check_simple_command"
  ]
}
```

## Implementation Notes

- `ShellTool` treats NEEDS_REVIEW as DENIED, so the carried rules must not keep `risk_base`
  (`python3` 0.4, `rm` 0.6 would refuse every use of an allowlisted command).
- Expected test change: none of the TASK-5901 deny tests; its `test_no_sandbox_unchanged` keeps
  `awk '{print > "o"}' f` ALLOWED.

## Implementation Blueprint

1. `files` parameter on both readers; wire into `_check_simple_command` at every level.
2. `restrictive()` carries the default rules.
3. `TestAwkEveryLevel` (RESTRICTIVE with awk allowlisted, MODERATE, PERMISSIVE without a sandbox) and
   `TestRestrictiveDefaultRules` (`find . -exec …`, `rm -rf x`, `python3 -c 'import os'` refused once
   allowlisted; `rm f`, `python3 x.py`, `find . -name x` stay ALLOWED; `restrictive().command_rules == {}`).

## Acceptance Criteria

- [ ] The issue's three repros are DENIED at the levels it names; each was ALLOWED on `308da65722`.
- [ ] Without a sandbox, `awk '{print > "o"}' f` and `awk -F: '{print $1}' f` stay ALLOWED.
- [ ] All Validation Commands pass; `ruff check` clean on the changed files.

## Validation Commands

- `pytest packages/ai-parrot/tests/test_command_sanitizer_core.py -q`
- `pytest packages/ai-parrot-tools/tests/shell_tool/test_command_sanitizer.py -q`
- `pytest packages/ai-parrot-tools/tests/shell_tool/test_sandbox.py -q`

## Test Specification

`TestAwkEveryLevel`, `TestRestrictiveDefaultRules` (core): see spec §4 "Rev 0.6 tests".

## Agent Instructions

Implemented directly in the `/sdd-fix` SDD lane (actor `agent:sdd-fix:34823831`).

## Completion Note

**Completed**: 2026-12-02 by `agent:sdd-fix:34823831` — code commit `de9ccdf539`.

- `_awk_program_problem(program, brackets="", files=True)` and `_awk_problem(args, files=True)`.
  With `files=False`, the `print`/`printf` `>`/`>>` check and the name `ARGV` (`_AWK_FILE_NAMES`) are
  skipped, and the file-writing `-d`/`-o`/`-p` (`_AWK_SHORT_FILE_OPTIONS`, the rest of the cluster is
  their value) and `--dump-variables`/`--pretty-print`/`--profile` (`_AWK_LONG_FILE_OPTIONS`) are
  accepted. `system`, `getline`, pipes, `|&`, `@`, the code-loading options and unknown options are
  refused at every level; the reason drops "under a sandbox_dir" when no sandbox is set.
- `_check_simple_command` runs the awk reader outside the `if sandboxed:` block, with
  `files=sandboxed` (launched awk too, through the launcher recursion).
- `SecurityPolicy.restrictive()`: `command_rules=None` carries
  `replace(rule, risk_base=0.0)` for each allowed command that has a default rule; explicit rules,
  `{}` included, are kept. `restrictive().command_rules` is still `{}`.
- Tests: `TestAwkEveryLevel`, `TestRestrictiveDefaultRules`. RESTRICTIVE refuses `>`, `;` and `||`
  in Layer 2 on its own, so the file-part controls run at PERMISSIVE only.
- Validation: `test_command_sanitizer_core.py`, `test_command_sanitizer.py`, `test_sandbox.py`, plus
  `test_security_policy.py`, `test_security_levels.py`, `test_secure_shell_mixin.py`: 833 passed;
  `ruff` and `black --check` clean.
