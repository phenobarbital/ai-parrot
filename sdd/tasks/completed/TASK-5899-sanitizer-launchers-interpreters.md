# TASK-5899: Check the command a launcher runs; keep interpreters out of the sandboxed defaults

**Feature**: FEAT-939 — Sandbox Escapes — CommandSanitizer Path Checks (`~`, Glued Paths, Globs, Redirections) and ShellTool `work_dir` / `env`
**Spec**: `sdd/specs/security-command-sanitizer-fixes.spec.md` (rev 0.5, Module 6)
**Discovered-from**: `issue:d0afd898c480`
**Status**: done
**Priority**: critical
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5898
**Assigned-to**: agent:sdd-fix:d668a899

---

## Context

On `305dfe0c67`, with a `sandbox_dir`, each of these printed an outside secret: `env sh -c "cat …"`
(MODERATE and PERMISSIVE: `env` is a MODERATE default and launches the denied `sh`),
`python3 -c "print(open('…').read())"`, `python3 x.py` on a file written inside the sandbox, and
`timeout 5 sh -c "cat …"` (PERMISSIVE). `RunCommand` runs `/bin/sh -lc`, a login shell that sources
`$HOME/.profile`. User decision (2026-12-02): fix it in the sanitizer, no OS containment.

## Scope

- Launcher table `_LAUNCHERS` (`env`, `timeout`, `nice`, `nohup`, `stdbuf`, `time`, `setsid`, `ionice`,
  `flock`, `command`, `builtin`): known flags, options that take a value, operands before the command,
  options that take a command string (`env -S`/`--split-string`, `flock -c`/`--command`: denied),
  lookup-only options (`command -v`/`-V`: nothing launched). An unknown option is denied. The launched
  command goes through `_check_simple_command` again (depth limit 8). `env NAME=value` operands use
  TASK-5898's `_assignment_problem` under a `sandbox_dir`. At every level.
- `SecurityPolicy.moderate()`: with a `sandbox_dir`, `_SANDBOX_INTERPRETERS`
  (`python`, `python3`, `pip`, `node`, `npm`) leave the defaults unless listed in `allowed_commands`.
- Under a `sandbox_dir`, a command name holding `/` that resolves inside the sandbox is denied.
- `RunCommand`: `/bin/sh -c` under a `sandbox_dir` (else `-lc`); `BaseAction._run_subprocess` sets
  `HOME` to `SANDBOX_HOME = "/nonexistent"` under a `sandbox_dir`.
- Docstrings: `SecurityPolicy.sandbox_dir` and `ShellTool` say `sandbox_dir` is an argument check, not a
  containment boundary, while an interpreter (or PERMISSIVE) is allowed.

**NOT in scope**: `git -c`, `tar --to-command`, `zip -TT`, `trap`, `alias`, `taskset`, `watch`, ... —
`issue:16bd7cc9020d`. `env -C` is denied by TASK-5900 (the table carries the option).

## Files to Create / Modify

| File | Action |
|---|---|
| `packages/ai-parrot/src/parrot/security/command_sanitizer.py` | MODIFY |
| `packages/ai-parrot-tools/src/parrot_tools/shell_tool/actions.py` | MODIFY |
| `packages/ai-parrot-tools/src/parrot_tools/shell_tool/models.py` | MODIFY |
| `packages/ai-parrot-tools/src/parrot_tools/shell_tool/tool.py` | MODIFY (class docstring) |
| `packages/ai-parrot/tests/test_command_sanitizer_core.py` | MODIFY |
| `packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_confinement.py` | MODIFY |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
# command_sanitizer.py: from typing import ... (:36) — add FrozenSet
# shell_tool/models.py imports os (used at :226)
```

### Existing Signatures to Use

```python
# command_sanitizer.py (305dfe0c67)
    def moderate(cls, allowed_commands: Optional[Set[str]] = None, sandbox_dir: Optional[str] = None) -> "SecurityPolicy":  # :554
#   merged = _MODERATE_SAFE_DEFAULTS.copy()  (:574)
# shell_tool/actions.py (305dfe0c67)
class RunCommand(BaseAction):  # :10 — argv = ["/bin/sh", "-lc", self.cmd] (:14)
# shell_tool/models.py (305dfe0c67)
    async def _run_subprocess(self, argv: Sequence[str]) -> ActionResult:  # :216 — env = os.environ.copy() (:226); env.update(self.env)
#   self._sanitizer = sanitizer  (:196)
```

### Does NOT Exist

- `_Launcher`, `_LAUNCHERS`, `_SANDBOX_INTERPRETERS`, `SANDBOX_HOME`, `_launched_command`.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/security/command_sanitizer.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-tools/src/parrot_tools/shell_tool/actions.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-tools/src/parrot_tools/shell_tool/models.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-tools/src/parrot_tools/shell_tool/tool.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/test_command_sanitizer_core.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_confinement.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#CommandSanitizer._check_simple_command",
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#SecurityPolicy.moderate",
    "sym:packages/ai-parrot-tools/src/parrot_tools/shell_tool/actions.py#RunCommand"
  ]
}
```

## Implementation Notes

- Mis-parsing a launcher's options must never make the sanitizer check a word other than the command
  that runs: only listed options are accepted, so an unknown one denies rather than guesses.
- `HOME=/nonexistent`: a non-root process cannot create it, and Layer 5 denies the path anyway, so no
  config file (`.gitconfig`, `.curlrc`, `.wgetrc`, `.profile`) can be planted there.

## Implementation Blueprint

### Steps (in order)

1. `_Launcher` dataclass + `_LAUNCHERS` table; `_SANDBOX_INTERPRETERS`.
2. `_check_simple_command(words, depth=0)`: after Layer 3/4 on the name, when it is a launcher, parse
   its options and recurse on the launched command (`depth + 1`, deny past 8).
3. `moderate()`: drop `_SANDBOX_INTERPRETERS` from the defaults when `sandbox_dir` is set, then merge
   `allowed_commands`.
4. Sandbox: a name with `/` resolving inside `sandbox_root` → deny (0.8).
5. `RunCommand` / `_run_subprocess` as in Scope; docstrings.

### FILL IN checklist

- [ ] Tests: launcher deny cases at both levels (with and without a sandbox), `env` assignments with a
      sandbox, interpreters denied at sandboxed MODERATE unless listed, `./x` denied, ALLOWED controls
      (`timeout 5 ls`, `env`, `nice -n 5 ls`, `command -v git`), ShellTool `-c` and `HOME`.

## Acceptance Criteria

- [ ] Every repro of `issue:d0afd898c480` is DENIED (at the levels it names) with a `sandbox_dir`;
      each deny case fails on `305dfe0c67`. `env sh -c` is DENIED at MODERATE without a sandbox too.
- [ ] `SecurityPolicy.moderate(allowed_commands={"python3"}, sandbox_dir=…)` allows `python3 x.py`.
- [ ] Without a `sandbox_dir`, `RunCommand` still runs `/bin/sh -lc` with the inherited `HOME`.
- [ ] All Validation Commands pass; `ruff check` clean on the changed files.

## Validation Commands

- `pytest packages/ai-parrot/tests/test_command_sanitizer_core.py -q`
- `pytest packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_confinement.py -q`
- `pytest packages/ai-parrot-tools/tests/shell_tool/test_command_sanitizer.py -q`
- `pytest packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_security.py -q`

## Test Specification

`TestLaunchers`, `TestSandboxInterpreters` (core) and `TestSandboxShellInvocation` (ShellTool): see
spec §4 "Rev 0.5 tests".

## Agent Instructions

Implemented directly in the `/sdd-fix` SDD lane (actor `agent:sdd-fix:d668a899`).

## Completion Note

**Completed**: 2026-12-02 by `agent:sdd-fix:d668a899` — code commit `b6d46b2d40`.

- `_Launcher` / `_LAUNCHERS` / `_launched_command`: only listed options are accepted (an unknown or
  abbreviated long option is refused, so `env --sp=` cannot reach `--split-string`); `env -S`,
  `flock -c` (before or after the lock-file operand) are refused; `command -v`/`-V` launches nothing.
  `_check_simple_command(words, depth=0, base=None)` + `_check_launched` recurse on the launched argv
  (deeper levels are an argv, so reserved words and `NAME=value` are not stripped there); more than
  8 nested launchers are refused. `env NAME=value` operands use `_assignment_problem` under a sandbox.
- `moderate()` drops `_SANDBOX_INTERPRETERS` when `sandbox_dir` is set, before merging `allowed_commands`.
- `_sandbox_program_problem`: a name with `/` is refused when it lies inside the sandbox as typed
  (lexically normalised, so a symlink planted there counts) or as resolved, from the command's cwd
  (`validate()` now computes `_sandbox_cwd` before Layer 4b and passes the base down). Beyond the
  blueprint: a program under `/proc` or `/dev` is refused too, since `/pro"c"/self/cwd/x` slips past
  Layer 2's raw-string pattern and names the command's own cwd.
- ShellTool: `BaseAction.sandboxed`; `RunCommand` uses `/bin/sh -c` under a sandbox (else `-lc`);
  `_run_subprocess` sets `HOME=SANDBOX_HOME` (`/nonexistent`) after `env.update`, so it wins over a
  subclass that allowlists `HOME`. Docstrings of `SecurityPolicy.sandbox_dir`, `moderate()`, `ShellTool`.
- Tests: `TestLaunchers`, `TestSandboxInterpreters` (83 cases), `TestSandboxShellInvocation` (6). Checked
  against the `305dfe0c67` module: every launcher/interpreter/program deny case was ALLOWED there except
  the MODERATE parameters of the program tests (refused by the allowlist; they assert the new reason).
  Suites: 630 passed (validation commands), 847 + 53 in the wider shell-tool/sanitizer set. `black` clean;
  `ruff` reports only the pre-existing ASYNC230 in `actions.py` (`open()` in `WriteFile`, untouched).
- With TASK-5898, this covers `issue:cb66794dbfa5` (the `env NAME=value` form).
