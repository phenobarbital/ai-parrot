# TASK-6406: forget_derived reports pages it could not delete

**Feature**: FEAT-1024 — the agent brain fails closed on privacy and erasure
**Spec**: `sdd/specs/dream-brain-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6405
**Assigned-to**: unassigned
**Discovered-from**: `issue:6a55618dbac5`

---

## Context

`BrainService.forget_derived` deletes the pages distilled from episodes a user asked to forget. It uses
`BrainStore.delete_pages`, which only logs a storage error, so the caller is told nothing while the page
stays readable (spec §1). `BrainStore.remove_pages` already reports failures; the background drain uses it.

---

## Scope

**Ladder**: R2 · reuses `BrainStore.remove_pages` (`brain.py:197`) · est. 4 LOC

- `forget_derived` calls `remove_pages` and raises `RuntimeError` naming the pages left.
- Remove `BrainStore.delete_pages` and the mention of it in the `remove_pages` docstring.
- Convert `test_brain_delete_pages`; add the failure test.

**NOT in scope**: `drain_forgotten`, `_drain_tenant`, the body of `remove_pages`, a new exception class,
hiding pages while a forget is pending (`issue:a6897dea613c`), the wiki (TASK-6407).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/dream/brain.py` | MODIFY | remove `delete_pages`; `remove_pages` docstring |
| `packages/ai-parrot/src/parrot/memory/dream/service.py` | MODIFY | `forget_derived` |
| `tests/memory/dream/test_brain.py` | MODIFY | one converted test |
| `packages/ai-parrot/tests/memory/dream/test_service.py` | MODIFY | one new test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# packages/ai-parrot/tests/memory/dream/test_service.py (existing): pytest, BrainService, EpisodicMemoryStore
from parrot.memory.dream import BrainService, DistilledKnowledge, DreamConfig   # line 26
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/memory/dream/brain.py
async def delete_pages(self, page_ids: Sequence[str]) -> list[str]: ...                    # line 177, removed here
async def remove_pages(self, page_ids: Sequence[str]) -> tuple[list[str], list[str]]: ...  # line 197
#   -> (handled, failed): handled = deleted or already absent; duplicates handled once; never raises

# packages/ai-parrot/src/parrot/memory/dream/service.py
async def forget_derived(self, tenant_id: str, episodes: Sequence[EpisodicMemory]) -> list[str]: ...  # line 189
#   self._registry.get(tenant_id) raises ValueError for an invalid tenant: keep it
registry   # public attribute/property used by the toolkit: service.registry.get(tenant) -> BrainStore

# packages/ai-parrot/tests/memory/dream/test_service.py — helpers: _store_episode(store, episode), _episode(tenant, lesson);
# fixtures: service (agent-a), fake_episodic_store
```

### Does NOT Exist
- ~~`BrainErasureError`~~ — use `RuntimeError`
- ~~a production caller of `forget_derived`~~ — the agent mixin only checks that the method exists
- ~~`BrainStore.delete_pages` callers other than `forget_derived`~~ (one test aside)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/memory/dream/brain.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/memory/dream/service.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/memory/dream/test_brain.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/memory/dream/test_service.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/memory/dream/brain.py#BrainStore",
    "sym:packages/ai-parrot/src/parrot/memory/dream/service.py#BrainService"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Attempt every page before raising: one stuck page must not keep the others readable.
- Page ids are hashes, so naming them in the error exposes no content.
- `test_brain.py` is not `black`-clean on the base branch: format only the lines you change.

---

## Implementation Blueprint

### Steps (in order)
1. Change `forget_derived` — *why*: it is the only caller of `delete_pages`.
2. Remove `delete_pages` — *why*: a variant that swallows errors should not stay available.
3. Convert the old test and add the failure test.

### `packages/ai-parrot/src/parrot/memory/dream/service.py` (MODIFY — docstring)
```python
# occurrences: 1 (verified: grep -c 'Delete finalized pages and every page an interrupted publication may have written.' packages/ai-parrot/src/parrot/memory/dream/service.py)
# REPLACE the one-line docstring of `forget_derived` (verified: service.py:190) with:
        """Delete finalized pages and every page an interrupted publication may have written.

        Every page is attempted before a failure is reported, and repeating the call is safe.

        Args:
            tenant_id: Tenant scope that owns the pages.
            episodes: Source episodes whose derived pages must go.

        Returns:
            The page ids that no longer exist: deleted, or already absent.

        Raises:
            ValueError: If the tenant id is invalid.
            RuntimeError: If any page could not be deleted; the message names the page ids left.
        """
```

### `packages/ai-parrot/src/parrot/memory/dream/service.py` (MODIFY — call)
```python
# occurrences: 1 (verified: grep -c 'deleted = await store.delete_pages(page_ids)' packages/ai-parrot/src/parrot/memory/dream/service.py)
# REPLACE the last three lines of `forget_derived` (verified: service.py:203-205) with:
        removed, failed = await store.remove_pages(page_ids)
        self.logger.info("Removed %d derived brain page(s) for tenant %s", len(removed), tenant_id)
        if failed:
            raise RuntimeError(f"Could not delete {len(failed)} derived brain page(s): {', '.join(failed)}")
        return removed
```
**Why**: a forget that did not happen must not look like one that did.

### `packages/ai-parrot/src/parrot/memory/dream/brain.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'async def delete_pages' packages/ai-parrot/src/parrot/memory/dream/brain.py)
# DELETE the whole method `delete_pages` (verified: brain.py:177-195).
# occurrences: 1 (verified: grep -c 'Unlike :meth:`delete_pages`' packages/ai-parrot/src/parrot/memory/dream/brain.py)
# REPLACE the two-line paragraph starting `Unlike :meth:` in the `remove_pages` docstring with:
        An absent page counts as handled — the goal is that it no longer exists — and a failed deletion
        is reported, not only logged, so a caller can retry.
```

### `tests/memory/dream/test_brain.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'test_brain_delete_pages' tests/memory/dream/test_brain.py)
# In `test_brain_delete_pages` (verified: test_brain.py:76): rename it, change its docstring, the call and the first assert:
    async def test_brain_remove_pages(self, brain):
        """Deletes existing ids once and counts an unknown id as already gone."""
        handled, failed = await brain.remove_pages([first["page_id"], "mem-unknown", first["page_id"]])

        assert handled == [first["page_id"], "mem-unknown"]
        assert failed == []
# keep the two `remember` lines above the call and the three asserts below unchanged
```

### `packages/ai-parrot/tests/memory/dream/test_service.py` (MODIFY — append at end of file)
```python
async def test_forget_derived_reports_undeleted_pages(
    service: BrainService,
    fake_episodic_store: EpisodicMemoryStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One failed deletion names its page, does not stop the others, and a second call finishes the work."""
    for lesson in ("Use the tungsten rollback procedure", "Use the cobalt restart procedure"):
        await _store_episode(fake_episodic_store, _episode("acme", lesson))
        await service.run_now("acme")  # one cycle per lesson: in one cycle they would share a page
    episodes = await fake_episodic_store._backend.get_recent({"tenant_id": "acme", "agent_id": "agent-a"}, limit=10)
    pages = {episode.metadata["consolidated_into"] for episode in episodes}
    assert len(pages) == 2
    stuck = episodes[0].metadata["consolidated_into"]
    wiki = service.registry.get("acme")._store
    delete_page = wiki.delete_page

    async def flaky(page_id: str) -> bool:
        if page_id == stuck:
            raise OSError("disk I/O error")
        return await delete_page(page_id)

    monkeypatch.setattr(wiki, "delete_page", flaky)
    with pytest.raises(RuntimeError, match=stuck):
        await service.forget_derived("acme", episodes)
    assert [page["concept_id"] for page in await service.registry.get("acme").list_pages()] == [stuck]

    monkeypatch.setattr(wiki, "delete_page", delete_page)
    assert set(await service.forget_derived("acme", episodes)) == pages
    assert await service.registry.get("acme").list_pages() == []
```
**Why**: it fails on the old code, where the call returns normally with the page still there.

### FILL IN checklist
- None: every block was run against `5207d6a2dd`.

---

## Acceptance Criteria

- [ ] A failed deletion makes `forget_derived` raise `RuntimeError` naming the page id, after every other page was attempted; a second call returns every page id (spec AC5)
- [ ] `grep -rn delete_pages packages tests wiki --include='*.py' --include='*.md'` finds nothing (AC6)
- [ ] `drain_forgotten` is unchanged
- [ ] `ruff check` reports nothing new on the changed files

---

## Validation Commands

- `pytest tests/memory/dream/test_brain.py -q`
- `pytest packages/ai-parrot/tests/memory/dream/test_service.py -q`
- `pytest packages/ai-parrot/tests/memory/dream/test_runner_recovery.py -q`

---

## Test Specification

| Test | What it proves |
|---|---|
| `test_brain_remove_pages` | duplicates handled once, an unknown id counts as gone, nothing failed |
| `test_forget_derived_reports_undeleted_pages` | partial failure is reported, does not stop the rest, and is retryable |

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
9. **Close the task** with `parrot sdd task close TASK-6406 dream-brain-tech-debt verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6406
- Feature: dream-brain-tech-debt
- Implementation SHA: 79d92eb7cb0398f9f3ecf30db97e4a786a1d61c3
- Closed at (UTC): 2026-12-14T16:18:08+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi · Backend: nova · Model: moonshotai.kimi-k2.5 · Attempts: 1 · Duration: 159s · Tokens: 955247 in / 4747 out |
