# TASK-5909: Fix the confirmed findings of the rev 0.6 adversarial review

**Feature**: FEAT-939 — Sandbox Escapes — CommandSanitizer Path Checks (`~`, Glued Paths, Globs, Redirections) and ShellTool `work_dir` / `env`
**Spec**: `sdd/specs/security-command-sanitizer-fixes.spec.md` (rev 0.6, Modules 11, 12, 14, 15)
**Discovered-from**: `issue:16bd7cc9020d`
**Status**: done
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
- Variable setters (under a `sandbox_dir`, next to another command): `unset`; `wait -p`; a bare name in
  `local`/`declare`/`typeset`; and, through a new `_ShellWord.sets_variable` mark set by the word splitter,
  an arithmetic command (`(( PATH = 1 ))` reaches the checks as a command named `PATH`) and a
  `{NAME}>` redirection (bash stores a descriptor number in NAME). The last three were found while fixing
  the review's `unset`/`((` items and verified with bash 5.2 (`local PATH` leaves PATH unset in a function).
- Layer 5: the `.git` check (not the containment check) skips the words that are printed text or name
  patterns (`_git_text_words`): every argument of `echo`/`printf`, grep `--exclude-dir`/`--exclude`/
  `--include` values, `find` name tests (`-name`, `-path`, `-regex`, ...), tar `--exclude` values and
  zip `-x`/`-i` lists. Path operands keep the check (`cat .git/config`, `ls .git`, `grep foo .git/config`
  stay DENIED), and so do redirection targets and the working directory. Equal words are checked once,
  so a word skips the check only when every occurrence of it is text (`echo .git; cp f .git` is DENIED).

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

- `_git_text_words`, `_short_option_letters`, `_ShellWord.sets_variable`, `_OptionTable.short_values`,
  `_OptionTable.at_operand`, `_OptionTable.at_options` (`at_sign` is replaced by the last two).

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

**Completed by**: agent:sdd-fix:34823831 (Claude Opus 5.5), 2026-12-02. Code commit `6fdf16340d`.

**Review triage** (codex and a Claude code-review subagent, same neutral brief; every finding checked with `validate()`
on `dcb8e5db8a` before triage):

- CONFIRM, fixed: findings 1–9 in Context. A probe of all of them showed 45 wrong verdicts on `dcb8e5db8a` and 0
  after this change.
- REJECT, sed `s/[/]/_/g`: the rev 0.5 reader deliberately reads every bracket form (`_BRACKET_READINGS`) and
  refuses when any reading finds a problem.
- REJECT, `read` next to another command: already refused under a `sandbox_dir` (TASK-5908); without one, its
  value is only usable through an expansion, which Layer 5 refuses.
- REJECT, `ext::` transports: git refuses them unless `protocol.ext.allow` is set, and every way to set it
  (`-c`, `git config`, `GIT_CONFIG_*` through a launcher) is refused, except the env route filed as
  `issue:855b5230e161`.
- REJECT, `sed -i.bak`: `-i` is refused at every level (GNU and BSD sed disagree on its value).
- REJECT, awk `-f`: refused by design (the program is not on the command line).
- ESCALATE: PERMISSIVE allows unlisted programs that run commands (`rg --pre`, `fd -x`, ...), filed as
  `issue:96ae06853ba1`.

**Deviations from the Scope as first written** (the Scope above is updated to match the code):

- The `.git` skip covers pattern and printed-text words (`_git_text_words`), not whole read-only commands. A
  command-level list would have allowed `cat .git/config` and `ls .git`, which TASK-5908's tests deny.
  `_ShellWord` equality ignores the command index, so a word skips the check only when every equal occurrence of
  it is text. Otherwise `echo .git; cp f .git` would dedupe to the `echo` word and lose the check.
- `((` cannot be a command name: the word splitter drops the operator, so `(( PATH = 1 ))` reaches the checks as
  a command named `PATH`. The splitter now marks the words of a command opened by `((`
  (`_ShellWord.sets_variable`).
- Added to the variable setters, all verified with bash 5.2 and `validate()` (ALLOWED before under a PERMISSIVE
  sandbox): `wait -p PATH` (stores a PID), `true {PATH}>/dev/null` (stores a descriptor number), and a bare name
  in `local`/`declare`/`typeset` inside a function (leaves PATH unset). `ls {PATH}>/dev/null` on its own stays
  allowed: bash looks `ls` up before the redirection runs.
- A `--` is no longer an end of options for the option tables, so a file named `-T` after `--` is refused
  (`tar -cf out.tar -- -T`). That is fail-closed. Three TASK-5907/5908 controls that asserted the opposite moved
  to the deny lists.
- git config: the installed git is 2.43, which has no `get`/`list` subcommands. There, `git config get a.b c` is
  the old syntax with the invalid key `get` and fails, so reading `get`/`list` (first argument only) as reads is
  safe on both old and new git.

**Validation**: all seven Validation Contract files pass (1,843 tests); all `shell_tool` tests pass (476);
`ruff check` and `black --check` are clean on both files.
