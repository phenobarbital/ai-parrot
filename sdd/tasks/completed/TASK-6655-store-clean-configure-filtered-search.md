# TASK-6655: Skill store: clean configure() retries, model-sized dimension, search filters before reading content

**Feature**: FEAT-1053 — skills mixin tech debt (encoder leases, store setup, agent identity, routing trust boundary)
**Spec**: `sdd/specs/skills-mixin-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6654
**Assigned-to**: unassigned

**Discovered-from**: `issue:c58cb6bd85ea`
**Discovered-from**: `issue:38d1ac2221be`
**Discovered-from**: `issue:c67f65ea6534`

---

## Context

Implements spec §2 **M3** (§1 D, §1 E store side). `SkillRegistry.configure()` (`store.py:339`) never resets
`_setup_failed`, so a successful retry after a failed attempt skips persistence on `cleanup()`; a failed shared attempt
leaves `_embedding_model` pointing at a model it no longer pins, so a private retry skips its load; and a second
`configure()` builds a fresh FAISS index while `_load_from_disk` appends to the old `_skill_ids` (`issue:c58cb6bd85ea`).
A model without `get_sentence_embedding_dimension()` keeps the constructor `dimension=768` (the remainder of
`issue:38d1ac2221be` after `a6a9a7666e`). `search_skills` reads (and counts) every candidate before the router filters
them (store side of `issue:c67f65ea6534`). The router side of these issues is TASK-6657.

---

## Scope

**Ladder**: R6 · reuses `SkillRegistry.configure` / `_validate_model_dimension` / `search_skills` / `read_skill` (MODIFY rows of
spec §6 Edit Sites) · est. 60 LOC

- In `configure()`, after the `_configured` early return: `self._setup_failed = False` and snapshot
  `previous_model = self._embedding_model`. Reset `self._skill_ids = []` whenever a FAISS index is created. In the
  `except BaseException` path also restore `self._embedding_model = previous_model` and set `self._faiss_index = None` and
  `self._skill_ids = []`. Never touch `_borrowed_encoder_lease` in `configure()` (the mixin borrows before configuring).
- Make `_validate_model_dimension` `async` (its only caller is `configure()`; await it there). When the model has no
  callable `get_sentence_embedding_dimension`, embed the fixed text `"dimension probe"` once through `_embedding_value` and
  set `self.dimension` to the vector length. A probe that raises (any `Exception`) logs ONE WARNING and keeps the constructor
  dimension; a non-positive dimension still raises `ValueError`.
- Add the private `_reconstruct_content(skill_id, version=None)` (today's `read_skill` body without the counter, same
  `KeyError`s); `read_skill` = `_reconstruct_content` + `access_count += 1`.
- `search_skills` gains keyword-only `min_similarity: float | None = None`, `exclude_names: Collection[str] = ()`,
  `count_access: bool = True`: candidates below `min_similarity` or whose `skill.metadata.name` is excluded are skipped
  BEFORE any content is read; content comes from `_reconstruct_content`, and only `count_access=True` increments
  `access_count`. Defaults keep every current caller's behaviour.
- Create `tests/skills/test_store_lifecycle.py` with the five Module 3 tests.

**NOT in scope**: the router passing these keywords (TASK-6657); the mixin's `skill_embedding_model` handling (TASK-6656);
the pin/executor code (TASK-6654, already done); wiki pages (TASK-6659).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/skills/store.py` | MODIFY | configure resets, async dimension probe, `_reconstruct_content`, filtered `search_skills` |
| `packages/ai-parrot/tests/skills/test_store_lifecycle.py` | CREATE | five Module 3 tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.skills.store import SkillRegistry  # verified: store.py:244
from collections.abc import Collection         # stdlib (for the exclude_names annotation)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/skills/store.py
class SkillRegistry:                                                              # line 244
    def __init__(self, namespace: str = "default", embedding_model: str | Any = SKILL_EMBEDDING_MODEL,
                 dimension: int = 768, redis_url: str | None = None, persistence_path: Path | None = None,
                 extraction_llm: Any | None = None, min_diff_threshold: int = 50): ...  # line 266
    # fields set in __init__: _embedding_model (None), _faiss_index (None), _skill_ids ([]), _configured, _setup_failed
    async def configure(self, extraction_llm: Any | None = None, embedding_model: Any | None = None, *,
                        share_embedding_model: bool = False) -> None: ...         # line 339
        # early return at :354; _validate_model_dimension() call at :398; FAISS index at :407; except BaseException at :427
    def _validate_model_dimension(self) -> None: ...                              # line 443
    async def _release_setup_resources(self) -> None: ...                         # line 456
    async def _embedding_value(self, text: str) -> Any: ...                       # line 471
    async def read_skill(self, skill_id: str, version: int | None = None) -> str: ...  # line 781 (counter at :818-820)
    async def search_skills(self, query: str, category: SkillCategory | None = None, tags: list[str] | None = None,
                            include_deprecated: bool = False, max_results: int = 5, *,
                            query_embedding: np.ndarray | None = None) -> list[SkillSearchResult]: ...  # line 824
        # read_skill call at :891; similarity = float(distance) at :894
    async def _load_from_disk(self) -> None: ...                                  # line 1164 (appends to _skill_ids at :1219)
    async def cleanup(self) -> None: ...                                          # line 1221 (skips persistence when _setup_failed)
```

### Does NOT Exist
- ~~`SkillRegistry._reconstruct_content`~~ — not defined (this task).
- ~~`SkillRegistry.reset()`~~ / ~~`SkillRegistry.reconfigure()`~~ — there is no reset API; `configure()` itself starts clean.
- ~~`search_skills(..., threshold=...)`~~ — the new keyword is `min_similarity`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/skills/store.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/skills/test_store_lifecycle.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/skills/store.py#SkillRegistry.configure",
    "sym:packages/ai-parrot/src/parrot/skills/store.py#SkillRegistry._validate_model_dimension",
    "sym:packages/ai-parrot/src/parrot/skills/store.py#SkillRegistry.read_skill",
    "sym:packages/ai-parrot/src/parrot/skills/store.py#SkillRegistry.search_skills"
  ]
}
```

## Implementation Notes

### Key Constraints
- A failed attempt leaves `_embedding_model` at its pre-attempt value and no index or id map behind (AC12); after any
  sequence configure/cleanup/configure, `len(_skill_ids) == _faiss_index.ntotal` (AC13).
- The probe goes through `_embedding_value`, so it uses the lease pin and the bounded executor of TASK-6654; it is
  awaited inside the same `try` as today's call, so a probe `CancelledError` unwinds the attempt like any other failure.
- `count_access=False` changes no counter; the default call still counts (AC15).
- Keep `self.logger`; no `print`.

---

## Implementation Blueprint

### Steps (in order)
1. Reset the attempt state at the top of `configure()` and in its failure path — *why*: AC11/AC12/AC13.
2. Make `_validate_model_dimension` async with the probe and await it — *why*: AC14.
3. Extract `_reconstruct_content` from `read_skill` — *why*: AC15, routing must not count.
4. Add the three keywords to `search_skills` and filter before reading — *why*: AC15.
5. Write `test_store_lifecycle.py` — *why*: each test fails on `dev` today.

### `packages/ai-parrot/src/parrot/skills/store.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    async def configure(' store.py)
# AFTER the early return "if self._configured: return" inside configure (verified: store.py:354-355)
        self._setup_failed = False
        previous_model = self._embedding_model

# REPLACE the call at store.py:398
                if self._embedding_model is not None:
                    await self._validate_model_dimension()

# REPLACE the FAISS block at store.py:406-408
            if FAISS_AVAILABLE:
                self._faiss_index = faiss.IndexFlatIP(self.dimension)
                self._skill_ids = []
                self.logger.info(f"FAISS index created, dim={self.dimension}")

# INSIDE "except BaseException:" (store.py:427-435), before "await self._release_setup_resources()"
            self._embedding_model = previous_model
            self._faiss_index = None
            self._skill_ids = []
```
**Why**: spec §2 M3 fixes the reset points. `_setup_failed` is still set to `True` in the failure path, so a failed last
attempt keeps protecting the persisted files.

```python
# occurrences: 1 (verified: grep -c '    def _validate_model_dimension(self) -> None:' store.py)
# REPLACE that method (store.py:443-454)
    async def _validate_model_dimension(self) -> None:
        """Dimension from get_sentence_embedding_dimension(), else one probe embedding; probe failure keeps the constructor value."""
        get_dimension = getattr(self._embedding_model, "get_sentence_embedding_dimension", None)
        if callable(get_dimension):
            self.dimension = int(get_dimension())
        else:
            # FILL IN: probe = await self._embedding_value("dimension probe"); set self.dimension to the flattened
            # vector length; on Exception log ONE self.logger.warning naming the namespace and keep the constructor
            # value — bounded by AC14 (CancelledError is not an Exception and must propagate)
            pass
        if not isinstance(self.dimension, int) or self.dimension <= 0:
            raise ValueError(f"Embedding dimension must be a positive integer, got {self.dimension!r}")
```

```python
# occurrences: 1 (verified: grep -c '        # Update access count' store.py)
# SPLIT read_skill (store.py:781-822): move its body up to "return content" (without the counter lines 818-820)
# into the new private method below, and make read_skill call it.
    async def _reconstruct_content(self, skill_id: str, version: int | None = None) -> str:
        """Rebuild a version's content from its diffs without counting an access; KeyError as read_skill."""
        # FILL IN: today's read_skill body from "if skill_id not in self._skills" to the diff loop — bounded by AC15

    async def read_skill(self, skill_id: str, version: int | None = None) -> str:
        """Read skill content, reconstructing from diffs if needed, and count one access."""
        content = await self._reconstruct_content(skill_id, version)
        self._skills[skill_id].access_count += 1
        return content
```

```python
# occurrences: 1 (verified: grep -c '    async def search_skills(' store.py)
# EXTEND the signature (store.py:824-833) after query_embedding:
        query_embedding: np.ndarray | None = None,
        min_similarity: float | None = None,
        exclude_names: Collection[str] = (),
        count_access: bool = True,
# In the loop, after the category/tags filters (store.py:880-888) and BEFORE "content = await self.read_skill(skill_id)":
            similarity = float(distance)
            if min_similarity is not None and similarity < min_similarity:
                continue
            if skill.metadata.name in exclude_names:
                continue
            # FILL IN: content = await self._reconstruct_content(skill_id); increment skill.access_count only when
            # count_access is true; keep relevance = 0.7 * similarity + 0.3 * (usefulness / 10.0) — bounded by AC15
```
**Why**: filtering moves before the content read; document the three keywords in the docstring's Args.

### `packages/ai-parrot/tests/skills/test_store_lifecycle.py` (CREATE)
```python
"""Lifecycle tests for SkillRegistry.configure(), its dimension probe and filtered search (FEAT-1053 M3)."""
from __future__ import annotations

import numpy as np
import pytest

from parrot.skills.store import SkillRegistry


@pytest.mark.asyncio
async def test_configure_retry_after_failure_persists_on_cleanup(tmp_path) -> None:
    """A successful retry after a failed configure() still persists on cleanup()."""
    # FILL IN: patch _load_from_disk to raise once, retry, upload one skill, cleanup -> skills.json written


@pytest.mark.asyncio
async def test_failed_shared_attempt_leaves_no_model(tmp_path) -> None:
    """A failed shared attempt leaves _embedding_model None; a private retry loads its own model."""
    # FILL IN: fail after the lease is acquired (e.g. patched FAISS creation), then retry with sharing off


@pytest.mark.asyncio
async def test_reconfigure_keeps_ids_aligned(tmp_path) -> None:
    """configure, cleanup, configure keeps len(_skill_ids) == _faiss_index.ntotal."""
    # FILL IN: a new skill lands at the right row after the second configure()


@pytest.mark.asyncio
async def test_dimension_probe_for_models_without_dimension_method(tmp_path, caplog) -> None:
    """An encode-only object of 384 values sets dimension 384; a raising callable keeps 768 with one WARNING."""
    # FILL IN: upload + search work with the 384-wide encoder


@pytest.mark.asyncio
async def test_search_filters_before_reading(tmp_path) -> None:
    """min_similarity / exclude_names skip candidates before _reconstruct_content; count_access=False counts nothing."""
    # FILL IN: spy on _reconstruct_content; default search still counts one access per result
```
**Why this shape**: the test names come from spec §4 Module 3. Use a deterministic local encoder object (an `encode` method
returning `np.ndarray`) as `tests/unit/test_skill_tenant_store.py`'s `FakeEncoder` does; never download a model.

### FILL IN checklist
- [ ] dimension probe + one WARNING on failure; AC14
- [ ] `_reconstruct_content` body moved verbatim; AC15
- [ ] filtered loop with `count_access`; AC15
- [ ] the five test bodies

---

## Acceptance Criteria

- [ ] AC11: a successful retry after a failed `configure()` persists on `cleanup()`.
- [ ] AC12: a failed attempt leaves `_embedding_model` at its pre-attempt value and no index or id map behind.
- [ ] AC13: `len(_skill_ids) == _faiss_index.ntotal` after any sequence of configure/cleanup/configure.
- [ ] AC14: the store dimension equals the model's vector size for encoders and callables without
  `get_sentence_embedding_dimension`; a failing probe keeps the constructor value and warns once.
- [ ] AC15: `search_skills` reads no content for filtered candidates; `count_access=False` changes no counter; defaults are unchanged.
- [ ] `ruff check` is clean on every changed file.

## Validation Commands

- `pytest packages/ai-parrot/tests/skills/test_store_lifecycle.py -q`
- `pytest packages/ai-parrot/tests/unit/test_skill_tenant_store.py -q`
- `pytest packages/ai-parrot/tests/unit/test_skill_tenant_mixin.py -q`
- `pytest packages/ai-parrot/tests/skills/test_routing.py -q`

## Test Specification

See the CREATE block above (spec §4, Module 3): `test_configure_retry_after_failure_persists_on_cleanup`,
`test_failed_shared_attempt_leaves_no_model`, `test_reconfigure_keeps_ids_aligned`,
`test_dimension_probe_for_models_without_dimension_method`, `test_search_filters_before_reading`. Each of the first three
and the last one fails on `dev` today; run them once against the unchanged store to see them red before implementing.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug skills-mixin-tech-debt --feature-id FEAT-1053`), never on `dev`.
2. Read the spec (§1, §2 M3, §4, §5, §7); every `Depends-on` task must be `"done"` in `sdd/tasks/index/skills-mixin-tech-debt.json`.
3. Verify the Codebase Contract against the source before writing code; fix a stale entry first; never use anything
   listed under "Does NOT Exist".
4. Set this task `"in-progress"` (with `started_at`) in the index and commit only that file.
5. Implement from the Implementation Blueprint; complete every `# FILL IN:`; never change a signature or path it fixes.
6. Run the Validation Commands from the worktree root with
   `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-embeddings/src:packages/ai-parrot-server/src` (the shared venv
   is editable-installed against the main checkout).
7. Commit only the files this task lists (never `git add .` / `-A`).
8. Close with `parrot sdd task close TASK-6655 skills-mixin-tech-debt verified` (never move the file by hand), fill in the
   Completion Note, and commit the SDD state.

---

## Completion Note


- Task: TASK-6655
- Feature: skills-mixin-tech-debt
- Implementation SHA: d583a1751c17bf08410c77555e3fe31fb600cbbf
- Closed at (UTC): 2026-12-19T11:09:58+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 (after 3 mistral attempts) · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 103s · Tokens: 373717/2533 |

**AC18 exception (owner-approved, 2026-12-19)**: the M3 dimension probe broke two tests that assert the fake
embedder is never called, so `tests/integration/test_skill_on_demand.py` gained
`_DeterministicEmbedder.get_sentence_embedding_dimension()` (commit a259713e3c). Assertions are unchanged. Outside the
tests, `configure()` runs one inference for a model without that method, even with routing off.
