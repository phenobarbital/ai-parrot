# TASK-5901: Deny the sed and awk program parts that run commands or open files

**Feature**: FEAT-939 — Sandbox Escapes — CommandSanitizer Path Checks (`~`, Glued Paths, Globs, Redirections) and ShellTool `work_dir` / `env`
**Spec**: `sdd/specs/security-command-sanitizer-fixes.spec.md` (rev 0.5, Module 8)
**Discovered-from**: `issue:41eebc05bb80`
**Status**: pending
**Priority**: critical
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5900
**Assigned-to**: agent:sdd-fix:d668a899

---

## Context

A quoted `sed`/`awk` program is one literal word to Layer 5. On `305dfe0c67`, with a `sandbox_dir`,
MODERATE and PERMISSIVE allow `sed 'e cat /etc/hostname' f` (GNU `e` runs a command),
`sed '1r /etc/hostname' f`, `sed -n 'w /etc/zz' f`, `awk '{print > "/etc/zz"}' f`. User decision:
rule-based denial that works with GNU and BSD tools (not GNU `--sandbox`).

## Scope

Under a `sandbox_dir`, in `_check_simple_command` (also for a launched `sed`/`awk`):

- `sed` (and `gsed`): find the script (`-e S`, `-eS`, `--expression=S`, `--expression S`, short
  clusters such as `-ne S`; else the first operand). `-f`/`--file` → deny. Parse each script with a
  small command parser: addresses (`N`, `$`, `/re/`, `\cREc`, `N~M`, `,addr`, `+N`, `!`), commands,
  `s` and `y` arguments, `a`/`i`/`c` text to end of line, labels (`:`, `b`, `t`, `T`) to `;` or
  newline. Deny `e r R w W`, the `e`/`w` flags of `s`, and any unrecognised command. Parse twice:
  without and with bracket expressions protecting the delimiter (GNU vs BSD); a problem in either
  reading, or an unterminated command, denies.
- `awk` (and `gawk`, `mawk`, `nawk`): `-f`, `-E`, `-i`, `-l`, `-e`, `--file`, `--exec`, `--include`,
  `--load`, `--source` → deny. In the program text (strings, regex literals in operand position and
  comments skipped): `>`, `>>` or `|` at the statement's top paren level inside `print`/`printf`,
  `|&`, `@include`, `@load` → deny. `system()` and `getline` are already denied by the default rule.

**NOT in scope**: `sed -i` clusters (existing rule), GNU `--sandbox` injection, `perl` (denied).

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
# command_sanitizer.py (305dfe0c67) — default rules: "sed" denied_args {"-i"} (:418),
#   "awk" denied_patterns [r"system\s*\(", r"\bgetline\b"] (:423)
```

### Does NOT Exist

- `_sed_script_problem`, `_sed_problem`, `_awk_program_problem`, `_awk_problem`.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/security/command_sanitizer.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/test_command_sanitizer_core.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#CommandSanitizer._check_simple_command"
  ]
}
```

## Implementation Notes

- Fail closed: whenever the parser is unsure where a command or a flag list ends, it denies. A `/`
  in awk is a regex only in operand position; elsewhere it is division, so a mis-read scans text
  rather than skipping it.

## Implementation Blueprint

### Steps (in order)

1. `_sed_script_problem(script, brackets) -> Optional[str]` and `_sed_problem(args)`.
2. `_awk_program_problem(program) -> Optional[str]` and `_awk_problem(args)`.
3. Wire both into `_check_simple_command` under a `sandbox_dir` (risk 0.8).

### FILL IN checklist

- [ ] Tests: the four repros and the `s///e`, `s///w`, `R`, `W`, `-f`, `--expression=`, `-ne` forms;
      awk `>>`, `|`, `|&`, `printf … >`; ALLOWED controls (`sed -n 's/a/b/p' f`, `sed 's|/x|/y|g' f`,
      `sed '1i header' f`, `sed '/re/d' f`, `awk '{print $1}' f`, `awk '$1 > 5' f`,
      `awk '{print ($1 > 5)}' f`, `awk -F: '{print $1}' f`).

## Acceptance Criteria

- [ ] Every repro of `issue:41eebc05bb80` is DENIED with a `sandbox_dir`; each fails on `305dfe0c67`.
- [ ] The ALLOWED controls stay ALLOWED; nothing changes without a `sandbox_dir`.
- [ ] All Validation Commands pass; `ruff check` clean on the changed files.

## Validation Commands

- `pytest packages/ai-parrot/tests/test_command_sanitizer_core.py -q`
- `pytest packages/ai-parrot-tools/tests/shell_tool/test_command_sanitizer.py -q`

## Test Specification

`TestSandboxSedAwk` (core): see spec §4 "Rev 0.5 tests".

## Agent Instructions

Implemented directly in the `/sdd-fix` SDD lane (actor `agent:sdd-fix:d668a899`).

## Completion Note

*(filled in at close)*
