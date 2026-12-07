# TASK-5945: Review checks through the real merge path

**Feature**: FEAT-947 — Agent memory test gaps — end-to-end ask, child-process crash, real review checks
**Spec**: `sdd/specs/agent-memory-test-lifecycle-tech-debt.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:cfd8fc592cad`

---

## Context

`issue:cfd8fc592cad` gap 3: every test in `tests/memory/dynamics/test_coder_evidence.py` assigns
`engine._review_checks[...]` by hand. No test drives the real merge path that fills it
(`engine.py:3360`, after a passing task-tier gate) and then records a review whose checked-pattern
claim cites that check. This task implements spec §3 Module 3 (G4).

---

## Scope

**Ladder**: R6 · reuses `git_sandbox_feature` (`conftest.py:141`), native prepare→merge flow (`test_engine_validation_gate.py:266`), review recording (`test_feedback.py:291`) · est. 120 LOC

- Create `test_review_checks_merge.py` in the sdd_coder test package, which is where the
  `git_sandbox_feature` / `noop_probe` fixtures live. It holds a gate double whose verdict carries
  `evidence=("validation-artifact",)`.
- Add `test_merge_records_review_checks_for_verified_claim`. Native roster: `begin_execution`, then
  `prepare_native` with that execution id, commit one change in the attempt worktree, and `merge`
  with the execution id, which must return `merged`. Then call `record_review` with a `CoderReview`
  whose `checked_patterns` cites `prep.attempt_uid` and `"validation-artifact"`. It succeeds, and
  the recorded `CoderReviewMeasurement.passed_check_ids == ("validation-artifact",)`. A claim
  citing `"unrelated"` raises `CoderFailure` matching "engine-owned passed check".
- Add `test_red_gate_leaves_no_review_checks`: same flow with a `failed` verdict → `merge` returns
  `validation_failed`, and the verified claim raises `CoderFailure` matching "validation receipt".
- Never assign `engine._review_checks` or `engine._feedback_sources` in this module.

**NOT in scope**: changing `test_coder_evidence.py` (its hand-seeded rejection tests stay as unit
tests), `test_engine_validation_gate.py`, `conftest.py`, or any production code.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_review_checks_merge.py` | CREATE | real merge path fills review checks; red gate leaves none |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.flows.dev_loop.sdd_coder.engine import CoderFailure, SddCoderEngine  # verified: tests/memory/dynamics/test_coder_evidence.py:12
from parrot.flows.dev_loop.sdd_coder.models import RosterConfig, RosterSeat  # verified: tests/memory/dynamics/test_coder_evidence.py:13
from parrot.flows.dev_loop.test_scope.datatypes import Failure, ValidationVerdict  # verified: tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py:15
from parrot.knowledge.wiki.ledger.coder_feedback import CoderFeedbackStore  # verified: tests/memory/dynamics/test_coder_evidence.py:14
from parrot.knowledge.wiki.ledger.coder_reviews import CoderReview, CoderReviewMeasurement  # verified: tests/memory/dynamics/test_coder_evidence.py:15
from parrot.memory.dynamics.models import CheckedPattern, MemoryRef  # verified: tests/memory/dynamics/test_coder_evidence.py:17
from parrot.memory.episodic.models import MemoryNamespace  # verified: tests/memory/dynamics/test_coder_evidence.py:18
from .test_engine_dispatch import _git  # verified: tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py:17
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py
self._review_checks: Dict[str, Tuple[str, Tuple[str, ...]]] = {}  # :546 — READ ONLY in this task
async def begin_execution(self, feature: str, worktree: str, execution_id: str, ...)  # :677
async def prepare_native(self, feature: str, worktree: str, task_id: str, execution_id: Optional[str] = None) -> NativePrep  # :2445
#   NativePrep: task_id, attempt_uid, model, worktree_path, branch (used at test_feedback.py:303-309, test_engine_validation_gate.py:278-292)
async def record_review(self, feature, worktree, review: CoderReview, execution_id: Optional[str] = None) -> CoderReviewReceipt  # :2783
def _verified_review_checks(self, review: CoderReview, execution_id: Optional[str]) -> Tuple[str, ...]  # :2869
#   merge fills: self._review_checks[self._attempt_uid_for(task.task_id, branch)] = (review_execution_id, passed_check_ids)  # :3360
#   passed_check_ids = verdict.evidence filtered by r"[A-Za-z0-9][A-Za-z0-9._:/@+=-]{0,255}"  # :3348-3354
async def merge(self, feature: str, worktree: str, task_id: str, execution_id: Optional[str] = None) -> TaskResult  # :3379
engine._validation_supervisor  # gate seam; a double with async start(**kw) and async wait_verdict(execution_id, handle, timeout_s) — test_engine_validation_gate.py:24-41

# packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/datatypes.py
class ValidationVerdict:  # :206 — schema, status, tier, runners, failures, cached=(), notes=(), evidence=() (:216)
# Failure("pytest", "tests/test_x.py::test_y", "new_red", "boom")  # test_engine_validation_gate.py:39

# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py
class CoderFeedbackStore:  self.log = log  # :93
    def from_root(cls, root: Path) -> CoderFeedbackStore  # :96 (classmethod)

# packages/ai-parrot/tests/flows/dev_loop/sdd_coder/conftest.py
async def git_sandbox_feature(tmp_path)  # :141 — yields (worktree, feature_branch, base_path, index_path)
def noop_probe() -> RosterProbe  # :210

# Patterns: CheckedPattern/MemoryRef claim — test_coder_evidence.py:24-38; CoderReview — test_coder_evidence.py:41-51;
# native commit in the attempt worktree — test_engine_validation_gate.py:281-284;
# reading the measurement — test_coder_evidence.py:83-85 (store.log.iter_events() → CoderReviewMeasurement.model_validate_json(event.payload["fact"]))
```

### Does NOT Exist
- ~~a public setter / fixture for `_review_checks`~~ — only `merge` fills it (`engine.py:3360`).
- ~~`FakeSupervisor(evidence=...)`~~ in `test_engine_validation_gate.py` — that double cannot
  return evidence; define a local double.
- ~~`git_sandbox_feature` in `tests/memory/dynamics/`~~ — the fixture only exists in the sdd_coder
  test package, which is why this module lives there.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_review_checks_merge.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.begin_execution",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.prepare_native",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.merge",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.record_review",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._verified_review_checks",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py#CoderFeedbackStore.from_root"
  ]
}
```

---

## Implementation Notes

### Pattern to Follow
- Engine: `SddCoderEngine(roster=RosterConfig(seats=[RosterSeat(label="h", kind="native")],
  feedback={"enabled": False}), probe=noop_probe, worktree_base_path=str(base_path))`, as at
  `test_feedback.py:296-300`; then set `engine._validation_supervisor = <double>`.
- Native flow: `begin_execution` → `prepare_native(..., execution_id)` → write
  `pkg/t<n>.py` + `git add -A` + `git commit` in `prep.worktree_path` → `merge(..., execution_id)`.

### Key Constraints
- The claim's `exposure_id` is `prep.attempt_uid`; its namespace `model_id` and the review's
  `model` are `prep.model`, because the engine matches review identity to the attempt.
- Read the measurement from the feature store `CoderFeedbackStore.from_root(Path(worktree))`, the
  same store `record_review` writes to (no monkeypatch needed in the sandbox).

### References in Codebase
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_feedback.py:291-330`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py:24-41`, `:266-292`
- `packages/ai-parrot/tests/memory/dynamics/test_coder_evidence.py:24-51`, `:76-87`

---

## Implementation Blueprint

### Steps (in order)
1. Write the module below — *why*: the gate double and claim builders are mechanical.
2. Fill the shared `_merged_attempt` helper — *why*: both tests run the same native flow up to
   `merge`.
3. Fill the two tests — *why*: AC6.
4. `ruff check` + `black` the file, then run the Validation Commands.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_review_checks_merge.py` (CREATE)
```python
"""The engine's real merge path, not a hand-seeded map, issues the checks a coder review may cite (FEAT-947)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from parrot.flows.dev_loop.sdd_coder.engine import CoderFailure, SddCoderEngine
from parrot.flows.dev_loop.sdd_coder.models import RosterConfig, RosterSeat
from parrot.flows.dev_loop.test_scope.datatypes import Failure, ValidationVerdict
from parrot.knowledge.wiki.ledger.coder_feedback import CoderFeedbackStore
from parrot.knowledge.wiki.ledger.coder_reviews import CoderReview, CoderReviewMeasurement
from parrot.memory.dynamics.models import CheckedPattern, MemoryRef
from parrot.memory.episodic.models import MemoryNamespace

from .test_engine_dispatch import _git

EXECUTION_ID = "550e0000-0000-4000-8000-000000000947"
CHECK_ID = "validation-artifact"


class _EvidenceSupervisor:
    """Gate double: one scripted verdict status, carrying engine-owned evidence when it passes."""

    def __init__(self, status: str) -> None:
        """Remember the verdict status this gate returns."""
        self.status = status

    async def start(self, **kwargs: Any) -> SimpleNamespace:
        """Accept one gate run."""
        return SimpleNamespace(handle="h1")

    async def wait_verdict(self, execution_id: str, handle: str, timeout_s: float) -> ValidationVerdict:
        """Return the scripted verdict."""
        passed = self.status == "passed"
        failures = () if passed else (Failure("pytest", "tests/test_x.py::test_y", "new_red", "boom"),)
        return ValidationVerdict(
            schema=1,
            status=self.status,
            tier="task",
            runners=(),
            failures=failures,
            evidence=(CHECK_ID,) if passed else (),
        )


def _review(prep: Any, *, check_id: str = CHECK_ID) -> CoderReview:
    """Build a zero-fix review whose claim cites one check for the merged attempt."""
    # FILL IN: CheckedPattern(pattern=..., ref=MemoryRef(namespace=MemoryNamespace(tenant_id="tenant-a",
    #          agent_id="agent-a", model_id=prep.model), kind="episode", memory_id="memory-a", content_version="v1"),
    #          exposure_id=prep.attempt_uid, evidence_refs=(check_id,)) — per test_coder_evidence.py:24-38;
    #          CoderReview(task_id=prep.task_id, attempt_uid=prep.attempt_uid, backend="native", model=prep.model,
    #          fix_commits=[], review_evidence=..., checked_patterns=[claim]) — per test_coder_evidence.py:41-51
    raise NotImplementedError


async def _merged_attempt(git_sandbox_feature: tuple, noop_probe: Any, status: str) -> tuple[SddCoderEngine, Any, Any]:
    """Run begin_execution → prepare_native → commit → merge under a scripted gate; return engine, prep, result."""
    # FILL IN: engine per test_feedback.py:296-300 + engine._validation_supervisor = _EvidenceSupervisor(status);
    #          begin_execution("demo", str(worktree), EXECUTION_ID); prepare_native(..., "TASK-0001", EXECUTION_ID);
    #          write + commit pkg/t1.py in prep.worktree_path (test_engine_validation_gate.py:281-284);
    #          result = await engine.merge("demo", str(worktree), "TASK-0001", EXECUTION_ID)
    raise NotImplementedError


async def test_merge_records_review_checks_for_verified_claim(git_sandbox_feature: tuple, noop_probe: Any) -> None:
    """A passing gate on the real merge path issues the check that a review claim may cite."""
    # FILL IN: result.outcome == "merged"; record_review(_review(prep)) succeeds; the last
    #          CoderReviewMeasurement in CoderFeedbackStore.from_root(Path(worktree)).log has
    #          passed_check_ids == (CHECK_ID,); record_review(_review(prep, check_id="unrelated"))
    #          raises CoderFailure match "engine-owned passed check" (AC6)
    raise NotImplementedError


async def test_red_gate_leaves_no_review_checks(git_sandbox_feature: tuple, noop_probe: Any) -> None:
    """A red gate issues no checks, so the same claim fails closed."""
    # FILL IN: result.outcome == "validation_failed"; record_review(_review(prep)) raises CoderFailure
    #          match "validation receipt" (AC6)
    raise NotImplementedError
```
**Why this shape**: spec §3 M3. The module must never write `_review_checks` or `_feedback_sources`,
because the point is that `prepare_native` and `merge` fill them. Async tests need no
`@pytest.mark.asyncio` here: the sibling modules in this package run without it (asyncio auto mode);
keep that convention. Remove every `raise NotImplementedError` once its `FILL IN` is done.

### FILL IN checklist
- [ ] `_review` claim + review — bounded by `test_coder_evidence.py:24-51`, identity = `prep`
- [ ] `_merged_attempt` native flow — bounded by `test_feedback.py:296-309`, `test_engine_validation_gate.py:281-285`
- [ ] passing-gate assertions — bounded by AC6
- [ ] red-gate assertions — bounded by AC6

---

## Acceptance Criteria

- [ ] AC6: a passing gate on the real merge path fills the review checks that `record_review`
      accepts, and a red gate leaves none.
- [ ] The module never assigns `_review_checks` / `_feedback_sources`.
- [ ] No production file changes; `ruff check` and `black --check` pass on the new file.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_review_checks_merge.py -q`

---

## Test Specification

`test_merge_records_review_checks_for_verified_claim` and `test_red_gate_leaves_no_review_checks`,
as described above (spec §4).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug agent-memory-test-lifecycle-tech-debt --feature-id FEAT-947`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — none
4. **Verify the Codebase Contract** before writing any code
5. **Update status** in `sdd/tasks/index/agent-memory-test-lifecycle-tech-debt.json` → `"in-progress"`
6. **Implement** from the blueprint, completing every `# FILL IN:` marker
7. **Verify** — run the Validation Commands with `PYTHONPATH=<worktree>/packages/ai-parrot/src`
8. **Commit the code** — stage only the file this task lists
9. **Close the task** with `scripts/sdd/close_task.sh TASK-5945 agent-memory-test-lifecycle-tech-debt verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: Claude (`/sdd-fix fixgroup:bdef32bab214`, `agent:sdd-fix:987ded11`)
**Date**: 2026-12-03
**Notes**: New `test_review_checks_merge.py` drives `begin_execution` → `prepare_native` → commit →
`merge` under a scripted gate double (`_EvidenceSupervisor`). With a passing verdict carrying
`evidence=("validation-artifact",)` the merge fills `_review_checks`, `record_review` accepts a claim citing
it, and the recorded `CoderReviewMeasurement.passed_check_ids == ("validation-artifact",)`; a claim citing
`"unrelated"` is refused ("engine-owned passed check"). With a red verdict the merge is `validation_failed`, the
claim is refused ("validation receipt") and nothing is recorded. The module never writes `_review_checks` or
`_feedback_sources`. Commit `a5f8da91d5`. `pytest .../sdd_coder/test_review_checks_merge.py -q`: 2 passed;
ruff/black clean.

**Deviations from spec**: the module sets `pytestmark = pytest.mark.task_tier_gate`. Without it the
autouse fixture `_task_tier_gate_green` (`sdd_coder/conftest.py:50`) replaces `_task_tier_gate` with a
green stub that returns no evidence, so the real gate call never happens. The task contract did not
mention this; it is the documented opt-out (`pyproject.toml:1121`). A `_measurements` helper reads the
feature store's log.
