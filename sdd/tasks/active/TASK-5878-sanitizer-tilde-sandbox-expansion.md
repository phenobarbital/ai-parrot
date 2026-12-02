# TASK-5878: Expand `~` before the CommandSanitizer sandbox check

**Feature**: FEAT-939 — CommandSanitizer — Expand `~` Before the Sandbox Check
**Spec**: `sdd/specs/security-command-sanitizer-fixes.spec.md`
**Discovered-from**: `issue:6f200c0c9ee8`
**Status**: pending
**Priority**: critical
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Resolve `issue:6f200c0c9ee8` as specified in `sdd/specs/security-command-sanitizer-fixes.spec.md`
(FEAT-939). `CommandSanitizer._check_path_sandbox` never expands a leading `~`, while ShellTool's
`/bin/sh -lc` does. So with a `sandbox_dir` policy, `cat ~/.ssh/known_hosts`, `cat ~`, `ls ~`,
`cp ~/x ./` and `cat ~root/x` are ALLOWED at MODERATE and PERMISSIVE (re-verified on `dev`
`021ec3ff57`, validation only).

---

## Scope

- In `_check_path_sandbox`, expand a token that starts with `~` with `os.path.expanduser` before the
  "does this look like a path?" guard, and check the expanded path against the sandbox.
- If the expansion leaves the token unchanged (unknown `~user`, `~+`, `~-`, `~N`), append
  `cannot expand home-relative path '<token>'` at risk `0.8` and continue (DENIED).
- When an expanded path resolves outside the sandbox, the reason names the token and its expansion
  and keeps the `resolves outside sandbox` wording.
- Update the method's docstring.
- Add `packages/ai-parrot/tests/security/test_command_sanitizer_tilde.py`.

**NOT in scope**: flag-attached / `key=` paths, bare `..`, PERMISSIVE `$HOME`
(`issue:0cbd4c82688f`); ShellTool `env` / `work_dir` handling; any other file.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/security/command_sanitizer.py` | MODIFY | Expand `~` in `_check_path_sandbox`; deny unresolvable forms |
| `packages/ai-parrot/tests/security/test_command_sanitizer_tilde.py` | CREATE | Regression tests at MODERATE and PERMISSIVE |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
# packages/ai-parrot/src/parrot/security/command_sanitizer.py already imports:
import os                                        # :27
from pathlib import Path                         # :32
from typing import Dict, List, Optional, Set, Tuple  # :33

# For the new test file:
from parrot.security.command_sanitizer import CommandSanitizer, CommandVerdict, SecurityPolicy
```

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/security/command_sanitizer.py
class CommandSanitizer:                                                           # :570
    def __init__(self, policy: SecurityPolicy) -> None:                           # :599
    def validate(self, command: str) -> ValidationResult:                         # :624
    def _check_path_sandbox(self, tokens: List[str]) -> Tuple[List[str], float]:  # :935
    def validate_path(self, path: str) -> ValidationResult:                       # :1007

class SecurityPolicy:
    @classmethod
    def moderate(cls, allowed_commands: Optional[Set[str]] = None, sandbox_dir: Optional[str] = None) -> "SecurityPolicy":  # :434
    @classmethod
    def permissive(cls, denied_commands: Optional[Set[str]] = None, sandbox_dir: Optional[str] = None) -> "SecurityPolicy":  # :472

class ValidationResult:  # frozen dataclass
    verdict: CommandVerdict
    reasons: Tuple[str, ...]
    @property
    def is_allowed(self) -> bool: ...   # :82
    @property
    def is_denied(self) -> bool: ...    # :87
```

### Does NOT Exist

- ~~`os.path.expanduser` anywhere in `command_sanitizer.py`~~ — 0 occurrences today.
- ~~`ValidationResult.expanded_path`~~ — the expansion is reported only in the reason string.
- ~~`packages/ai-parrot/tests/security/test_command_sanitizer_tilde.py`~~ — created by this task.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/security/command_sanitizer.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/security/test_command_sanitizer_tilde.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#CommandSanitizer._check_path_sandbox",
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#CommandSanitizer.validate_path"
  ]
}
```

---

## Implementation Notes

- Tests pin `HOME` with `monkeypatch.setenv`; never depend on the real home directory.
- Run pytest from the worktree with
  `PYTHONPATH=<wt>/packages/ai-parrot/src:<wt>/packages/ai-parrot-tools/src`.
- `black` line length 120; `ruff check` clean on the new test file.

---

## Implementation Blueprint

### Steps (in order)

1. Replace the path-guard + resolve block of `_check_path_sandbox` — *why*: check the path the shell
   will expand, and fail closed when the expansion is unknown.
2. Update the `_check_path_sandbox` docstring — *why*: document the `~` rule.
3. Create the regression test file — *why*: lock in `issue:6f200c0c9ee8`.

### `packages/ai-parrot/src/parrot/security/command_sanitizer.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -c 'if "/" not in token and not token.startswith("..")' command_sanitizer.py)
# REPLACE lines 958-975 (from "# Only check tokens that look like filesystem paths" through the
# "cannot resolve path" branch) with:
            path_token = token
            if token.startswith("~"):
                # /bin/sh expands a leading "~" ("~", "~/x", "~user/x") before the
                # command runs: check the path the shell will actually use.
                path_token = os.path.expanduser(token)
                if path_token.startswith("~"):
                    # Unknown user, or a form only some shells expand ("~+", "~-",
                    # "~N"): the target cannot be known here, so fail closed.
                    reasons.append(f"cannot expand home-relative path '{token}'")
                    risk = max(risk, 0.8)
                    continue
            elif "/" not in token and not token.startswith(".."):
                # Only check tokens that look like filesystem paths
                continue

            try:
                if not Path(path_token).is_absolute():
                    resolved = (self._sandbox_resolved / path_token).resolve()
                else:
                    resolved = Path(path_token).resolve()
                resolved.relative_to(self._sandbox_resolved)
            except ValueError:
                expansion = f" (expands to '{path_token}')" if path_token != token else ""
                reasons.append(
                    f"path '{token}'{expansion} resolves outside sandbox "
                    f"'{self._sandbox_resolved}'"
                )
                risk = max(risk, 0.8)
            except (OSError, RuntimeError):
                reasons.append(f"cannot resolve path '{token}'")
                risk = max(risk, 0.5)
```

### `packages/ai-parrot/tests/security/test_command_sanitizer_tilde.py` (CREATE)

Fixtures: `policy_factory` (params `SecurityPolicy.moderate`, `SecurityPolicy.permissive`),
`fake_home` (`tmp_path / "home"` with a `work/` subdir, `monkeypatch.setenv("HOME", ...)`),
`sanitizer` (`CommandSanitizer(policy_factory(sandbox_dir=str(fake_home / "work")))`).

Tests (names fixed by spec §4):

- `test_tilde_paths_outside_sandbox_denied` — parametrized over `cat ~/.bashrc`,
  `cat ~/.ssh/known_hosts`, `cat ~`, `ls ~`, `cp ~/x ./`: DENIED and a `resolves outside sandbox`
  reason.
- `test_tilde_other_user_home_denied` — `cat ~root/x` is DENIED.
- `test_unresolvable_tilde_forms_denied` — `cat ~nosuchuser-feat939/x`, `cat ~+/x`, `cat ~-/x`:
  DENIED and a `cannot expand home-relative path` reason.
- `test_tilde_path_inside_sandbox_allowed` — `cat ~/work/notes.txt`: ALLOWED, no sandbox reason.
- `test_validate_path_expands_tilde` — `validate_path("~/.ssh/id_rsa")` is denied,
  `validate_path("~/work/a.txt")` is allowed.
- `test_non_tilde_tokens_unchanged` — `cat ./ok.txt` and `cat notes.txt` ALLOWED, `cat /opt/x`
  DENIED.

**Why this shape**: the only change is where a token's path comes from; the resolve /
`relative_to` logic, risk levels and every non-`~` token keep their current behaviour.

### FILL IN checklist

- [ ] `command_sanitizer.py::_check_path_sandbox` — expansion + fail-closed branch + docstring.
- [ ] `test_command_sanitizer_tilde.py` — six tests above, both policy levels.

---

## Acceptance Criteria

- [ ] The issue's repro commands are DENIED at MODERATE and PERMISSIVE with a `sandbox_dir`.
- [ ] Unresolvable `~` forms are DENIED with `cannot expand home-relative path`.
- [ ] `~/work/...` inside a sandbox under `HOME` stays ALLOWED.
- [ ] All Validation Commands pass.
- [ ] `ruff check` and `black --check` clean on the new test file; no new `ruff` findings on
      `command_sanitizer.py`.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/security/test_command_sanitizer_tilde.py -q`
- `pytest packages/ai-parrot/tests/test_command_sanitizer_core.py -q`
- `pytest packages/ai-parrot-tools/tests/shell_tool/test_sandbox.py -q`
- `pytest packages/ai-parrot-tools/tests/shell_tool/test_command_sanitizer.py -q`

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**:
**Date**:
**Notes**:

**Deviations from spec**:
