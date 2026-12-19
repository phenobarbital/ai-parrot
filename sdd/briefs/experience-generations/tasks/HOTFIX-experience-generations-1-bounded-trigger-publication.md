# HOTFIX-experience-generations-1: Publish experience generations with bounded triggers and never leak a failed generation

**Feature**: experience-generations — The experience plane is unreadable through wiki federation and has stopped publishing
**Spec**: `sdd/briefs/experience-generations.brief.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: owner report 2026-12-19

---

## Context

`ExperienceIndex.rebuild()` stopped publishing on 2026-12-03. The reduced trigger map (837,573 bytes for 727 lessons) exceeds `max_triggers_bytes` (262,144), and the method returns `-1` at `index.py:138`. By then it has already created the generation directory and written its whole `wiki.db`; the marker write and the pruning never run. Every refresh repeats this, so 471 generations (950 MB) piled up and the hooks still serve the 2026-12-03 snapshot. Task 2 also needs one public way to resolve the published generation. See the brief's Root cause section.

---

## Scope

1. In `packages/ai-parrot/src/parrot/knowledge/wiki/experience/index.py`:
   - Add `import re` and the module constant `_GENERATION_NAME = re.compile(r"^generation-[0-9a-f]{32}$")` — the exact shape `rebuild()` creates (`f"generation-{uuid.uuid4().hex}"`, line 130).
   - Add the public module function `published_generation_dir(plane_dir: Path) -> Path | None` (Google-style docstring). It reads `plane_dir / _MARKER_FILE` through `ExperienceIndex._read_json(..., _MAX_MARKER_BYTES)` and returns `plane_dir / _GENERATIONS_DIR / generation` only when:
     - the marker is a `dict`;
     - `generation` is a `str` that fully matches `_GENERATION_NAME`;
     - that path is a real directory (`lstat` + `stat.S_ISDIR`, so a symlink is rejected);
     - its `wiki.db` passes `ExperienceIndex._regular_file`.
     In every other case (absent, malformed or oversized marker, traversal-shaped or non-uuid name, missing database) it returns `None`. It never raises and never writes.
   - `ExperienceIndex.search`: resolve the generation with `published_generation_dir(self.plane_dir)` instead of its inline marker parsing. Results are unchanged for every marker `rebuild()` writes.
   - Add `ExperienceIndex._bounded_triggers(self, lessons: dict[str, Any], recording_sessions: dict[tuple[str, str], str], max_bytes: int) -> tuple[dict[str, list[dict[str, Any]]], dict[str, int]]`:
     - Only lessons whose `state` is `"candidate"` or `"confirmed"` are eligible — the only states the hook matches (`fastpath.py:444`). The others are counted as `excluded`.
     - Build the map with the existing `_triggers()` over the eligible lessons, so the stub shape does not change. If `len(self._json_bytes(map)) <= max_bytes`, return it with nothing dropped.
     - Otherwise order the eligible lessons by priority — `confirmed` before `candidate`, `repo` before `global` tier, `recorded_at` newest first, then `lesson_id` ascending — and keep the **longest priority prefix** whose map, built by `_triggers()` over that subset, serializes within `max_bytes`. Binary search over the prefix length, or incremental accounting confirmed by a final exact `_json_bytes` check; the result must never exceed the cap. The rest are `dropped`.
     - `_triggers()` iterates `sorted(lessons)`, so the same lessons and cap always give byte-identical output.
     - Return the map and `{"published": <stubs kept>, "dropped": <eligible not kept>, "excluded": <ineligible>}`.
   - `ExperienceIndex.rebuild()`:
     - Compute `max_bytes = min(self.config.max_triggers_bytes, _MAX_HOOK_TRIGGER_BYTES)`; import `_MAX_HOOK_TRIGGER_BYTES` from `fastpath` next to `safe_open` (the hook ignores any larger value, `fastpath.py:246`).
     - Replace `triggers = self._triggers(...)` and the `if len(trigger_payload) > self.config.max_triggers_bytes: return -1` block (lines 136-139) with `_bounded_triggers(..., max_bytes)`. An oversized map no longer stops publication.
     - Publish the clamped `max_bytes` as `"max_triggers_bytes"` in `fastpath.json` (line 158), so the hook reads the bound the publisher used.
     - Add `"triggers": stats` to the generation `metadata` dict. It is also written as the `index.json` marker; `is_stale()` compares only `sources`, so staleness is unaffected.
     - When `stats["dropped"] > 0`, emit one `self.logger.warning` naming the published and dropped counts and `max_bytes`.
     - Remove the new generation directory on **every** exit after `generation_dir.mkdir(...)` (line 134) that does not reach the marker write: the caught `(OSError, TypeError, ValueError)` path and any other exception. Use a `published` flag and `try/finally`; do not swallow exceptions the method does not catch today.
     - Extract the per-directory removal of `_prune_generations` (its `try` body) into `ExperienceIndex._remove_generation(self, path: Path) -> None` and use it in both places, with the same no-symlink, best-effort semantics (failures logged at debug level).
2. In `packages/ai-parrot/src/parrot/knowledge/wiki/experience/models.py`: change the default to `max_triggers_bytes: int = 524288` (line 97). No other field changes.
3. Add the tests in the Test Specification, and update the default dump at `test_models.py:66` to `524288`.

**NOT in scope**:

- `fastpath.py`, `experience_hook.py`, `transitions.py`: sandbox control files for worker experience hooks. `_DEFAULT_HOOK_LIMITS["max_triggers_bytes"]` stays `262_144`; it applies only when `fastpath.json` is absent.
- Wiki federation and `cli.py` (HOTFIX-experience-generations-2).
- Lesson capture: `leading_command` treating `source … &&` and `rtk proxy` prefixes as the executable.
- A `prune` verb or any manual deletion of the existing orphans; the next successful `rebuild()` reclaims them through `_prune_generations`.
- The untracked, machine-local `.parrot/wiki.json`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/experience/index.py` | MODIFY | `published_generation_dir`, `_bounded_triggers`, `_remove_generation`; `rebuild` and `search` changes |
| `packages/ai-parrot/src/parrot/knowledge/wiki/experience/models.py` | MODIFY | default `max_triggers_bytes` = 524288 |
| `packages/ai-parrot/tests/knowledge/wiki/experience/test_index.py` | MODIFY | trimming, cleanup, orphan reclaim, marker resolution, clamped cap |
| `packages/ai-parrot/tests/knowledge/wiki/experience/test_models.py` | MODIFY | default dump |

---

## Codebase Contract (Anti-Hallucination)

### Verified anchors (origin/dev 7db9a5ca1d, 2026-12-19)

Paths are relative to `packages/ai-parrot/src/parrot/knowledge/wiki/experience/` unless stated.

- `index.py:19` — `from parrot.knowledge.wiki.experience.fastpath import safe_open`
- `index.py:27` — `_GENERATIONS_DIR = "generations"`; `index.py:29` — `_MARKER_FILE = "index.json"`; `index.py:33` — `_MAX_MARKER_BYTES = 64 * 1024`
- `index.py:41` — `class ExperienceIndex:`
- `index.py:102` — `async def rebuild(self) -> int:`
- `index.py:130` — `generation = f"generation-{uuid.uuid4().hex}"`; `index.py:131` — `generation_dir = self.plane_dir / _GENERATIONS_DIR / generation`
- `index.py:134` — `generation_dir.mkdir(parents=True, exist_ok=False)`
- `index.py:136` — `triggers = self._triggers(lessons, recording_sessions)`
- `index.py:138` — `if len(trigger_payload) > self.config.max_triggers_bytes:`
- `index.py:158` — `"max_triggers_bytes": self.config.max_triggers_bytes,`
- `index.py:166` — `self._atomic_write(self.plane_dir / _MARKER_FILE, self._json_bytes(metadata))`
- `index.py:167` — `self._prune_generations({generation, previous_generation})`
- `index.py:168` — `except (OSError, TypeError, ValueError):`
- `index.py:175` — `async def search(self, query: str, limit: int = 10) -> list[dict[str, Any]]:`
- `index.py:256` — `def _triggers(` (iterates `sorted(lessons)`)
- `index.py:375` — `def _prune_generations(self, keep: set[str]) -> None:`
- `index.py:399` — `def _marker(self) -> dict[str, Any] | None:`
- `index.py:492` — `def _read_json(path: Path, max_bytes: int) -> Any | None:` (staticmethod)
- `index.py:513` — `def _regular_file(path: Path) -> bool:` (staticmethod)
- `models.py:16` — `LessonState = Literal["candidate", "confirmed", "quarantined", "retired"]`
- `models.py:53` — `class Lesson(BaseModel):` with `tier` (line 60), `state` (line 61) and `recorded_at: str` (line 69)
- `models.py:97` — `max_triggers_bytes: int = 262144`
- `fastpath.py:52` — `_MAX_HOOK_TRIGGER_BYTES = 1_048_576`
- `fastpath.py:444` — `or state not in {"candidate", "confirmed"}`
- `service.py:88` — `await self.index.rebuild()` (the refresh caller; it only logs failures)
- `reducer.py:144-149` — a `lesson.retired` event makes the lesson `retired`
- `packages/ai-parrot/tests/knowledge/wiki/experience/test_index.py:18` — `_record()` event builder; `:76` — `plane` fixture (`tmp_path/primary/.git` plus `PARROT_HOME`); `:183` — `test_rebuild_prunes_superseded_generations` (must keep passing)
- `packages/ai-parrot/tests/knowledge/wiki/experience/test_models.py:66` — `"max_triggers_bytes": 262144,`

### Does NOT Exist

- ~~`published_generation_dir`~~, ~~`_GENERATION_NAME`~~, ~~`ExperienceIndex._bounded_triggers`~~, ~~`ExperienceIndex._remove_generation`~~: this task adds them.
- ~~`import re`~~ in `index.py`: not imported yet.
- ~~`parrot sdd experience prune`~~: no such verb; do not add one.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/experience/index.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/experience/models.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/experience/test_index.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/experience/test_models.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/experience/index.py#ExperienceIndex.rebuild",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/experience/index.py#ExperienceIndex.search",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/experience/index.py#ExperienceIndex._prune_generations",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/experience/models.py#ExperienceConfig"
  ]
}
```

---

## Implementation Notes

- `rebuild()` holds `index.lock` from before `mkdir` until it returns, so no other builder can own a `generation-*` directory while `_prune_generations` or `_remove_generation` runs.
- Keep the class docstring's guarantee that readers stay on the preceding generation: nothing outside the new generation directory is written until the bounded map is known.
- `published_generation_dir` is a module-level function because task 2 imports it from federation. Keep it free of side effects and independent of `ExperienceConfig`.
- Sort explicitly for the prefix: never rely on the dict order of `reduce_events`.
- Keep the diff minimal and do not reformat unrelated lines.

---

## Acceptance Criteria

- [ ] **AC-1**: With more trigger data than `max_triggers_bytes`, `rebuild()` returns the lesson count and publishes `index.json`; `triggers.json` is at most the cap. The marker's `triggers` stats satisfy `published + dropped + excluded == len(lessons)`.
- [ ] **AC-2**: Kept stubs form a priority prefix: a `confirmed` lesson is kept before any `candidate`; with equal state and tier, the newer `recorded_at` wins. Two calls of `_bounded_triggers` with the same input give byte-identical `_json_bytes`.
- [ ] **AC-3**: Quarantined and retired lessons never appear in `triggers.json`. `_write_store` is unchanged.
- [ ] **AC-4**: When `_write_store` raises `OSError`, `rebuild()` returns `-1` and leaves no new `generation-*` directory. When it raises `RuntimeError`, the exception propagates and leaves no new `generation-*` directory. In both cases the previous marker and its generation are untouched.
- [ ] **AC-5**: Pre-existing orphan `generation-<32 hex>` directories not named by the marker are removed by the next successful `rebuild()`; entries whose names do not start with `generation-` are left alone.
- [ ] **AC-6**: `published_generation_dir` returns the generation directory for a marker `rebuild()` wrote, and `None` for: no marker; a marker that is not a dict; `generation` missing, not a string, `"generation-../x"`, or not 32 lowercase hex; a generation directory that is a symlink; a missing `wiki.db`.
- [ ] **AC-7**: `fastpath.json` carries the clamped cap: `ExperienceConfig(max_triggers_bytes=2_000_000)` publishes `1048576`.
- [ ] **AC-8**: `ExperienceConfig().max_triggers_bytes == 524288`.
- [ ] **AC-9**: The validation commands pass and `ruff check` is clean on the changed files.

---

## Validation Commands

- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/knowledge/wiki/experience/test_index.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/knowledge/wiki/experience/test_models.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/knowledge/wiki/experience/test_service.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/knowledge/wiki/experience/test_index.py — additions.
# Reuse the existing plane fixture, _append and the event shape of _record().

def _recorded(lesson_id: str, *, ts: str, executable: str = "gh", tier: str = "repo") -> dict[str, object]:
    """A validated lesson.recorded event like _record(), parameterised by identity, time, family and tier."""


def _retired(lesson_id: str, *, ts: str) -> dict[str, object]:
    """A validated lesson.retired event (build it through validate_event; see models.py RetiredPayload)."""


@pytest.mark.asyncio
async def test_rebuild_trims_oversize_triggers(plane: Path) -> None:
    """40 lessons and a cap that fits only a few: rebuild publishes, triggers.json <= cap,
    marker["triggers"]["dropped"] > 0, and the kept lesson ids are the newest recorded_at."""


def test_bounded_triggers_is_deterministic_and_prefers_confirmed(plane: Path) -> None:
    """Same reduced input twice -> identical bytes; with a cap that fits one stub the confirmed
    lesson (use _confirmation()) is kept over newer candidates."""


@pytest.mark.asyncio
async def test_triggers_exclude_non_hook_states(plane: Path) -> None:
    """A retired lesson is absent from triggers.json and counted in stats["excluded"]."""


@pytest.mark.asyncio
async def test_failed_rebuild_removes_its_generation(plane: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Publish once; then _write_store raising OSError -> -1, and raising RuntimeError -> propagates.
    Either way only the published generation remains and index.json is unchanged."""


@pytest.mark.asyncio
async def test_rebuild_reclaims_orphaned_generations(plane: Path) -> None:
    """Three pre-existing generation-<hex> dirs (each with a wiki.db file) plus an 'interrupted' dir:
    after rebuild only the marker's generation remains among generation-* and 'interrupted' is kept."""


@pytest.mark.parametrize("case", ["no-marker", "not-dict", "traversal", "not-hex", "symlink", "no-db"])
def test_published_generation_dir_rejects_untrusted_markers(plane: Path, case: str) -> None:
    """published_generation_dir returns None for every untrusted marker shape."""


@pytest.mark.asyncio
async def test_fastpath_publishes_clamped_trigger_cap(plane: Path) -> None:
    """ExperienceConfig(max_triggers_bytes=2_000_000) -> fastpath.json max_triggers_bytes == 1_048_576."""
```

---

## Agent Instructions

1. Work in the brief worktree (`fix-experience-generations-experience-generations`), never on `dev`.
2. Read the brief `sdd/briefs/experience-generations.brief.md`.
3. Verify every anchor in the Codebase Contract before editing; if one moved, update the contract first.
4. Implement exactly the Scope; stage only the files listed above.
5. Run the Validation Commands, then commit the code.
6. Close the task with the SDD tooling (never move the file by hand) and fill in the Completion Note.

---

## Completion Note

**Completed by**: sdd-worker (orchestrator), from kimi-k3 attempt 1
**Date**: 2026-12-19
**Notes**:
- Two kimi-k3 attempts were rejected (40 passed / 1 failed) and the engine then refused to re-dispatch with
  `recovery_stale` (issue:fef87537cbce). The user authorised applying attempt 1
  (`e7f4d364a6ba4ac08a1bde2403106c02`) by hand, outside the recovery gate.
- Commits: ef95e7105c (attempt 1's four files), 6662ca45ad (review fixes: confirmed-lesson fixture, tier and
  `lesson_id` ordering tests). Attempt 2's inverted sort was not carried over.
- Task validation on the final HEAD: 43 passed. `parrot sdd lint apply`: no edits, no errors.
- Feedback: coder-feedback:c2163c17f01db2f0b89b8c66, coder-feedback:d8220a151d5ff939ce5e581b.
- Reuse Assessment | bounded publication, marker resolution, generation removal | 3e9ca8833c | index.py callers
- Decision | R7 | grep of the experience package for resolver, removal helper, rmtree | none found; the wiki
  lookup was unavailable (sqlite could not open the database)
- Close | omitted: nothing in scope | unverified: wiki symbol search | risk: none known

**Deviations from spec**: none

**Resolved**: `experience/test_sync.py::test_export_carries_quarantine` asserted the quarantined state from
`triggers.json`, which AC-3 forbids. With the owner's approval (file outside the brief's list) it now asserts the
reduced lesson state and the marker's `excluded` count. Experience and federation tests: 159 passed.
