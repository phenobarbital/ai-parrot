---
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [sdd, test-scope, sdd-coder, guard, codex]
docs:
  policy: required
  pages: [wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md]
  api_modules: []
---

# Feature Specification: Codex scope hook denies the guard's verdict action

**Feature ID**: FEAT-1030
**Date**: 2026-12-15
**Author**: Jesus Lara
**Status**: approved
**Target version**: 3.0.1

---

## 1. Motivation & Business Requirements

### Problem Statement

Source: `issue:805da8dd182e` (ledger, `bug`, `minor`, discovered from FEAT-1029).

`evaluate_scope` (`parrot_tools/tool_optimizations/hooks.py`) is the codex half of the FEAT-563 test-scope guard. A
codex seat cannot have its command rewritten, so the hook denies an over-broad test run and quotes the command the seat
should run instead. It denies on two kernel actions only, `rewrite` and `block`.

Since FEAT-709 (TASK-4525) the kernel (`test_scope/guard.py`) never returns `rewrite`: `GuardOutcome.action` is
`allow | verdict | block`, and a broad runner command with a non-empty task plan gets `verdict`. `evaluate_scope`
returns `None` for it, `main()` falls through to the read guard, and the codex seat runs the broad command. Only the
empty-plan `block` still reaches a codex seat. `test_hooks.py` covers the `rewrite` path only, with a stub, so the
drift went unnoticed; the wiki Guard section still says the hook denies the call.

Reproduced on dev @ `4875f66bab` by stubbing `_load_scope_guard`: `rewrite` → deny, `block` → deny, `verdict` → `None`.

### Goals

- G1: Inside an attempt, a broad runner command that the kernel answers with `verdict` is denied for the codex host,
  and the denial reason quotes the verdict command the kernel built (with its `cd <worktree>` and activation prefix).
- G2: `block`, `allow`, a missing kernel and a failing guard behave as today: `block` denies with the guard message;
  the rest return `None` and never raise.
- G3: `rewrite` is still denied. The hook runs from the main checkout's venv (`scripts/sdd/codex_hook.sh`) while the
  kernel is loaded from the attempt worktree, so the two can come from different revisions.
- G4: A test drives `evaluate_scope` with the real kernel's `guard_bash`, so a change to the kernel's action vocabulary
  fails a test instead of silently opening the guard again.

### Non-Goals (explicitly out of scope)

- Changing the kernel (`test_scope/guard.py`), its actions or its verdict command.
- The native Claude hook (`worktree_environment._scope_guard`) and the MCP seats (`dispatchers/llm.py`): they already
  handle `verdict`.
- Rewriting codex commands transparently: denial stays the codex mechanism (wiki Guard section).
- The read guard (`evaluate_read`, `evaluate_shell`) and `render_output`.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:1102744822698930f93053a7464936ebfab296a3b0fbf3d73ff8e212fb137b9f evaluation_digest=sha256:415a39c0e83c6e9f185d5a026d97dd89583093b895f0bf870bb63e631231e79b rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

`evaluate_scope` already receives two values from `guard_bash` and discards the second (`_rewritten`). The fix keeps
it and widens the existing deny branch:

- action `verdict` or `rewrite` → deny, reason `f"{outcome.message} Run the scoped command instead: {scoped}"`, where
  `scoped` is the command `guard_bash` returned when it is a non-empty string, otherwise `outcome.argvs` joined with
  ` && ` (today's `rewrite` formatting);
- action `block` → unchanged;
- anything else → `None`.

The returned command is preferred because it is the exact text the native hook runs:
`cd <worktree> && [source <venv>/bin/activate && ]python scripts/sdd/select_tests.py --tier task --run --verdict --worktree <worktree>`.
Joining `argvs` alone would drop the `cd` and the activation, and `select_tests.py` imports `parrot`
(`guard.py:189`). FEAT-1029 (AC3) made `guard_bash` return `allow` for that text, so the seat's resend passes the hook.

### Component Diagram
```
codex PreToolUse ─→ scripts/sdd/codex_hook.sh ─→ hooks.main (main-checkout venv)
                                                   └─→ evaluate_scope (changed) ─→ _load_scope_guard ─→ guard_bash (attempt kernel, unchanged)
                                                   └─→ evaluate_shell (unchanged, only when evaluate_scope returns None)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `test_scope.guard.guard_bash` | callee, unchanged | returns `(GuardOutcome, str \| None)`; the string is now used |
| `hooks.main` | caller, unchanged | `evaluate_scope(command, cwd) or evaluate_shell(command, cwd, policy)` |
| `hooks.render_output` | unchanged | renders the codex `deny` envelope |

### Data Models

None.

### New Public Interfaces

None. `evaluate_scope` keeps its signature.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Verdict denial in the codex scope hook | R6 | deny branch of `evaluate_scope` — verified: `packages/ai-parrot-tools/src/parrot_tools/tool_optimizations/hooks.py:529`; the verdict command is already built and returned by `guard_bash` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/guard.py:190` | G1, G2, G3, G4 | a branch condition and the reason source at one existing site | ~8 |
| M2: Guard documentation | R6 | "Guard (task tier only)" section — verified: `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md:623` | G1 | one paragraph | ~0 |

Totals: 2 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 2 · new 0 · deferred 0 · est. new LOC 8

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Verdict denial in the codex scope hook | yes | Branch condition, reason text and fallback fixed in §2 and the skeleton | — |
| M2: Guard documentation | yes | Content fixed in §10 | — |

### Module 1: Verdict denial in the codex scope hook
- **Path**: `packages/ai-parrot-tools/src/parrot_tools/tool_optimizations/hooks.py`
- **Responsibility**: deny a kernel `verdict` (and a legacy `rewrite`) for the codex host, quoting the command to run.
- **Depends on**: nothing in this spec.
- **Interface Skeleton** *(signatures + docstrings only — bodies belong to task blueprints, FEAT-545)*:
  ```python
  # packages/ai-parrot-tools/src/parrot_tools/tool_optimizations/hooks.py  (modifies hooks.py:510-540)
  def evaluate_scope(command: str, cwd: Path) -> Optional[GuardDecision]:  # verified: hooks.py:510
      """Deny an over-broad pytest inside an sdd-coder attempt (FEAT-563, FEAT-1030).

      Args:
          command: The raw shell command.
          cwd: The host's working directory.

      Returns:
          A denying decision whose reason quotes the command to run instead (``verdict``, or ``rewrite`` from an
          older kernel) or the guard message (``block``); None when the guard is inactive, allows the command,
          or fails.
      """
  ```

### Module 2: Guard documentation
- **Path**: `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md`
- **Responsibility**: describe what each host does with the kernel's `verdict` and `block`.
- **Depends on**: Module 1 (describes its behaviour).
- **Interface Skeleton**: prose only.

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_scope_verdict_denies_with_verdict_command` | Module 1 | Stub returns `verdict` plus a command → codex output is `deny` and the reason contains that command verbatim |
| `test_scope_verdict_without_command_joins_argvs` | Module 1 | Stub returns `verdict` with `argvs` and `None` → the reason contains the argvs joined with ` && ` |
| `test_scope_block_denies_with_message` | Module 1 | Stub returns `block` → `deny` with the guard message |
| `test_scope_guard_error_is_silent` | Module 1 | Stub raises → `evaluate_scope` returns `None` |

The existing `test_scope_rewrite_denies_with_scoped_command`, `test_scope_inactive_falls_back_to_read_guard` and
`test_scope_missing_kernel_is_silent` stay unmodified (G2, G3).

### Integration Tests
| Test | Description |
|---|---|
| `test_scope_real_kernel_verdict_is_denied` | `_load_scope_guard` patched to return the real `parrot.flows.dev_loop.test_scope.guard.guard_bash`, with that module's `_task_plan` patched to a one-invocation plan: `pytest packages/ai-parrot/tests` → codex `deny` quoting `scripts/sdd/select_tests.py`; the quoted command fed back to `evaluate_scope` → `None` |

### Validation Contract

tests:
- packages/ai-parrot-tools/tests/tool_optimizations/test_hooks.py
markers: none

### Validation Notes

Run with `PYTHONPATH=packages/ai-parrot-tools/src:packages/ai-parrot/src` inside a worktree: the shared venv is
editable-installed against the main checkout.

---

## 5. Acceptance Criteria

- [ ] AC1: For the codex host, a `verdict` outcome with a command is denied and the reason contains that command
      verbatim (G1).
- [ ] AC2: A `verdict` outcome without a command is denied with `outcome.argvs` joined by ` && ` (G1).
- [ ] AC3: `block` is denied with the guard message; `allow`, a missing kernel and a raising guard return `None`; the
      three existing `test_scope_*` tests pass unmodified (G2, G3).
- [ ] AC4: With the real kernel and a non-empty task plan, `pytest packages/ai-parrot/tests` is denied with a reason
      quoting `scripts/sdd/select_tests.py`, and `evaluate_scope` returns `None` for the quoted command (G1, G4).
- [ ] AC5: `hooks.py` gains no import and `main()` still always returns 0.
- [ ] AC6: Every Validation Contract file passes.
- [ ] AC7: The wiki page in §10 is updated (`parrot sdd techwiki check`).
- [ ] AC8: No public symbol, file or dependency beyond §3 and §6.

---

## 6. Codebase Contract

### Verified Imports
```python
import shlex  # verified: packages/ai-parrot-tools/src/parrot_tools/tool_optimizations/hooks.py:38
from parrot_tools.tool_optimizations import hooks as hooks_module  # verified: packages/ai-parrot-tools/tests/tool_optimizations/test_hooks.py:11
from parrot_tools.tool_optimizations.hooks import evaluate_scope, main  # verified: test_hooks.py:12-21
from parrot.flows.dev_loop.test_scope import guard as guard_mod  # verified: packages/ai-parrot/tests/flows/dev_loop/test_scope/test_guard.py:7
from parrot.flows.dev_loop.test_scope.datatypes import Invocation, ScopePlan  # verified: test_guard.py:8
```

### Existing Class Signatures
```python
# packages/ai-parrot-tools/src/parrot_tools/tool_optimizations/hooks.py
class GuardDecision:  # line 116 — deny: bool (129), reason: str (130), coverage: str (134)
SCOPE_KERNEL_DIR = Path("packages/ai-parrot/src/parrot/flows/dev_loop")  # line 475
def _load_scope_guard(cwd: Path) -> Optional[tuple[Any, Path]]:  # line 478 — (guard_bash, repo_root) or None
def evaluate_scope(command: str, cwd: Path) -> Optional[GuardDecision]:  # line 510
def render_output(decision: Optional[GuardDecision], host: str) -> Optional[str]:  # line 549
def main(argv: Optional[list[str]] = None, stdin: Any = None, stdout: Any = None) -> int:  # line 629

# packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/guard.py
VERDICT_ARGV: tuple[str, ...]  # line 21 — ("python", "scripts/sdd/select_tests.py", "--tier", "task", "--run", "--verdict")
class GuardOutcome:  # line 28 — action: str "allow" | "verdict" | "block" (31); argvs; message
def _task_plan(worktree: Path) -> ScopePlan | None:  # line 50
def guard_bash(command: str, *, worktree: Path) -> tuple[GuardOutcome, str | None]:  # line 147 — verdict command at 190

# packages/ai-parrot-tools/tests/tool_optimizations/test_hooks.py
class _Outcome:  # line 428 — stub with action, argvs, message
def _run(payload, *, host="claude", cwd=None):  # line 34
def _bash_payload(command):  # line 49
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `verdict` deny branch | `guard_bash` second return value | `outcome, rewritten = guard_bash(...)` | `hooks.py:526` |

### Does NOT Exist (Anti-Hallucination)
- ~~`GuardOutcome(action="rewrite")` from the current kernel~~ — only `allow`, `verdict`, `block` (`guard.py:31`).
- ~~`guard_bash(command, cwd=…)`~~ — the only keyword is `worktree`.
- ~~a `verdict` branch in `evaluate_scope`~~ — added by this spec; today it denies `rewrite` and `block` only.
- ~~`ScopePlan(invocations=…)` with defaults~~ — every field is required; copy `_plan` from `test_guard.py:12`.

### Edit Sites (Blueprint Anchors)

Verified against: `a02294481d`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/tool_optimizations/hooks.py` | MODIFY | `        A denying decision whose reason is the scoped command (rewrite) or` | `hooks.py:518` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/tool_optimizations/hooks.py` | MODIFY | `        outcome, _rewritten = guard_bash(command, worktree=root)` | `hooks.py:526` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/tool_optimizations/hooks.py` | MODIFY | `    if outcome.action == "rewrite":` | `hooks.py:529` | 1 |
| `packages/ai-parrot-tools/tests/tool_optimizations/test_hooks.py` | MODIFY | `def test_scope_missing_kernel_is_silent(tmp_path):` | `test_hooks.py:457` | 1 |
| `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` | MODIFY | `similar), the guard either **rewrites** it to the task-tier plan (MCP seats via` | `sdd-coder-orchestrator.md:632` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- `hooks.py` is dependency-light: it loads the kernel by path and never imports `parrot`. Add no import.
- Keep the `try/except Exception` around `guard_bash`: a broken guard must never break the codex session.
- Fail open on any doubt: a wrongly allowed broad run costs time, a wrong denial blocks a seat.

### Known Risks / Gotchas
- Version skew: the hook comes from the main checkout's venv, the kernel from the attempt worktree. Keep `rewrite`.
- The integration test must patch `_task_plan` on `parrot.flows.dev_loop.test_scope.guard`, the same module object whose
  `guard_bash` the patched `_load_scope_guard` returns.
- Without an attempt context the kernel uses only its built-in runners; `pytest packages/<dist>/tests` is broad there
  (`test_guard.py:36`).

### External Dependencies

None.

---

## Worktree Strategy

- Isolation: one feature worktree; the `sdd-coder` engine gives each task its own sub-worktree.
- Module dependency graph: M2 → M1 (the wiki paragraph describes M1's behaviour); no other edge.
- Shared files: none.
- Exclusive resources: none.
- Cross-feature dependencies: none (FEAT-1029 is merged).

---

## Consequences

<!-- decision-audit: input_digest=sha256:1102744822698930f93053a7464936ebfab296a3b0fbf3d73ff8e212fb137b9f evaluation_digest=sha256:415a39c0e83c6e9f185d5a026d97dd89583093b895f0bf870bb63e631231e79b rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/tool-optimizations-hooks-fixes.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, sdd-tooling, skills, tools
- Unmapped tags: codex, guard, sdd-coder, test-scope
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
    "subsystems": [
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "sdd-tooling",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "codex",
      "guard",
      "sdd-coder",
      "test-scope"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/tool-optimizations-hooks-fixes.spec.md"
    }
  ],
  "evaluation_digest": "sha256:415a39c0e83c6e9f185d5a026d97dd89583093b895f0bf870bb63e631231e79b",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:1102744822698930f93053a7464936ebfab296a3b0fbf3d73ff8e212fb137b9f",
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
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

None.

---

## 9. Design Research Cross-Check

Status: skipped (no accepted exploration document; the spec derives from a ledger issue)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` — update: in "Guard (task tier only)", say the kernel
    replaces a broad command with the task-tier **verdict** command (native hook and MCP seats run it), blocks it when
    the plan is empty, and the codex hook denies both, quoting the verdict command.
- **API modules**: none.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-15 | Jesus Lara | Initial draft from `issue:805da8dd182e` |
