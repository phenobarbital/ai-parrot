---
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [sdd, test-scope, sdd-coder, guard]
docs:
  policy: required
  pages: [wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md]
  api_modules: []
---

# Feature Specification: Test-scope guard recognises a wrapped lone runner command

**Feature ID**: FEAT-1029
**Date**: 2026-12-15
**Author**: Jesus Lara
**Status**: approved
**Target version**: 3.0.1

---

## 1. Motivation & Business Requirements

### Problem Statement

Source: `issue:23a424623807` (ledger, `bug`, `minor`).

`guard_bash` (`test_scope/guard.py`) turns an over-broad test command issued inside an sdd-coder attempt into
the task-tier verdict command, or blocks it when the task declares nothing to run. It only looks at a command
that is a single segment: any `&&`, `||`, `;` or `|` makes it return `allow`.

That was deliberate. FEAT-709 (2026-10-20) lists "Compound native Bash commands" under Non-Goals and relies on
the engine gate for what slips through. Two weeks later FEAT-768 (2026-11-02) told every native `sdd-coder` to
start each Bash command with `cd <its sub-worktree> && …`. Since then no native coder command is a single
segment, so the guard never acts on that seat and FEAT-709's own goal ("a native-seat Bash `pytest` lone command
inside an attempt is rewritten to the verdict command") no longer holds.

Measured on 2026-12-15 over the 47 native `sdd-coder` transcripts of the previous 21 days: 106 distinct commands
mention `pytest`; 81 were classified as naming specific tests; the other 25 were not classified by the script
(14 were read by hand and, where they run pytest, also name test files). No broad run was found. This is a missing
safety net, not a live incident, and the fix is sized accordingly.

### Goals

- G1: A lone runner command keeps its guard decision when it is wrapped the way native coders write it: a leading
  `cd <worktree root> &&`, then an optional `source <…>/bin/activate &&`, and an optional output tail
  (`2>&1`, `| tail …`, `| head …`).
- G2: Every other compound command is still allowed untouched (FEAT-563 R2: never break a command).
- G3: The rewritten command is stable: resending it through the hook returns it unchanged, so auto mode can approve it.

### Non-Goals (explicitly out of scope)

- Real compounds: two runner commands, `&& git …`, `|| true`, `;`, `| grep`, redirections to a file, subshells,
  `$(…)`, heredocs. They stay on the allow path and the engine gate still covers them.
- A leading `cd` to anything other than the worktree root (a subdirectory, a relative path, another worktree):
  operands would mean something else there, so the command stays allowed.
- `timeout … pytest` and `rtk pytest`: the runner registry does not normalise those launchers today, wrapped or not.
- `parrot_tools.tool_optimizations.hooks.evaluate_scope` (codex hook) ignoring the `verdict` action: a separate
  defect, filed on its own in the ledger.
- The wording of `.claude/agents/sdd-coder.md`: it already describes the behaviour this spec restores.
- Deferred: following a `cd` into another worktree under the Bubblewrap backend — would be justified if that
  backend hosts pooled coders again; the native and auto backends already pass the task worktree to the guard.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:a2226111a197eb1fa8d9c29a22e24f3cf3987b0b3e6fbf13b79d50f4b907dcfc evaluation_digest=sha256:b74c24588e3f5e02041d6d247939615d81e4d869ab3219a714d47a33b721520a rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

One private helper in `test_scope/guard.py` peels the known wrappers from the parsed segments and returns the
runner argv, or `None` when anything else is left. `guard_bash` calls it where it now checks for separators; the
runner lookup, the broadness rule, the task plan, the block message and the verdict command are unchanged.

Peeling order, each step optional and exact:

1. `cd <path> &&`, only when `<path>` is absolute and resolves to `worktree`. A leading `cd` with any other target
   ends the analysis (`None`).
2. `source <path> &&` or `. <path> &&`, only when `<path>` ends in `bin/activate` and needs no shell quoting (no
   `~`, `$` or spaces). Any other sourced file ends the analysis.
3. A final `| tail …` or `| head …`.

`2>&1` is dropped from the token list before segmentation, only when it ends the command or precedes a `|`.

The rewritten command keeps step 2's activation, because `scripts/sdd/select_tests.py` is a shim that imports
`parrot` and needs the interpreter the coder chose:
`cd <worktree> && source <path> && python scripts/sdd/select_tests.py --tier task --run --verdict --worktree <worktree>`.
The output tail is dropped: the verdict is already a bounded JSON document and cutting it would make it unreadable.

### Component Diagram
```
PreToolUse hook ─→ _wrap_bash ─→ native_task_cwd (resolves the leading cd)
                        └─→ _scope_guard ─→ guard_bash ─→ _lone_runner_argv (new)
                                                └─→ _runner_for / _task_plan (unchanged)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `worktree_environment._scope_guard` | caller, unchanged | passes the raw command and the task worktree |
| `native_claude_sandbox.native_task_cwd` | unchanged | already resolves `cd <sub-worktree> &&` to the root given to the guard |
| `parrot_tools…hooks.evaluate_scope` | caller, unchanged | receives `block` for wrapped commands as well |

### Data Models

None.

### New Public Interfaces

None. The helpers are private and `guard_bash` keeps its signature.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Wrapped lone-runner recognition | R7 | `_runner_for` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/guard.py:34`; `_task_plan` — verified: `guard.py:48`; `shlex` (stdlib). Nothing peels the wrappers: Does NOT Exist `guard._lone_runner_argv`; `native_task_cwd` returns only a path and `_is_lone_runner_command` refuses every compound (query: `wikitoolkit query "native_task_cwd leading cd prefix sdd-coder sub-worktree"`) | G1, G2, G3 | 2 private helpers, 2 constants | ~50 |
| M2: Guard documentation | R6 | Existing "Guard (task tier only)" section — verified: `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md:623` | G1, G2 | one paragraph | ~0 |

Totals: 2 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 1 · new 1 · deferred 1 · est. new LOC 50

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Wrapped lone-runner recognition | yes | Peeling order, accepted forms, return values and rewritten text are fixed in §2 and in the skeleton | — |
| M2: Guard documentation | yes | Content fixed in §10 | — |

### Module 1: Wrapped lone-runner recognition
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/guard.py`
- **Responsibility**: give a wrapped lone runner command the decision its bare form gets.
- **Depends on**: nothing in this spec.
- **Interface Skeleton** *(signatures + docstrings only — bodies belong to task blueprints, FEAT-545)*:
  ```python
  # packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/guard.py  (modifies guard.py:22 and guard.py:91)
  _ACTIVATE_COMMANDS: frozenset[str]  # {"source", "."}
  _OUTPUT_FILTERS: frozenset[str]  # {"tail", "head"}

  def _drop_stderr_merge(tokens: Sequence[str]) -> list[str]:
      """Remove each ``2>&1`` that ends the command or precedes a pipe; leave any other redirection in place."""

  def _lone_runner_argv(
      segments: Sequence[Sequence[str]], separators: Sequence[str], *, worktree: Path
  ) -> tuple[list[str], str] | None:
      """Peel the wrappers a native coder puts around one command.

      Returns the remaining argv and the activation prefix to keep in a rewrite (``""`` or
      ``"source <path> && "``), or None when the command is a real compound.
      """

  def guard_bash(command: str, *, worktree: Path) -> tuple[GuardOutcome, str | None]:  # verified: guard.py:91
      """Return a verdict command for one broad runner command, bare or wrapped; real compounds remain allowed."""
  ```

### Module 2: Guard documentation
- **Path**: `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md`
- **Responsibility**: state which command forms the guard recognises and which stay allowed.
- **Depends on**: Module 1 (describes its behaviour).
- **Interface Skeleton**: prose only.

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_guard_bash_recognises_wrapped_lone_runner` | Module 1 | Parametrised: `cd <wt> &&`, `+ activate`, `+ 2>&1`, `+ tail`, `+ head`, env prefix, and activation without `cd` → `verdict` |
| `test_guard_bash_blocks_wrapped_runner_with_empty_plan` | Module 1 | `cd <wt> && pytest` with no invocations → `block` |
| `test_guard_bash_keeps_activation_in_verdict_command` | Module 1 | The rewrite keeps `source … &&` and drops the output tail |
| `test_guard_bash_verdict_command_is_a_fixed_point` | Module 1 | Feeding each rewritten command back → `allow` |
| `test_guard_bash_leaves_real_compounds_alone` | Module 1 | Parametrised: §1 Non-Goals forms, `cd` to a subdirectory, `cd …;`, `source ~/…`, empty segments → `allow` |
| `test_guard_bash_allows_wrapped_narrow_command` | Module 1 | `cd <wt> && pytest <file> 2>&1 \| tail` → `allow` |

### Integration Tests
| Test | Description |
|---|---|
| `test_native_hook_blocks_broad_pytest_behind_cd_prefix` | Real `guard_bash` through `hook_response` (`claude-native`): `cd <task worktree> && pytest` with an empty plan is denied |

### Validation Contract

tests:
- packages/ai-parrot/tests/flows/dev_loop/test_scope/test_guard.py
- packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py
- packages/ai-parrot-tools/tests/tool_optimizations/test_hooks.py
markers: none

### Validation Notes

The existing cases `test_guard_bash_compound_and_unparseable` and `test_guard_bash_allows_compound_broad_runner_commands`
must pass unmodified: they pin G2.

---

## 5. Acceptance Criteria

- [ ] AC1: Inside an attempt, `cd <worktree> && pytest packages/<dist>/tests` gets the decision of the bare command, with or
      without activation and an output tail (G1).
- [ ] AC2: Every form in §1 Non-Goals returns `allow` with no rewrite, and the two existing compound tests pass
      unmodified (G2).
- [ ] AC3: `guard_bash` returns `allow` for each verdict command it produces (G3).
- [ ] AC4: The native hook denies `cd <task worktree> && pytest` when the task plan is empty, using the real guard.
- [ ] AC5: `guard.py` stays stdlib-only and never raises: a failure inside the guard still means `allow`.
- [ ] AC6: Every Validation Contract file passes.
- [ ] AC7: The wiki page in §10 is updated (`parrot sdd techwiki check`).
- [ ] AC8: No public symbol, file or dependency beyond §3 and §6.

---

## 6. Codebase Contract

### Verified Imports
```python
import shlex  # verified: packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/guard.py:5
from pathlib import Path  # verified: guard.py:7
from typing import Sequence  # verified: guard.py:8
from parrot.flows.dev_loop.test_scope.guard import VERDICT_ARGV, guard_argv, guard_bash  # verified: packages/ai-parrot/tests/flows/dev_loop/test_scope/test_guard.py:9
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/guard.py
_ALLOW_SEPARATORS: frozenset[str]  # line 22
class GuardOutcome:  # line 26 — action: "allow" | "verdict" | "block"; argvs; message
def _runner_for(argv: Sequence[str], *, worktree: Path) -> RunnerAdapter | None:  # line 34
def _task_plan(worktree: Path) -> ScopePlan | None:  # line 48
def guard_argv(argv: Sequence[str], *, worktree: Path) -> GuardOutcome:  # line 71
def guard_bash(command: str, *, worktree: Path) -> tuple[GuardOutcome, str | None]:  # line 91

# packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py
def _load_guard_bash() -> Any:  # line 543 — imports the kernel as top-level `test_scope.guard`, not `parrot.…`
def _scope_guard(command: str, cwd: Path) -> tuple[str, str | None]:  # line 584
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `_drop_stderr_merge` | `guard_bash` | applied to the token list | `guard.py:100` |
| `_lone_runner_argv` | `guard_bash` | replaces the single-segment check | `guard.py:118` |

### Does NOT Exist (Anti-Hallucination)
- ~~`guard._lone_runner_argv`~~, ~~`guard._drop_stderr_merge`~~ — created by this spec.
- ~~`GuardOutcome(action="rewrite")`~~ — no longer produced by the kernel since FEAT-709; only `allow`, `verdict`, `block`.
- ~~`guard_bash(command, cwd=…)`~~ — the only keyword is `worktree`.
- `shlex` with `punctuation_chars=True` does not yield `2>&1` as one token: it yields `2`, `>&`, `1`.

### Edit Sites (Blueprint Anchors)

Verified against: `4875f66bab`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/guard.py` | MODIFY | `_ALLOW_SEPARATORS: frozenset[str] = frozenset({"&&", "\|\|", ";", "\|"})` | `guard.py:22` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/guard.py` | MODIFY | `def guard_bash(command: str, *, worktree: Path) -> tuple[GuardOutcome, str \| None]:` | `guard.py:91` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/guard.py` | MODIFY | `            tokens = list(lexer)` | `guard.py:100` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/guard.py` | MODIFY | `        if separators or len(segments) != 1:` | `guard.py:118` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/guard.py` | MODIFY | `        rewritten = f"cd {shlex.quote(str(worktree))} && {shlex.join(verdict_argv)}"` | `guard.py:132` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_guard.py` | MODIFY | `def test_absolute_path_to_a_broad_directory_uses_verdict(tmp_path, with_plan):` | `test_guard.py:121` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py` | MODIFY | `def test_native_hook_prepends_degraded_banner_only_with_marker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:` | `test_worktree_environment.py:940` | 1 |
| `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` | MODIFY | `outside an attempt (no context file) every guard call is a no-op. When the attempt issues a` | `sdd-coder-orchestrator.md:630` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- The kernel is imported by hooks that run under a bare system Python: standard library and relative imports only.
- Keep the outer `try/except Exception` of `guard_bash`: a broken guard must never break a seat.
- Fail open on any doubt. A wrongly allowed broad run costs time; a wrongly rewritten command breaks a coder.

### Known Risks / Gotchas
- In auto mode a rewritten command is refused once and the coder resends the text the refusal quotes
  (`.claude/agents/sdd-coder.md`). AC3 is what makes that resend succeed.
- `_wrap_bash` raises before the guard when a leading `cd` is malformed; this spec does not change that.
- The integration test must patch `_task_plan` on the module `_load_guard_bash()` returns (`test_scope.guard`), not on
  `parrot.flows.dev_loop.test_scope.guard`: they are two module objects.

### External Dependencies

None.

---

## Consequences

<!-- decision-audit: input_digest=sha256:a2226111a197eb1fa8d9c29a22e24f3cf3987b0b3e6fbf13b79d50f4b907dcfc evaluation_digest=sha256:b74c24588e3f5e02041d6d247939615d81e4d869ab3219a714d47a33b721520a rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/test-scope-guard-fixes.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, sdd-tooling, skills, tools
- Unmapped tags: guard, sdd-coder, test-scope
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
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/test-scope-guard-fixes.spec.md"
    }
  ],
  "evaluation_digest": "sha256:b74c24588e3f5e02041d6d247939615d81e4d869ab3219a714d47a33b721520a",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:a2226111a197eb1fa8d9c29a22e24f3cf3987b0b3e6fbf13b79d50f4b907dcfc",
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

- [x] Should the guard cover wrapped commands although FEAT-709 excluded compounds? — *Resolved by the owner on
      2026-12-15*: yes, for a leading `cd`, the activation and a `tail`/`head` output; other compounds stay allowed.

---

## 9. Design Research Cross-Check

Status: skipped (no accepted exploration document; the spec derives from a ledger issue)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` — update: in "Guard (task tier only)", list the wrapped
    forms the guard recognises, the forms that stay allowed, and that the output tail is dropped from the rewrite.
- **API modules**: none.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-15 | Jesus Lara | Initial draft from `issue:23a424623807` |
