# TASK-5864: Documentation — wiki/sdd-tooling/sdd/ledger-fix-groups.md

**Feature**: FEAT-934 — Ledger Issue Group Visibility
**Spec**: `sdd/specs/featgroup-ledger-issue.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-5860, TASK-5861, TASK-5862, TASK-5863
**Assigned-to**: unassigned

## Context

Implement spec §3 M5 and §10 docs.policy=required. Deliver exactly one operator page describing all three identifiers and safe use of a copied fixgroup selector.

## Scope

- Create the listed wiki page using `sdd/templates/techwiki-page.md` frontmatter and sections.
- Explain issue identity, source-feature provenance and computed open-pool grouping separately.
- Show a listing example and copy-to-fix workflow; explain hidden members, changing membership, non-open nulls and unknown provenance.
- Document source task/review ownership and ambiguity, preserved local/remote JSON envelopes, and per-issue claim/evidence behavior.
- Run the mandatory techwiki content check, the documented service-listing regressions, and the exact rendering regression after prerequisites land.

**NOT in scope**: implementation, new docs pages/index entries, remote fix execution, claims or publishing generated documentation.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/sdd-tooling/sdd/ledger-fix-groups.md` | CREATE | Operator guide for identifiers, filtering and whole-group fixes |

## Codebase Contract (Anti-Hallucination)

Reverified on 2026-12-02 against `b902eb1cf35f4fc93c3051bd958a191b90e8ac4d`. Existing anchors and counts were
checked from source; predecessor-created imports are explicitly labeled below.

### Verified Imports

```python
# Documentation only; no Python imports are introduced.
```

### Existing Signatures to Use

- Documentation template `sdd/templates/techwiki-page.md:1` requires YAML title/summary and Purpose, Public API, Configuration & Parameters, Usage Examples, Gotchas and Related sections.
- Existing `LedgerService.list_issues` is at `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py:313`; TASK-5861 supplies its new metadata/provenance semantics.
- Existing `op_ledger_list` is at `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/operations.py:151`; TASK-5862 supplies its shared text/data result.
- TASK-5860 creates `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/listing.py` and `packages/ai-parrot/tests/knowledge/wiki/test_ledger_listing.py::test_render_issue_listing`. Verify these landed symbols before writing ref: links.
- TASK-5863 publishes the exact `$sdd-fix fixgroup:<12 lowercase hex>` contract in `.agents/skills/sdd-fix/SKILL.md`.
- Existing related page `wiki/sdd-tooling/sdd/ledger-outbox.md` documents ledger delivery; it does not describe this new selector.

### Does NOT Exist

The new wiki page before this task; a source FEAT ID fix selector; stable historical group IDs; support for remote fix execution.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/sdd-tooling/sdd/ledger-fix-groups.md",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py#LedgerService.list_issues",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/operations.py#op_ledger_list"
  ]
}
```

## Implementation Notes

- Follow spec §2 and the task's acceptance criteria; preserve the fixed signatures and file ownership.
- Use only existing dependencies. Python changes use strict type hints, Google-style docstrings, black and ruff.
- Blueprint gaps are planning instructions only: remove every FILL IN and unimplemented stub from completed files.
- Parallelism: Documents enrich_issue_listing/render_issue_listing and their exact-output test from TASK-5860, list_issues ownership/null semantics from TASK-5861, local/remote output from TASK-5862, and the copy-to-fix workflow shipped by TASK-5863. Owns only the new wiki page and runs after all documented behavior lands.
- No Delegation Contract is emitted: implementation and test bodies remain bounded blueprint work for the normal implementer.
- Keep validation logs in `artifacts/logs/FEAT-934/TASK-5864/`; do not commit logs.

## Implementation Blueprint

### Steps (in order)

1. Read the landed functions and host workflow — because docs must describe delivered behavior rather than only the original plan.
2. Write one template-shaped page with complete examples and provenance/null rules — because the copyable identifiers have different meanings.
3. Run the documented service-listing regressions, exact rendering regression and mandatory techwiki content check, then inspect the examples — because a zero-exit informational docs check alone does not prove factual correctness.

### `wiki/sdd-tooling/sdd/ledger-fix-groups.md` (CREATE)

````markdown
---
title: Ledger issue and fix-group identifiers
summary: Find issue IDs, source feature IDs and copyable groups in ledger listings.
---

# Ledger issue and fix-group identifiers

## Purpose

<!-- FILL IN: explain the three identifiers and their distinct roles; AC1. -->

## Public API

- [enrich_issue_listing](ref:parrot.knowledge.wiki.ledger.listing.enrich_issue_listing)
- [render_issue_listing](ref:parrot.knowledge.wiki.ledger.listing.render_issue_listing)
- [LedgerService.list_issues](ref:parrot.knowledge.wiki.ledger.service.LedgerService.list_issues)
- [op_ledger_list](ref:parrot.knowledge.wiki.ledger.operations.op_ledger_list)

## Configuration & Parameters

<!-- FILL IN: existing list filters, default statuses and --json; no new setting. -->

## Usage Examples

<!-- FILL IN: complete illustrative listing, wikitoolkit ledger list invocation,
then separately a host-workflow invocation using a copied full fixgroup ID.
Clearly label sample IDs; do not claim they are real current ledger issues. -->

## Gotchas

<!-- FILL IN: full open-pool identity before display filtering, hidden open members,
membership-change/stale ID behavior, claimed/terminal group=-, unknown feature=-,
task/review ownership, local versus raw remote JSON, forbidden group-target flags,
per-issue claims/evidence, and no remote fix execution. -->

## Related

- [Ledger outbox](ledger-outbox.md) — delivery of recorded ledger events.

````

**Why**: This single page follows the techwiki template and documents the shipped symbols. Do not invent a second grouping model or include implementation scaffolding in the completed prose.

### FILL IN checklist

- [ ] Three-identifier explanations and provenance (AC1).
- [ ] Copyable examples validated against landed output/workflow (AC2).
- [ ] Filtering, stale IDs, nulls and local/remote caveats (AC3).
- [ ] Complete prose, links, techwiki check and exact-rendering regression (AC4).

## Acceptance Criteria

- [ ] AC1: The one declared page has title/summary frontmatter and explains issue, fixgroup and source FEAT IDs accurately.
- [ ] AC2: Examples show complete IDs and whole-group selection; feature IDs are explicitly provenance, not selectors.
- [ ] AC3: Page covers hidden members, stale membership IDs, non-open/unknown nulls, task ownership, preserved JSON envelopes and individual claims/evidence.
- [ ] AC4: All prose placeholders are replaced; ref links point to delivered symbols; the mandatory docs check reports this page present/nonempty/titled and the documented rendering regression passes.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_ledger_list_issues.py -q`

## Test Specification

Documentation-only task: the registered pytest operand verifies the service listing's documented status/filter/provenance behavior, extended by TASK-5861; it is not a substitute for checking this page's content. This is the narrow existing feature test file relevant to this page, not the spec-wide test suite. Run the separate mandatory techwiki command, require this page to be reported present/nonempty/titled, and manually compare example text/flags with the delivered functions and workflow. No new test file or production edits are authorized.

### Mandatory documentation validation

Run `parrot sdd techwiki check --spec sdd/specs/featgroup-ledger-issue.spec.md --root .` from the implementation worktree. This content check is required even though it is informational and not a registered test-runner command. Keep it outside the runner-only Validation Commands section. Treat warnings naming this page as unfinished work.

Also run `pytest packages/ai-parrot/tests/knowledge/wiki/test_ledger_listing.py::test_render_issue_listing -q` after TASK-5860 lands; this prerequisite-created test verifies the exact output used in the page examples. The runner-only section uses an already-existing feature test file so graph validation does not mistake a predecessor-owned, not-yet-created test for an undeclared file.

## Agent Instructions

1. Work in the feature worktree provisioned by `parrot sdd worktree ensure --slug featgroup-ledger-issue --feature-id FEAT-934`; do not implement on dev.
2. Read the spec and confirm dependencies are done in `sdd/tasks/index/featgroup-ledger-issue.json`.
3. Reverify existing anchors and predecessor-created imports before editing. Report scope/contract drift before expanding files.
4. Implement only declared targets from the blueprints; preserve unrelated changes.
5. Activate the shared environment and set `PYTHONPATH=packages/ai-parrot/src` when testing from a worktree so imports resolve to that branch.
6. Run the Validation Commands and the task's additional content/asset checks; apply black and ruff to changed Python files.
7. Commit only task implementation files. Complete via `parrot sdd task finalize` with real TaskCompletionEvidence and the exact implementation HEAD.
8. Let finalization own the Completion Note and active-to-completed move; inspect and commit the resulting SDD state. Never manually move this task or use legacy close_task.sh.

## Completion Note


- Task: TASK-5864
- Feature: featgroup-ledger-issue
- Implementation SHA: d6d62b87abb0688142d64916ef64c438ad9b49b3
- Closed at (UTC): 2026-12-02T21:59:52+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| deviation_refs | ref: links name modules (listing, service, operations, fix_planner) with the symbols in the link text; no wiki page links a function-level ref |
| deviation_title | frontmatter title 'Ledger issue and fix group identifiers' (no hyphen): techwiki page_name() rejects a literal hyphen and would drop every authored page |
| merge_tier | green (execution 9b18ace8, all 11 targets cached green) |
| seat_summary | Seat: host (Claude Opus 5.5) · Backend: native · Model: claude-opus-5-5 · Attempts: 1 · Duration: n/a · Tokens: n/a |
| task_tests | test_ledger_list_issues.py + test_render_issue_listing: 8 passed |
| techwiki_bundle_strict_dry_run | exit 0, authored 319 (includes this page), dangling 0, collisions 0 |
| techwiki_check | Docs: required — ok |
