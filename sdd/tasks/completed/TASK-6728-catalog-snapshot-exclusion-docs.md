# TASK-6728: Documentation — Data Catalog

**Feature**: FEAT-1072 — Catalog Snapshot Exclusions
**Spec**: `sdd/specs/catalog-snapshot-exclusions.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S
**Depends-on**: TASK-6726
**Assigned-to**: unassigned

## Context

Implement M3 and AC6 by updating the already published Data Catalog wiki page for the new trusted policy field.

## Scope

**Ladder**: R6 · reuses the policy table at `wiki/tools/data-catalog.md:112` · est. ~0 LOC

- Add one table row and one paragraph as specified in §3 M3 and §10.
- Explain catalog name matching, per-session lazy fetch, ignored source revisions and equal borrower policies. Retain the current page structure from `sdd/templates/techwiki-page.md`.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/tools/data-catalog.md` | MODIFY | Document exclusion configuration and session behavior. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.tools.dataset_manager.catalog_snapshots import DatasetCachePolicy  # verified: packages/ai-parrot/src/parrot/bots/data.py:34
```

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py:30–55`: existing frozen `DatasetCachePolicy`; `exclude_entries` introduced by TASK-6726.
- `packages/ai-parrot/src/parrot/bots/data.py:883–906`: `borrow_catalog_snapshots(self, owner: PandasAgent) -> bool` compares policy equality.
- `wiki/tools/data-catalog.md:112,123–126`: existing policy table and anonymous grant semantics paragraph.

### Does NOT Exist

- No catalog metadata exclusion flag or runtime exclusion method exists.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/tools/data-catalog.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py#DatasetCachePolicy",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent.borrow_catalog_snapshots"
  ]
}
```

## Delegation Contract

```json
{
  "schema_version": 1,
  "task_id": "TASK-6728",
  "spec_path": "sdd/specs/catalog-snapshot-exclusions.spec.md",
  "design_complete": true,
  "targets": [
    {
      "path": "wiki/tools/data-catalog.md",
      "action": "modify",
      "expected_sha256": "82fdc427765e739392395f33cdf301bcb04e55e140609e9465b124f1f983ce71",
      "planned_changes": "Document exclusion configuration and session behavior.",
      "blocks": [
        "impl-1"
      ]
    }
  ],
  "references": [],
  "implementation_blocks": [
    "impl-1"
  ],
  "acceptance_criteria": [
    "AC6: policy table and paragraph cover the field, empty default, trusted catalog names, lazy fetch, source revisions and borrower equality.",
    "Spec-scoped techwiki check passes."
  ],
  "validation_commands": [
    [
      "parrot",
      "sdd",
      "techwiki",
      "check",
      "--spec",
      "sdd/specs/catalog-snapshot-exclusions.spec.md",
      "--root",
      "."
    ]
  ]
}
```

## Implementation Notes

Update the existing page only, preserving its frontmatter and section layout. The documentation consumes the policy field from TASK-6726; adopter behavior is fully specified by the approved spec.

## Implementation Blueprint

### Steps (in order)

1. Add the field to the existing policy table because the default and trusted matching need to be discoverable.
2. Add the paragraph after Anonymous grant semantics to explain the relationship to existing lazy registration and compatibility.
3. Run the spec-scoped techwiki check to verify the required page contract.

### `wiki/tools/data-catalog.md` (MODIFY)

```markdown id=impl-1
<!-- occurrences: 1 (grep -Fc 'Trusted map of catalog `entry_id` to a revision string.' wiki/tools/data-catalog.md, line 112) -->
<!-- INSERT after the source_revisions table row: -->
| `exclude_entries` | `frozenset()` | Trusted set of catalog entry names excluded from shared snapshots. |

<!-- occurrences: 1 (grep -Fc '**Anonymous grant semantics.**' wiki/tools/data-catalog.md, line 123) -->
<!-- INSERT after the complete paragraph, ending with "recomputes to the published fingerprint." -->
**On-demand catalog entries.** Set `exclude_entries` on the trusted `DatasetCachePolicy` (for example,
`DatasetCachePolicy(enabled=True, exclude_entries={"visits"})`) to keep selected entries on the per-session lazy
path. Each session fetches an excluded entry when it first uses it. Use the catalog entry name as declared in the catalog definition. Excluded entries ignore `source_revisions` and do not count as cache hits or misses.
The owner and every borrower must declare equal exclusion sets to share the cache.
```

**Why** — The table and paragraph explain the policy and the behavior of excluded entries using the existing page organization.

### FILL IN checklist

- [ ] Apply the verified inserts with their surrounding context, confirm all tests and acceptance criteria, and resolve any formatting/import-order issues within the declared files.

## Acceptance Criteria

- [ ] AC6: policy table and paragraph cover the field, empty default, trusted catalog names, lazy fetch, source revisions and borrower equality.
- [ ] Spec-scoped techwiki check passes.

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/catalog-snapshot-exclusions.spec.md --root .`

## Test Specification

Run the spec-scoped techwiki check and review the edited page for accuracy against M1/M2.

## Agent Instructions

1. Work in the feature worktree provisioned by `sdd-start`; read the spec and verify dependencies in `sdd/tasks/index/catalog-snapshot-exclusions.json`.
2. Reverify imports, signatures, anchor counts and delegation hashes before implementing. Refresh the contract if required.
3. Mark the task in progress via the SDD workflow, implement the blueprint and run the validation commands. Run `ruff check` on touched Python files.
4. Commit only declared implementation files. Finalize using `parrot sdd task finalize` with actual completion evidence and implementation HEAD.

## Completion Note


- Task: TASK-6728
- Feature: catalog-snapshot-exclusions
- Implementation SHA: e9c97335f2ab92cf85f111b652ff6487e045e25a
- Closed at (UTC): 2026-12-21T22:20:59+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 169s · Tokens: n/a |
