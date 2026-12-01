# TASK-5809: Eligibility predicate and dream model fields

**Feature**: FEAT-889 — Agent's Brain
**Spec**: `sdd/specs/agent-brain.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Today every conversation turn is recorded as `QUERY_RESOLUTION` / `PARTIAL` with importance 5 —
exactly the cycle threshold — so every turn is eligible and the brain fills with noise; and
personal preferences can flow into a brain shared by every user of a tenant (spec §1, defects 2
and 3). This task implements spec **Module 2**: a pure `is_eligible(episode, config)` predicate
with the four rules of spec §2 "Eligibility", plus the new fields on `DreamConfig`,
`DistilledKnowledge` and `DreamCycleReport` that the runner (TASK-5811), the scheduler
(TASK-5812) and the service (TASK-5813) read.

The four rules — an episode is eligible when **all** hold:
1. It is not already consolidated (`"consolidated_into"` absent from its metadata).
2. Its category is not in `DreamConfig.excluded_categories` (default `["user_preference"]`).
3. It is not an unverified conversation turn — category `query_resolution` with outcome
   `partial` — unless `DreamConfig.include_unverified_turns` is true (default false).
4. Its importance is at least `importance_threshold`, or it carries a non-empty `lesson_learned`.

---

## Scope

- Create `parrot/memory/dream/eligibility.py` with `is_eligible()`.
- Add `excluded_categories`, `include_unverified_turns`, `lease_retry_seconds` to `DreamConfig`;
  `personal_data` to `DistilledKnowledge`; `tenant_id`, `groups_rejected_privacy` to
  `DreamCycleReport` (update each class docstring's Attributes list).
- Write `packages/ai-parrot/tests/memory/dream/test_eligibility.py`; extend
  `tests/memory/dream/test_models.py` with the new defaults.

**NOT in scope**:
- Calling `is_eligible` from the runner's `_collect` (TASK-5811).
- The distill prompt, privacy handling, redaction (TASK-5811).
- Using `lease_retry_seconds` (TASK-5812).
- Exporting `is_eligible` from `parrot/memory/dream/__init__.py` (TASK-5813 owns that file).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/dream/eligibility.py` | CREATE | Pure `is_eligible()` predicate |
| `packages/ai-parrot/src/parrot/memory/dream/models.py` | MODIFY | New fields on `DreamConfig`, `DistilledKnowledge`, `DreamCycleReport` |
| `packages/ai-parrot/tests/memory/dream/test_eligibility.py` | CREATE | M2 eligibility tests |
| `tests/memory/dream/test_models.py` | MODIFY | New-field default tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `dev` at `663e5dbc65` (2026-12-01).

### Verified Imports
```python
from parrot.memory.episodic.models import EpisodicMemory, EpisodeOutcome, EpisodeCategory  # memory/episodic/models.py:54, :25, :34
from parrot.memory.dream.models import DreamConfig, DistilledKnowledge, DreamCycleReport    # memory/dream/models.py:58, :87, :103
from pydantic import BaseModel, Field                                                       # already imported at models.py:24
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/memory/episodic/models.py
class EpisodeOutcome(str, Enum):        # :25   SUCCESS="success", FAILURE="failure", PARTIAL="partial", TIMEOUT="timeout"
class EpisodeCategory(str, Enum):       # :34   TOOL_EXECUTION, QUERY_RESOLUTION="query_resolution", ERROR_RECOVERY,
                                        #       USER_PREFERENCE="user_preference", WORKFLOW_PATTERN, DECISION, HANDOFF
class EpisodicMemory(BaseModel):        # :54
    outcome: EpisodeOutcome             # :97   (required)
    lesson_learned: str | None = None   # :104
    category: EpisodeCategory = EpisodeCategory.TOOL_EXECUTION  # :108
    importance: int = 5  # ge=1, le=10  # :112
    metadata: dict[str, Any]            # :136

# packages/ai-parrot/src/parrot/memory/dream/models.py
class DreamConfig(BaseModel):           # :58
    importance_threshold: int = 5       # :78
    ...
    failure_backoff_divisor: int = 4    # :84   <- last field (anchor)
class DistilledKnowledge(BaseModel):    # :87
    title: str; body: str; category: str = "lesson"
    confidence: float = 0.5             # :100  <- last field (anchor)
class DreamCycleReport(BaseModel):      # :103
    started_at: datetime; finished_at; episodes_collected; groups_formed; groups_distilled;
    groups_skipped; pages_written; pages_promoted; aborted
    abort_reason: str | None = None     # :129  <- last field (anchor)

# packages/ai-parrot/src/parrot/memory/dream/runner.py — the CURRENT inline predicate this replaces
#   (runner.py:258-266): (ep.importance >= threshold or bool(ep.lesson_learned)) and "consolidated_into" not in ep.metadata
```

### Does NOT Exist
- ~~`parrot.memory.dream.eligibility`~~ — this task creates it.
- ~~`DreamConfig.excluded_categories` / `include_unverified_turns` / `lease_retry_seconds`~~,
  ~~`DistilledKnowledge.personal_data`~~, ~~`DreamCycleReport.tenant_id` /
  `groups_rejected_privacy`~~ — this task adds them.
- ~~`EpisodicMemory.verified`~~ / ~~`EpisodeOutcome.VERIFIED`~~ — there is no "verified" flag; an
  unverified turn is identified ONLY by category `query_resolution` + outcome `partial` (FEAT-571 M0).
- ~~`models.py` importing from `parrot.memory.episodic`~~ — `models.py` is import-light by design
  (module docstring, `models.py:12`); keep episodic imports in `eligibility.py`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/memory/dream/eligibility.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/src/parrot/memory/dream/models.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/memory/dream/test_eligibility.py", "action": "CREATE"},
    {"path": "tests/memory/dream/test_models.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/memory/episodic/models.py#EpisodicMemory",
    "sym:packages/ai-parrot/src/parrot/memory/episodic/models.py#EpisodeOutcome",
    "sym:packages/ai-parrot/src/parrot/memory/episodic/models.py#EpisodeCategory",
    "sym:packages/ai-parrot/src/parrot/memory/dream/models.py#DreamConfig",
    "sym:packages/ai-parrot/src/parrot/memory/dream/models.py#DistilledKnowledge",
    "sym:packages/ai-parrot/src/parrot/memory/dream/models.py#DreamCycleReport"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `is_eligible` is **pure and never raises**: no I/O, no logging inside the predicate; any
  unexpected attribute shape returns `False`.
- Compare categories by **value string** (`episode.category.value` when it has `.value`, else
  `str(...)`) against `config.excluded_categories` — because `excluded_categories` is a list of
  plain strings from configuration, and episodes loaded from some backends may carry the raw string.
  The runner already uses this idiom (`runner.py:348-352`).
- Default values must keep FEAT-390 behaviour for every field that exists today — the existing
  `test_dream_config_defaults` must still pass unchanged.
- Use `Field(default_factory=lambda: ["user_preference"])` for the list default and
  `Field(default=300, ge=1)` for `lease_retry_seconds` (a zero/negative retry would spin).

---

## Implementation Blueprint

### Steps (in order)
1. Add the model fields — *why*: TASK-5811/5812/5813 read them; adding them first keeps every
   later task's imports valid.
2. Create `eligibility.py` and complete rules 3 and 4 — *why*: it replaces the inline predicate at
   `runner.py:258` in TASK-5811.
3. Write `test_eligibility.py` and append the model-default tests to `tests/memory/dream/test_models.py`.
4. Run the Validation Commands.

### `packages/ai-parrot/src/parrot/memory/dream/eligibility.py` (CREATE)
```python
"""Eligibility — which episodes may be consolidated into a brain (FEAT-889 M2).

A conversation turn has no verified outcome (FEAT-571 M0), so it is not evidence; personal
preferences never enter a brain shared by a tenant's users. See spec §2 "Eligibility".
"""
from __future__ import annotations

from ..episodic.models import EpisodeCategory, EpisodeOutcome, EpisodicMemory
from .models import DreamConfig


def _value(member: object) -> str:
    """Return an enum member's value, or the plain string form."""
    return str(getattr(member, "value", member))


def is_eligible(episode: EpisodicMemory, config: DreamConfig) -> bool:
    """Apply the four rules of spec §2 "Eligibility". Pure; never raises.

    Args:
        episode: Candidate episode.
        config: Dream tunables (threshold, excluded categories, unverified-turn flag).

    Returns:
        True only when all four rules hold.
    """
    try:
        if "consolidated_into" in (episode.metadata or {}):  # rule 1
            return False
        category = _value(episode.category)
        if category in config.excluded_categories:  # rule 2
            return False
        # FILL IN rule 3: return False when category == EpisodeCategory.QUERY_RESOLUTION.value and
        #   _value(episode.outcome) == EpisodeOutcome.PARTIAL.value and not
        #   config.include_unverified_turns — bounded by spec §2 rule 3.
        # FILL IN rule 4: return episode.importance >= config.importance_threshold or
        #   bool(episode.lesson_learned) — bounded by spec §2 rule 4 (same as runner.py:261-264 today).
        raise NotImplementedError
    except Exception:  # noqa: BLE001 - pure predicate: an unexpected shape is "not eligible"
        return False
```
**Why this shape**: rules 1–2 are mechanical; rules 3–4 are left for you with the exact bound.
Do not add logging — the predicate runs for every episode of every cycle.

### `packages/ai-parrot/src/parrot/memory/dream/models.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cxF '    failure_backoff_divisor: int = 4' packages/ai-parrot/src/parrot/memory/dream/models.py)
# AFTER — insert below `    failure_backoff_divisor: int = 4` (verified: models.py:84)
    excluded_categories: list[str] = Field(default_factory=lambda: ["user_preference"])
    include_unverified_turns: bool = False
    lease_retry_seconds: int = Field(default=300, ge=1)
```
```python
# occurrences: 1 (verified: grep -cxF '    confidence: float = 0.5' models.py)
# AFTER — insert below `    confidence: float = 0.5` (verified: models.py:100)
    personal_data: bool = False
```
```python
# occurrences: 1 (verified: grep -cxF '    abort_reason: str | None = None' models.py)
# AFTER — insert below `    abort_reason: str | None = None` (verified: models.py:129)
    tenant_id: str | None = None
    groups_rejected_privacy: int = 0
```
**Why**: exactly the fields of spec §2 "Data Models". Also add one `Attributes:` docstring line
per new field in each class (`excluded_categories`: categories never consolidated;
`include_unverified_turns`: restores FEAT-390 behaviour for `query_resolution`/`partial` turns;
`lease_retry_seconds`: standby retry interval for the scheduler lease; `personal_data`: the model
reports it could not avoid personal data; `tenant_id`: the scope the cycle ran for;
`groups_rejected_privacy`: groups not archived because they reported personal data).

### `packages/ai-parrot/tests/memory/dream/test_eligibility.py` (CREATE)
```python
"""FEAT-889 M2 — eligibility predicate."""
from typing import Any

from parrot.memory.dream.eligibility import is_eligible
from parrot.memory.dream.models import DreamConfig
from parrot.memory.episodic.models import EpisodeCategory, EpisodeOutcome, EpisodicMemory


def _episode(**overrides: Any) -> EpisodicMemory:
    """Build an episode; defaults to a verified tool success with importance 1."""
    defaults: dict[str, Any] = {
        "agent_id": "a1",
        "situation": "s",
        "action_taken": "a",
        "outcome": EpisodeOutcome.SUCCESS,
        "importance": 1,
    }
    defaults.update(overrides)
    return EpisodicMemory(**defaults)


def test_unverified_turn_not_eligible() -> None:
    """query_resolution / partial is rejected even with a lesson and importance 5."""
    # FILL IN


def test_user_preference_not_eligible() -> None:
    """Excluded category rejected regardless of importance."""
    # FILL IN: category=USER_PREFERENCE, importance=10, lesson set -> False


def test_verified_episode_eligible() -> None:
    """A tool failure with importance 7, and a decision with a lesson, are accepted."""
    # FILL IN


def test_include_unverified_turns_flag() -> None:
    """The flag restores the FEAT-390 behaviour."""
    # FILL IN: DreamConfig(include_unverified_turns=True) accepts query_resolution/partial importance 5


def test_consolidated_and_low_importance_rejected() -> None:
    """Rule 1 and rule 4: consolidated, or low importance without a lesson, is rejected."""
    # FILL IN
```

### `tests/memory/dream/test_models.py` (MODIFY)
```python
# AFTER — append at end of file (last line verified: tests/memory/dream/test_models.py:66
#   `    assert report.aborted is False`)


def test_dream_config_feat889_defaults():
    """FEAT-889 fields default to the safe values of spec §2."""
    # FILL IN: excluded_categories == ["user_preference"] (and a fresh list per instance),
    #   include_unverified_turns is False, lease_retry_seconds == 300; lease_retry_seconds=0 raises.


def test_privacy_fields_defaults():
    """personal_data defaults to False; report tenant_id None, groups_rejected_privacy 0."""
    # FILL IN
```
Make sure the names the new tests use (`DreamConfig`, `DistilledKnowledge`, `DreamCycleReport`,
`datetime`, `UTC`) are imported at the top of the file — read lines 1–10 and extend the existing
import only if something is missing.

### FILL IN checklist
- [ ] `eligibility.py::is_eligible` — rules 3 and 4; bounded by spec §2
- [ ] `models.py` — three insertions + docstring Attributes lines
- [ ] `test_eligibility.py` — five test bodies
- [ ] `test_models.py` — two test bodies

---

## Acceptance Criteria

- [ ] A `query_resolution` / `partial` episode is not eligible with the default configuration (spec §5).
- [ ] A `user_preference` episode is never eligible with the default configuration (spec §5).
- [ ] `include_unverified_turns=True` restores FEAT-390 eligibility for those turns.
- [ ] `is_eligible` never raises.
- [ ] Existing `tests/memory/dream/test_models.py` tests pass unchanged.
- [ ] `ruff check` passes on the changed files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/dream/test_eligibility.py -q`
- `pytest tests/memory/dream/test_models.py -q`

---

## Test Specification

See the test blocks in the Implementation Blueprint. Pure unit tests: no I/O, no fixtures beyond
the `_episode()` builder.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug agent-brain --feature-id FEAT-889`)
2. **Read the spec** at `sdd/specs/agent-brain.spec.md` (§2 Eligibility, §2 Data Models, §3 Module 2)
3. **Check dependencies** — none for this task
4. **Verify the Codebase Contract** before coding
5. **Update status** in `sdd/tasks/index/agent-brain.json` → `"in-progress"` (set `started_at`)
6. **Implement** — blueprint first, then every `# FILL IN:` marker
7. **Verify** — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the files this task lists
9. **Close the task** with `scripts/sdd/close_task.sh TASK-5809 agent-brain verified` from the worktree
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

**Completed by**: sdd-worker (orchestrator), execution 6395cce2-436a-43fe-b188-0d1d1158249c
**Date**: 2026-12-01
**Notes**: is_eligible predicate and new dream model fields added; merge-tier validation green; no review fixes. Closed with close_task.sh because finalize only checks the HEAD commit.

Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 355s · Tokens: n/a

**Deviations from spec**: none
