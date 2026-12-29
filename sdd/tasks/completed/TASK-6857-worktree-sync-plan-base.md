# TASK-6857: Resolve the base branch of a plan-lane worktree

**Feature**: FEAT-1092 — Plan lane for /sdd-brief (`--plan`)
**Spec**: `sdd/specs/sdd-brief-plan-lane.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Implements spec §3 Module 3. `parrot sdd worktree sync-base` reads the brief to find its base; a plan-lane worktree has `<slug>.plan.md` instead, and today that raises `SyncError`.

---

## Scope

**Ladder**: R6 · reuses `resolve_base_branch` (`packages/ai-parrot/src/parrot/sdd/scripts/worktree_sync.py:189`) · est. 3 LOC

- Try `<slug>.brief.md`, then `<slug>.plan.md`.
- Add the test.

**NOT in scope**: the index lookup, the `SyncError` fallback or any other function of the module.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/worktree_sync.py` | MODIFY | loop over the two file names |
| `packages/ai-parrot/tests/sdd/test_brief_flow_meta.py` | MODIFY | one test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.sdd.scripts import worktree_sync  # verified: packages/ai-parrot/tests/sdd/test_brief_flow_meta.py:12
```

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/sdd/scripts/worktree_sync.py
from parrot.sdd.scripts.sdd_meta import parse                              # line 19
def resolve_base_branch(wt: Path, override: str | None) -> str: ...        # line 189
# packages/ai-parrot/tests/sdd/test_brief_flow_meta.py
def _brief(path: Path, body: str) -> Path: ...                             # line 17, writes a frontmatter file
```

### Does NOT Exist

- a `plan` branch in `parse()`: not needed, `kind: brief` already drives the inference

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/worktree_sync.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_brief_flow_meta.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/worktree_sync.py#resolve_base_branch"
  ]
}
```

---

## Implementation Blueprint

The code below was applied to a baseline of `dev` at 78b7cd9769 and its tests passed there. Apply it as written unless an anchor has moved.

### Steps (in order)

1. Replace the brief lookup block (lines 201-209) with the loop. *Why*: a brief that fails to parse must still fall through, now to the plan and then to the next slug.
2. Update the docstring to `Resolve override, selected per-spec index, brief or plan frontmatter, then dev.`
3. Append the test.

### `packages/ai-parrot/src/parrot/sdd/scripts/worktree_sync.py` (MODIFY)

Occurrences of the anchor: 1 (verified with `grep -cF` on 78b7cd9769). Replace lines 201-209, which start at `        brief = wt / "sdd" / "briefs" / f"{slug}.brief.md"` (verified: `worktree_sync.py:201`).

```python
        for lane in ("brief", "plan"):
            brief = wt / "sdd" / "briefs" / f"{slug}.{lane}.md"
            if not brief.is_file():
                continue
            try:
                base = parse(brief).base_branch
            except Exception as exc:
                logger.warning("Cannot parse selected brief %s: %s", brief, exc)
            else:
                _validate_base(base)
                return base
```
**Why**: same parsing, warning and validation as today, for two names.

### `packages/ai-parrot/tests/sdd/test_brief_flow_meta.py` (MODIFY)

Append at the end of the file (no anchor).

```python
def test_resolve_base_branch_reads_plan_frontmatter(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """FEAT-1092 AC4: a plan-lane worktree holds ``<slug>.plan.md`` and no ``<slug>.brief.md``."""
    wt = tmp_path / "wt"
    _brief(
        wt / "sdd" / "briefs" / "thing.plan.md",
        "kind: brief\nlane: plan\nslug: thing\nkey: abc123\nbase_branch: dev\n",
    )
    monkeypatch.setattr(worktree_sync, "_branch", lambda _wt: "fix-abc123-thing")
    assert worktree_sync.resolve_base_branch(wt, None) == "dev"
```
**Why**: AC4.

### FILL IN checklist

- none: every block is complete

---

## Acceptance Criteria

- [ ] AC4: a worktree with only `<slug>.plan.md` resolves its base branch.
- [ ] The existing tests of the file pass unmodified.
- [ ] `ruff check` is clean on the changed Python files.
- [ ] No public symbol, file or dependency beyond the ones this task lists.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_brief_flow_meta.py -q`

---

## Test Specification

The tests are the ones in the blueprint. Inside the worktree run them with
`PYTHONPATH=$PWD/packages/ai-parrot/src:$PWD`; without it the shared environment imports the main checkout.

---

## Agent Instructions

1. Work in the feature worktree: `parrot sdd worktree ensure --slug sdd-brief-plan-lane --feature-id FEAT-1092`.
2. Check that every `Depends-on` task is `done` in `sdd/tasks/index/sdd-brief-plan-lane.json`.
3. Re-run `grep -cF` for every anchor before editing; a count other than 1 means it moved: locate it again.
4. Stage only the files this task lists, commit, then close with `scripts/sdd/close_task.sh TASK-6857 sdd-brief-plan-lane verified` from the worktree.
5. Fill in the Completion Note and commit the staged SDD state.

---

## Completion Note


- Task: TASK-6857
- Feature: sdd-brief-plan-lane
- Implementation SHA: dcd6c4b4e47be6e8d92f40a1b55717bd252eeb92
- Closed at (UTC): 2026-12-29T00:30:06+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 171s · Tokens: n/a |
