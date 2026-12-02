# TASK-5879: Confine ShellTool `work_dir` and `env` to the sandbox

**Feature**: FEAT-939 — Sandbox Escapes — `~` in CommandSanitizer, `work_dir` and `env` in ShellTool
**Spec**: `sdd/specs/security-command-sanitizer-fixes.spec.md` (rev 0.2, Module 2)
**Discovered-from**: `issue:3620bd888c1c`
**Status**: pending
**Priority**: critical
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5878
**Assigned-to**: unassigned

---

## Context

Resolve `issue:3620bd888c1c` as specified in spec rev 0.2 §1 and §2. ShellTool validates only the
command string, while two LLM-facing arguments decide where and how that command runs:

- `work_dir` (tool-level, per-command, per-plan-step) is never checked against `sandbox_dir`, and its
  default is `os.getcwd()`.
- `env` is merged over `os.environ`: `HOME` makes the `/bin/sh -lc` login shell source a planted
  `.profile`, and `PATH` runs a planted binary.

Re-verified on the FEAT-939 branch `2ab58668e8` at MODERATE and PERMISSIVE (spec §1).

---

## Scope

Everything below applies only when the policy sets `sandbox_dir`. Without one, behaviour is
unchanged.

- `CommandSanitizer.validate(command, cwd=None)`: a `cwd` outside the sandbox is denied (risk
  `0.8`); relative path arguments resolve against `cwd`. Add `_sandbox_cwd()` and a `base`
  parameter on `_check_path_sandbox()`.
- `SecureShellMixin`: `cwd` forwarded by `validate_command` / `assert_command_safe`;
  `confine_work_dir()`; `assert_env_safe()`; `allowed_env_keys` / `allowed_env_prefixes`.
- `ShellTool`: default and confine `work_dir` in `_execute`; resolve, check env and validate
  (with `cwd`) in `_make_action_from_cmdobj`; drop the now-duplicate `assert_command_safe` calls in
  `_run_commands` / `_run_plan`; confine each plan step's `work_dir`.
- `ShellToolArgs._abs_or_none`: `expanduser()` only (no `.resolve()`); mention the sandbox in the
  `work_dir` / `env` field descriptions.
- New test file `test_shell_tool_confinement.py` (spec §4, rev 0.2 table).

**NOT in scope**: env assignments inside the command string (`issue:cb66794dbfa5`); bare-name
symlinks (`issue:303def078376`); flag-attached paths / bare `..` (`issue:0cbd4c82688f`); globs that
expand to `..` (`issue:5ecad43d6fe7`); `SecurityPolicy` fields; file actions in `actions.py`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/security/command_sanitizer.py` | MODIFY | `validate(cwd=)`, `_sandbox_cwd`, `_check_path_sandbox(base=)` |
| `packages/ai-parrot-tools/src/parrot_tools/shell_tool/security.py` | MODIFY | `cwd` forwarding, `confine_work_dir`, `assert_env_safe`, env allowlist |
| `packages/ai-parrot-tools/src/parrot_tools/shell_tool/tool.py` | MODIFY | confine `work_dir` / `env` at every entry point |
| `packages/ai-parrot-tools/src/parrot_tools/shell_tool/models.py` | MODIFY | `work_dir` validator stops resolving; field descriptions |
| `packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_confinement.py` | CREATE | regression tests |

---

## Codebase Contract (Anti-Hallucination)

Verified against `2ab58668e8e7ccb9a14895d1a07528346d6a6231` (spec §6 "Rev 0.2 contract").

### Verified Imports

```python
# command_sanitizer.py already imports: os (:28), Path (:33), Dict/List/Optional/Set/Tuple (:34)
# shell_tool/security.py imports: from typing import Optional (:15) and, from
#   parrot.security.command_sanitizer (:17): SecurityLevel, CommandVerdict, ValidationResult,
#   CommandRule, CommandSecurityError, SecurityPolicy, CommandSanitizer
# shell_tool/tool.py imports `os` and `from .security import SecurityPolicy, SecureShellMixin` (:24)
# tests: from parrot.tools.shell_tool import ShellTool, CommandSecurityError, SecurityPolicy
#        from parrot.tools.shell_tool.security import CommandSanitizer, SecureShellMixin
```

### Existing Signatures to Use

```python
class CommandSanitizer:
    def validate(self, command: str) -> ValidationResult:                         # :739 (Layer 5 :833-837)
    def _check_path_sandbox(self, tokens: List[str]) -> Tuple[List[str], float]:  # :1043 (join :1093)
    def validate_path(self, path: str) -> ValidationResult:                       # :1136
    self._sandbox_resolved: Optional[Path]                                        # set in __init__
class CommandSecurityError(Exception):
    def __init__(self, message: str, result: ValidationResult) -> None
@dataclass(frozen=True)
class ValidationResult:  # verdict, command, reasons=(), sanitized_command=None, risk_score=0.0; .is_allowed
class SecureShellMixin:  # :45; _sanitizer: Optional[CommandSanitizer] = None (:68)
    def validate_command(self, command: str) -> ValidationResult:  # :78
    def assert_command_safe(self, command: str) -> None:           # :97
class ShellTool:  # tool.py
    async def _execute(...)                     # :70; `work_dir=work_dir or os.getcwd(),` at :87 and :98
    async def _run_commands(...)                # :131; `self.assert_command_safe(c.command)` :146
    def _make_action_from_cmdobj(spec, default_timeout, base_work_dir, base_env,
                                 tool_level_pty, tool_level_non_interactive, tool_level_ignore_errors)  # :167
    async def _run_plan(...)                    # :215; `step_work_dir = ...` :232; `assert_command_safe` :254
class ShellToolArgs:  # models.py; _abs_or_none :97-102
```

### Does NOT Exist

- No `cwd` parameter anywhere in the sanitizer or the mixin.
- No `confine_work_dir`, `assert_env_safe`, `allowed_env_keys`, `allowed_env_prefixes`.
- No `SecurityPolicy` field for env keys — do not add one.
- `AbstractTool.execute()` returns a `ToolResult`; it does not raise on `CommandSecurityError`
  (check `ToolResult` fields before asserting on them in tests).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/security/command_sanitizer.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-tools/src/parrot_tools/shell_tool/security.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-tools/src/parrot_tools/shell_tool/tool.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-tools/src/parrot_tools/shell_tool/models.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_confinement.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#CommandSanitizer.validate",
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#CommandSanitizer._check_path_sandbox",
    "sym:packages/ai-parrot-tools/src/parrot_tools/shell_tool/security.py#SecureShellMixin",
    "sym:packages/ai-parrot-tools/src/parrot_tools/shell_tool/tool.py#ShellTool._make_action_from_cmdobj",
    "sym:packages/ai-parrot-tools/src/parrot_tools/shell_tool/tool.py#ShellTool._run_plan"
  ]
}
```

---

## Implementation Notes

- Tests pin the process `HOME` with `monkeypatch.setenv`, so `/bin/sh -lc` never sources the real
  `~/.profile`.
- Run pytest from the worktree with
  `PYTHONPATH=<wt>/packages/ai-parrot/src:<wt>/packages/ai-parrot-tools/src`.
- Only `RunCommand` / `ExecFile` / `ListFiles` spawn processes; file actions already check the final
  absolute path, so they need only the confined `work_dir`.
- `black` line length 120; `ruff check` clean on every changed file.

---

## Implementation Blueprint

### Steps (in order)

1. `command_sanitizer.py` — add `cwd` to `validate`, `_sandbox_cwd`, `base` on
   `_check_path_sandbox` — *why*: relative arguments must resolve where the command really runs.
2. `shell_tool/security.py` — `cwd` forwarding, `confine_work_dir`, `assert_env_safe`, allowlist
   attributes — *why*: one place owns the shell-side confinement rules.
3. `shell_tool/tool.py` — call them in `_execute`, `_make_action_from_cmdobj`, `_run_plan`, and remove
   the two now-duplicate `assert_command_safe` calls — *why*: every action is built from a confined
   `work_dir`, a checked `env`, and a command validated against that `work_dir`.
4. `shell_tool/models.py` — validator keeps `expanduser()` only; field descriptions — *why*: a
   relative `work_dir` from the LLM must reach ShellTool unresolved.
5. Create the test file (spec §4 rev 0.2 table).

### `packages/ai-parrot/src/parrot/security/command_sanitizer.py` (MODIFY)

```python
# validate(): signature and Layer 5 (anchor :739 and :834)
def validate(self, command: str, cwd: Optional[str] = None) -> ValidationResult:
    ...
    if self._sandbox_resolved:
        base, cwd_reasons = self._sandbox_cwd(cwd)
        if cwd_reasons:
            reasons.extend(cwd_reasons)
            risk_score = max(risk_score, 0.8)
        path_reasons, path_risk = self._check_path_sandbox(tokens, base=base)
        ...

def _sandbox_cwd(self, cwd: Optional[str]) -> Tuple[Path, List[str]]:
    # None -> (sandbox, []); relative -> sandbox / cwd; resolve; outside -> (sandbox, [reason]);
    # OSError/RuntimeError -> (sandbox, ["cannot resolve working directory ..."])

# _check_path_sandbox(tokens, base=None): relative join uses `base or self._sandbox_resolved` (:1093)
```

### `packages/ai-parrot-tools/src/parrot_tools/shell_tool/security.py` (MODIFY)

```python
class SecureShellMixin:
    allowed_env_keys: FrozenSet[str] = frozenset({"LANG", "LANGUAGE", "LC_ALL", "TZ", "TERM", "COLUMNS",
        "LINES", "NO_COLOR", "FORCE_COLOR", "CLICOLOR", "CLICOLOR_FORCE", "CI", "PYTHONUNBUFFERED",
        "PYTHONDONTWRITEBYTECODE", "PYTHONIOENCODING", "PYTHONUTF8", "PYTHONHASHSEED"})
    allowed_env_prefixes: Tuple[str, ...] = ("LC_",)

    def _sandbox_root(self) -> Optional[Path]: ...            # policy.sandbox_dir resolved, else None
    def validate_command(self, command: str, cwd: Optional[str] = None) -> ValidationResult: ...
    def assert_command_safe(self, command: str, cwd: Optional[str] = None) -> None: ...
    def confine_work_dir(self, work_dir: Optional[str], base: Optional[str] = None) -> str:
        # no sandbox: return work_dir or base or os.getcwd()
        # sandbox: start = Path(base) if base else sandbox; target = Path(work_dir) if work_dir else start
        #          relative -> start / target; validate_path(str(target)); not allowed -> raise
        #          CommandSecurityError; return str(target.resolve())
    def assert_env_safe(self, env: Optional[Dict[str, str]]) -> None:
        # no env or no sandbox: return; rejected = sorted keys not allowed -> raise CommandSecurityError
        # with a DENIED ValidationResult (risk 0.9) naming each key
```

### `packages/ai-parrot-tools/src/parrot_tools/shell_tool/tool.py` (MODIFY)

```python
# _execute (:87, :98):      work_dir=self.confine_work_dir(work_dir),
# _run_commands (:144-147): drop the validation loop; actions are built (and validated) before any runs
# _make_action_from_cmdobj (:178-181):
        work_dir = self.confine_work_dir(spec.work_dir, base_work_dir)
        env = dict(base_env)
        if spec.env:
            env.update(spec.env)
        self.assert_env_safe(env)
        raw = spec.command.strip()
        self.assert_command_safe(raw, cwd=work_dir)
# _run_plan (:232):         step_work_dir = self.confine_work_dir(step.work_dir, work_dir)
# _run_plan (:253-254):     drop `self.assert_command_safe(objs[0].command)` (the factory validates)
```

### `packages/ai-parrot-tools/src/parrot_tools/shell_tool/models.py` (MODIFY)

```python
        return str(Path(v).expanduser())   # was .expanduser().resolve() (:102)
```

**Why this shape**: the confinement rules live in the mixin (shell-specific security), the sanitizer
only learns the working directory, and ShellTool calls both at the single point where a command's
`work_dir` and `env` are merged.

### FILL IN checklist

- [ ] `command_sanitizer.py` — `cwd` + `_sandbox_cwd` + `base`; docstrings.
- [ ] `security.py` — four methods + two attributes; Google docstrings.
- [ ] `tool.py` — five call-site edits; class docstring notes the sandbox rules.
- [ ] `models.py` — validator + two field descriptions.
- [ ] `test_shell_tool_confinement.py` — every row of the spec §4 rev 0.2 table, both levels.

---

## Acceptance Criteria

- [ ] With `sandbox_dir`: `work_dir` outside the sandbox (tool-level, per-command, plan step, plan
      file step) raises `CommandSecurityError` and nothing outside the sandbox is read.
- [ ] With `sandbox_dir`: `env` `HOME` / `PATH` / `LD_PRELOAD` / ... raise; a planted `.profile` or
      `ls` never runs; allowlisted keys reach the subprocess.
- [ ] With `sandbox_dir` and no `work_dir`, commands run in the sandbox root; a relative `work_dir`
      through `execute()` lands under the sandbox.
- [ ] Without `sandbox_dir`, `work_dir` and `env` behave as before.
- [ ] All Validation Commands pass; `ruff check` and `black --check` clean on the changed files.

---

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_confinement.py -q`
- `pytest packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_security.py -q`
- `pytest packages/ai-parrot-tools/tests/shell_tool/test_secure_shell_mixin.py -q`
- `pytest packages/ai-parrot-tools/tests/shell_tool/test_sandbox.py -q`
- `pytest packages/ai-parrot/tests/security/test_command_sanitizer_tilde.py -q`

---

## Completion Note

*(Agent fills this in when done)*
