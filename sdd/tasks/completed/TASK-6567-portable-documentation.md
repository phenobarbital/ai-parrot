# TASK-6567: Documentation — wiki/operations/install/global-runtime.md (project-venv default)

**Feature**: FEAT-1043 — SDD installs that work in repositories other than ai-parrot
**Spec**: `sdd/specs/sdd-installer-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6562
**Assigned-to**: unassigned
**Discovered-from**: `issue:3d50af5f92cb` (ledger, severity major) — "Repo-only installs bake the installer's absolute .venv path into committed agent and Codex files by default"

---

## Context

The spec's `docs.policy` is `required`, and its only page is
`wiki/operations/install/global-runtime.md`. The section "Committable host config:
`--portable`" (:212) explains `--portable`, but not the new default when an installer runs
from the repository's own venv. This task covers spec Module 6 (AC9).

---

## Scope

**Ladder**: R6 · reuses the section at `wiki/operations/install/global-runtime.md:212` · est. 6 LOC

- Add a short paragraph to that section stating:
  - the rung order: explicit → sticky → launcher → project venv → baked;
  - from the repository's own venv (a repo-only install) the hosts write the bare,
    committable form;
  - sessions must then start with that venv active;
  - an install that is already baked stays baked until `--portable`;
  - the new baked note.

**NOT in scope**: other sections or pages; code (TASK-6562).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/operations/install/global-runtime.md` | MODIFY | Paragraph in the `--portable` section |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# none — documentation only
```

### Existing Signatures to Use
```text
wiki/operations/install/global-runtime.md:212  ## Committable host config: `--portable`
  :214-218 <!-- verify: flag=… install:--portable --> markers — keep them untouched
```

### Does NOT Exist
- ~~A `--project-venv` flag~~: the rung is automatic; there is no new flag.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/operations/install/global-runtime.md", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Read TASK-6562's merged `portability.py` (the rung, the reason name and the note text).
   *Why*: the page must match the code.
2. Add the paragraph after the existing command examples in the section, leaving the
   `<!-- verify: … -->` markers untouched. *Why*: AC9.
3. Run the Validation Commands and the techwiki check.

### `wiki/operations/install/global-runtime.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -cF '## Committable host config: `--portable`' wiki/operations/install/global-runtime.md) -->
<!-- FILL IN: one paragraph inside that section, after its command block, covering the five points of Scope — bounded by AC9 and TASK-6562's code -->
```

### FILL IN checklist
- [ ] the paragraph; bounded by AC9

---

## Acceptance Criteria

- [ ] Spec AC9 holds.
- [ ] `parrot sdd techwiki check --spec sdd/specs/sdd-installer-fixes.spec.md --root .` reports the page present.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_portable_mode_parity.py -q`

---

## Test Specification

Run `parrot sdd techwiki check --spec sdd/specs/sdd-installer-fixes.spec.md --root .` separately.

---

## Agent Instructions

1. Work in the feature worktree; confirm TASK-6562 is `done`.
2. Edit only the page; commit only that file; close with `parrot sdd task close TASK-6567 sdd-installer-fixes verified`.

---

## Completion Note


- Task: TASK-6567
- Feature: sdd-installer-fixes
- Implementation SHA: 4f6e12ab648f8aabcab3e206bd7a088f6e26d0a9
- Closed at (UTC): 2026-12-17T14:51:20+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| notes | Docs-only task. techwiki check: Docs required — ok. Merge-tier validation exit 0 (all targets cached green; no pytest invocations applicable). |
| seat_summary | Seat: qwen · Backend: nova · Model: qwen.qwen3-coder-480b-a35b-instruct · Attempts: 1 · Duration: 58.5s · Tokens: 600929 in / 1791 out |
