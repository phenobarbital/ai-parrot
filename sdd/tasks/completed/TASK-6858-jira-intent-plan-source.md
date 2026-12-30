# TASK-6858: Accept a plan as a Jira intent source

**Feature**: FEAT-1092 — Plan lane for /sdd-brief (`--plan`)
**Spec**: `sdd/specs/sdd-brief-plan-lane.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Implements spec §3 Module 8. Step 11 of `/sdd-brief` runs `parrot sdd jira prepare` on the committed document, and today any source that does not end in `.brief.md` is refused.

---

## Scope

**Ladder**: R6 · reuses `_source_details` (`packages/ai-parrot/src/parrot/sdd/jira_auto.py:122`) · est. 2 LOC

- Accept `.plan.md` next to `.brief.md`.
- Add the test.

**NOT in scope**: intent identity, namespaces, dispatch or the ledger rules.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/jira_auto.py` | MODIFY | suffix check |
| `packages/ai-parrot/tests/sdd/test_jira_auto.py` | MODIFY | one test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.sdd.jira_auto import prepare  # verified: packages/ai-parrot/tests/sdd/test_jira_auto.py:14
```

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/sdd/jira_auto.py
def _source_details(root: Path, source: Path, config: object) -> tuple[str, str, str | None]: ...  # line 122
# packages/ai-parrot/tests/sdd/test_jira_auto.py
def _repo(tmp_path: Path) -> tuple[Path, Path]: ...                                   # line 72, (primary, worktree)
def _configure(primary: Path, value: object = True) -> None: ...                      # line 90
def _brief(worktree: Path, slug: str, source_type: str, reference: str) -> Path: ...  # line 135
```

### Does NOT Exist

- a `"plan"` namespace: a plan keeps the `brief` namespace and its key as identity

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/jira_auto.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_jira_auto.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/jira_auto.py#_source_details"
  ]
}
```

---

## Implementation Blueprint

The code below was applied to a baseline of `dev` at 78b7cd9769 and its tests passed there. Apply it as written unless an anchor has moved.

### Steps (in order)

1. Replace the two lines of the suffix check. *Why*: `str.endswith` takes a tuple, so no new branch is needed.
2. Append the test.

### `packages/ai-parrot/src/parrot/sdd/jira_auto.py` (MODIFY)

Occurrences of the anchor: 1 (verified with `grep -cF` on 78b7cd9769). Replace this line and the `raise` below it `    if not source.name.endswith(".brief.md"):` (verified: `jira_auto.py:139`).

```python
    if not source.name.endswith((".brief.md", ".plan.md")):
        raise ValueError(f"brief source must end in .brief.md or .plan.md: {source}")
```
**Why**: the check stays fail-closed for every other suffix.

### `packages/ai-parrot/tests/sdd/test_jira_auto.py` (MODIFY)

Append at the end of the file (no anchor).

```python
def test_prepare_accepts_plan_source(tmp_path: Path) -> None:
    """FEAT-1092 AC15: a plan-lane document is a brief source; any other suffix is still refused."""
    primary, worktree = _repo(tmp_path)
    _configure(primary)
    brief = _brief(worktree, "planned", "text", "demo")
    plan = brief.rename(brief.with_name("planned.plan.md"))

    intent = prepare(worktree, plan, work_kind="hotfix")

    assert intent is not None
    recorded = json.loads(intent.read_text(encoding="utf-8"))
    assert (recorded["namespace"], recorded["source"]) == ("brief", "sdd/briefs/planned.plan.md")
    with pytest.raises(ValueError, match="must end in"):
        prepare(worktree, plan.rename(plan.with_name("planned.notes.md")), work_kind="hotfix")
```
**Why**: AC15, both directions.

### FILL IN checklist

- none: every block is complete

---

## Acceptance Criteria

- [ ] AC15: `prepare` accepts `sdd/briefs/<slug>.plan.md` and still refuses other suffixes.
- [ ] `ruff check` is clean on the changed Python files.
- [ ] No public symbol, file or dependency beyond the ones this task lists.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_jira_auto.py -q`

---

## Test Specification

The tests are the ones in the blueprint. Inside the worktree run them with
`PYTHONPATH=$PWD/packages/ai-parrot/src:$PWD`; without it the shared environment imports the main checkout.

---

## Agent Instructions

1. Work in the feature worktree: `parrot sdd worktree ensure --slug sdd-brief-plan-lane --feature-id FEAT-1092`.
2. Check that every `Depends-on` task is `done` in `sdd/tasks/index/sdd-brief-plan-lane.json`.
3. Re-run `grep -cF` for every anchor before editing; a count other than 1 means it moved: locate it again.
4. Stage only the files this task lists, commit, then close with `scripts/sdd/close_task.sh TASK-6858 sdd-brief-plan-lane verified` from the worktree.
5. Fill in the Completion Note and commit the staged SDD state.

---

## Completion Note


- Task: TASK-6858
- Feature: sdd-brief-plan-lane
- Implementation SHA: 56c2a7a200df3ee50fe3b67da5b8b28bbe3c7d34
- Closed at (UTC): 2026-12-29T00:37:17+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 192s · Tokens: n/a |
