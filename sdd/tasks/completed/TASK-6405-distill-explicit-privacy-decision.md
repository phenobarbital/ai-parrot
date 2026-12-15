# TASK-6405: Refuse a distilled reply without an explicit privacy decision

**Feature**: FEAT-1024 — the agent brain fails closed on privacy and erasure
**Spec**: `sdd/specs/dream-brain-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:6a55618dbac5`

---

## Context

The agent brain is shared by every user of a tenant. The distillation prompt asks the model for
`personal_data`, but the field defaults to `False`, so a reply that omits it is published as if the
model had cleared it (spec §1). This is a privacy control: every doubtful reply must be refused.

---

## Scope

**Ladder**: R5 · reuses Pydantic `StrictBool`, `ConfigDict(hide_input_in_errors=True)`, `field_validator` · est. 20 LOC

- `DistilledKnowledge.personal_data`: required `StrictBool`, no default.
- `DistilledKnowledge.category`: `Literal` of the four documented values, normalised by a validator.
- `hide_input_in_errors` on the model, so a refused reply is not quoted in the log.
- `_heuristic_distill` passes `personal_data=False` explicitly.
- Add the two new tests; add `personal_data` to the existing test values that lack it.

**NOT in scope**: `brain.py`, `service.py` (TASK-6406), the wiki (TASK-6407), the prompt, `run_cycle`,
`_llm_distill`, the behaviour of the heuristic path, any new report counter.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/dream/models.py` | MODIFY | imports, `DistilledCategory`, `DistilledKnowledge` |
| `packages/ai-parrot/src/parrot/memory/dream/runner.py` | MODIFY | explicit flag in `_heuristic_distill` |
| `tests/memory/dream/test_models.py` | MODIFY | two values, one new test, `import pytest` |
| `tests/memory/dream/test_runner.py` | MODIFY | three mock replies |
| `packages/ai-parrot/tests/memory/dream/test_runner_privacy.py` | MODIFY | one mock reply, one new test |
| `packages/ai-parrot/tests/memory/dream/test_runner_fairness.py` | MODIFY | two values |
| `packages/ai-parrot/tests/memory/dream/test_runner_recovery.py` | MODIFY | two values |
| `packages/ai-parrot/tests/memory/dream/test_service.py` | MODIFY | one value |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# packages/ai-parrot/src/parrot/memory/dream/models.py:19-28 (existing)
from pathlib import Path
from pydantic import BaseModel, Field
from parrot.memory.gate import GateReceipt
# added by this task
from typing import Any, Literal, get_args
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator

# packages/ai-parrot/tests/memory/dream/test_runner_privacy.py:1-18 (existing)
import json
from pathlib import Path
from typing import Any
import pytest
from parrot.memory.dream import BrainStore, DreamConfig, DreamCycleRunner, DreamState
from parrot.memory.episodic.backends.faiss import FAISSBackend
from parrot.memory.episodic.models import EpisodeCategory, EpisodeOutcome, EpisodicMemory, MemoryNamespace
from parrot.memory.episodic.store import EpisodicMemoryStore
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/memory/dream/models.py
class DistilledKnowledge(BaseModel):   # line 113: title, body, category, confidence, personal_data

# packages/ai-parrot/src/parrot/memory/dream/runner.py
async def _llm_distill(self, group) -> DistilledKnowledge: ...   # line 449; ValidationError becomes ValueError
def _heuristic_distill(group) -> DistilledKnowledge | None: ...  # line 541; constructs at line 569
# run_cycle, lines 193-203: any exception from _distill → groups_skipped += 1, a warning with the error
# text, the group stays pending. Do not add a branch for the missing flag.

# packages/ai-parrot/tests/memory/dream/test_runner_privacy.py
def _episode(**overrides: Any) -> EpisodicMemory: ...            # line 21
class StubLLMClient: def __init__(self, response: dict[str, Any])  # line 44; replies with json.dumps(response)
# fixtures: episodic_store, backend, brain, namespace
```

### Does NOT Exist
- ~~`DistilledCategory`~~, ~~`DistilledKnowledge._known_category`~~ — this task creates them
- ~~`DreamCycleReport.groups_invalid`~~ — an invalid reply is counted in `groups_skipped`
- ~~a `DreamConfig` option to accept a missing flag~~ — do not add one

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/memory/dream/models.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/memory/dream/runner.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/memory/dream/test_models.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/memory/dream/test_runner.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/memory/dream/test_runner_privacy.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/memory/dream/test_runner_fairness.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/memory/dream/test_runner_recovery.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/memory/dream/test_service.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/memory/dream/models.py#DistilledKnowledge",
    "sym:packages/ai-parrot/src/parrot/memory/dream/runner.py#DreamCycleRunner"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Keep `hide_input_in_errors=True`. Without it, Pydantic's "Field required" error quotes the reply, and
  `run_cycle` logs it: the fix would leak the text it refuses to publish.
- `StrictBool`, not `bool`: a lax bool accepts `"false"` and `0`.
- The validator returns a non-string unchanged, so the `Literal` check rejects it.
- `test_models.py` and `test_runner.py` are not `black`-clean on the base branch: format only the lines
  you change. The four files under `packages/ai-parrot/tests/memory/dream/` are clean: keep them so.

---

## Implementation Blueprint

### Steps (in order)
1. Change `models.py` — *why*: it is the contract; everything else follows from it.
2. Add the explicit flag in `runner.py` — *why*: the heuristic builds the model itself and would raise.
3. Update the test values, then add the two new tests — *why*: the old values omit a required field.
4. Run the new tests against the old `models.py` once — *why*: they must fail there (the `null` and
   `"decision"` cases pass on both).

### `packages/ai-parrot/src/parrot/memory/dream/models.py` (MODIFY — imports)
```python
# occurrences: 1 (verified: grep -c 'from pydantic import BaseModel, Field' packages/ai-parrot/src/parrot/memory/dream/models.py)
# REPLACE `from pathlib import Path` + blank line + `from pydantic import BaseModel, Field` with:
from pathlib import Path
from typing import Any, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator
```
**Why**: `get_args` keeps the list of categories in one place.

### `packages/ai-parrot/src/parrot/memory/dream/models.py` (MODIFY — model)
```python
# occurrences: 1 (verified: grep -c 'class DistilledKnowledge(BaseModel):' packages/ai-parrot/src/parrot/memory/dream/models.py)
# REPLACE the whole class (verified: models.py:113-128) with:
DistilledCategory = Literal["lesson", "decision", "concept", "note"]


class DistilledKnowledge(BaseModel):
    """Output contract of one distill LLM call.

    Attributes:
        title: Short title for the distilled knowledge page.
        body: Full distilled text body.
        category: One of ``lesson | decision | concept | note``.
        confidence: Model confidence in [0, 1].
        personal_data: Whether the model could not avoid personal data. Required
            and strictly boolean: a reply without it is invalid, never "safe".
    """

    # A validation error must not quote the distilled text: it may carry the personal data being refused.
    model_config = ConfigDict(hide_input_in_errors=True)

    title: str
    body: str
    category: DistilledCategory = "lesson"
    confidence: float = 0.5
    personal_data: StrictBool

    @field_validator("category", mode="before")
    @classmethod
    def _known_category(cls, value: Any) -> Any:
        """Normalise the model's category; an unknown one becomes ``note``, the weakest."""
        if not isinstance(value, str):
            return value
        category = value.strip().lower()
        return category if category in get_args(DistilledCategory) else "note"
```
**Why this shape**: the page id hashes title and category, so `"Lesson"` and `"lesson"` must not fork a
page; an unknown category is not worth losing the knowledge for, a missing privacy decision is.

### `packages/ai-parrot/src/parrot/memory/dream/runner.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '^            confidence=0.5,$' packages/ai-parrot/src/parrot/memory/dream/runner.py)
# AFTER — insert below `            confidence=0.5,` (verified: runner.py:573)
            # Unchecked: no model reviewed these lessons; DreamConfig.heuristic_distill gates this path.
            personal_data=False,
```
**Why**: same behaviour as before, now stated instead of inherited from a default.

### Test values (MODIFY — six files)
```python
# tests/memory/dream/test_models.py — occurrences: 2 (lines 58, 89): DistilledKnowledge(title="t", body="b") →
DistilledKnowledge(title="t", body="b", personal_data=False)
# tests/memory/dream/test_models.py — docstring of test_privacy_fields_defaults (line 88): "personal_data defaults to False; report" →
#   "personal_data is kept as given; report"
# tests/memory/dream/test_runner.py — occurrences: 3 (lines 78, 192, 219): add to each mock reply, after "confidence":
"personal_data": False
# packages/ai-parrot/tests/memory/dream/test_runner_privacy.py — occurrences: 1 (line 301, test_disabled_heuristic_keeps_the_llm_path): same
"personal_data": False
# packages/ai-parrot/tests/memory/dream/test_runner_fairness.py — occurrences: 2 (lines 148, 183): add to the DistilledKnowledge(...) call
personal_data=False
# packages/ai-parrot/tests/memory/dream/test_runner_recovery.py — occurrences: 2 (lines 154, 253): same
personal_data=False
# packages/ai-parrot/tests/memory/dream/test_service.py — occurrences: 1 (line 423): same
personal_data=False
```
**Why**: these build a valid reply; the field is now part of one. Change nothing else in those tests.

### `packages/ai-parrot/tests/memory/dream/test_runner_privacy.py` (MODIFY — append at end of file)
```python
@pytest.mark.parametrize(
    "flag",
    [{}, {"personal_data": None}, {"personal_data": "false"}, {"personal_data": 0}],
    ids=["missing", "null", "string", "integer"],
)
async def test_unusable_privacy_flag_never_publishes(
    episodic_store: EpisodicMemoryStore,
    backend: FAISSBackend,
    brain: BrainStore,
    namespace: MemoryNamespace,
    caplog: pytest.LogCaptureFixture,
    flag: dict[str, Any],
) -> None:
    """Without an explicit boolean no page is written, the group stays pending, and the reply is not logged."""
    episode = _episode()
    await backend.store(episode)
    client = StubLLMClient(
        {"title": "Contact Zelda", "body": "Zelda's number is 555-0100.", "category": "note", "confidence": 0.9, **flag}
    )
    runner = DreamCycleRunner(episodic_store, brain, namespace, llm_client=client)
    state = DreamState(agent_id="test-agent")

    report = await runner.run_cycle(state)

    assert report.pages_written == []
    assert report.groups_skipped == 1
    assert report.aborted is False
    assert await brain.list_pages() == []
    assert "consolidated_into" not in episode.metadata
    assert [candidate.episode_id for candidate in await runner._collect(state)] == [episode.episode_id]
    assert "Distill failed" in caplog.text
    assert "Zelda" not in caplog.text
```
**Why**: the last assertion is the one that pins `hide_input_in_errors`.

### `tests/memory/dream/test_models.py` (MODIFY — `import pytest` above the `from parrot` import; test at end of file)
```python
@pytest.mark.parametrize(
    ("raw", "expected"),
    [("decision", "decision"), (" Lesson ", "lesson"), ("rule", "note"), ("", "note")],
)
def test_distilled_category_is_normalised(raw: str, expected: str) -> None:
    """The page id hashes the category, so casing must not fork a page and an unknown value is a note."""
    assert DistilledKnowledge(title="t", body="b", category=raw, personal_data=False).category == expected
```
**Why**: `pytest` is not imported in this file today.

### FILL IN checklist
- None: every block was run against `5207d6a2dd`.

---

## Acceptance Criteria

- [ ] A reply with `personal_data` missing, `null`, `"false"` or `0` writes no page, is counted in `groups_skipped`, and its episode stays collectable (spec AC1)
- [ ] No log record contains the title or body of that reply (AC2)
- [ ] `true` is still counted in `groups_rejected_privacy`, `false` still publishes (AC3)
- [ ] `category` is always one of the four values (AC4)
- [ ] The heuristic path behaves as before (AC7)
- [ ] Existing tests change only by adding `personal_data` to the values they build
- [ ] `ruff check` reports nothing new on the changed files

---

## Validation Commands

- `pytest tests/memory/dream/test_models.py -q`
- `pytest tests/memory/dream/test_runner.py -q`
- `pytest packages/ai-parrot/tests/memory/dream/test_runner_privacy.py -q`
- `pytest packages/ai-parrot/tests/memory/dream/test_runner_fairness.py -q`
- `pytest packages/ai-parrot/tests/memory/dream/test_runner_recovery.py -q`
- `pytest packages/ai-parrot/tests/memory/dream/test_service.py -q`

---

## Test Specification

| Test | What it proves |
|---|---|
| `test_unusable_privacy_flag_never_publishes` | four unusable flags: nothing published, retried later, reply text not logged |
| `test_distilled_category_is_normalised` | known value kept, casing and spaces normalised, unknown becomes `note` |

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug dream-brain-tech-debt --feature-id FEAT-1024`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/dream-brain-tech-debt.json`
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every class/method in "Existing Signatures" still has the listed attributes
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/dream-brain-tech-debt.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6405 dream-brain-tech-debt verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6405
- Feature: dream-brain-tech-debt
- Implementation SHA: a90d31d4b7d56775908ca25e9884b42438ca6c1e
- Closed at (UTC): 2026-12-14T16:13:36+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 184s · Tokens: 1377385 in / 8568 out |
