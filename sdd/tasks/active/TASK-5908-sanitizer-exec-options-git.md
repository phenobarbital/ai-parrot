# TASK-5908: Refuse options that run commands, git config writes, and the builtins that run a string

**Feature**: FEAT-939 — Sandbox Escapes — CommandSanitizer Path Checks (`~`, Glued Paths, Globs, Redirections) and ShellTool `work_dir` / `env`
**Spec**: `sdd/specs/security-command-sanitizer-fixes.spec.md` (rev 0.6, Module 15)
**Discovered-from**: `issue:16bd7cc9020d`
**Status**: pending
**Priority**: critical
**Estimated effort**: L (4–8h)
**Depends-on**: TASK-5907
**Assigned-to**: agent:sdd-fix:34823831

---

## Context

On `308da65722`, MODERATE and PERMISSIVE (and RESTRICTIVE with the program allowlisted) allow
`git -c alias.x='!cat /etc/hostname' x`, `git -c core.pager='cat /etc/hostname' log`,
`tar --to-command='cat /etc/hostname' -xf a.tar`, `tar -I 'cat /etc/hostname' -xf a.tar`,
`zip -T -TT 'cat /etc/hostname' a.zip f`, `sort --compress-program=x f`, `git config alias.x '!id'`.
PERMISSIVE allows `trap 'cat /etc/hostname' EXIT`, `alias ls='…'<newline>ls`, `taskset 1 bash -c x`,
`watch -g '…'`; under a `sandbox_dir`, `read PATH < f<newline>ls` rewrites `PATH` for the next command.

User decision (2026-12-02): close every route the word checks can see; re-file the rest
(`issue:a06075fae131`).

## Scope

At every level, `_exec_option_problem(name, args)` from `_check_simple_command`, risk 0.8:

- `git` global options before the subcommand: `-c KEY=VALUE` (next word or glued) unless the key
  (lower-cased) is `user.name`, `user.email`, `core.quotepath`, `init.defaultbranch`,
  `commit.gpgsign`, `tag.gpgsign`, `color.*` or `advice.*`; `--config-env`; `--exec-path=…`
  (bare `--exec-path` prints and stays allowed).
- `git` subcommands: `config` unless a read form (`--get`, `--get-all`, `--get-regexp`,
  `--get-urlmatch`, `--list`/`-l`, `get`, `list`) and no write form (`--add`, `--unset*`,
  `--replace-all`, `--rename-section`, `--remove-section`, `--edit`/`-e`, `set`, `unset`, `edit`, …);
  `rebase -x`/`--exec`; `bisect run`; `submodule foreach`; `grep -O`/`--open-files-in-pager`;
  `archive --exec`; `--upload-pack` (any subcommand); `clone -u`; `push --receive-pack`/`--exec`;
  `init`/`clone --template`; `clone -c`/`--config`; the subcommands `filter-branch`, `difftool`,
  `mergetool`, `send-email`, `instaweb`, `web--browse`.
- `tar`/`gtar`/`bsdtar`: `--to-command`, `--use-compress-program`, `--checkpoint-action`,
  `--info-script`, `--new-volume-script`, `--rsh-command`, `--rmt-command` (abbreviations; not
  `--checkpoint`), `-I`/`-F` in a short cluster or an old-style first argument.
- `zip`: a short word holding `TT`, `--unzip-command`.
- `sort`/`gsort`: `--compress-program` (abbreviations).

`_DEFAULT_DENIED_COMMANDS` gains `trap`, `alias`, `watch`, `script`, `taskset`, `chrt`, `prlimit`,
`setpriv`, `numactl`, `sg`, `runuser`, `enable`, `hash`, `coproc`, `compgen`, `complete`, `bind`,
`fc`, `busybox`, `strace`, `ltrace`, `gdb`, `parallel`, `systemd-run`, `unbuffer`, `expect`.

Under a `sandbox_dir`:

- Layer 5: a candidate whose typed or resolved path has a `.git` component below the sandbox root
  is refused ("writing there can make git run commands").
- `_git_repository_problem(args)`: `--git-dir` (global), `init --bare` / `--separate-git-dir`,
  `clone --bare` / `--mirror` / `--separate-git-dir`.
- Variable setters in a line with another command (`total > 1`): `read`, `mapfile`, `readarray`,
  `getopts`, and `printf` with `-v`.

Tests: update `TestSandboxDirectoryChanges.test_allowed` control `git -c a=b log -C` to
`git -c user.name=x log -C` (key `a` is now refused).

**NOT in scope**: `issue:a06075fae131` (indirect writes into `.git`, bare repositories found from
`work_dir`, ShellTool git hardening); `issue:11d7e1d85efa` (`wget` askpass).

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
_GIT_VALUE_OPTIONS = frozenset(   # :733 — git global options whose value is the next word (no "-C")
def _chdir_option_problem(name: str, args: List[str]) -> Optional[str]:   # :924
    def _check_simple_command(self, words, depth=0, base=None, total=1) -> Tuple[List[str], float]:   # :2451
    def _candidate_sandbox_problem(self, candidate, unquoted, base, budget)   # :2758
    def _path_outside_sandbox(self, path_text: str, shown: str, base: Path) -> Optional[Tuple[str, float]]:   # :2836
```

### Does NOT Exist

- `_exec_option_problem`, `_git_repository_problem`, a `.git` check in Layer 5.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/security/command_sanitizer.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/test_command_sanitizer_core.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#_DEFAULT_DENIED_COMMANDS",
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#CommandSanitizer._check_simple_command",
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#CommandSanitizer._path_outside_sandbox"
  ]
}
```

## Implementation Notes

- The `.git` check refuses reads too (`cat .git/config`): a word cannot tell a read from a write.
- Abbreviation rule as in TASK-5907.

## Implementation Blueprint

1. `_exec_option_problem` (git/tar/zip/sort) and the denylist additions.
2. `_git_repository_problem`, the `.git` Layer 5 check and the variable setters, under a sandbox.
3. `TestExecOptions` (every level, RESTRICTIVE with the program allowlisted), `TestSandboxGitRepository`,
   `TestSandboxVariableSetters`, `TestDeniedBuiltins`; ALLOWED controls from spec §4.

## Acceptance Criteria

- [ ] Every repro in the issue is DENIED at the levels it names; each was ALLOWED on `308da65722`.
- [ ] `git log`, `git status`, `git -c user.name=x commit -m m`, `git config --get user.name`,
      `tar -xf a.tar`, `zip -q out.zip f`, `sort f`, `read x` alone, `printf '%s' x` stay ALLOWED.
- [ ] All Validation Commands pass; `ruff check` clean on the changed files.

## Validation Commands

- `pytest packages/ai-parrot/tests/test_command_sanitizer_core.py -q`
- `pytest packages/ai-parrot-tools/tests/shell_tool/test_command_sanitizer.py -q`
- `pytest packages/ai-parrot-tools/tests/shell_tool/test_sandbox.py -q`
- `pytest packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_security.py -q`

## Test Specification

`TestExecOptions`, `TestSandboxGitRepository`, `TestSandboxVariableSetters`, `TestDeniedBuiltins`
(core): see spec §4 "Rev 0.6 tests".

## Agent Instructions

Implemented directly in the `/sdd-fix` SDD lane (actor `agent:sdd-fix:34823831`).

## Completion Note

(Agent fills this in when done)
