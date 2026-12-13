# TASK-6038: Fix planner decides inline vs delegated execution (plan contract v2)

**Feature**: FEAT-965 — /sdd-brief and /sdd-fix build through sdd-worker + sdd-coder seats
**Spec**: `sdd/specs/sdd-brief-worker-coder.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6037
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 2 (`planner-execution`), Goal G7, AC2/AC3. Ordering, grouping and lane rules live ONLY in
`fix_planner.py`; the `/sdd-fix` twins execute the plan. So the inline/delegated decision is computed here,
per group, next to `lane`, and the contract version is bumped because the group shape changes.

---

## Scope

**Ladder**: R7 · reuses `decide_lane` (`fix_planner.py:165`), `FixGroup` (`:58`), `plan_fix_batch` (`:230`) · est. ~30 LOC

- Set `PLANNER_VERSION = "2"`.
- Add `"lint"` to `FAST_LANE_KINDS` (a minor/low single-file `lint` group takes the Fast lane like `tech_debt`).
- Add `INLINE_KINDS`, the `Execution` alias, `FixGroup.execution` / `FixGroup.execution_reason`, and `decide_execution(group)`.
- Call `decide_execution` in `plan_fix_batch` right after `decide_lane`.
- Unit tests in `test_ledger_fix_planner.py`; integration test in `test_cli_plan_fix.py`; bump the runtime version assertion in `test_fix_group_selection_docs.py:254`.

**NOT in scope**: the `/sdd-fix` twins' `planner_version == "1"` sentence and the matching doc assertion at
`test_fix_group_selection_docs.py:320` (TASK-6044); `wiki/sdd-tooling/sdd/ledger-fix-groups.md` (TASK-6046).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/fix_planner.py` | MODIFY | version, constants, fields, `decide_execution`, call site |
| `tests/knowledge/wiki/test_ledger_fix_planner.py` | MODIFY | unit tests (`TestDecideExecution`) |
| `tests/knowledge/wiki/test_cli_plan_fix.py` | MODIFY | `test_plan_fix_json_carries_execution` |
| `packages/ai-parrot/tests/sdd/test_fix_group_selection_docs.py` | MODIFY | line 254 only: runtime plan version `"1"` → `"2"` |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.knowledge.wiki.ledger.events import SEVERITY_ORDER, IssueKind, IssueSeverity   # verified: fix_planner.py:20
from parrot.knowledge.wiki.ledger.fix_planner import (                                     # verified: tests/knowledge/wiki/test_ledger_fix_planner.py:11-22
    PLANNER_VERSION, FixGroup, FixIssue, FixPlan, ParentFeature, decide_lane, files_for, group_issues, plan_fix_batch, suggest_slug,
)
from parrot.knowledge.wiki.cli import _dedupe_slugs, _spec_parent_ids, ledger              # verified: tests/knowledge/wiki/test_cli_plan_fix.py:13
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/fix_planner.py
from typing import Any, Final, Literal, get_args                                  # line 16
PLANNER_VERSION: Final[str] = "1"  # S2 — bump on ANY change to the contract shape or the ordering/lane rules   # line 22
FAST_LANE_KINDS: Final[frozenset[str]] = frozenset({"tech_debt"})                 # line 24
ALWAYS_SDD_KINDS: Final[frozenset[str]] = frozenset({"vulnerability"})            # line 26
Lane = Literal["fast", "sdd"]                                                     # line 30
class FixGroup(BaseModel):                                                        # line 58
    lane: Lane = "sdd"
    lane_reason: str = ""                                                         # line 66
    suggested_slug: str = ""
    parents: list[ParentFeature] = Field(default_factory=list)
def decide_lane(group: FixGroup, *, override: Lane | None = None) -> tuple[Lane, str]:   # line 165; last line 188: return "sdd", "does not meet fast-lane criteria"
def suggest_slug(group: FixGroup) -> str:                                         # line 191
def plan_fix_batch(issues, *, kind=None, severity=None, lane_override=None, parent_index_status=None, generated_at=None) -> FixPlan:  # line 230
        group.lane, group.lane_reason = decide_lane(group, override=lane_override)     # line 264

# tests/knowledge/wiki/test_ledger_fix_planner.py
def _issue(issue_id: str, *files: str, severity: str = "minor", kind: str = "tech_debt") -> FixIssue:   # line 35
def _group(*issues: FixIssue) -> FixGroup:                                        # line 120
class TestDecideLane:                                                             # line 124

# packages/ai-parrot/tests/sdd/test_fix_group_selection_docs.py:254
    assert plan["planner_version"] == "1"
```

### Does NOT Exist
- ~~`FixGroup.execution` / `FixGroup.execution_reason`~~ — added by this task
- ~~`decide_execution`, `INLINE_KINDS`, `Execution`~~ — added by this task
- ~~an `--execution` override on `wikitoolkit ledger plan-fix`~~ — not part of the design; `--lane` stays the only override
- ~~`lint` in `IssueKind` before TASK-6037~~ — this task depends on it

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/ledger/fix_planner.py", "action": "MODIFY"},
    {"path": "tests/knowledge/wiki/test_ledger_fix_planner.py", "action": "MODIFY"},
    {"path": "tests/knowledge/wiki/test_cli_plan_fix.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/sdd/test_fix_group_selection_docs.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/fix_planner.py#FixGroup",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/fix_planner.py#decide_lane",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/fix_planner.py#plan_fix_batch"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- The module is pure (no I/O, no clock). Keep `decide_execution` pure.
- `"delegated"` is the safe default, exactly like `lane = "sdd"`.
- A `--lane` override changes `lane` only; `execution` is then derived from the overridden lane by the same rule.
- Do not touch the doc-text assertion at `test_fix_group_selection_docs.py:320` — TASK-6044 changes the docs and that line together.

---

## Implementation Blueprint

### Steps (in order)
1. Bump the version and extend `FAST_LANE_KINDS`; add `INLINE_KINDS` and `Execution` — *why*: spec §3 M2 skeleton.
2. Add the two `FixGroup` fields after `lane_reason` — *why*: the plan JSON carries them per group (AC2).
3. Add `decide_execution` before `suggest_slug` — *why*: it reads `group.lane`, so it sits beside `decide_lane`.
4. Call it in `plan_fix_batch` — *why*: single place where the plan is assembled.
5. Tests — *why*: AC2, AC3; the `planner_version` assertion at line 254 is a runtime check of the plan.

### `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/fix_planner.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'PLANNER_VERSION: Final\[str\] = "1"' fix_planner.py) — line 22: "1" -> "2" (keep the comment)
# occurrences: 1 (verified: grep -c 'FAST_LANE_KINDS: Final\[frozenset\[str\]\] = frozenset({"tech_debt"})' fix_planner.py) — line 24, REPLACE with:
FAST_LANE_KINDS: Final[frozenset[str]] = frozenset({"tech_debt", "lint"})
# AFTER `ALWAYS_SDD_KINDS: ...` (line 26) insert:
INLINE_KINDS: Final[frozenset[str]] = frozenset({"lint"})
# AFTER `Lane = Literal["fast", "sdd"]` (occurrences: 1, line 30) insert:
Execution = Literal["inline", "delegated"]

# occurrences: 1 (verified: grep -c '    lane_reason: str = ""' fix_planner.py)
# AFTER — insert below `    lane_reason: str = ""` (line 66):
    execution: Execution = "delegated"  # filled by decide_execution; "delegated" is the safe default
    execution_reason: str = ""

# occurrences: 1 (verified: grep -c 'def suggest_slug(group: FixGroup) -> str:' fix_planner.py)
# BEFORE — insert above `def suggest_slug(group: FixGroup) -> str:` (line 191):
def decide_execution(group: FixGroup) -> tuple[Execution, str]:
    """Return how the group's fix is built, plus a one-line reason (FEAT-965).

    "inline" only when ``group.lane == "fast"`` AND every issue kind is in ``INLINE_KINDS``;
    "delegated" otherwise (any SDD-lane group, any Fast-lane group holding a non-lint issue).
    Pure; reads ``group.lane``, so it runs after ``decide_lane``.
    """
    # FILL IN: the two-branch rule above, with reasons "fast-lane group of lint issues only" /
    #          "sdd lane" / "fast-lane group holds a non-lint issue" — bounded by AC3
    ...

# occurrences: 1 (verified: grep -c 'group.lane, group.lane_reason = decide_lane(group, override=lane_override)' fix_planner.py)
# AFTER — insert below that line (264):
        group.execution, group.execution_reason = decide_execution(group)
```
**Why this shape**: AC2/AC3 — the twins never re-derive the rule; the version bump makes an older twin refuse the new plan (fail-closed).

### `packages/ai-parrot/tests/sdd/test_fix_group_selection_docs.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    assert plan\["planner_version"\] == "1"' test_fix_group_selection_docs.py)
# REPLACE line 254 with:
    assert plan["planner_version"] == "2"
```

### `tests/knowledge/wiki/test_ledger_fix_planner.py` (MODIFY)
```python
# Add `decide_execution` to the import block at lines 11-22, then APPEND after class TestDecideLane:
class TestDecideExecution:
    def test_lint_only_fast_group_is_inline(self): ...           # FILL IN — AC3
    def test_mixed_lint_tech_debt_group_is_delegated(self): ...  # FILL IN — fast lane, delegated
    def test_major_lint_group_is_sdd_delegated(self): ...        # FILL IN — severity rule wins
    def test_tech_debt_fast_group_is_delegated(self): ...        # FILL IN
    def test_lane_override_drives_execution(self): ...           # FILL IN — plan_fix_batch(..., lane_override="sdd") on a lint row
    def test_planner_version_is_2(self): ...                     # FILL IN — PLANNER_VERSION == "2"
```

### `tests/knowledge/wiki/test_cli_plan_fix.py` (MODIFY)
```python
# APPEND:
def test_plan_fix_json_carries_execution(runner, mock_service):
    """AC2: every group in `plan-fix --json` has execution + execution_reason; version is "2"."""
    # FILL IN: mirror test_cli_plan_fix_json_matches_fixplan_schema (line 74) — patch(_FROM_ROOT, ...),
    #          parse with json.loads, assert planner_version == "2" and both keys on every group
```

### FILL IN checklist
- [ ] `decide_execution` body and reasons — bounded by AC3.
- [ ] Six `TestDecideExecution` tests (use `_issue(..., kind="lint")` and `_group`; set `group.lane` via `decide_lane` first).
- [ ] `test_plan_fix_json_carries_execution`.

---

## Acceptance Criteria

- [ ] `plan-fix --json` reports `planner_version == "2"` and per-group `execution`, `execution_reason` (spec AC2).
- [ ] A Fast-lane group is `inline` only when every issue is `lint`; everything else is `delegated` (spec AC3).
- [ ] `ruff check` clean on `fix_planner.py`.

---

## Validation Commands

- `pytest tests/knowledge/wiki/test_ledger_fix_planner.py -q`
- `pytest tests/knowledge/wiki/test_cli_plan_fix.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_fix_group_selection_docs.py -q`

---

## Test Specification

See the blueprint test blocks.

---

## Agent Instructions

1. Work in the feature worktree; never on `dev`. Run pytest with `PYTHONPATH=packages/ai-parrot/src`.
2. Confirm TASK-6037 is `done` (needs `lint` in `IssueKind`).
3. Mark `in-progress` in the per-spec index, implement from the blueprint, commit only the listed files, close with `parrot sdd task close TASK-6038 sdd-brief-worker-coder verified`, fill in the Completion Note.

---

## Completion Note

Delivered by seat gpt-5.6-terra (codex), 1 attempt, 233s. Review: `coder-review` recorded, no corrections. Validation commands: 32, 9 and 9 passed; `ruff check` clean.

Merge-tier validation was **red** only on the environmental launcher test
`test_legacy_mode_uses_bubblewrap_hook_and_ignores_domains` (`issue:2baf30373588`; 1 failed, 91 passed in that group).
Closed with `close_task.sh` (no green engine receipt for `finalize`).
