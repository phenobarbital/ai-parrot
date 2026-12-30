# TASK-6476: Documentation — ledger-outbox, delegated-fix-lane and ledger-fix-groups

**Feature**: FEAT-1031 — Reliable Ledger Issue Closure and Claim Recovery
**Spec**: `sdd/specs/ledger-issue-closure-reliability.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (under 2h)
**Depends-on**: TASK-6467, TASK-6468, TASK-6469, TASK-6470, TASK-6471, TASK-6472, TASK-6473, TASK-6474, TASK-6475
**Assigned-to**: unassigned

## Context

Implement the bounded deliverable for spec §2–§4, modules M6. The incident involved claims remaining assigned after work completed; correctness requires explicit evidence, integration proof and safe ownership transitions.

## Scope

**Ladder**: R2 · reuses Existing fix/done/brief/worker workflows; verified: `.claude/commands/sdd-done.md:6` and §6 edit sites · serves G6, AC22–AC24 · est. 100 LOC for M6 (shared across its subtasks).

- Update exactly the three docs.pages entries using the technical-wiki page template.
- Describe the implemented public APIs, evidence schema, nine CLI actions, limits, ownership guards and recovery outcomes.
- Use the validated workflow/wheel examples and document mixed-version host limitations without claiming distributed leases.

**NOT in scope**: any file outside the table, undeclared public APIs, dependencies, scheduler/TTL services, automatic source merges, or live ledger reconciliation.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/sdd-tooling/sdd/ledger-outbox.md` | MODIFY | Scoped update described in its blueprint |
| `wiki/sdd-tooling/sdd/ledger-fix-groups.md` | MODIFY | Scoped update described in its blueprint |
| `wiki/sdd-tooling/sdd/delegated-fix-lane.md` | MODIFY | Scoped update described in its blueprint |

## Codebase Contract (Anti-Hallucination)

Verified at `63075efdea7500ce75d87479afccf47b423aad55`; signatures, anchors and their line numbers re-verified on 2026-12-30 at `adab4527eb746ffc4eca9d1e5302fbd7941a8245`. Base-file anchors were re-read and counted with exact full-line matches. Dependency-created files are explicitly marked below: verify their produced interfaces/anchors after dependencies land; they are not claimed to exist at the base.

### Verified Imports

```python
# No Python imports: documentation links refer to the modules produced by the dependencies.
```

Imports from modules this task creates are test imports and become available during this task. Dependency module imports are supplied by the named dependencies; all other referenced project symbols below were read from current source. Standard library, pytest and Pydantic are already available; no dependency addition is permitted.

### Existing Signatures to Use

No runtime symbols are imported. Existing document anchors and template usage are specified per file below.

### Does NOT Exist

- No automatic scheduler, TTL release, remote-only recovery or v1 pin-retention cleanup exists.
- Preparation and a successful PR creation are not closure; unknown activity is not a stale-claim proof.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/sdd-tooling/sdd/ledger-outbox.md",
      "action": "MODIFY"
    },
    {
      "path": "wiki/sdd-tooling/sdd/ledger-fix-groups.md",
      "action": "MODIFY"
    },
    {
      "path": "wiki/sdd-tooling/sdd/delegated-fix-lane.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Notes

Describe the ignored inline index and its lifetime in ledger-fix-groups, the signed-HEAD sequence
and re-attestation in ledger-outbox, and voluntary Cancel with `--owner-binding FILE` in delegated-fix-lane.
Contrast this with inactive-owner recovery and the explicit reviewed-orphan mode. Include refusal and retry
examples from TASK-6475. Never suggest signing by a worker or using an actor string as release authority.

TASK-6467 supplies documented resolution/claim models (packages/ai-parrot/src/parrot/knowledge/wiki/ledger/resolution_models.py); TASK-6468 supplies documented assertion/evidence APIs (packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py); TASK-6469 supplies documented durable storage (packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py); TASK-6470 supplies documented guarded LedgerService transitions (packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py); TASK-6471 supplies documented confirmation/retry APIs (packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py); TASK-6472 supplies documented closure CLI flags/exits (packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py); TASK-6473 supplies documented claim recovery APIs (packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py); TASK-6474 supplies documented host workflow sequences (.claude/commands/sdd-done.md); TASK-6475 supplies the tested examples/fixtures consumed by Usage Examples (packages/ai-parrot/tests/sdd/test_issue_closure_workflows.py and packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py)



Use the shared activated environment and `PYTHONPATH=packages/ai-parrot/src` in the feature worktree. Do not run uv sync there. Async I/O must remain nonblocking; preserve project logging, Pydantic and formatting conventions. Use only temporary repositories/ledgers in tests; store validation logs under `artifacts/logs/FEAT-1031/`. Runtime edits must contain no blueprint placeholders.

## Implementation Blueprint

### Steps (in order)

1. Read the implemented dependency APIs and tested examples — documentation must describe actual behavior.
2. Update the three existing pages with the template sections and valid reference links — no additional pages are needed.
3. Run the spec-scoped technical wiki checker — invalid frontmatter, references and missing required pages must be corrected.

### `wiki/sdd-tooling/sdd/ledger-outbox.md` (MODIFY)

```markdown
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `# Ledger outbox (FEAT-758)` (verified: wiki/sdd-tooling/sdd/ledger-outbox.md:5)
Preserve valid frontmatter and the existing page title; follow sdd/templates/techwiki-page.md.
## Purpose
# FILL IN: Explain prepared closure intentions versus completed-event outbox batches, durable manifests/evidence/pins, receipt phases, bounded retry after worktree deletion, independent event delivery/Jira outcomes, retained refs and disk usage.
## Public API
# FILL IN: link applicable symbols using ref:parrot.knowledge.wiki.ledger.resolution_models,
# ref:parrot.knowledge.wiki.ledger.closure_store, ref:parrot.sdd.scripts.issue_closure,
# ref:parrot.sdd.scripts.issue_claims and ref:parrot.sdd.scripts.close_resolved_issues.
## Configuration & Parameters
# FILL IN: only implemented schema, paths, flags, limits and exit codes; AC17, AC24.
## Usage Examples
# FILL IN: adapt the command examples exercised by the workflow regression and wheel suite.
## Gotchas
# FILL IN: partial evidence, unknown activity, stale ownership, mixed-version readers and pending delivery.
## Related
# FILL IN: link sibling wiki pages; outside-wiki sources use commit-pinned URLs.
```

**Why**: Document the implemented behavior and its conservative limits, using the required template without changing unrelated pages.

### `wiki/sdd-tooling/sdd/ledger-fix-groups.md` (MODIFY)

```markdown
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `# Ledger issue and fix-group identifiers (FEAT-934)` (verified: wiki/sdd-tooling/sdd/ledger-fix-groups.md:6)
Preserve valid frontmatter and the existing page title; follow sdd/templates/techwiki-page.md.
## Purpose
# FILL IN: Explain association versus fixing execution, index-only follow-ups, explicit resolved/partial/deferred assertions, report/exit meanings, legacy missing evidence, coordinated host upgrades and per-issue recovery.
## Public API
# FILL IN: link applicable symbols using ref:parrot.knowledge.wiki.ledger.resolution_models,
# ref:parrot.knowledge.wiki.ledger.closure_store, ref:parrot.sdd.scripts.issue_closure,
# ref:parrot.sdd.scripts.issue_claims and ref:parrot.sdd.scripts.close_resolved_issues.
## Configuration & Parameters
# FILL IN: only implemented schema, paths, flags, limits and exit codes; AC17, AC24.
## Usage Examples
# FILL IN: adapt the command examples exercised by the workflow regression and wheel suite.
## Gotchas
# FILL IN: partial evidence, unknown activity, stale ownership, mixed-version readers and pending delivery.
## Related
# FILL IN: link sibling wiki pages; outside-wiki sources use commit-pinned URLs.
```

**Why**: Document the implemented behavior and its conservative limits, using the required template without changing unrelated pages.

### `wiki/sdd-tooling/sdd/delegated-fix-lane.md` (MODIFY)

```markdown
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `# Delegated fix lane (FEAT-965)` (verified: wiki/sdd-tooling/sdd/delegated-fix-lane.md:6)
Preserve valid frontmatter and the existing page title; follow sdd/templates/techwiki-page.md.
## Purpose
# FILL IN: Explain revision-bound host/process/pane bindings, launch_pending and successful handoff, inline/brief/feature parity, guarded release, unknown observations, and explicit reviewed-orphan limits.
## Public API
# FILL IN: link applicable symbols using ref:parrot.knowledge.wiki.ledger.resolution_models,
# ref:parrot.knowledge.wiki.ledger.closure_store, ref:parrot.sdd.scripts.issue_closure,
# ref:parrot.sdd.scripts.issue_claims and ref:parrot.sdd.scripts.close_resolved_issues.
## Configuration & Parameters
# FILL IN: only implemented schema, paths, flags, limits and exit codes; AC17, AC24.
## Usage Examples
# FILL IN: adapt the command examples exercised by the workflow regression and wheel suite.
## Gotchas
# FILL IN: partial evidence, unknown activity, stale ownership, mixed-version readers and pending delivery.
## Related
# FILL IN: link sibling wiki pages; outside-wiki sources use commit-pinned URLs.
```

**Why**: Document the implemented behavior and its conservative limits, using the required template without changing unrelated pages.

### FILL IN checklist

- [ ] `wiki/sdd-tooling/sdd/ledger-outbox.md` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `wiki/sdd-tooling/sdd/ledger-fix-groups.md` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `wiki/sdd-tooling/sdd/delegated-fix-lane.md` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.

**Added after code review:** Document `supersede` and the closeout ownership rule (ten actions, not nine): a claimed
issue needs a claim binding for the index `feature_id`; unbound claims, including older ones, are refused.

## Acceptance Criteria

Covers: AC17, AC24

- [ ] AC24: exactly the three required pages cover all declared documented modules and contain usable examples.
- [ ] AC17–AC23: phases/exits, explicit assertions, pending operations, conservative recovery and advisory Jira are accurately explained.
- [ ] Coordinated upgrades are explicit; no TTL/distributed-lease guarantee is implied.
- [ ] The spec-scoped techwiki check passes; no template placeholders remain.
- [ ] Document the signed-history, inline and owner-withdrawal examples and their failure outcomes.
- [ ] Targeted validation passes; modified Python meets black/ruff project gates and no out-of-scope change remains.

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/ledger-issue-closure-reliability.spec.md --root .`

## Test Specification

Run the declared existing checker/smoke suite and verify each changed document against the acceptance criteria. The feature contract is cached once in the per-spec index; do not substitute the entire feature suite for this task's targeted commands. No production issue, active process or real provider request may be used as a fixture.

## Agent Instructions

1. Provision/reuse the feature worktree with `parrot sdd worktree ensure --slug ledger-issue-closure-reliability --feature-id FEAT-1031`; implement there.
2. Read the spec and verify dependencies are done in `sdd/tasks/index/ledger-issue-closure-reliability.json`.
3. Recheck the contract and attachment anchors before edits; stop on drift rather than inventing an API.
4. Implement only declared files, complete the bounded blueprint gaps, and run the Validation Commands.
5. Commit scoped implementation and finalize with `parrot sdd task finalize`, real TaskCompletionEvidence and the exact implementation HEAD. The finalizer owns the Completion Note and active-to-completed move; never manually stamp done or move this file.
6. Report pending host actions; no worker-side ledger publication or merge confirmation.

## Completion Note

- Task: TASK-6476
- Feature: ledger-issue-closure-reliability
- Implementation SHA: 85454c320c0cd0caefa9b9c2bc9e6464bac64e11
- Closed at (UTC): 2026-12-30T14:32:42+00:00
- Fix commits: 85454c320c0cd0caefa9b9c2bc9e6464bac64e11

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-6.1-terra · Backend: codex · Model: gpt-6.1-terra · Attempts: 1 · Duration: 197s · Tokens: n/a |
