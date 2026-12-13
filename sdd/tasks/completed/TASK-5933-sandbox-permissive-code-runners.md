# TASK-5933: PERMISSIVE under a sandbox_dir denies code runners; their command options refused at every level

**Feature**: FEAT-939 — Sandbox Escapes — CommandSanitizer Path Checks (`~`, Glued Paths, Globs, Redirections) and ShellTool `work_dir` / `env`
**Spec**: `sdd/specs/security-command-sanitizer-fixes.spec.md` (rev 0.8, Module 19)
**Discovered-from**: `issue:96ae06853ba1`
**Status**: done
**Priority**: critical
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-5912
**Assigned-to**: agent:sdd-fix:821158fb

---

## Context

PERMISSIVE is a denylist. Checked on `f5fe016825`: with a `sandbox_dir` it allowed `rg --pre sh foo .`,
`fd -x id`, `man -P sh ls`, `ag --pager sh foo`, `ack --pager=sh foo` and `vim -c ':!id' x` (the issue's
repros), and also `node -e '…execSync(…)'`, `python3 x.py` and `make`. Through ShellTool a bare `x.sh` passed
the check as a program name and ran as a script, because `_make_action_from_cmdobj` builds an `ExecFile` for
a command ending in `.sh`, and `ExecFile` runs `/bin/sh x.sh`. User decision (2026-12-03): tighten PERMISSIVE
under a `sandbox_dir` with a longer denylist (no allowlist, no OS containment).

## Scope

- `_SANDBOX_PERMISSIVE_DENIED: FrozenSet[str]` in `command_sanitizer.py`: the names listed in spec rev 0.8
  item 1 (interpreters and package runners with their versioned names `python3.0`–`python3.19` and
  `pip3.0`–`pip3.19`, build runners, `rg`, `fd`, `fdfind`, `man`, `ag`, `ack`, `ack-grep`, the vi family,
  `ed`).
- `SecurityPolicy.permissive()`: with a `sandbox_dir`, the denied set is the effective set (default or the
  caller's) united with `_SANDBOX_PERMISSIVE_DENIED`, in a new set (the caller's set is not mutated).
  Docstring updated.
- `_EXEC_OPTIONS` (every level): `rg` (`--pre` exact, `--hostname-bin` down to `--host`), `fd`/`fdfind`
  (`--exec`, `--exec-batch` down to `--exec-b`, short `x`/`X`; value letters `dteEcjSo`), `man`
  (`--pager` down to `--pag`, `--html` down to `--ht`, `--config-file` down to `--conf`, short `P`/`H`/`C`;
  value letters `CMPrELmSsepRTHX`), `ag` (`--pager` down to `--pag`), `ack`/`ack-grep` (`--pager` down to
  `--pag`). The vi family and `ed`: an `_OptionTable` with `refused` set; `_exec_option_problem` honours
  `refused` the way `_name_list_problem` does.
- `_EXEC_VARIABLES` gains `RIPGREP_CONFIG_PATH ACK_OPTIONS ACKRC ACK_PAGER ACK_PAGER_COLOR MANROFFOPT
  GROFF_BIN_PATH GROFF_COMMAND_PREFIX`.
- `ShellTool._make_action_from_cmdobj`: under a `sandbox_dir`, never `ExecFile` (a command that is not an
  `ls` listing is a `RunCommand`).

**NOT in scope**: an allowlist for PERMISSIVE; OS containment; programs outside the list (a denylist is
never complete — the spec's Non-Goals record it); `moderate()` and `restrictive()`.

## Files to Create / Modify

| File | Action |
|---|---|
| `packages/ai-parrot/src/parrot/security/command_sanitizer.py` | MODIFY |
| `packages/ai-parrot/tests/security/test_command_sanitizer_code_runners.py` | CREATE |
| `packages/ai-parrot-tools/src/parrot_tools/shell_tool/tool.py` | MODIFY |
| `packages/ai-parrot/tests/test_command_sanitizer_core.py` | MODIFY (added at implementation, see Completion Note) |
| `packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_confinement.py` | MODIFY |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
# test files, as test_command_sanitizer_exec_env.py and test_shell_tool_confinement.py do:
from parrot.security.command_sanitizer import CommandSanitizer, SecurityPolicy
from parrot.tools.shell_tool import CommandSecurityError, SecurityPolicy, ShellTool
```

### Existing Signatures to Use

```python
# command_sanitizer.py @ f5fe016825
    def permissive(cls, denied_commands: Optional[Set[str]] = None, sandbox_dir: Optional[str] = None) -> "SecurityPolicy":  # :644
_SANDBOX_INTERPRETERS: FrozenSet[str] = frozenset({"python", "python3", "pip", "node", "npm"})  # :781
class _OptionTable:                                                      # :1036 (long, exceptions, short, short_values, ..., refused)
def _refused_option(args: List[str], table: _OptionTable) -> Optional[str]: ...   # :1091
def _name_list_problem(name: str, args: List[str]) -> Optional[str]: ...          # :1174 (reads table.refused)
_EXEC_VARIABLES = frozenset(                                             # :1273
_EXEC_OPTIONS: Dict[str, _OptionTable] = {                               # :1423
def _exec_option_problem(name: str, args: List[str]) -> Optional[str]: ...        # :1690
# tool.py @ f5fe016825
    def _make_action_from_cmdobj(...) -> BaseAction:                     # :193
        elif raw.endswith(".sh") or raw.startswith(("./", "/")):         # :231
# security.py @ f5fe016825
    def _sandbox_root(self) -> Optional[Path]:                           # :169
```

### Does NOT Exist

- `_SANDBOX_PERMISSIVE_DENIED`; `_EXEC_OPTIONS` entries for `rg`, `fd`, `fdfind`, `man`, `ag`, `ack`,
  `ack-grep`, the vi family or `ed`; `_exec_option_problem` does not read `refused` yet.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/security/command_sanitizer.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/security/test_command_sanitizer_code_runners.py", "action": "CREATE"},
    {"path": "packages/ai-parrot-tools/src/parrot_tools/shell_tool/tool.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/test_command_sanitizer_core.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_confinement.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#SecurityPolicy.permissive",
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#_exec_option_problem",
    "sym:packages/ai-parrot-tools/src/parrot_tools/shell_tool/tool.py#ShellTool._make_action_from_cmdobj"
  ]
}
```

## Implementation Notes

- Denylist matching is on the exact basename (`_check_command_access`), so versioned names are listed.
- `_refused_option` matches a long option when the given word is a prefix of the refused name at least
  `shortest` long: `--pre-glob` is not a prefix of `--pre`, so it stays allowed.
- `_short_option_letters` cuts a short-option word after its first value letter: `fd -tx` (type
  executable) is `t` + value, not `-x`.

## Implementation Blueprint

1. `_SANDBOX_PERMISSIVE_DENIED` next to `_SANDBOX_INTERPRETERS`; `permissive()` unites it under a
   `sandbox_dir`.
2. The new `_EXEC_OPTIONS` tables and `_EXEC_VARIABLES` names; `_exec_option_problem` returns
   `f"'{name}' {table.refused}"` for a refused program.
3. `_make_action_from_cmdobj`: `elif self._sandbox_root() is None and (raw.endswith(".sh") or ...)`.
4. Tests: `TestPermissiveSandboxDenied`, `TestCodeRunnerOptions`, `TestCodeRunnerVariables`
   (new file); `TestSandboxExecFile` (ShellTool).

## Acceptance Criteria

- [ ] At PERMISSIVE with a `sandbox_dir`: the issue's repros, `node -e …`, `python3 x.py`,
      `python3.12 x.py`, `make`, `npx x`, `env node -v` and `timeout 5 python3 x.py` are DENIED; without a
      `sandbox_dir` `python3 x.py`, `node -v`, `make` and `rg foo` stay ALLOWED.
- [ ] A custom `denied_commands` set passed to `permissive(sandbox_dir=...)` gets the sandbox names too and
      is not mutated.
- [ ] With the program allowlisted (RESTRICTIVE), with and without a `sandbox_dir`: `rg --pre sh foo`,
      `rg --pre=./x foo`, `rg --hostname-bin=sh foo`, `fd -x id`, `fd -X id`, `fd --exec id`,
      `fd --exec-batch id`, `fd -Hx id`, `man -P sh ls`, `man --pager=sh ls`, `man -Hfirefox ls`,
      `man -C cfg ls`, `ag --pager sh foo`, `ack --pager=sh foo`, `vim x`, `ex x`, `ed x` and
      `RIPGREP_CONFIG_PATH=c rg foo` are DENIED; `rg --pre-glob '*.gz' foo`, `fd -e py`, `fd -tx`,
      `man ls`, `ag --nopager foo` stay ALLOWED.
- [ ] Through ShellTool at PERMISSIVE with a `sandbox_dir`, `x.sh` does not run the script; without a
      `sandbox_dir` the action type is unchanged.
- [ ] Each deny case fails on `f5fe016825`; all Validation Commands pass; `ruff check` clean on the changed
      files.

## Validation Commands

- `pytest packages/ai-parrot/tests/security/test_command_sanitizer_code_runners.py -q`
- `pytest packages/ai-parrot/tests/security/test_command_sanitizer_exec_env.py -q`
- `pytest packages/ai-parrot/tests/test_command_sanitizer_core.py -q`
- `pytest packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_confinement.py -q`
- `pytest packages/ai-parrot-tools/tests/shell_tool/test_command_sanitizer.py -q`

## Test Specification

`TestPermissiveSandboxDenied`, `TestCodeRunnerOptions`, `TestCodeRunnerVariables`
(`test_command_sanitizer_code_runners.py`); `TestSandboxExecFile` (`test_shell_tool_confinement.py`): see
spec §4 "Rev 0.8 tests".

## Agent Instructions

Implemented directly in the `/sdd-fix` SDD lane (actor `agent:sdd-fix:821158fb`).

## Completion Note

**Completed by**: agent:sdd-fix:821158fb (`/sdd-fix issue:27b2917b3493`, group with `issue:96ae06853ba1`)
**Date**: 2026-12-03
**Code commit**: `870d6d1dc5`

Implemented as specified: `_VI_FAMILY` and `_SANDBOX_PERMISSIVE_DENIED` next to `_SANDBOX_INTERPRETERS`;
`permissive(sandbox_dir=...)` unites the latter into a new set (a caller's set is copied, never changed;
without a `sandbox_dir` it is still used as-is); the `rg`, `fd`/`fdfind`, `man`, `ag`, `ack`/`ack-grep`
option tables, the vi family and `ed` (`_EDITOR_REFUSED`, honoured by `_exec_option_problem`) in
`_EXEC_OPTIONS`; the eight variables in `_EXEC_VARIABLES`; and no `ExecFile` under a `sandbox_dir` in
`_make_action_from_cmdobj`.

Deviations and findings:
- **`test_command_sanitizer_core.py` changed (not in the original file list).** Eight existing tests
  expected `make` to be ALLOWED at PERMISSIVE under a `sandbox_dir` (the `make -C` directory checks and the
  `make` control). Those cases moved to a MODERATE policy with `make` allowlisted, so the directory check
  keeps its coverage; PERMISSIVE now denies `make` outright under a sandbox.
- **`fd --exec id` was already DENIED on `f5fe016825`** (the `exec` dangerous pattern). It stays in the
  deny list; `fd --exec=id`, `--exec-batch` and `-x` were ALLOWED there.
- **`./x` was already refused** under a `sandbox_dir` ("program lies inside sandbox"), so an executable
  extracted by `tar`/`unzip` with its mode bits cannot run through ShellTool's `RunCommand`; only the
  `ExecFile` route (`x.sh` read as a script by `/bin/sh`) was open, and it is closed here.
- At RESTRICTIVE and at MODERATE a prefix assignment is refused as a command name before the variable
  rule; the variable tests run at PERMISSIVE without a `sandbox_dir`, where `rg`/`ack`/`man` run.

Validation: all five Validation Commands pass (`code_runners` 200, `exec_env` 505, `core` 1505,
`test_shell_tool_confinement.py` 154, `shell_tool/test_command_sanitizer.py` 87); `ruff check` and
`black -l 120 --check` clean on the changed files. Old-tip check: with the `f5fe016825` sanitizer loaded in
place of the module, every new deny case of `test_command_sanitizer_code_runners.py` fails except
`fd --exec id`; with the `f5fe016825` `tool.py`, a sandboxed `x.sh` runs as `exec_file` and writes its
marker, with this change it is a `run_command` and nothing runs.
