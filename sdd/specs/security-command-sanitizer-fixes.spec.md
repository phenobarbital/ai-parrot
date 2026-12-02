---
type: feature
base_branch: dev
projects: [core]
tags: [security, shell-tool]
docs:
  policy: none
---

# Feature Specification: CommandSanitizer — Expand `~` Before the Sandbox Check

**Feature ID**: FEAT-939
**Date**: 2026-12-02
**Author**: Jesus Lara (with Claude)
**Status**: approved

---

## 1. Motivation & Business Requirements

### Problem Statement

Resolve `issue:6f200c0c9ee8` (critical vulnerability, re-filed from `issue:cb0be93c74eb`).

With a `sandbox_dir` policy, `CommandSanitizer._check_path_sandbox`
(`packages/ai-parrot/src/parrot/security/command_sanitizer.py:935`) lets any path argument that
starts with `~` escape the sandbox. ShellTool runs commands through `/bin/sh -lc`
(`parrot_tools/shell_tool/actions.py:14`), and the shell expands a leading `~` to the service
user's home before the command runs. The sanitizer never expands it:

- `~/.bashrc` is not absolute, so it is resolved as `<sandbox>/~/.bashrc`, which lies inside the
  sandbox, and the check passes.
- A bare `~` or `~user` token has no `/`, so the `if "/" not in token ...: continue` guard skips it.

Re-verified on `dev` (`021ec3ff57`, 2026-12-02, validation only, nothing executed) —
`CommandSanitizer(SecurityPolicy.<level>(sandbox_dir=<dir>)).validate(cmd)` returns `ALLOWED` at
both MODERATE and PERMISSIVE for `cat ~/.bashrc`, `cat ~/.ssh/known_hosts`, `cat ~`, `ls ~`,
`cp ~/x ./`, `cat ~root/x`, `cat ~nosuchuser/x` and `cat ~+/x`. Controls (`cat /opt/x`,
`cat ../../.bashrc`) are denied. RESTRICTIVE is not affected in practice (`cat` is not in its
allowlist), but the code path is shared.

`sandbox_dir` is the confinement boundary for agent-driven shell commands: a prompt-injected agent
can read or copy anything the service user can read under its home (SSH keys, cloud credentials,
`.env` files) despite the configured policy.

### Goals

- A path argument that starts with `~` is checked against `sandbox_dir` as the path the shell will
  actually use (`os.path.expanduser`), whether or not it contains a `/`.
- A `~` form the sanitizer cannot resolve (unknown `~user`, and the `~+` / `~-` / `~N` forms only
  some shells expand) is **denied**, never skipped.
- A `~/...` path that expands inside the sandbox (the sandbox lives under the home directory) is
  still allowed.
- `CommandSanitizer.validate_path()` gets the same behaviour for free (it calls
  `_check_path_sandbox`).
- Regression tests at MODERATE and PERMISSIVE.

### Non-Goals (explicitly out of scope)

- Paths glued to flags (`grep -f/abs`, `sort -o/abs`, `--file=/abs`), `key=/abs` tokens, bare `..`,
  and `$HOME`/`${HOME}` under PERMISSIVE — same function, different gaps, filed separately as
  `issue:0cbd4c82688f`.
- ShellTool-side inputs the sanitizer never sees (the caller-supplied `env`, which can override
  `HOME` for the subprocess, and the per-command `work_dir`). The sanitizer expands `~` with the
  calling process's `HOME`; reconciling it with a caller-supplied `HOME` belongs to ShellTool
  (`parrot_tools/shell_tool/`), not to this fix.
- Any change to RESTRICTIVE's allowlist, the dangerous-pattern table, or `SecurityPolicy`.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:ce4255704ac9f5bb2468956a4eeb7659118423393785e2fe1bc39a688ed5211e evaluation_digest=sha256:0f27719ccb2fee0b788b74992d8a0becf714e6863b89efecdb8829d0ce7369a0 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

One change inside `CommandSanitizer._check_path_sandbox` (Layer 5). Before the "does this token
look like a path?" guard, a token that starts with `~` is expanded with `os.path.expanduser`:

1. **Expansion succeeds** (`~`, `~/x`, `~root/x`): the expanded string is absolute, so it goes
   through the existing absolute-path branch (`Path(...).resolve()` + `relative_to(sandbox)`). Inside
   the sandbox → allowed; outside → the existing `resolves outside sandbox` reason at risk `0.8`
   (DENIED). The reason names both the original token and its expansion.
2. **Expansion leaves the token unchanged** (it still starts with `~`: unknown user, `~+`, `~-`,
   `~N`): the sanitizer cannot know what the shell will do, so it appends
   `cannot expand home-relative path '<token>'` at risk `0.8` (DENIED) and moves on.

Tokens that do not start with `~` follow the current code path unchanged.

**Fail-closed choices** (recorded here, no ADR):

- `shlex.split` removes quotes, so `cat '~/x'` (which the shell would *not* expand) is checked the
  same way as `cat ~/x`. A quoted literal `~` path is rare; denying it when it points outside the
  sandbox is the safe side.
- Some actions run without a shell (ShellTool's `ListFiles` executes `ls` argv directly), where `~`
  stays literal. The sanitizer is shared by all callers and cannot tell them apart, so it assumes
  the shell's expansion.
- Expansion uses the sanitizer process's `HOME` (or the password database when `HOME` is unset),
  which is the environment ShellTool's subprocess inherits unless the caller overrides it (see
  Non-Goals).

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `CommandSanitizer.validate` (Layer 5) | unchanged caller | calls `_check_path_sandbox(tokens)` when `_sandbox_resolved` is set |
| `CommandSanitizer.validate_path` | unchanged caller | calls `_check_path_sandbox(["__path_check__", path])` |
| `parrot_tools.shell_tool.security.SecureShellMixin` | re-export consumer | gets the fix through the re-exported `CommandSanitizer`; no code change |

### New Public Interfaces

None. The verdicts change only for tokens that start with `~` under a `sandbox_dir` policy.

---

## 3. Module Breakdown

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: `~` expansion in the sandbox check + regression tests | no | — | Single small security fix, implemented directly in the `/sdd-fix` SDD lane |

### Module 1: `~` expansion in `_check_path_sandbox`

- **Path**: `packages/ai-parrot/src/parrot/security/command_sanitizer.py` (MODIFY),
  `packages/ai-parrot/tests/security/test_command_sanitizer_tilde.py` (CREATE)
- **Responsibility**: expand a leading `~` before the sandbox check, deny unresolvable `~` forms,
  and lock the behaviour in with tests.
- **Depends on**: nothing new (`os` and `Path` are already imported at
  `command_sanitizer.py:27,32`).
- **Interface Skeleton** (body of the existing loop; signature unchanged):
  ```python
  # packages/ai-parrot/src/parrot/security/command_sanitizer.py  (modifies :958-975)
  def _check_path_sandbox(self, tokens: List[str]) -> Tuple[List[str], float]:
      ...
      for token in tokens[1:]:
          ...  # flags / URLs / "." / ".." skips unchanged
          path_token = token
          if token.startswith("~"):
              path_token = os.path.expanduser(token)
              if path_token.startswith("~"):
                  reasons.append(f"cannot expand home-relative path '{token}'")
                  risk = max(risk, 0.8)
                  continue
          elif "/" not in token and not token.startswith(".."):
              continue
          ...  # existing resolve / relative_to block, operating on path_token
  ```

---

## 4. Test Specification

### Unit Tests

All in `packages/ai-parrot/tests/security/test_command_sanitizer_tilde.py`, parametrized over
`SecurityPolicy.moderate` and `SecurityPolicy.permissive`. `HOME` is pinned with
`monkeypatch.setenv("HOME", <tmp home>)` and the sandbox is `<tmp home>/work`, so the tests never
depend on the real home directory.

| Test | Description |
|---|---|
| `test_tilde_paths_outside_sandbox_denied` | `cat ~/.bashrc`, `cat ~/.ssh/known_hosts`, `cat ~`, `ls ~`, `cp ~/x ./` → DENIED with a `resolves outside sandbox` reason |
| `test_tilde_other_user_home_denied` | `cat ~root/x` → DENIED (expands to root's home, outside the sandbox) |
| `test_unresolvable_tilde_forms_denied` | `cat ~nosuchuser-feat939/x`, `cat ~+/x`, `cat ~-/x` → DENIED with `cannot expand home-relative path` |
| `test_tilde_path_inside_sandbox_allowed` | `cat ~/work/notes.txt` → no sandbox reason, verdict ALLOWED |
| `test_validate_path_expands_tilde` | `validate_path("~/.ssh/id_rsa")` → DENIED; `validate_path("~/work/a.txt")` → ALLOWED |
| `test_non_tilde_tokens_unchanged` | `cat ./ok.txt` and `cat notes.txt` stay ALLOWED; `cat /opt/x` stays DENIED |

### Validation Contract

tests:
- packages/ai-parrot/tests/security/test_command_sanitizer_tilde.py
- packages/ai-parrot/tests/test_command_sanitizer_core.py
- packages/ai-parrot-tools/tests/shell_tool/test_sandbox.py
- packages/ai-parrot-tools/tests/shell_tool/test_command_sanitizer.py
markers: none

---

## 5. Acceptance Criteria

- [ ] Every command in the issue's repro list (`cat ~/.bashrc`, `cat ~/.ssh/known_hosts`, `cat ~`,
      `ls ~`, `cp ~/x ./`, `cat ~root/x`) is DENIED at MODERATE and PERMISSIVE with a `sandbox_dir`.
- [ ] Unresolvable `~` forms are DENIED, not skipped.
- [ ] `~/<path inside the sandbox>` is still ALLOWED when the sandbox lives under `HOME`.
- [ ] All four files of the Validation Contract pass with `PYTHONPATH` pointing at the worktree's
      `packages/ai-parrot/src` and `packages/ai-parrot-tools/src`.
- [ ] `ruff check` and `black --check` (line length 120) are clean on the new test file; `ruff check`
      reports nothing new on `command_sanitizer.py`.

---

## 6. Codebase Contract

Verified against `021ec3ff57bb6c761638805f1eab00b8b81ebe07` (`origin/dev`, 2026-12-02).

### Verified Imports

```python
from parrot.security.command_sanitizer import (  # packages/ai-parrot/src/parrot/security/command_sanitizer.py
    CommandSanitizer,   # :570
    CommandVerdict,
    SecurityPolicy,     # moderate() :434, permissive() :472
)
# command_sanitizer.py already imports: os (:27), shlex (:29), Path (:32), List/Tuple (:33)
```

### Existing Class Signatures

```python
# packages/ai-parrot/src/parrot/security/command_sanitizer.py
class CommandSanitizer:                                                           # :570
    def __init__(self, policy: SecurityPolicy) -> None:                           # :599 — sets self._sandbox_resolved = Path(sandbox_dir).resolve()
    def validate(self, command: str) -> ValidationResult:                         # :624 — tokens = shlex.split(raw); Layer 5 at :717-722
    def _check_path_sandbox(self, tokens: List[str]) -> Tuple[List[str], float]:  # :935
    def validate_path(self, path: str) -> ValidationResult:                       # :1007 — calls _check_path_sandbox(["__path_check__", path])

class SecurityPolicy:
    @classmethod
    def moderate(cls, ..., sandbox_dir: Optional[str] = None, ...) -> "SecurityPolicy":    # :434
    @classmethod
    def permissive(cls, ..., sandbox_dir: Optional[str] = None, ...) -> "SecurityPolicy":  # :472
```

### Does NOT Exist (Anti-Hallucination)

- No tilde or `HOME` handling anywhere in `command_sanitizer.py` today (`expanduser` occurs 0 times).
- No `packages/ai-parrot/tests/security/test_command_sanitizer_tilde.py` yet.
- `ValidationResult` has no `expanded_path` field — the expansion is reported only in the reason
  string.

### Edit Sites (Blueprint Anchors)

Verified against: `021ec3ff57bb6c761638805f1eab00b8b81ebe07`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/security/command_sanitizer.py` | MODIFY | `            if "/" not in token and not token.startswith(".."):` | `command_sanitizer.py:959` | 1 |
| `packages/ai-parrot/src/parrot/security/command_sanitizer.py` | MODIFY | `                if not Path(token).is_absolute():` | `command_sanitizer.py:963` | 1 |
| `packages/ai-parrot/tests/security/test_command_sanitizer_tilde.py` | CREATE | — | — | — |

---

## 7. Implementation Notes & Constraints

- Work only inside the worktree from
  `parrot sdd worktree ensure --slug security-command-sanitizer-fixes --feature-id FEAT-939`.
- Run tests with
  `PYTHONPATH=<wt>/packages/ai-parrot/src:<wt>/packages/ai-parrot-tools/src` so the shared venv
  imports the worktree's sources.
- Watch for concurrent edits to `command_sanitizer.py`: FEAT-935 (`shelltool-hardening`, rev 0.3)
  plans to touch the same file after this fix lands (its §7 asks for this fix first).
- Worktree strategy: single feature worktree, single task.

---

## Consequences

<!-- decision-audit: input_digest=sha256:ce4255704ac9f5bb2468956a4eeb7659118423393785e2fe1bc39a688ed5211e evaluation_digest=sha256:0f27719ccb2fee0b788b74992d8a0becf714e6863b89efecdb8829d0ce7369a0 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /tmp/claude-1000/-home-jesuslara-proyectos-ai-parrot/26985d6f-22e7-4440-8a8e-4a4bedbacc75/scratchpad/dev-clone/sdd/specs/security-command-sanitizer-fixes.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: not recorded
- Unmapped tags: security, shell-tool
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "security",
      "shell-tool"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/tmp/claude-1000/-home-jesuslara-proyectos-ai-parrot/26985d6f-22e7-4440-8a8e-4a4bedbacc75/scratchpad/dev-clone/sdd/specs/security-command-sanitizer-fixes.spec.md"
    }
  ],
  "evaluation_digest": "sha256:0f27719ccb2fee0b788b74992d8a0becf714e6863b89efecdb8829d0ce7369a0",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:ce4255704ac9f5bb2468956a4eeb7659118423393785e2fe1bc39a688ed5211e",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

None. Follow-ups found while researching are filed, not folded in: `issue:0cbd4c82688f`
(flag-attached / `key=` paths, bare `..`, PERMISSIVE `$HOME`).

---

## 9. Design Research Cross-Check

Skipped: a one-function fail-closed fix whose shape the issue already prescribes.

---

## 10. Documentation

- **Policy**: `none` — no wiki page documents the sanitizer's sandbox path rules today; the
  behaviour is captured in the `_check_path_sandbox` docstring and the regression tests.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-02 | Jesus Lara (with Claude) | Initial spec for FEAT-939 resolving `issue:6f200c0c9ee8` |
