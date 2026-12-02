# TASK-5912: Harden git under a sandbox_dir: built-in subcommands only, a fixed git environment

**Feature**: FEAT-939 — Sandbox Escapes — CommandSanitizer Path Checks (`~`, Glued Paths, Globs, Redirections) and ShellTool `work_dir` / `env`
**Spec**: `sdd/specs/security-command-sanitizer-fixes.spec.md` (rev 0.7, Module 18)
**Discovered-from**: `issue:a06075fae131`
**Status**: done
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
  `for-each-repo`, `hook`, `merge-index`, `difftool`, `archive`, `interpret-trailers`, the transport and
  credential plumbing and the daemons); `--help` anywhere in git's arguments, `--ext-diff` (down to `--ext`)
  and `commit --trailer` (down to `--tr`) are refused. `git` with no subcommand (`git --version`) is
  allowed.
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
| `packages/ai-parrot/tests/test_command_sanitizer_core.py` | MODIFY (the `env -i ls` sandbox control) |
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
    {"path": "packages/ai-parrot/tests/test_command_sanitizer_core.py", "action": "MODIFY"},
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
- [ ] Through ShellTool under a `sandbox_dir`, a planted hook, `core.fsmonitor` and
      `remote.<name>.uploadpack` never run; each runs when the environment is removed (mutation check).
      (`diff.external` is re-filed: user decision 2026-12-02, see the Completion Note.)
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

**Completed by**: Claude Opus 5.5 (/sdd-fix session, actor agent:sdd-fix:8334684d)
**Date**: 2026-12-02
**Implementing commit**: 5171c1ee54
**Resolves**: the hardening part of issue:a06075fae131; the rest is re-filed as `issue:27b2917b3493`

- `_GIT_SANDBOX_SUBCOMMANDS` is git 2.43's `--list-cmds=builtins` (140) less `help`, `submodule--helper`,
  `maintenance`, `for-each-repo`, `hook`, `merge-index`, `difftool`, `archive`, `interpret-trailers`,
  `checkout--worker`, the credential helpers, `fetch-pack`/`send-pack`/`receive-pack`/`upload-pack`/
  `upload-archive(--writer)`, `remote-ext`/`remote-fd` and `fsmonitor--daemon`. `submodule` is not a
  builtin in 2.43, so it is refused too.
- Probed with git 2.43 beyond the spec list: `tar.<format>.command` runs on `git archive -o out.<fmt>`
  even with the environment (so `archive` is refused); `trailer.<token>.cmd` runs on
  `interpret-trailers`/`commit --trailer` naming its token (refused, `--trailer` down to `--tr`);
  `core.alternateRefsCommand` runs on a fetch into a repository with alternates and the
  `core.alternateRefsCommand=true` pin stops it (added). Only exact `--help` launches the man viewer
  (`--hel`, `-h`, `--help-all` do not). `interactive.diffFilter` and `gpg.ssh.defaultKeyCommand` did not
  fire on 2.43 and are not pinned.
- **Deviation, user decision (2026-12-02)**: the spec's empty `diff.external` pin makes git 2.43 run a
  program named '' on every `git diff` with changes (exit 128). It is dropped; plain `git diff` stays
  allowed and `diff.external` is re-filed with the `.gitattributes` drivers in `issue:27b2917b3493`.
  `--ext-diff` (down to `--ext`) is refused under a `sandbox_dir`. `test_git_diff_still_works` guards
  against the pin coming back. The ShellTool test therefore plants a hook, `core.fsmonitor` and
  `remote.<name>.uploadpack` (no `diff.external`).
- `env -i` is refused under a `sandbox_dir` for every launched command, as the spec says (a program may run
  git itself after the environment is emptied). That changed one existing control in
  `test_command_sanitizer_core.py` (`env -i ls` → `env -u LC_ALL ls`, allowed under a sandbox); the file was
  added to this task's file list. Without a `sandbox_dir`, `env -i` keeps its verdict
  (`TestSandboxEnvClear.test_unchanged_without_sandbox`).
- `_Launcher` gained `clear_options` / `unset_options` (set for `env`), read by `_launched_command`
  (glued, clustered and next-word values).
- Old-tip check: all 38 new deny cases were ALLOWED on `6fdf16340d` under a `sandbox_dir` at MODERATE and
  PERMISSIVE. Mutation check: with `sandbox_git_environment` patched to `dict`, the planted hook,
  fsmonitor and uploadpack all run through ShellTool.
- Validation: the eight Validation Contract files, 2351 tests, pass; ruff and black clean.
