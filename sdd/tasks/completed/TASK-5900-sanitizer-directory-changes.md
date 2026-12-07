# TASK-5900: Deny directory changes inside a sandboxed command line

**Feature**: FEAT-939 — Sandbox Escapes — CommandSanitizer Path Checks (`~`, Glued Paths, Globs, Redirections) and ShellTool `work_dir` / `env`
**Spec**: `sdd/specs/security-command-sanitizer-fixes.spec.md` (rev 0.5, Module 7)
**Discovered-from**: `issue:289c322ea84c`
**Status**: done
**Priority**: critical
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-5899
**Assigned-to**: agent:sdd-fix:d668a899

---

## Context

Layer 5 resolves relative words against the command's working directory. A directory change inside
the command makes the shell or the program resolve them elsewhere. On `305dfe0c67`, with a
`sandbox_dir`: PERMISSIVE allows `cd; cat .ssh/id_rsa`, `cd && cat .ssh/id_rsa`, `cd sub && cat evil`
(`evil` a symlink in `sub/`); MODERATE and PERMISSIVE allow `env -C sub cat evil`,
`env --chdir=sub cat evil`, `git -C sub show HEAD:evil`. User decision: deny them; ShellTool's
per-command `work_dir` (TASK-5879) replaces `cd x && …`.

## Scope

Under a `sandbox_dir`, in `_check_simple_command` (so a launched command counts too):

- `cd`, `pushd`, `popd` in a line with more than one simple command → deny (0.8). Alone they change
  nothing that outlives the shell.
- `git`: a `-C` (or `-C<dir>`) global option before the subcommand → deny. `git log -C` stays allowed.
- `make`: `-C`, `-C<dir>`, `--directory`, `--directory=…`, a short-option cluster holding `C` → deny.
- `tar`: `-C`, `-C<dir>`, `--directory`, `--directory=…`, a short cluster or an old-style first
  argument (no dash) holding `C` → deny.
- `env -C` / `--chdir`: the TASK-5899 launcher table marks them; deny under a `sandbox_dir`.

**NOT in scope**: other programs' directory options (`ninja -C`, `npm --prefix`, …).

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
# command_sanitizer.py (after TASK-5899)
    def _check_simple_command(self, words: List[_ShellWord], depth: int = 0, base: Optional[Path] = None) -> Tuple[List[str], float]:
#   (TASK-5899 shipped `base`, not `total`; this task adds `total: int = 1` after `base`)
_LAUNCHERS["env"].chdir_options  # {"-C", "--chdir"}
```

### Does NOT Exist

- `_DIRECTORY_CHANGERS`, `_chdir_option_problem`.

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

- The count of simple commands comes from `_simple_commands` (TASK-5897); `_check_simple_commands`
  passes it down.

## Implementation Blueprint

### Steps (in order)

1. `_DIRECTORY_CHANGERS = frozenset({"cd", "pushd", "popd"})`.
2. `_chdir_option_problem(name, args) -> Optional[str]` for `git`, `make`, `tar`.
3. Wire both, and the `env` chdir options, into `_check_simple_command` under a `sandbox_dir`.

### FILL IN checklist

- [ ] Tests: deny cases at MODERATE and PERMISSIVE (where each is reachable), ALLOWED controls
      (`cd sub` alone, `git log -C`, `tar xf a.tar`, `make`), no change without a sandbox.

## Acceptance Criteria

- [ ] Every repro of `issue:289c322ea84c` is DENIED with a `sandbox_dir`; each fails on `305dfe0c67`.
- [ ] All Validation Commands pass; `ruff check` clean on the changed files.

## Validation Commands

- `pytest packages/ai-parrot/tests/test_command_sanitizer_core.py -q`
- `pytest packages/ai-parrot-tools/tests/shell_tool/test_sandbox.py -q`

## Test Specification

`TestSandboxDirectoryChanges` (core): see spec §4 "Rev 0.5 tests".

## Agent Instructions

Implemented directly in the `/sdd-fix` SDD lane (actor `agent:sdd-fix:d668a899`).

## Completion Note

**Completed**: 2026-12-02 by `agent:sdd-fix:d668a899` — code commit `11506e6220`.

- `_DIRECTORY_CHANGERS`, `_GIT_VALUE_OPTIONS` (git global options whose value is the next word, so
  `git -c a=b -C x` is still seen) and `_chdir_option_problem(name, args)` for `git`/`make`/`tar`.
  `make`/`tar` are scanned up to `--` (both permute arguments); `--directory` abbreviations
  (`--dir`) count, since getopt accepts them.
- `_check_simple_command(words, depth=0, base=None, total=1)`: the contract named `total` without
  `base`; TASK-5899 had shipped `base`, so `total` was added after it (contract corrected above).
  `_check_simple_commands` passes `len(simple_commands)`, and `_check_launched` passes it on, so
  `builtin cd sub; cat x` is refused too. `env -C`/`--chdir` is refused in `_check_launched`.
- A `#` line is read twice by `_simple_commands`, so `cd sub # note` counts as two commands and is
  refused (fail-closed over-deny, accepted).
- Layer 5 docstring updated: these directory changes are refused; other programs' directory options
  are not seen.
- Tests: `TestSandboxDirectoryChanges` (48 cases). All 36 deny cases were ALLOWED on `305dfe0c67`.
  Validation: `test_command_sanitizer_core.py` 429 passed, `test_sandbox.py` 15 passed; `ruff`/`black` clean.
