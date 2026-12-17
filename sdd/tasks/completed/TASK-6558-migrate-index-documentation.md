# TASK-6558: Documentation — wiki/sdd-tooling/sdd/PLATFORM.md (migrate-index header resolution)

**Feature**: FEAT-1041 — migrate-index honours sdd/config.json and the spec frontmatter
**Spec**: `sdd/specs/scripts-migrate-index-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6557
**Assigned-to**: unassigned
**Discovered-from**: `issue:71ea47b2f634` (ledger, severity major) — "parrot sdd docs migrate-index hardcodes base_branch 'dev' and leaves spec null"

---

## Context

The spec's `docs.policy` is `required`, and its only page is
`wiki/sdd-tooling/sdd/PLATFORM.md`. That page's bullet on `scripts/sdd/migrate_index.py`
(line 293) still describes a plain split. This task rewrites the bullet to describe the
behaviour TASK-6557 delivers (spec Module 2, AC8).

---

## Scope

**Ladder**: R6 · reuses the existing bullet at `wiki/sdd-tooling/sdd/PLATFORM.md:293` · est. 6 LOC

- Rewrite the `scripts/sdd/migrate_index.py` bullet to state:
  - the root: `--root`, else discovered from `--source`; outside a repository, the defaults;
  - the spec: the declared one, else `<slug>.spec.md`, else the single ticket-prefixed
    `<KEY>-<slug>.spec.md`; several matches give a WARN and `null`;
  - the base branch: the spec's declared base, else `sdd/config.json` `base_branch`;
    `_orphans.json` uses the config;
  - `--dry-run`: prints one `PLAN` line per file and writes nothing;
  - an invalid `sdd/config.json` aborts before writing (exit 2);
  - the monolith is still never modified.
- Keep the bullet's markdown style (dash bullet, backticked path, wrapped at about 75 columns).

**NOT in scope**: any other section of `PLATFORM.md`; code or tests (TASK-6557); new wiki pages.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/sdd-tooling/sdd/PLATFORM.md` | MODIFY | Rewrite the migrate_index bullet |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# none — documentation only
```

### Existing Signatures to Use
```text
# wiki/sdd-tooling/sdd/PLATFORM.md:293-295 (the bullet to replace, verbatim)
- `scripts/sdd/migrate_index.py` — one-time split of the legacy
  `.index.json` monolith into per-spec files (the monolith is preserved but
  ignored; unattributable tasks went to `_orphans.json`).
```

### Does NOT Exist
- ~~A dedicated migrate-index wiki page~~: the behaviour is documented only in this bullet. Do
  not create a page.
- ~~A `--config` flag~~ or ~~a `type` resolution~~: the spec rules both out (Non-Goals).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/sdd-tooling/sdd/PLATFORM.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Describe only what TASK-6557 actually implemented. Read its merged code first, and match the
  PLAN line format and the WARN text exactly.
- The page is user-facing: one paragraph-sized bullet, no code dumps.

---

## Implementation Blueprint

### Steps (in order)
1. Read the final `migrate_index.py` from TASK-6557. *Why*: the page must match the shipped
   behaviour, not the plan.
2. Replace the three-line bullet at `PLATFORM.md:293-295`. *Why*: AC8.
3. Run the Validation Commands and the techwiki check in Test Specification. *Why*: the docs
   policy is `required`.

### `wiki/sdd-tooling/sdd/PLATFORM.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -c -- '- `scripts/sdd/migrate_index.py` — one-time split of the legacy' wiki/sdd-tooling/sdd/PLATFORM.md) -->
<!-- REPLACE the bullet at PLATFORM.md:293-295 with: -->
- `scripts/sdd/migrate_index.py` (`parrot sdd docs migrate-index`) — one-time split of the
  legacy `.index.json` monolith into per-spec files (the monolith is never modified;
  unattributable tasks go to `_orphans.json`). <!-- FILL IN: 3–5 more wrapped lines on header
  resolution — root (`--root`, else found from `--source`; outside a repository the defaults),
  `spec` (declared → `<slug>.spec.md` → single `<KEY>-<slug>.spec.md`; several → WARN + null),
  `base_branch` (spec frontmatter → `sdd/config.json`; orphans → config), `--dry-run` PLAN lines,
  invalid config → exit 2 before writing — bounded by AC8 and TASK-6557's code -->
```
**Why**: one bullet keeps the page's list structure. The FILL IN is bounded by the shipped
code, so the text cannot describe behaviour that does not exist.

### FILL IN checklist
- [ ] `PLATFORM.md` bullet — header resolution and `--dry-run`; bounded by AC8 and TASK-6557's final code

---

## Acceptance Criteria

- [ ] The bullet at `PLATFORM.md:293` describes the root, spec and base-branch resolution, the
      orphans base, the `--dry-run` PLAN lines and the invalid-config exit (spec AC8).
- [ ] `parrot sdd techwiki check --spec sdd/specs/scripts-migrate-index-fixes.spec.md --root .`
      reports the page present.
- [ ] No other line of `PLATFORM.md` changes.

## Validation Commands

- `pytest tests/sdd_scripts/test_migrate_index.py -q`

---

## Test Specification

Run the documentation check separately from pytest:
`parrot sdd techwiki check --spec sdd/specs/scripts-migrate-index-fixes.spec.md --root .`.
Confirm that the PLAN line format and the WARN text in the bullet match the code.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug scripts-migrate-index-fixes --feature-id FEAT-1041`).
2. Confirm TASK-6557 is `done` in `sdd/tasks/index/scripts-migrate-index-fixes.json`.
3. Set this task `in-progress` and commit only the index file.
4. Edit only `wiki/sdd-tooling/sdd/PLATFORM.md`; commit only that file.
5. Close with `parrot sdd task close TASK-6558 scripts-migrate-index-fixes verified`, fill the Completion Note, commit the SDD state.

---

## Completion Note


- Task: TASK-6558
- Feature: scripts-migrate-index-fixes
- Implementation SHA: 35a7a97f023fe31de8f69b7fcce3765c26019aa5
- Closed at (UTC): 2026-12-17T14:44:17+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: mistral · Backend: nova · Model: mistral.devstral-2-123b · Attempts: 1 · Duration: 64.5s · Tokens: 389773 in / 1237 out |
