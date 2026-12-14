# TASK-6417: Documentation — wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md

**Feature**: FEAT-1025 - SDD autofix confined to the delivery diff
**Spec**: `sdd/specs/sdd-lint-diff-scope.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-6411, TASK-6412, TASK-6413, TASK-6414, TASK-6415, TASK-6416
**Assigned-to**: unassigned
**Parallel**: true
**Parallelism notes**: Documents TASK-6411's new run_bounded input_text, TASK-6412's skipped field/private confinement behavior, TASK-6413's safe run_lint_pass and recovery/deadline contract, TASK-6414's new lint_scope.main/CLI, TASK-6415's hook protocol and TASK-6416's worker/closeout instructions. Reads their completed APIs and command contracts; only writes the existing wiki page.

## Context

Implements spec §3 M4 and its corresponding §4 regressions. Update exactly the docs.policy page using sdd/templates/techwiki-page.md sections, preserving its existing orchestrator content.
The specification is authoritative for byte preservation, ownership, report semantics
and the implementation file allowlist.

## Scope

**Ladder**: R6 · reuses existing orchestrator page `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md:7` · est. 0 code LOC

- Update exactly the docs.policy page using sdd/templates/techwiki-page.md sections, preserving its existing orchestrator content.
- Explain default diff confinement, config precedence/local extends/nested-config working directory, byte-preserving atomic fixes, formatter rejection, scope skips and protected F401.
- Document check/apply command examples, roster-derived policy/shared-worktree lookup, disabled mode, exact exit precedence and reason-code classes. Explain that failure-class skips are not a performed pass even on exit 1.
- Document task-base versus cumulative feature-base ownership, non-ancestor merge-base handling, clean-state requirements, interrupted-journal recovery and deadline behavior. Scope limits (renames/copies/unsupported encodings) are visible skips.
- Explain migration from no-base whole-file fallback and engine-only file opt-in; CLI never widens scope. Retain the distinction between read-only whole-file diagnostics and permission to edit.
- Link public API references for lint, lint_scope and run_bounded with ref: module links; include explicit stdin compatibility and unchanged process lifetime guarantees.

**NOT in scope**: New wiki pages, generated reference files, implementation source, additional tools/dependencies and hypothetical behavior.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` | MODIFY | Operator behavior, CLI migration and API references |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No executable imports are needed; documentation references the verified modules below.

Standard-library imports need no dependency additions. Existing project symbols were
reread during decomposition; dependency-created symbols are explicitly identified below.
Any new private helper import must be verified after its owning dependency lands.

### Existing Signatures to Use

The existing page has frontmatter/title and a unique '## What it does' at :7. sdd/templates/techwiki-page.md requires purpose/API/configuration/examples/gotchas/related sections and module-only ref: links. Existing symbols run_bounded, run_lint_pass, LintConfig and LintReport were verified in M1 contracts; their new behavior comes from TASK-6411–6413. lint_scope.main is created by TASK-6414 and must be reread before documenting. Public reference destinations are ref:parrot.flows.dev_loop.sdd_coder.lint, ref:parrot.sdd.scripts.lint_scope and ref:parrot.flows.dev_loop.procs; do not add symbol suffixes to ref: targets.

Exact existing symbol IDs:

- `sym:packages/ai-parrot/src/parrot/flows/dev_loop/procs.py#run_bounded`
- `sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py#run_lint_pass`
- `sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#LintConfig`
- `sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#LintReport`

### Does NOT Exist

- No second page or public lint service is in docs.policy.
- No existing CLI flag allows file scope; documentation must not invent one.
- The CLI helper is dependency-created, so its final behavior must be verified before writing examples.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/procs.py#run_bounded",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py#run_lint_pass",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#LintConfig",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#LintReport"
  ]
}
```

## Implementation Notes

Use the shared main-checkout venv and prefix worktree tests with
`PYTHONPATH=packages/ai-parrot/src`. Do not run `uv sync` in the worktree.
Use Black for Python formatting only within authorized edits; never use a whole-file
autofix as a validation shortcut. Keep logs under `artifacts/logs/FEAT-1025/`.
No new dependency, public API, package or undeclared file is authorized.
Blueprint gaps are planning instructions; delivered source must contain no placeholders.


## Implementation Blueprint

### Steps (in order)

1. Read the completed APIs and command/report examples from all dependencies — documentation must describe actual behavior.
2. Extend the existing page using techwiki template sections — preserve current orchestrator setup and provide module reference links.
3. Add migration, reason classes and runnable check/apply examples — operators need to distinguish skipped policy from failed execution.
4. Run the declared techwiki checker — exactly the docs.policy page is in scope.

### `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` (MODIFY)

Anchor verified on 2026-12-14 with `grep -Fnx`: 1 occurrence; `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md:7`.

```text
## What it does
```

```text
## Diff-scoped lint
Automated fixes and formatting are confined to the delivery's original diff.
A touched path does not authorize rewriting its untouched lines.

### Public API
- [run_lint_pass](ref:parrot.flows.dev_loop.sdd_coder.lint)
- [Lint command](ref:parrot.sdd.scripts.lint_scope)
- [run_bounded explicit stdin](ref:parrot.flows.dev_loop.procs)

### Configuration and migration
FILL IN: repository config precedence, local extends, nested working directory,
roster settings, protected F401, missing-base refusal and engine-only file scope.

### Usage examples
FILL IN: complete check/apply examples for task and feature ownership; committed
input, repeated --path, --deadline-s 120 and final-HEAD validation.

### Reports and recovery
FILL IN: all policy/failure reason codes and exit precedence, failure on exit 1,
dirty/stale state refusal, per-worktree journal recovery and conservative limits.

### Gotchas
FILL IN: unchanged correctness diagnostics, unsupported files and no fallback.
Use the template's sections within this page; retain existing orchestrator content.
```

**Why**: Operator behavior, CLI migration and API references implements this task's bounded responsibility; retain unrelated content and the spec's safety guarantees.

### FILL IN checklist

- [ ] Fill configuration, migration, command examples and complete reason/exit table.
- [ ] Verify all dependency behavior before documenting; finish template sections and API references.

## Acceptance Criteria

- [ ] Exactly the frontmatter docs.policy page is updated with actual delivered behavior and all requested migration/operator details (AC13).
- [ ] Examples use the shared CLI and correct ownership bases; no CLI file-scope option or broad cleanup is suggested (AC10/AC13).
- [ ] Module reference links, stdin guarantee, policy/failure classes and recovery/deadline limitations are accurate; techwiki validation passes.

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/sdd-lint-diff-scope.spec.md --root .`

## Test Specification

1. Exactly the frontmatter docs.policy page is updated with actual delivered behavior and all requested migration/operator details (AC13).
2. Examples use the shared CLI and correct ownership bases; no CLI file-scope option or broad cleanup is suggested (AC10/AC13).
3. Module reference links, stdin guarantee, policy/failure classes and recovery/deadline limitations are accurate; techwiki validation passes.

Use temporary repositories and controlled tool output for failures; real installed
tools only for the integration cases that require them. Never use provider credentials.
Documentation validation is the declared techwiki command; no new test file is authorized.

## Agent Instructions

1. Work in the FEAT-1025 feature worktree based on `dev`; provision it through
   `parrot sdd worktree ensure` under the sdd-start workflow.
2. Read the spec and confirm dependencies are done in
   `sdd/tasks/index/sdd-lint-diff-scope.json`.
3. Reverify this contract and every dependency-created anchor before editing.
   Update stale contract evidence first; stop on a spec/convention conflict.
4. Implement only the declared files and complete every bounded blueprint gap.
5. Run the Validation Commands and applicable source/asset checks; save evidence.
6. Commit only task-owned implementation files, preserving unrelated staging.
7. Finalize using `parrot sdd task finalize` with real `TaskCompletionEvidence`
   and the exact implementation HEAD. Let it own the Completion Note and move;
   inspect and commit only its returned SDD staged paths. Do not manually move
   this file, fabricate evidence or fall back to legacy close scripts.

## Completion Note


- Task: TASK-6417
- Feature: sdd-lint-diff-scope
- Implementation SHA: 77e668ad09730e81acb6cdb429a0413f1b7412ca
- Closed at (UTC): 2026-12-14T22:25:41+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 143.4s · Tokens: 1857555 in / 6562 out |
