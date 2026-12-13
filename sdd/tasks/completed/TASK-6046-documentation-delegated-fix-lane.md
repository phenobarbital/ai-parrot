# TASK-6046: Documentation — delegated-fix-lane.md, ledger-fix-groups.md, WORKFLOW docs

**Feature**: FEAT-965 — /sdd-brief and /sdd-fix build through sdd-worker + sdd-coder seats
**Spec**: `sdd/specs/sdd-brief-worker-coder.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6042, TASK-6043, TASK-6044, TASK-6045
**Assigned-to**: unassigned

---

## Context

Spec §10 (`docs.policy: required`) and §3 Module 10, AC16. Documents what TASK-6037…6045 built: the `lint`
kind and plan contract v2, the delegated Fast/SDD lanes, the cap, the light profile, the hand-off and the
close-after-merge rule.

---

## Scope

**Ladder**: R7 · reuses `wiki/sdd-tooling/sdd/ledger-fix-groups.md` (frontmatter `title`/`summary`), `docs/sdd/WORKFLOW.md` § Ledger-Driven Fix Lane (`:128`), `sdd/WORKFLOW.md` command table (`:413`) · docs only

- Create `wiki/sdd-tooling/sdd/delegated-fix-lane.md` from `sdd/templates/techwiki-page.md`: how `/sdd-brief` and `/sdd-fix` hand a fix to `sdd-worker` (mini-brief, launch, `fix_max_workers`, light profile, hand-off, close after merge, `--inline`, fallbacks).
- Update `wiki/sdd-tooling/sdd/ledger-fix-groups.md`: plan contract v2 (`execution`, `execution_reason`), the `lint` kind; fix the `planner_version` mention (`:92`).
- Update `docs/sdd/WORKFLOW.md` § Ledger-Driven Fix Lane and `sdd/WORKFLOW.md` (command table row + fix-lane text); regenerate `_assets/sdd/WORKFLOW.md`.
- Add a docs content test to `tests/sdd/test_sdd_fix_docs.py`.

**NOT in scope**: command or agent prompts; `CLAUDE.md`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/sdd-tooling/sdd/delegated-fix-lane.md` | CREATE | new page |
| `wiki/sdd-tooling/sdd/ledger-fix-groups.md` | MODIFY | v2 contract, `lint` |
| `docs/sdd/WORKFLOW.md` | MODIFY | fix-lane section |
| `sdd/WORKFLOW.md` | MODIFY | command table + fix lane |
| `packages/ai-parrot/src/parrot/sdd/_assets/sdd/WORKFLOW.md` | MODIFY | regenerated |
| `tests/sdd/test_sdd_fix_docs.py` | MODIFY | `test_delegated_fix_lane_documented` |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from pathlib import Path   # tests/sdd/test_sdd_fix_docs.py already defines _REPO_ROOT and _TABLES (line 10)
```

### Existing Signatures to Use
| File | Anchor | Line | Count |
|---|---|---|---|
| `docs/sdd/WORKFLOW.md` | ``## Ledger-Driven Fix Lane (`/sdd-fix`)`` | 128 | 1 |
| `sdd/WORKFLOW.md` | ``| `/sdd-fix [issue-id]` | `sdd-fix` |`` | 413 | 1 |
| `wiki/sdd-tooling/sdd/ledger-fix-groups.md` | `planner_version` | 92 | 1 |

- Wiki page frontmatter shape (from `ledger-fix-groups.md:1-4`): `---\ntitle: …\nsummary: …\n---`.
- `tests/sdd/test_sdd_fix_docs.py:14` `test_command_table_lists_sdd_fix`, `:19` `test_workflow_doc_has_fix_lane_section` — keep passing.
- `sdd/WORKFLOW.md` ships to every repository: no monorepo paths (`packages/ai-parrot/...`) or repo-specific text in it — `check_asset_sync.py --check` reports them (C16/C22).

### Does NOT Exist
- ~~`wiki/sdd-tooling/sdd/delegated-fix-lane.md`~~ — created here
- ~~a wiki index entry required per page~~ — `wiki/_index.yaml` does not list `sdd-tooling/sdd/*` pages individually; verify with `parrot sdd techwiki check` rather than editing the index

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/sdd-tooling/sdd/delegated-fix-lane.md", "action": "CREATE"},
    {"path": "wiki/sdd-tooling/sdd/ledger-fix-groups.md", "action": "MODIFY"},
    {"path": "docs/sdd/WORKFLOW.md", "action": "MODIFY"},
    {"path": "sdd/WORKFLOW.md", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/sdd/_assets/sdd/WORKFLOW.md", "action": "MODIFY"},
    {"path": "tests/sdd/test_sdd_fix_docs.py", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Describe only what TASK-6037…6045 shipped; read their merged text first, never the spec's intent alone.
- `docs/sdd/WORKFLOW.md` is loaded into every Claude session: keep the fix-lane section short and point to the wiki page.
- After editing `sdd/WORKFLOW.md`: `python scripts/sdd/check_asset_sync.py --write`; `--check` exits 0.

---

## Implementation Blueprint

### Steps (in order)
1. Write `delegated-fix-lane.md` from `sdd/templates/techwiki-page.md` — *why*: §10 page 1.
2. Update `ledger-fix-groups.md` — *why*: §10 page 2; its `planner_version` line is stale after TASK-6038.
3. Update both WORKFLOW docs; asset sync — *why*: the Fast lane no longer always opens its own PR.
4. Add the docs test.

### `wiki/sdd-tooling/sdd/delegated-fix-lane.md` (CREATE)
```markdown
---
title: Delegated fix lane
summary: How /sdd-brief and /sdd-fix hand a fix to a detached sdd-worker and its sdd-coder seats.
---

# Delegated fix lane (FEAT-965)

## Purpose
<!-- FILL IN: problem (fixes built by the invoking thinking model, unsandboxed) and the outcome -->

## How it works
<!-- FILL IN: /sdd-brief step 12 launch; /sdd-fix execution inline|delegated from plan-fix v2; mini-brief;
     `parrot sdd launch worker <KEY> --tmux --detach`; `parrot sdd launch workers --json` and `fix_max_workers` (default 3) -->

## Review profile
<!-- FILL IN: light vs full rule; Sonnet orchestrator in both -->

## Hand-off and closing
<!-- FILL IN: claim kept, claim_actor + ledger_issues in the brief, /sdd-done dry-run two keys, close after confirmed merge, unclaim on a failed key -->

## Escapes and fallbacks
<!-- FILL IN: --inline, lint kind stays inline, no tmux → inline, launch pending, dead worker recovery -->
```

### `tests/sdd/test_sdd_fix_docs.py` (MODIFY)
```python
# APPEND:
def test_delegated_fix_lane_documented() -> None:
    """FEAT-965: the wiki page exists and the workflow doc points at the delegated lane."""
    page = (_REPO_ROOT / "wiki/sdd-tooling/sdd/delegated-fix-lane.md").read_text(encoding="utf-8")
    workflow = (_REPO_ROOT / "docs/sdd/WORKFLOW.md").read_text(encoding="utf-8")
    # FILL IN: assert "launch worker", "--inline", "fix_max_workers" in page; "delegated-fix-lane" in workflow
```

### FILL IN checklist
- [ ] Five page sections.
- [ ] `ledger-fix-groups.md` v2 + `lint` paragraph.
- [ ] WORKFLOW edits.
- [ ] Docs test.

---

## Acceptance Criteria

- [ ] Both §10 pages exist with frontmatter; `parrot sdd techwiki check --spec sdd/specs/sdd-brief-worker-coder.spec.md --root .` passes (spec AC16).
- [ ] `python scripts/sdd/check_asset_sync.py --check` exits 0 (spec AC15).

---

## Validation Commands

- `pytest tests/sdd/test_sdd_fix_docs.py -q`
- `pytest tests/sdd_scripts/test_check_asset_sync.py -q`

Also run (acceptance, not a registered test runner):
`parrot sdd techwiki check --spec sdd/specs/sdd-brief-worker-coder.spec.md --root .`

---

## Test Specification

See the blueprint test block.

---

## Agent Instructions

1. Work in the feature worktree after TASK-6042…6045 are `done`.
2. Mark `in-progress`, write the docs, run `check_asset_sync.py --write`, run the Validation Commands and the techwiki check, commit only the listed files, close with `parrot sdd task close TASK-6046 sdd-brief-worker-coder verified`, fill in the Completion Note.

---

## Completion Note

Done from a host session (2026-12-05), commit da4c933c2c.

- New page `wiki/sdd-tooling/sdd/delegated-fix-lane.md` (purpose, how it works, review profile, hand-off and closing, escapes and fallbacks). It follows the five sections of the task blueprint, not the generic techwiki template headings; `parrot sdd techwiki check` accepts it.
- `ledger-fix-groups.md`: `planner_version` is now `"2"`; a paragraph explains `execution` / `execution_reason` and the `lint` kind.
- `docs/sdd/WORKFLOW.md`: the fix-lane section says delegation is the default and points at the wiki page; the `/sdd-brief` and `/sdd-fix` command rows mention `--inline`.
- `sdd/WORKFLOW.md`: it has no fix-lane prose, only the command table, so only the `/sdd-fix` row changed; `_assets/sdd/WORKFLOW.md` regenerated.
- The page also notes that coder seats cannot change agent, command, skill, hook or settings files. That comes from commit 34371acbf3 on this branch, not from TASK-6037…6045.
- Validation: 33 passed in the two listed test files; techwiki check prints `Docs: required — ok`; `check_asset_sync.py --check` exits 0.
