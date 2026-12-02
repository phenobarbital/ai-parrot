# TASK-5909: Fix the confirmed findings of the rev 0.6 adversarial review

**Feature**: FEAT-939 — Sandbox Escapes — CommandSanitizer Path Checks (`~`, Glued Paths, Globs, Redirections) and ShellTool `work_dir` / `env`
**Spec**: `sdd/specs/security-command-sanitizer-fixes.spec.md` (rev 0.6, Modules 11, 12, 14, 15)
**Discovered-from**: `issue:16bd7cc9020d`
**Status**: pending
**Priority**: critical
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-5908
**Assigned-to**: agent:sdd-fix:34823831

---

## Context

Two independent reviews of `308da65722..dcb8e5db8a` (codex, and a Claude code-review subagent, same
neutral brief) were verified by running `validate()` on `dcb8e5db8a`. Confirmed findings:

Bypasses (ALLOWED, must be DENIED):

1. An option VALUE equal to `--` ends the option checks: `tar --exclude -- -xf a.tar --to-command=id`,
   `sort -T -- --files0-from=-`, `tar --exclude -- -cf o.tar --files-from=l` (`_refused_option`; the
   same early return is in `_chdir_option_problem` for `make`/`tar`).
2. `git config` misreads: `git config -flocal alias.pwn '!id'` (the `l` of the `-f` value read as `-l`),
   `git config --file get alias.pwn '!id'` (the `--file` value read as the `get` subcommand),
   `git config --file --get alias.pwn '!id'`.
3. awk: `mawk 'BEGIN { 1system("id") }'` runs `system` (the number scan swallows `1system`; verified
   with the installed mawk). `original-awk` is not read as awk.
4. Under a `sandbox_dir`: `(( PATH = 1 )); ls` and `unset PATH; ls` (with `PATH` unset, dash and bash
   look commands up in the working directory; verified).

Regressions (DENIED, must be ALLOWED):

5. A sandbox `.git` named as a pattern or by a read-only command: `grep -r foo --exclude-dir=.git .`,
   `find . -name .git -prune -o -print`, `tar --exclude=.git -cf a.tar .`, `zip -r x.zip . -x '.git/*'`,
   `echo .git`.
6. `tar -cf a x --mtime=@0` (a long option value starting with `@` read as a bsdtar `@archive`).
7. Glued option values read as refused letters: `git grep -eTODO`, `git clone -bfeature src dst`,
   `tar -cfFile.tar data`.
8. Implicit git config reads: `git config user.name`, `git config --global user.email`.
9. `sed --help`, `sed --version`, `awk --version`, `awk --help`.

Rejected (recorded in the Completion Note): sed `s/[/]/_/g` (deliberate rev 0.5 multi-reading), `read`
next to another command (its value is only usable through an expansion, already refused), `ext::`
transports (git refuses them by default; enabling needs config, which is refused), `sed -i.bak` (the
default `sed` rule denies `-i`; the glued forms were a gap in it), awk `-f` (by design). Escalated:
`issue:96ae06853ba1` (PERMISSIVE allows unlisted programs that run commands: `rg --pre`, `fd -x`, ...).

## Scope

- `_refused_option`: no early return at `--` (an option's value may be `--`); a per-table
  `short_values` (letters whose value is the rest of the cluster, in every implementation listed: tar
  `f`, `b`; git grep `e`, `f`; git clone `b`, `o`; git rebase `X`, `s`; file `e`, `F`, `m`, `P`; the
  checksum programs `a`, `l`); `at_sign` split into `at_operand` (a word starting with `@`) and
  `at_options` (a short option holding `@`, a long value starting with `@`): tar keeps only the first.
- `_chdir_option_problem`: no early return at `--` for `make`/`tar`.
- `_git_config_problem`: a real option parser (value options `-f`/`--file`, `--blob`, `-t`/`--type`,
  `--default`, `--comment`, `--url`, `--value`; known flags; anything else refused); read when a read
  option or the `get`/`list` subcommand is given, or with at most one operand and no write option.
- awk: a numeric run holding a refused name is refused; `original-awk` and `goawk` are awk names.
- sed and awk: `--help`/`--version` with no script/program is allowed.
- `_VARIABLE_SETTERS` gains `unset` and `((` (also a name starting with `((`).
- Layer 5: the `.git` check (not the containment check) skips every argument of a command that never
  writes the files its arguments name (`_GIT_SAFE_READERS`; `find` only without `-delete`, `-fprint*`,
  `-fls`), and tar `--exclude` / zip `-x`/`--exclude` values. Redirection targets and the working
  directory are always checked.

**NOT in scope**: `issue:96ae06853ba1`, `issue:855b5230e161`, `issue:a06075fae131`, `issue:11d7e1d85efa`.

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
# command_sanitizer.py @ dcb8e5db8a
class _OptionTable: ...                                   # TASK-5908
def _refused_option(args: List[str], table: _OptionTable) -> Optional[str]: ...
def _git_config_problem(args: List[str]) -> Optional[str]: ...
def _variable_setter_problem(name: str, args: List[str], total: int) -> Optional[str]: ...
def _sandbox_argument_words(command: str) -> List[_ShellWord]: ...
def _pattern_word_ids(words, read_commands) -> Set[int]: ...
    def _check_path_sandbox(self, words, base=None) -> Tuple[List[str], float]: ...
    def _path_outside_sandbox(self, path_text, shown, base) -> Optional[Tuple[str, float]]: ...
```

### Does NOT Exist

- `_GIT_SAFE_READERS`, `_OptionTable.short_values`, `_OptionTable.at_operand`, `_OptionTable.at_options`.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/security/command_sanitizer.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/test_command_sanitizer_core.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#_refused_option",
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#_git_config_problem",
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#CommandSanitizer._path_outside_sandbox"
  ]
}
```

## Implementation Notes

- Every bypass above becomes a DENIED test and every regression an ALLOWED control, at the levels the
  finding names.

## Acceptance Criteria

- [ ] Findings 1–4 DENIED; findings 5–9 ALLOWED; `cat .git/config`, `echo x > .git/config`,
      `cp f .git/hooks/pre-commit` stay DENIED under a `sandbox_dir`.
- [ ] All seven Validation Contract files pass; `ruff check` and `black --check` clean.

## Validation Commands

- `pytest packages/ai-parrot/tests/test_command_sanitizer_core.py -q`
- `pytest packages/ai-parrot-tools/tests/shell_tool/ -q`

## Test Specification

`TestReviewFixes` (core).

## Agent Instructions

Implemented directly in the `/sdd-fix` SDD lane (actor `agent:sdd-fix:34823831`).

## Completion Note

(Agent fills this in when done)
