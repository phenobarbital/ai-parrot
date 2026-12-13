# TASK-5911: Refuse the variables that make a program run a command, at every level

**Feature**: FEAT-939 — Sandbox Escapes — CommandSanitizer Path Checks (`~`, Glued Paths, Globs, Redirections) and ShellTool `work_dir` / `env`
**Spec**: `sdd/specs/security-command-sanitizer-fixes.spec.md` (rev 0.7, Module 17)
**Discovered-from**: `issue:855b5230e161`
**Status**: done
**Priority**: major
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-5910
**Assigned-to**: agent:sdd-fix:8334684d

---

## Context

On `0ccf1965df` (re-checked on `6fdf16340d`), without a `sandbox_dir`, each of these is ALLOWED at
MODERATE, PERMISSIVE and RESTRICTIVE (`allowed_commands={git, env, tar, zip, less}`):
`env GIT_PAGER=x git log`, `env GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.pager GIT_CONFIG_VALUE_0=x git log`,
`env TAR_OPTIONS=--to-command=x tar -xf a.tar`, `env ZIPOPT=-TTx zip a.zip f`,
`env LESSOPEN='|x %s' less f`, `env GIT_SSH_COMMAND=x git fetch`. `GIT_PAGER='x' git log` is ALLOWED at
PERMISSIVE. The command in the value gets past the denylist (`bash`, `rm`, ...) at every level. Under
a `sandbox_dir` they are already DENIED by the env allowlist.

A plain assignment is enough when the variable is already exported (this host exports
`LESSOPEN='| /usr/bin/lesspipe %s'`): under `/bin/sh` (dash), `LESSOPEN=x; …`, `for LESSOPEN in x; …`
and `read LESSOPEN` change what the next command sees; under bash, `printf -v` and `declare -n` too.

## Scope

At every level, risk 0.8, for a name in `_EXEC_VARIABLES` or with a prefix in `_EXEC_VARIABLE_PREFIXES`
(`GIT_`, `LD_`, `DYLD_`, `LESS`, `BASH_FUNC_`), except the git identity names (`GIT_AUTHOR_NAME`,
`GIT_AUTHOR_EMAIL`, `GIT_AUTHOR_DATE`, `GIT_COMMITTER_NAME`, `GIT_COMMITTER_EMAIL`,
`GIT_COMMITTER_DATE`) and `GIT_TERMINAL_PROMPT`:

- a leading or standalone assignment of a simple command, and a command name that is bash's
  `NAME+=value` / `NAME[i]=value`;
- an `env` launcher operand (`_check_launched`);
- an argument of `export`/`readonly`/`declare`/`typeset`/`local` (`NAME`, `NAME=value`, `NAME+=value`,
  `NAME[i]=value`; the value of `NAME=OTHER` when it is a bare name, for `declare -n`);
- the variable a builtin sets: `read` (also a glued `-aNAME`), `mapfile`/`readarray`, `getopts`, `let`,
  the first operand of `for`/`select`, `printf -v NAME` / `-vNAME`.

`_EXEC_VARIABLES`: `PAGER`, `MANPAGER`, `MANOPT`, `SYSTEMD_PAGER`, `BROWSER`, `EDITOR`, `VISUAL`,
`SUDO_EDITOR`, `FCEDIT`, `SSH_ASKPASS`, `SUDO_ASKPASS`, `TAR_OPTIONS`, `ZIPOPT`, `ZIP`, `UNZIP`, `UNZIPOPT`,
`GZIP`, `WGETRC`, `SYSTEM_WGETRC`, `RSYNC_RSH`, `RSYNC_CONNECT_PROG`, `CVS_RSH`, `BASH_ENV`, `ENV`,
`PROMPT_COMMAND`, `PS4`, `SHELLOPTS`, `BASHOPTS`, `SHELL`, `EXINIT`, `VIMINIT`, `GCONV_PATH`, `PERL5OPT`,
`PERL5LIB`, `PERLLIB`, `PERL5DB`, `RUBYOPT`, `RUBYLIB`, `NODE_OPTIONS`, `NODE_PATH`, `PYTHONPATH`,
`PYTHONHOME`, `PYTHONSTARTUP`, `PYTHONUSERBASE`, `PYTHONWARNINGS`, `PYTHONBREAKPOINT`.

**NOT in scope**: `PATH` without a `sandbox_dir`; the arithmetic forms (`(( X = 1 ))`, `{X}>f`,
`wait -p X`), which set only numbers; `env -u`/`env -i` (TASK-5912).

## Files to Create / Modify

| File | Action |
|---|---|
| `packages/ai-parrot/src/parrot/security/command_sanitizer.py` | MODIFY |
| `packages/ai-parrot/tests/security/test_command_sanitizer_exec_env.py` | MODIFY |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
# nothing new
```

### Existing Signatures to Use

```python
# command_sanitizer.py @ 6fdf16340d
_DECLARATION_COMMANDS = frozenset({"export", "readonly", "declare", "typeset", "local"})   # :771
_VARIABLE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")                                     # :1209
def _split_command_words(words: List[_ShellWord]) -> Tuple[List[_ShellWord], List[_ShellWord]]: ...  # :2784
    def _check_simple_command(self, words, depth=0, base=None, total=1) -> Tuple[List[str], float]: ...  # :3411
    def _check_launched(self, name, launcher, args, depth, base, total=1) -> Tuple[List[str], float]: ...  # :3524
```

### Does NOT Exist

- `_EXEC_VARIABLES`, `_EXEC_VARIABLE_PREFIXES`, `_GIT_SAFE_VARIABLES`, `_is_exec_variable`,
  `_exec_variable_problem`, `_exec_assignment_problem`.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/security/command_sanitizer.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/security/test_command_sanitizer_exec_env.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#CommandSanitizer._check_simple_command",
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#CommandSanitizer._check_launched"
  ]
}
```

## Implementation Notes

- A name list is never complete; the docstring says so, and OS containment stays out of scope.
- `read -p PAGER x` is over-denied (the prompt reads as a name), fail-closed.

## Implementation Blueprint

1. The name tables and `_is_exec_variable`, `_exec_assignment_problem(text)`,
   `_exec_variable_problem(name, args)` after the variable-setter block.
2. Call sites in `_check_simple_command` (assignments, command name, declarations and setters) and in
   `_check_launched` (`env` operands), outside the `sandboxed` branches.
3. `TestExecVariables` in the new test file.

## Acceptance Criteria

- [ ] Every repro of the issue is DENIED at MODERATE, PERMISSIVE and RESTRICTIVE (with the programs
      allowlisted), with and without a `sandbox_dir`; each was ALLOWED on `6fdf16340d` without one.
- [ ] `env LC_ALL=C sort f`, `GIT_AUTHOR_NAME=x git commit -m m`, `env GIT_TERMINAL_PROMPT=0 git ls-remote origin`,
      `export FOO=bar`, `read x`, `printf '%s' x`, `for f in a b; do echo x; done` stay ALLOWED without a
      `sandbox_dir`.
- [ ] All Validation Commands pass; `ruff check` clean on the changed files.

## Validation Commands

- `pytest packages/ai-parrot/tests/security/test_command_sanitizer_exec_env.py -q`
- `pytest packages/ai-parrot/tests/test_command_sanitizer_core.py -q`
- `pytest packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_security.py -q`
- `pytest packages/ai-parrot-tools/tests/shell_tool/test_sandbox.py -q`

## Test Specification

`TestExecVariables` in `test_command_sanitizer_exec_env.py`: see spec §4 "Rev 0.7 tests".

## Agent Instructions

Implemented directly in the `/sdd-fix` SDD lane (actor `agent:sdd-fix:8334684d`).

## Completion Note

**Completed by**: Claude Opus 5.5 (/sdd-fix session, actor agent:sdd-fix:8334684d)
**Date**: 2026-12-02
**Implementing commit**: a5197ed679 (rebased onto the TASK-5909 tip; first committed as 6b55c46e84)
**Resolves**: issue:855b5230e161

- `_EXEC_VARIABLES`, `_EXEC_VARIABLE_PREFIXES`, `_GIT_SAFE_VARIABLES`, `_is_exec_variable`,
  `_exec_assignment_problem(text)` (the name is what precedes `=`, without bash's `+`/`[i]`, so an `env`
  operand such as `BASH_FUNC_ls%%=…` counts) and `_exec_variable_problem(name, args)` (declaration
  commands and setter builtins through `_variable_targets`).
- Call sites, outside the `sandboxed` branches: leading/standalone assignments and a bash
  `NAME+=`/`NAME[i]=` command name in `_check_simple_command`, declarations and setters next to
  `_exec_option_problem`, `env` operands in `_check_launched`.
- Checked first under `/bin/sh` (dash) with an exported `LESSOPEN`: a plain assignment, `for` and `read`
  change what the next command sees; under bash `printf -v` and `declare -n` too.
- RESTRICTIVE refuses a line that starts with an assignment in Layer 3 (hard deny, before Layer 4b), so
  the tests assert only DENIED there for the leading forms; every other form carries the new reason at
  RESTRICTIVE with the programs allowlisted.
- Old-tip check: all 34 deny cases were ALLOWED on `6fdf16340d` at PERMISSIVE without a `sandbox_dir`;
  under one, 23 were already DENIED by the env allowlist or the rev 0.6 setter check (the tests assert the
  new reason, so they fail on that commit either way).
- Validation: 2320 tests pass (the core sanitizer files, the new file and every `shell_tool` test);
  ruff and black clean.
