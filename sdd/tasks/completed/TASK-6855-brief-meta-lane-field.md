# TASK-6855: BriefMeta lane field and document path

**Feature**: FEAT-1092 — Plan lane for /sdd-brief (`--plan`)
**Spec**: `sdd/specs/sdd-brief-plan-lane.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Implements spec §3 Module 2. The per-brief index header takes its `spec` from `meta.brief_path`, so the frontmatter must say whether the document is a brief or a plan.

---

## Scope

**Ladder**: R6 · reuses `BriefMeta` (`packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py:89`) · est. 4 LOC

- Add the `BriefLane` literal and `BriefMeta.lane` (default `"brief"`).
- Make `brief_path` follow `lane`.
- Add the three lane tests.

**NOT in scope**: the plan template (next task); `approved_at`, `approved_by` and `execution`, which are never model fields.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py` | MODIFY | `BriefLane`, `BriefMeta.lane`, `brief_path` |
| `tests/sdd_scripts/test_brief_template_contract.py` | MODIFY | lane tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from scripts.sdd.brief_meta import BriefMeta, parse_brief  # verified: scripts/sdd/brief_meta.py (shim re-exporting parrot.sdd.scripts.brief_meta)
from pydantic import ValidationError  # verified: packages/ai-parrot/tests/sdd/test_brief_flow_meta.py:8
```

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py
BRIEFS_DIR: str = "sdd/briefs"                    # line 27
ReviewProfile = Literal["light", "full"]          # line 34
class BriefMeta(BaseModel):                       # line 89, no model_config: unknown keys are ignored
    claim_actor: str | None = None                # line 102
    @property
    def brief_path(self) -> str: ...              # line 164
    @property
    def index_path(self) -> str: ...              # line 169, unchanged
```

### Does NOT Exist

- `BriefMeta.lane` / `BriefLane`: this task creates them
- `BriefMeta.approved_at`, `.approved_by`, `.execution`: frontmatter keys only

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/sdd_scripts/test_brief_template_contract.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py#BriefMeta",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py#BriefMeta.brief_path"
  ]
}
```

---

## Implementation Blueprint

The code below was applied to a baseline of `dev` at 78b7cd9769 and its tests passed there. Apply it as written unless an anchor has moved.

### Steps (in order)

1. Apply the three `brief_meta.py` blocks. *Why*: `write_brief_index` already reads `meta.brief_path`, so nothing else changes.
2. Extend the imports of the test file, then append the tests.

### `packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py` (MODIFY)

Occurrences of the anchor: 1 (verified with `grep -cF` on 78b7cd9769). Insert below `ReviewProfile = Literal["light", "full"]` (verified: `brief_meta.py:34`).

```python
#: Which document a brief index points at: the regular brief, or the one approved plan of ``--plan`` (FEAT-1092).
BriefLane = Literal["brief", "plan"]
```
**Why**: module-level literal, next to its sibling.

### `packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py` (MODIFY)

Occurrences of the anchor: 1 (verified with `grep -cF` on 78b7cd9769). Insert below `    claim_actor: str | None = None` (verified: `brief_meta.py:102`).

```python
    #: Absent in every brief written before FEAT-1092, which therefore stays "brief".
    lane: BriefLane = "brief"
```
**Why**: a default keeps every existing brief valid (AC13).

### `packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py` (MODIFY)

Occurrences of the anchor: 1 (verified with `grep -cF` on 78b7cd9769). Replace the docstring line above it and the line `        return f"{BRIEFS_DIR}/{self.slug}.brief.md"` (verified: `brief_meta.py:166`).

```python
        """Repo-relative path of the document: ``<slug>.plan.md`` in the plan lane, else ``<slug>.brief.md``."""
        return f"{BRIEFS_DIR}/{self.slug}.{self.lane}.md"
```
**Why**: the lane value is the file suffix, so no branch is needed.

### `tests/sdd_scripts/test_brief_template_contract.py` (MODIFY)

Occurrences of the anchor: 1 (verified with `grep -cF` on 78b7cd9769). Replace `from scripts.sdd.brief_meta import parse_brief` (verified: `test_brief_template_contract.py:7`).

```python
import pytest
from pydantic import ValidationError

from scripts.sdd.brief_meta import BriefMeta, parse_brief
```
**Why**: imports of the new tests.

### `tests/sdd_scripts/test_brief_template_contract.py` (MODIFY)

Append at the end of the file (no anchor).

```python
def _meta(**extra: object) -> dict[str, object]:
    """Minimal valid brief frontmatter, plus ``extra`` keys."""
    return {
        "kind": "brief",
        "slug": "demo-fix",
        "key": "abc123",
        "base_branch": "dev",
        "source": {"type": "text", "ref": "demo"},
        "created": "2026-12-29",
        **extra,
    }


def test_brief_lane_defaults_to_brief() -> None:
    """FEAT-1092 AC3: frontmatter without ``lane`` keeps the regular brief path."""
    meta = BriefMeta.model_validate(_meta())
    assert meta.lane == "brief"
    assert meta.brief_path == "sdd/briefs/demo-fix.brief.md"


def test_brief_lane_plan_moves_the_document_path() -> None:
    """FEAT-1092 AC3: ``lane: plan`` only changes the document path."""
    meta = BriefMeta.model_validate(_meta(lane="plan"))
    assert meta.brief_path == "sdd/briefs/demo-fix.plan.md"
    assert meta.index_path == "sdd/briefs/demo-fix.index.json"


def test_brief_lane_rejects_unknown() -> None:
    """FEAT-1092 AC3: any other lane fails validation."""
    with pytest.raises(ValidationError):
        BriefMeta.model_validate(_meta(lane="other"))
```
**Why**: covers default, plan and rejection (AC3).

### FILL IN checklist

- none: every block is complete

---

## Acceptance Criteria

- [ ] AC3: `lane` defaults to `brief`, accepts `plan`, rejects anything else; `brief_path` follows it.
- [ ] AC13: the existing tests of the file pass unmodified.
- [ ] `ruff check` is clean on the changed Python files.
- [ ] No public symbol, file or dependency beyond the ones this task lists.

---

## Validation Commands

- `pytest tests/sdd_scripts/test_brief_template_contract.py -q`

---

## Test Specification

The tests are the ones in the blueprint. Inside the worktree run them with
`PYTHONPATH=$PWD/packages/ai-parrot/src:$PWD`; without it the shared environment imports the main checkout.

---

## Agent Instructions

1. Work in the feature worktree: `parrot sdd worktree ensure --slug sdd-brief-plan-lane --feature-id FEAT-1092`.
2. Check that every `Depends-on` task is `done` in `sdd/tasks/index/sdd-brief-plan-lane.json`.
3. Re-run `grep -cF` for every anchor before editing; a count other than 1 means it moved: locate it again.
4. Stage only the files this task lists, commit, then close with `scripts/sdd/close_task.sh TASK-6855 sdd-brief-plan-lane verified` from the worktree.
5. Fill in the Completion Note and commit the staged SDD state.

---

## Completion Note


- Task: TASK-6855
- Feature: sdd-brief-plan-lane
- Implementation SHA: 4d16d4aa9b8d452fba0243cf770c47e34fb4d219
- Closed at (UTC): 2026-12-29T00:30:01+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.1-terra · Backend: codex · Model: gpt-6.1-terra · Attempts: 1 · Duration: 105s · Tokens: n/a |
