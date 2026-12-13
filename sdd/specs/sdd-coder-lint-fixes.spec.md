---
type: feature
base_branch: dev
projects: [ai-parrot, dev-loop]
tags: [sdd-coder, lint, ruff, ledger-fix]
docs:
  policy: none
---

# Feature Specification: Engine lint autofix keeps unused imports (F401)

**Feature ID**: FEAT-946
**Date**: 2026-12-03
**Author**: Claude (`/sdd-fix fixgroup:c6a10f0964df`, `agent:sdd-fix:1910d5a2`)
**Status**: approved
**Target version**: next dev release

---

## 1. Motivation & Business Requirements

> Ledger-driven fix (`/sdd-fix fixgroup:c6a10f0964df`). Resolves `issue:681bedd01be1`
> (major, bug): "sdd-coder engine lint autofix deletes intentional re-exports (F401),
> failing every seat's delivery". Discovered from `task:TASK-5779` (FEAT-917).

### Problem Statement

`run_lint_pass` (`packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py:215`) runs
`ruff check --fix --exit-zero --quiet <changed .py files>` (`lint.py:245`) on every task branch at
the merge boundary and commits the result as `style(<feature>): TASK-<n> — engine lint autofix`,
**before** the task-tier validation gate runs (`engine.py` merge path: lint pass → banned-import
gate → `_task_tier_gate`). Ruff treats F401 ("imported but unused") as a *safe* fix in an ordinary
module, so the autofix deletes any import that the module itself never uses, including an
intentional re-export that other modules or tests import from it.

In FEAT-917 TASK-5779 the autofix removed `RESERVED_TENANT_NAMES` from the re-export import block
of `parrot/skills/tenancy.py`. The coder's tests passed before the autofix and failed after it, so
the engine reported `validation_failed` on 3 attempts across 2 models (commit `9f1ecfea19`): the
coders' work was correct, and the engine's own edit made it fail. Every seat hits this for any
task that adds a re-export.

### Goals
- G1: the engine autofix never applies an F401 fix: an unused import a coder wrote stays in the
  file, and the merged branch keeps it.
- G2: the finding is still reported, never silently dropped: F401 stays in `LintReport.residual`
  (or `LintReport.errors` when a roster puts it in `error_select`), so the orchestrator and
  `/sdd-done` can still see it.
- G3: the never-autofixed rule set is roster configuration, `LintConfig.autofix_unfixable`
  (default `["F401"]`), next to the existing `error_select`. A roster may add rules or set `[]`
  to bring back the old behaviour. The engine passes it to ruff as `--unfixable`, which ruff
  **adds** to the repository's own `lint.unfixable` setting and never replaces (verified with
  ruff 0.17.4: a repo `unfixable = ["F541"]` plus `--unfixable F401` leaves both unfixed).

### Non-Goals (explicitly out of scope)
- Re-running task validation on the pre-autofix tree and reverting autofixes that turn it red
  (the issue's second suggestion). It doubles every task's validation cost to guard against
  failures that, with F401 unfixable, no known safe fix produces. A future report of another
  semantics-changing safe fix should add that rule to `autofix_unfixable` first.
- `/sdd-done` Step 4.5 "Full Lint Pass" (`.claude/commands/sdd-done.md` and its twins) also runs
  `ruff check --fix` over the feature's changed files and can drop the same re-exports. That is a
  different file set (workflow assets in three copies) and is filed as its own ledger issue,
  `discovered-from spec:FEAT-946`.
- No change to the formatter step, `format_scope`, `error_select`, the commit message, or the
  fidelity and banned-import gates.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:ee96d2be5e94c1d1f8b1172a1d89cca7b635438549bacd9a7ad994f574e12495 evaluation_digest=sha256:cfce9787299e0757c8142b0a6db716d7bba53bf82fbbe7c90c78d81cd352c524 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

One argument at one existing call site. `LintConfig` gains
`autofix_unfixable: List[str] = Field(default_factory=lambda: ["F401"])`. In `run_lint_pass`, the
autofix invocation becomes:

```python
unfixable = [arg for code in config.autofix_unfixable for arg in ("--unfixable", code)]
await _run([ruff, "check", "--fix", "--exit-zero", "--quiet", *unfixable, *py_files], cwd)
```

An empty list adds no flag, so `LintConfig(autofix_unfixable=[])` reproduces today's argv
exactly. The findings pass (`_ruff_findings`, `--no-fix`) is unchanged, so an F401 the autofix
left in place is reported as residual, as G2 requires.

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `run_lint_pass` (`lint.py:215`, autofix call `lint.py:245`) | modified | adds `--unfixable <code>` pairs from config |
| `LintConfig` (`models.py:191`) | modified | new field `autofix_unfixable`, docstring entry |
| `RosterConfig.lint` (`models.py:337`) | unchanged | carries the new field with its default |
| `SddCoderEngine.merge` lint call (`engine.py`, `run_lint_pass(`) | unchanged | passes `config=self.roster.lint` already |

### New Public Interfaces

```python
class LintConfig(BaseModel):
    autofix_unfixable: List[str] = Field(default_factory=lambda: ["F401"])
    """Ruff rule codes the engine autofix never fixes; still reported as findings."""
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: autofix keeps F401 | R6 | ruff's own `--unfixable` option (installed tool, `packages/ai-parrot/pyproject.toml:887` `ruff>=0.4`); `LintConfig` list-field pattern — verified: `models.py:211` `error_select` | G1, G2, G3, AC1–AC4 | one config field + one argv argument at `lint.py:245` | ~6 |

Totals: 1 module — reuse 0 · stdlib/platform 0 · dependency 0 · single change 1 · new 0 · deferred 0 · est. new LOC 6

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: autofix keeps F401 | yes | exact field, argv and tests below | — |

### Module 1: Autofix keeps F401
- **Paths**: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py`,
  `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py`,
  `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_lint.py`
- **Interface Skeleton**:
  ```python
  # models.py — LintConfig, after format_scope (verified: models.py:212)
  autofix_unfixable: List[str] = Field(default_factory=lambda: ["F401"])
  # Docstring "Attributes:" entry: rule codes passed to the autofix as `--unfixable`, which ruff
  # adds to the repo's own `lint.unfixable`. F401 by default: in an ordinary module ruff's fix
  # deletes intentional re-exports (issue:681bedd01be1). The findings are still reported.

  # lint.py — run_lint_pass, inside `if config.autofix:` (verified: lint.py:244-245)
  unfixable = [arg for code in config.autofix_unfixable for arg in ("--unfixable", code)]
  await _run([ruff, "check", "--fix", "--exit-zero", "--quiet", *unfixable, *py_files], cwd)
  ```
  The module docstring sentence at `lint.py:3-5` ("``ruff check --fix`` plus the repo's declared
  formatter …") gains: "rules in ``LintConfig.autofix_unfixable`` (F401 by default) are never
  auto-fixed, only reported".

---

## Worktree Strategy

- Isolation: one feature worktree (`feat-FEAT-946-sdd-coder-lint-fixes`), one task.
- Module dependency graph: a single module, no edges.
- Shared files: none beyond the module's own three files.
- Exclusive resources: none.
- Cross-feature dependencies: none.

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_autofix_keeps_unused_import_and_reports_it` (new) | M1 | tmp git repo with `_RUFF_CFG`; `t.py` = `from os import path\nx = {'a':1}\n`; `run_lint_pass(..., config=LintConfig())` → file is `from os import path\nx = {"a": 1}\n` (formatted, import kept), `report.commit` set, an `F401` finding for `t.py:1` in `report.residual`, `report.tool_error == ""` |
| `test_autofix_unfixable_empty_restores_removal` (new) | M1 | same repo with `LintConfig(autofix_unfixable=[])` → `from os import path` is removed and no F401 remains in `report.residual` |
| `test_autofix_unfixable_keeps_repo_unfixable` (new) | M1 | ruff config with `unfixable = ["F541"]` and F541 selected; `t.py` has an unused import and `y = f"a"`; default `LintConfig()` → both the import and the `f` prefix stay (the `--unfixable` flag adds to the repo setting, never replaces it) |
| `test_lint_config_autofix_unfixable_default` (new) | M1 | `LintConfig().autofix_unfixable == ["F401"]` |
| `test_merge_autofixes_formats_and_commits` (existing, updated) | M1 | through `engine.merge`: `pkg/t1.py` is now `'import os\nx = {"a": 1}\n'` (formatted, import kept) and `residual_count == 1` with the F401 finding; outcome still `merged`, lint commit still present |
| all other `test_lint.py` tests (existing) | M1 | unchanged, still pass |

### Integration Tests

`pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_lint.py -q` green. The other engine
tests monkeypatch or bypass `run_lint_pass` (`test_engine_validation_gate.py:89-99`) and are
unaffected.

### Validation Contract

tests:
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_lint.py
markers: none

### Test Data / Fixtures

- `git_sandbox_feature`, `noop_probe` (`packages/ai-parrot/tests/flows/dev_loop/sdd_coder/conftest.py:141`, `:210`).
- `_RUFF_CFG` and `_write_and_commit` / `_git` helpers already in `test_lint.py:18-35`; the new
  tests build their throwaway repo the same way `_repo_with_unclean_base` does (`git init -q -b main`,
  local `user.email` / `user.name`).
- The module is skipped when ruff is absent (`pytestmark`, `test_lint.py:15`).

---

## 5. Acceptance Criteria

- [ ] AC1: with the default `LintConfig`, a task branch that adds an import its module does not
      use keeps that import after `run_lint_pass` and after `engine.merge`.
- [ ] AC2: that import is reported as an F401 finding in `LintReport.residual`; the lint pass
      still never raises or blocks, and other safe fixes plus formatting still apply.
- [ ] AC3: `LintConfig(autofix_unfixable=[])` restores the previous behaviour (the import is removed).
- [ ] AC4: a repository's own `lint.unfixable` rules stay unfixed when the engine passes
      `--unfixable`.
- [ ] AC5: `ruff check` on the changed files reports nothing new, and
      `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_lint.py` passes.

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot.flows.dev_loop.sdd_coder.lint import detect_formatter, parse_unified_hunks, resolve_bin, run_lint_pass  # verified: test_lint.py:12
from parrot.flows.dev_loop.sdd_coder.models import LintConfig, RosterConfig, RosterSeat  # verified: test_lint.py:13
from parrot.flows.dev_loop.sdd_coder.models import LintConfig, LintReport  # verified: lint.py:27
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator  # verified: models.py:13
from typing import Any, Dict, List, Literal, Optional, Tuple  # verified: models.py:10
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py
async def _run(argv: List[str], cwd: str) -> Tuple[int, str, str]  # :35
async def _ruff_findings(ruff: str, cwd: str, files: List[str], select: Optional[List[str]]) -> Tuple[List[str], str]  # :93
async def run_lint_pass(cwd: str, changed: List[str], *, config: LintConfig, commit_message: str, diff_base: Optional[str] = None) -> LintReport  # :215
#   if config.autofix:  # :244
#       await _run([ruff, "check", "--fix", "--exit-zero", "--quiet", *py_files], cwd)  # :245

# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py
class LintConfig(BaseModel):  # :191
    autofix: bool = True  # :209
    formatter: LintFormatter = "auto"  # :210
    error_select: List[str] = Field(default_factory=lambda: ["E9", "F63", "F7", "F82"])  # :211
    format_scope: Literal["changed-lines", "file"] = "changed-lines"  # :212
class LintReport(BaseModel):  # :215 — residual: List[str], residual_count: int, errors: List[str], tool_error: str
class RosterConfig(...):  lint: LintConfig = Field(default_factory=LintConfig)  # :337
```

### Does NOT Exist (Anti-Hallucination)
- ~~`LintConfig.autofix_unfixable`~~ — added by this feature (query: `git grep -n "unfixable" -- packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/` → no hit).
- ~~`ruff check --unfixable` replacing the repo's `lint.unfixable`~~ — it adds to it (see G3).
- ~~`LintReport.kept_imports`~~ / any new report field — the kept import is reported through the
  existing `residual` / `errors` lists only.

### Edit Sites (Blueprint Anchors)

Verified against: 1c49e0cfe4

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py` | MODIFY | `        await _run([ruff, "check", "--fix", "--exit-zero", "--quiet", *py_files], cwd)` | `:245` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py` | MODIFY | `What remains is reported, never blocking — correctness findings (``LintConfig.error_select``)` | `:6` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` | MODIFY | `    format_scope: Literal["changed-lines", "file"] = "changed-lines"` | `:212` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` | MODIFY | `            task added are always formatted whole (FEAT-702).` | `:206` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_lint.py` | MODIFY | `async def test_merge_autofixes_formats_and_commits(git_sandbox_feature, noop_probe):` | `:52` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Work only inside the worktree provisioned by
  `parrot sdd worktree ensure --slug sdd-coder-lint-fixes --feature-id FEAT-946`.
- Run tests with `PYTHONPATH=<worktree>/packages/ai-parrot/src` so the shared venv imports the
  worktree's sources; `ruff check` and `black` (line length 120) on the changed files.
- One `--unfixable` flag per code (repeated flags, never a comma-joined value) so the argv is
  identical across ruff versions.
- The field follows `error_select`: a plain `List[str]` with a `default_factory`, documented in
  the class docstring's `Attributes:` block.

### Known Risks / Gotchas
- Behaviour change, by design: an unused import a coder leaves behind is no longer cleaned up per
  task. It shows up as residual and is handled by `/sdd-done`'s full lint pass or a reviewer.
  `test_merge_autofixes_formats_and_commits` encoded the old behaviour and is updated.
- An `--unfixable` code ruff does not know (a typo in a roster) makes ruff exit non-zero. The
  autofix call already ignores the return code, so nothing is fixed and the findings pass still
  reports. That matches today's "never blocking" contract.

### External Dependencies
None.

---

## Consequences

<!-- decision-audit: input_digest=sha256:ee96d2be5e94c1d1f8b1172a1d89cca7b635438549bacd9a7ad994f574e12495 evaluation_digest=sha256:cfce9787299e0757c8142b0a6db716d7bba53bf82fbbe7c90c78d81cd352c524 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/sdd-coder-lint-fixes.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, dev-loop, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, skills, tools
- Unmapped tags: ledger-fix, lint, ruff, sdd-coder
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
      "dev-loop",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "ledger-fix",
      "lint",
      "ruff",
      "sdd-coder"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/sdd-coder-lint-fixes.spec.md"
    }
  ],
  "evaluation_digest": "sha256:cfce9787299e0757c8142b0a6db716d7bba53bf82fbbe7c90c78d81cd352c524",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:ee96d2be5e94c1d1f8b1172a1d89cca7b635438549bacd9a7ad994f574e12495",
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

None.

---

## 9. Design Research Cross-Check

Status: skipped (ledger-driven single-site fix; the issue itself proposed `--unfixable F401`, and
the ruff semantics it relies on were checked directly).

---

## 10. Documentation

- **Policy**: `none`. No wiki page describes the engine lint pass; the module and `LintConfig`
  docstrings are updated inside M1.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-03 | Claude (`agent:sdd-fix:1910d5a2`) | Initial spec for FEAT-946 resolving `issue:681bedd01be1` |
