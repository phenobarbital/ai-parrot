# TASK-5934: Check git's repository and config right before git runs under a sandbox_dir; one action at a time per sandbox

**Feature**: FEAT-939 — Sandbox Escapes — CommandSanitizer Path Checks (`~`, Glued Paths, Globs, Redirections) and ShellTool `work_dir` / `env`
**Spec**: `sdd/specs/security-command-sanitizer-fixes.spec.md` (rev 0.9, Module 20)
**Discovered-from**: `issue:27b2917b3493`
**Status**: done
**Priority**: critical
**Estimated effort**: L (4–6h)
**Depends-on**: TASK-5933
**Assigned-to**: agent:sdd-fix:821158fb

---

## Context

Rev 0.7 hardened git's environment under a `sandbox_dir`, but no environment variable or command-line
config can override what a repository's own config names through a driver: `diff.external` on a plain
`git diff`, `filter.<driver>.clean`/`smudge`/`process`, `diff.<driver>.command`/`textconv` and
`merge.<driver>.driver` selected by `.gitattributes`, and `core.worktree` outside the sandbox. A command can
write that config without naming `.git` (`printf` archive bytes into `a.tar`, then `tar -xf a.tar`;
`unzip`; `cp -r d/. .`), so the word checks never see it. User decision (2026-12-03): read the repository's
config right before each command that runs git and refuse the command when it names a driver; no OS
containment.

Checked with git 2.43: every route needs a key in the config (an attribute only names the driver), and
`git config --list --show-scope --includes -z` prints `scope NUL key LF value NUL` entries without running
anything (included files report the including file's scope; `GIT_CONFIG_COUNT` pins report `command`).
`git rev-parse --absolute-git-dir --show-toplevel` prints the work tree `core.worktree` names, and exits 128
with "not a git repository" outside one. On `f5fe016825` a background `&` is allowed at every level and
`setsid` wherever it is allowlisted, so a writer could outlive the command and the lock.

## Scope

Sanitizer (`command_sanitizer.py`):

- `_shell_words(..., operator_runs: Optional[List[str]] = None)`: appends every operator run it reads.
- `_leaf_program(words)` (launchers looked through, as `_check_simple_command` does) and public
  `command_programs(command: str) -> FrozenSet[str]` (the programs of every simple command).
- `_GIT_LINE_COMPANIONS` (output filters that write only files named on the line). Under a `sandbox_dir`,
  in `_check_simple_commands`: a line whose programs include `git` and a program outside the companions is
  refused; a line holding a background `&` (an `&` that is not part of `&&` and not right after `<`/`>`) is
  refused. In `_check_simple_command`, `setsid` is refused under a `sandbox_dir`.
- Public `git_config_problem(listing: bytes) -> Optional[str]`: parse the `-z --show-scope` listing; ignore
  the `command` scope; refuse a non-empty `diff.external`, `diff.<d>.command`/`textconv`,
  `filter.<d>.clean`/`smudge`/`process`, `merge.<d>.driver`, and a `submodule.<n>.update` starting with
  `!`; a malformed listing is refused.

ShellTool:

- `models.py`: `GIT_PREFLIGHT_TIMEOUT = 10`; `BaseAction._command_env()` (the environment
  `_run_subprocess` builds, now shared); a per-event-loop, per-sandbox-root `asyncio.Lock` taken by
  `BaseAction.run()` under a `sandbox_dir`; `BaseAction._git_preflight_problem()` runs the two git commands
  with the command's environment plus `LC_ALL=C` in the action's `work_dir` and returns the reason to
  refuse, or `None`.
- `actions.py`: `RunCommand._run_impl`, under a `sandbox_dir`, when `command_programs(self.cmd)` holds
  `git` (or cannot be read), raises `CommandSecurityError` for a preflight problem.
- Rev 0.9 (review): `_git_preflight_problem` also runs both checks in every nested repository of the
  work tree: `_nested_repositories(top)` (sync, run with `asyncio.to_thread`) lists each directory
  holding a `.git` entry and each symbolic link to a directory holding one, never enters `.git` or a
  link, raises `_GitPreflightError` for an unreadable directory or past `GIT_PREFLIGHT_MAX_ENTRIES`
  (200 000) entries or `GIT_PREFLIGHT_MAX_REPOSITORIES` (32) repositories; `_run_git_check` takes the
  directory to run in.

**NOT in scope**: OS containment; writers outside ShellTool; self-daemonizing programs; programs other than
git that run git; git without a `sandbox_dir`.

## Files to Create / Modify

| File | Action |
|---|---|
| `packages/ai-parrot/src/parrot/security/command_sanitizer.py` | MODIFY |
| `packages/ai-parrot/tests/security/test_command_sanitizer_git_preflight.py` | CREATE |
| `packages/ai-parrot-tools/src/parrot_tools/shell_tool/models.py` | MODIFY |
| `packages/ai-parrot-tools/src/parrot_tools/shell_tool/actions.py` | MODIFY |
| `packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_confinement.py` | MODIFY |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
# models.py already imports asyncio (:4), os (:5), Path (:10) and, from the core sanitizer,
from parrot.security.command_sanitizer import sandbox_git_environment          # :12
# actions.py imports from .models (:6); it may import from the core sanitizer as models.py does:
from parrot.security.command_sanitizer import CommandSecurityError, CommandVerdict, ValidationResult
```

### Existing Signatures to Use

```python
# command_sanitizer.py @ f5fe016825
class CommandSecurityError(Exception):                                       # :142
    def __init__(self, message: str, result: ValidationResult) -> None: ... # :156
_MAX_LAUNCH_DEPTH = 8                                                        # :783
_LAUNCHERS: Dict[str, _Launcher] = {                                         # :819
def _launched_command(name: str, launcher: _Launcher, args: List["_ShellWord"]) -> _LaunchedCommand: ...  # :910
def _shell_words(command: str, skip_comments: bool = False, for_commands: bool = False) -> List[_ShellWord]: ...  # :2918
def _simple_commands(command: str) -> List[List[_ShellWord]]: ...           # :3188
def _split_command_words(words: List[_ShellWord]) -> Tuple[List[_ShellWord], List[_ShellWord]]: ...  # :3232
    def _check_simple_commands(self, command: str, base: Optional[Path] = None) -> Tuple[List[str], float]: ...  # :3831
    def _check_simple_command(self, words, depth=0, base=None, total=1) -> Tuple[List[str], float]: ...  # :3859
# models.py @ f5fe016825
class BaseAction:                                                            # :175
    async def run(self) -> ActionResult:                                     # :222
    async def _run_subprocess(self, argv: Sequence[str]) -> ActionResult:    # :228
            env.update(sandbox_git_environment())                            # :244
# actions.py @ f5fe016825
class RunCommand(BaseAction):                                                # :10
        argv = ["/bin/sh", "-c" if self.sandboxed else "-lc", self.cmd]     # :18
```

### Does NOT Exist

- `command_programs`, `git_config_problem`, `_GIT_LINE_COMPANIONS`, `_leaf_program`, the `operator_runs`
  parameter, `GIT_PREFLIGHT_TIMEOUT`, `BaseAction._command_env`, `BaseAction._git_preflight_problem`, a
  ShellTool lock.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/security/command_sanitizer.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/security/test_command_sanitizer_git_preflight.py", "action": "CREATE"},
    {"path": "packages/ai-parrot-tools/src/parrot_tools/shell_tool/models.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-tools/src/parrot_tools/shell_tool/actions.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_confinement.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#_shell_words",
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#CommandSanitizer._check_simple_commands",
    "sym:packages/ai-parrot-tools/src/parrot_tools/shell_tool/models.py#BaseAction.run",
    "sym:packages/ai-parrot-tools/src/parrot_tools/shell_tool/models.py#BaseAction._run_subprocess"
  ]
}
```

## Implementation Notes

- `/bin/sh` is dash on Debian/Ubuntu: `cmd &> f` is `cmd &` then `> f`, so `&>` counts as a background `&`.
- A git config key is `section[.subsection].variable`; the subsection may hold dots, so split at the first
  and the last dot. git prints section and variable lower-case.
- uvloop loops accept weak references (checked), so the lock map is a `WeakKeyDictionary` keyed by loop.
- `LC_ALL=C` makes "not a git repository" stable; `LANGUAGE` is ignored when `LC_ALL=C`.

## Implementation Blueprint

1. Sanitizer: `operator_runs`, `_leaf_program`, `command_programs`, `_GIT_LINE_COMPANIONS`, the line rule
   and the background rule in `_check_simple_commands`, `setsid` in `_check_simple_command`,
   `git_config_problem`.
2. `models.py`: `_command_env`, the lock, `_git_preflight_problem`; `run()` takes the lock.
3. `actions.py`: the preflight in `RunCommand._run_impl`.
4. Tests: `TestGitLineCompanions`, `TestSandboxBackground`, `TestCommandPrograms`, `TestGitConfigProblem`
   (new file); `TestSandboxGitPreflight`, `TestSandboxActionLock` (ShellTool, real git, skipped without
   git).

## Acceptance Criteria

- [ ] Under a `sandbox_dir`: `tar -xf a.tar | git diff`, `cp -r d/. . && git status`, `git log | less`,
      `tar -xf a.tar &`, `tar -xf a.tar & git diff`, `ls &> f`, `ls |& cat`, `setsid tar -xf a.tar` and
      `env setsid git log` are DENIED; `git status`, `git log | head -5`, `git diff | grep x`,
      `git add f && git commit -m m`, `timeout 5 git log` (RESTRICTIVE, allowlisted), `ls && ls`,
      `ls 2>&1`, `ls >&2` stay ALLOWED; without a `sandbox_dir` every case keeps its verdict.
- [ ] `git_config_problem` refuses each driver key and `submodule.<n>.update=!x`, accepts ordinary keys,
      the `command` scope and empty values, and refuses a malformed listing.
- [ ] Through ShellTool under a `sandbox_dir`, a command that runs git raises `CommandSecurityError` and does
      not run when the repository config (directly or through `include.path`) sets `diff.external`, a
      `filter` clean driver, a `diff` textconv or a `merge` driver, when `core.worktree` or a `.git` file
      points outside the sandbox, or when the repository is a parent of the sandbox; with the preflight
      patched out the planted `diff.external` runs (mutation check).
- [ ] Rev 0.9: the same holds for every nested repository of the work tree (spec §5 "Rev 0.9", first
      item): `git status`, `git diff` and `git commit -am m` in the outer repository do not run a nested
      clean filter, `git diff --submodule=diff` does not run a nested `diff.external`; with
      `_nested_repositories` patched to return `[]` the nested clean filter runs (mutation check).
- [ ] Through ShellTool under a `sandbox_dir`, `git init`, `git status`, `git diff`, `git add` and
      `git commit -m m` work in a clean repository, and non-git commands do not start a preflight.
- [ ] Two concurrent `_execute` calls on one sandbox do not overlap; without a `sandbox_dir` they may.
- [ ] Each deny case fails on `f5fe016825`; all Validation Commands pass; `ruff check` clean on the changed
      files.

## Validation Commands

- `pytest packages/ai-parrot/tests/security/test_command_sanitizer_git_preflight.py -q`
- `pytest packages/ai-parrot/tests/security/test_command_sanitizer_code_runners.py -q`
- `pytest packages/ai-parrot/tests/security/test_command_sanitizer_exec_env.py -q`
- `pytest packages/ai-parrot/tests/test_command_sanitizer_core.py -q`
- `pytest packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_confinement.py -q`
- `pytest packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_security.py -q`

## Test Specification

`TestGitLineCompanions`, `TestSandboxBackground`, `TestCommandPrograms`, `TestGitConfigProblem`
(`test_command_sanitizer_git_preflight.py`); `TestSandboxGitPreflight`, `TestSandboxActionLock`
(`test_shell_tool_confinement.py`): see spec §4 "Rev 0.8 tests" and, for nested repositories,
"Rev 0.9 tests".

## Agent Instructions

Implemented directly in the `/sdd-fix` SDD lane (actor `agent:sdd-fix:821158fb`).

## Completion Note

**Closed**: 2026-12-03 by `agent:sdd-fix:821158fb` (verified). **Resolves**: `issue:27b2917b3493`.

**Commits**: `30fc6b19e8` (rev 0.8: git-line rules, background `&`, `setsid`, `command_programs`,
`git_config_problem`, per-sandbox action lock, repository preflight) and `4b5c75585d` (rev 0.9: nested
repositories).

**Review of rev 0.8** (adversarial Claude subagent; every claim re-run by hand before acting): the preflight
read only the repository found from `work_dir`, but git's child processes read a nested repository's own
config. The reviewer's repro was `git diff --submodule=diff` running a nested `diff.external`; probing showed
it is wider: plain `git status`, `git diff` and `git commit -am m` in the outer repository ran a nested
`filter.<d>.clean`. The probe also showed that the environment pins do reach those child processes (a nested
`core.fsmonitor` did not run), so only the driver keys needed the extra check. Fixed by running both checks in
every nested repository (`_nested_repositories`, spec Module 20 "Rev 0.9").

**Tests**: all ten Validation Contract files, 2725 passed, 11 skipped; ruff and black clean on the changed
files. Old-code check: the new nested tests run against `30fc6b19e8` (baseline tree) fail 14 of 16; the two
that pass are the clean-nested-repository controls.

**Notes**: the Codebase Contract line numbers above are at `f5fe016825`; spec §6 "Rev 0.9 contract" has them
at `30fc6b19e8`. `CommandSecurityError`'s message names only the command, so the tests read
`exc.result.reasons`. Accepted non-goals stay as in the spec (OS containment, writers outside ShellTool,
self-daemonizing programs, programs other than git that run git, git without a `sandbox_dir`).
