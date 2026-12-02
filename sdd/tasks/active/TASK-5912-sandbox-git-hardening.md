# TASK-5912: Harden git under a sandbox_dir: built-in subcommands only, a fixed git environment

**Feature**: FEAT-939 — Sandbox Escapes — CommandSanitizer Path Checks (`~`, Glued Paths, Globs, Redirections) and ShellTool `work_dir` / `env`
**Spec**: `sdd/specs/security-command-sanitizer-fixes.spec.md` (rev 0.7, Module 18)
**Discovered-from**: `issue:a06075fae131`
**Status**: pending
**Priority**: critical
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-5911
**Assigned-to**: agent:sdd-fix:8334684d

---

## Context

Rev 0.6 refuses, under a `sandbox_dir`, the words that name a `.git` directory. Other programs still write
into `.git` without naming it (`cp -r d/. .`, `tar -x`/`unzip` members, symlinks), or create a bare
repository git finds from the working directory. The next git command then runs what that config says:
a hook, `core.fsmonitor`, `core.pager`, `alias.x='!cmd'`, `diff.external`, `remote.<name>.uploadpack`.
User decision (2026-12-02): harden git's environment under a `sandbox_dir` and re-file what the
hardening cannot reach.

Checked with git 2.43 on a scratch repository: a hook, `core.fsmonitor`, `diff.external`, an alias and
`remote.<name>.uploadpack` (local-path fetch) all ran; with the environment below only the alias still
ran, and bare-repository discovery failed (`safe.bareRepository is 'explicit'`).

## Scope

Sanitizer, under a `sandbox_dir` only (risk 0.8):

- `_git_sandbox_subcommand_problem(args)`: the subcommand must be in `_GIT_SANDBOX_SUBCOMMANDS` (git's
  built-in commands, which an alias cannot shadow, minus `help`, `submodule--helper`, `maintenance`,
  `for-each-repo`, `hook`, `merge-index`, `difftool`, the transport and credential plumbing and the
  daemons); `--help` anywhere in git's arguments is refused (help viewers come from config). `git` with no
  subcommand (`git --version`) is allowed.
- `env -i`, `env -`, `env --ignore-environment`, and `env -u`/`--unset` of `HOME` or any `GIT_*` name:
  `_launched_command` records `cleared` and the `unset` names; `_check_launched` refuses them.

Executor:

- `sandbox_git_environment() -> Dict[str, str]` in `command_sanitizer.py` (public; an executor that runs
  commands under a `sandbox_dir` must add it): the variables and `GIT_CONFIG_COUNT` entries listed in
  spec rev 0.7 item 3.
- `BaseAction._run_subprocess` adds it after `HOME` when the action is sandboxed.

Re-file, as one new issue, what stays open: attribute-selected `filter`/`diff`/`merge` drivers and
`core.worktree`.

**NOT in scope**: OS containment; `git` without a `sandbox_dir`.

## Files to Create / Modify

| File | Action |
|---|---|
| `packages/ai-parrot/src/parrot/security/command_sanitizer.py` | MODIFY |
| `packages/ai-parrot/tests/security/test_command_sanitizer_exec_env.py` | MODIFY |
| `packages/ai-parrot-tools/src/parrot_tools/shell_tool/models.py` | MODIFY |
| `packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_confinement.py` | MODIFY |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
# models.py may import from the core sanitizer, as shell_tool/security.py does:
from parrot.security.command_sanitizer import sandbox_git_environment  # created by this task
```

### Existing Signatures to Use

```python
# command_sanitizer.py @ 6fdf16340d
class _LaunchedCommand:                                                   # :884
def _launched_command(name: str, launcher: _Launcher, args: List["_ShellWord"]) -> _LaunchedCommand: ...  # :900
def _git_repository_problem(args: List[str]) -> Optional[str]: ...     # :1500
def _split_git_arguments(args: List[str]) -> Tuple[List[str], Optional[str], List[str]]: ...
    def _check_launched(self, name, launcher, args, depth, base, total=1) -> Tuple[List[str], float]: ...  # :3524
# models.py @ 6fdf16340d
SANDBOX_HOME = "/nonexistent"                                            # :171
            env["HOME"] = SANDBOX_HOME                                   # :240 (BaseAction._run_subprocess)
```

### Does NOT Exist

- `sandbox_git_environment`, `_SANDBOX_GIT_CONFIG`, `_GIT_SANDBOX_SUBCOMMANDS`,
  `_git_sandbox_subcommand_problem`, `_LaunchedCommand.cleared`, `_LaunchedCommand.unset`.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/security/command_sanitizer.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/security/test_command_sanitizer_exec_env.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-tools/src/parrot_tools/shell_tool/models.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_confinement.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#_launched_command",
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#CommandSanitizer._check_launched"
  ]
}
```

## Implementation Notes

- Command-line config (`GIT_CONFIG_COUNT`) outranks every config file, and an empty
  `credential.helper` resets the helper list.
- `GIT_ASKPASS` set but empty stops git from falling back to `core.askPass` and `SSH_ASKPASS`.
- `protocol.file.allow=never` also refuses local-path clones and fetches under a `sandbox_dir`
  (accepted over-denial, recorded in the spec).

## Implementation Blueprint

1. `sandbox_git_environment()` and `_GIT_SANDBOX_SUBCOMMANDS` / `_git_sandbox_subcommand_problem` after
   `_git_repository_problem`; the sandbox call site in `_check_simple_command`.
2. `_LaunchedCommand.cleared` / `.unset`, filled by `_launched_command`; refused in `_check_launched`
   under a `sandbox_dir`.
3. `BaseAction._run_subprocess`: `env.update(sandbox_git_environment())` after `HOME`.
4. Tests: `TestSandboxGitSubcommands`, `TestSandboxEnvClear`, `TestSandboxGitEnvironment` (core);
   `TestSandboxGitHardening` (ShellTool, real git, planted repository config, skipped without git).

## Acceptance Criteria

- [ ] Under a `sandbox_dir`, `git x`, `git help log`, `git log --help`, `git submodule update`, `git lfs pull`,
      `env -i git log`, `env -u GIT_CONFIG_COUNT git log` and `env --unset=HOME git log` are DENIED;
      without a `sandbox_dir` they keep their verdict.
- [ ] Through ShellTool under a `sandbox_dir`, a planted hook, `core.fsmonitor`, `diff.external` and
      `remote.<name>.uploadpack` never run; each runs when the environment is removed (mutation check).
- [ ] `git status`, `git log`, `git diff`, `git commit -m m`, `git --version`, `git log -h`,
      `env -u LC_ALL git log` stay ALLOWED under a `sandbox_dir`.
- [ ] All Validation Commands pass; `ruff check` clean on the changed files.

## Validation Commands

- `pytest packages/ai-parrot/tests/security/test_command_sanitizer_exec_env.py -q`
- `pytest packages/ai-parrot/tests/test_command_sanitizer_core.py -q`
- `pytest packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_confinement.py -q`
- `pytest packages/ai-parrot-tools/tests/shell_tool/test_secure_shell_mixin.py -q`

## Test Specification

`TestSandboxGitSubcommands`, `TestSandboxEnvClear`, `TestSandboxGitEnvironment`
(`test_command_sanitizer_exec_env.py`); `TestSandboxGitHardening` (`test_shell_tool_confinement.py`): see
spec §4 "Rev 0.7 tests".

## Agent Instructions

Implemented directly in the `/sdd-fix` SDD lane (actor `agent:sdd-fix:8334684d`).

## Completion Note

_Pending._
