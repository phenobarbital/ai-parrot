# TASK-6908: Documentation — wiki/sdd-tooling/sdd/private-research.md

**Feature**: FEAT-1096 - Private SDD research
**Spec**: `sdd/specs/private-sdd-research.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-6888, TASK-6893, TASK-6892, TASK-6898, TASK-6899, TASK-6900, TASK-6901, TASK-6902, TASK-6897
**Assigned-to**: unassigned

## Context

Operators need one guide covering private storage, enforcement and response. The wiki index already lists the sdd-tooling section.

## Scope

**Ladder**: R7 · reuses `load_secrets` and `published_lines` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/check_secret_leaks.py:82` and `packages/ai-parrot/src/parrot/sdd/scripts/check_secret_leaks.py:130`. Does NOT Exist `check_sdd_privacy` (query: `git grep -n check_sdd_privacy -- packages scripts .github`) · est. ~190 LOC

- Write the private research operator guide.

**NOT in scope** — Changes beyond the declared files, new dependencies, migration of operator data or history rewrites.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/sdd-tooling/sdd/private-research.md` | CREATE | Write the private research operator guide |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No new imports. Retain the existing file format and dependencies.

### Existing Signatures to Use

Use the exact text anchors and line numbers below. No Python API changes.

### Does NOT Exist

- No tracked terms list, encryption service, automatic scratch pruner or research-root CLI is provided.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/sdd-tooling/sdd/private-research.md",
      "action": "CREATE"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Notes

TASK-6888 defines research_root and research_dirs. TASK-6893 defines the current consultation layout. TASK-6892 enforces prune behavior. TASK-6898 provides published_patches and added_lines. TASK-6899 creates PrivacyFinding, load_terms, forbidden_paths, scan_lines and main. TASK-6900 registers the public CLI. TASK-6901 adds render_privacy_block and installation behavior. TASK-6902 defines the CI base and secret policy. TASK-6897 ships the revised flow instructions.

Use synthetic inputs in temporary repositories. Keep private data out of output, fixtures and commits.

## Implementation Blueprint

### Steps (in order)

1. Use sdd/templates/techwiki-page.md to create a single page in the existing section so no new navigation key is required.
2. Explain how to choose storage, keep documents self-contained and recover from publication. Use only synthetic examples.
3. Check the page with the spec-scoped techwiki command and verify the API link resolves to the defining module.

### `wiki/sdd-tooling/sdd/private-research.md` (CREATE)

```text
---
title: Private SDD research
summary: Choose where to keep evidence and check public SDD changes before publication.
---

# Private SDD research

## Purpose

# FILL IN: AC15 explain shared primary evidence and disposable current-checkout
# scratch. Include isolated consultation runs, collision handling, resume, intake
# pruning, operator cleanup, the absence of encryption, and the requirement to restate sanitized facts.

## Public API

- [PrivacyFinding and the privacy checks](ref:parrot.sdd.scripts.check_sdd_privacy)

## Configuration & Parameters

# FILL IN: AC15 explain per-clone hooks, ignored local terms, line syntax, environment
# precedence, empty fork secrets, credential scope, allowed domains and generated exports.
# Name .parrot/private-terms.txt and SDD_PRIVATE_TERMS. Never show real terms.
# Explain the primary .parrot/research/ root and disposable checkout-local scratch.

## Usage Examples

    parrot sdd hooks install
    parrot sdd closeout check-privacy --staged
    parrot sdd closeout check-privacy --base origin/dev
    parrot sdd hooks install --uninstall

## Gotchas

# FILL IN: AC15 explain exits 0, 1 and 2, per-commit and final path checks, plumbing
# bypass and the limits of Git exclusion. CI detects after publication. Rotate any
# exposed credential, remove the text and decide separately about published history.
# Before a push remove the leak from every affected commit. A revert alone is insufficient.

## Related

- [Expert consultation](expert-consult.md)
```

**Why** — This page belongs to the existing sdd-tooling section in wiki/_index.yaml line 39. Replace authoring notes with final prose.

### FILL IN checklist

- [ ] `private-research.md` — Write the private research operator guide. Check AC15, AC17 as applicable.

## Acceptance Criteria

Covers: AC15, AC17

- [ ] The page covers storage lifetimes, cleanup, per-run isolation, self-contained documents, guard configuration and response.
- [ ] All examples are synthetic. The page links to the correct API module and passes the documentation check.

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/private-sdd-research.spec.md --root .`

## Test Specification

Check the page with the spec-scoped techwiki command and verify the API link resolves to the defining module. Run the listed checks and record the result, including any environmental skip.

## Agent Instructions

1. Use the FEAT-1096 worktree on `feat-FEAT-1096-private-sdd-research`. Read the spec, confirm prerequisites in `sdd/tasks/index/private-sdd-research.json` and recheck anchors.
2. Follow `sdd-start` for status transitions. Complete the blueprint within the table and resolve every marked decision.
3. Validate before committing only the listed implementation paths. Use `parrot sdd task finalize` with the implementation HEAD and evidence for closeout.

## Completion Note

- Task: TASK-6908
- Feature: private-sdd-research
- Implementation SHA: bb5471267a75c69c53e03913a04de29a916d7793
- Closed at (UTC): 2026-12-30T11:12:42+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| verification | Checked the privacy module, term and credential handling, retention, recovery and the reference link. Spec-scoped techwiki check passed. |
