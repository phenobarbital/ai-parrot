# TASK-6386: Documentation — scoped cyclomatic metric in the sdd-coder orchestrator page

**Feature**: FEAT-1017 — sdd-coder cyclomatic metric scoped to the task's contract symbols
**Spec**: `sdd/specs/sdd-coder-complexity-collectors-fixes-2.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6385
**Assigned-to**: unassigned
**Discovered-from**: `issue:6283a59cac5d`

---

## Context

Spec §10 requires the orchestrator wiki page to describe the cyclomatic signal as TASK-6385
implements it. The scoring table today says `Ruff C901 from MODIFY files only`, which no longer
tells the whole story.

---

## Scope

**Ladder**: R6 · reuses the existing scoring table (`wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md:304`) · est. 8 LOC

- Update the Notes cell of the cyclomatic row in the "Scoring system" table.
- Add one short paragraph directly below the "Hard triggers for complex classification" list
  explaining the scope rule, the fallback and the audit fields.

**NOT in scope**: any other section of the page; any other wiki page; thresholds; Python files.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` | MODIFY | Cyclomatic row and one explanatory paragraph |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# none — documentation only
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py
async def _collect_ruff_cyclomatic(worktree, contract, policy, semaphore)   # line 350
# after TASK-6385 its details dict holds:
#   "cyclomatic_values"   — the C901 values that were counted
#   "cyclomatic_file_max" — maximum over every function of every MODIFY file
#   "cyclomatic_scope"    — {path: "symbols" | "file"}
```

Page text today (`wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md`):
- line 304: `| Max existing cyclomatic complexity (C901) | 0–10 | 11–20 | ≥21 | Ruff C901 from MODIFY files only |`
- line 311: `**Hard triggers for complex classification** (any of):` followed by four bullets (lines 312-315)

### Does NOT Exist
- ~~a `cyclomatic_scope` policy setting~~ — the scope rule is not configurable
- ~~a changed threshold~~ — the 0–10 / 11–20 / ≥21 bands are unchanged

---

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
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py#_collect_ruff_cyclomatic"
  ]
}
```

---

## Implementation Notes

Read the merged code of TASK-6385 before writing: the page must describe what the collector does,
not what the spec planned. Keep the table's column count and the surrounding text untouched.

---

## Implementation Blueprint

### Steps (in order)
1. Replace the Notes cell of the cyclomatic row — *why*: it is the canonical one-line description.
2. Insert the paragraph below the hard-trigger bullets — *why*: readers auditing a routing decision look there.
3. Run the techwiki check from the Acceptance Criteria.

### `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -c 'Ruff C901 from MODIFY files only') -->
<!-- REPLACE the Notes cell `Ruff C901 from MODIFY files only` with: -->
Ruff C901 over the functions declared in `contract_symbols`; whole MODIFY file when none is declared

<!-- AFTER the bullet `- Transitive downstream task count ≥5` (line 315), insert a blank line and: -->
**What the cyclomatic signal measures.** For each Python `MODIFY` file, only the functions the
task's Complexity Contract declares in `contract_symbols` are counted: a declared class covers its
methods and a declared function covers its nested functions. A file with no declared function —
or one that cannot be read or parsed — is measured as a whole, as before. The evidence details
record `cyclomatic_values` (the values counted), `cyclomatic_file_max` (the whole-file maximum)
and `cyclomatic_scope` (`symbols` or `file` per path), so a routing decision can be audited.
```
**Why**: two small edits; nothing else on the page describes the measurement.

---

## Acceptance Criteria

- [ ] The cyclomatic row's Notes cell describes the contract-symbol scope and the fallback.
- [ ] The paragraph names `contract_symbols`, `cyclomatic_values`, `cyclomatic_file_max` and
      `cyclomatic_scope`, and matches the merged behaviour of TASK-6385.
- [ ] `parrot sdd techwiki check --spec sdd/specs/sdd-coder-complexity-collectors-fixes-2.spec.md --root .` passes.
- [ ] No other line of the page changes.

---

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/sdd-coder-complexity-collectors-fixes-2.spec.md --root .`

---

## Test Specification

No pytest file: the techwiki check above is the validation.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
2. **Check dependencies** — TASK-6385 must be `"done"` in `sdd/tasks/index/sdd-coder-complexity-collectors-fixes-2.json`
3. **Verify the Codebase Contract** — confirm the two page anchors and the details keys in the code
4. **Implement** the two edits, nothing else
5. **Commit** only the wiki page
6. **Close the task** with `parrot sdd task close TASK-6386 sdd-coder-complexity-collectors-fixes-2 verified`
7. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6386
- Feature: sdd-coder-complexity-collectors-fixes-2
- Implementation SHA: a8254807613d930157b75db2d7ff5efc2d766de0
- Closed at (UTC): 2026-12-11T23:37:03+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi · Backend: nova · Model: moonshotai.kimi-k2.5 · Attempts: 1 · Duration: 54s · Tokens: 489088 in / 1558 out |
