# TASK-6409: Hide pages derived from forgotten episodes from every brain read

**Feature**: FEAT-1026 — brain reads honour a pending forget
**Spec**: `sdd/specs/dream-service-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6408
**Assigned-to**: unassigned
**Discovered-from**: `issue:a6897dea613c`

---

## Context

A user's forget marks the source episodes `forgotten`. The page distilled from them is deleted later, by
`BrainService.drain_forgotten`. Until then the agent's search and the administrator tools still return it:
for a few minutes normally, and without end when the deletion keeps failing or no process runs the
scheduler (spec §1). This is a privacy control: a doubtful read must return nothing.

---

## Scope

**Ladder**: R7 · reuses `EpisodicMemoryStore.get_forgotten_derivations` (`store.py:1504`) and `BrainService._derived_page_ids` · est. 30 LOC

- `BrainStore.search` and `BrainStore.list_pages` take `exclude`.
- `BrainService.pending_forgotten_pages(tenant_id)`, used by `search`, `list_pages` and `read_page`.
- `cycle_status` reports `pending_forgotten_pages` per tenant.
- New test file; three assertions in `test_service.py` that pinned the gap.

**NOT in scope**: `drain_forgotten`, `_drain_tenant`, `forget_derived`, the episodic store and its backends,
an index, a new tool, the wiki (TASK-6410).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/dream/brain.py` | MODIFY | `exclude` on two reads |
| `packages/ai-parrot/src/parrot/memory/dream/service.py` | MODIFY | the lookup, and three reads that use it |
| `packages/ai-parrot/src/parrot/memory/dream/toolkit.py` | MODIFY | the count in `cycle_status` |
| `packages/ai-parrot/tests/memory/dream/test_service.py` | MODIFY | three assertions in two drain tests |
| `packages/ai-parrot/tests/memory/dream/test_brain_reads.py` | CREATE | tests on the SQLite episode backend |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
import sys                                          # stdlib; new in service.py
from collections.abc import Collection, Sequence    # brain.py:15 imports Sequence only
# test_brain_reads.py
from parrot.memory.dream import BrainService
from parrot.memory.dream.models import brain_admin_grant                       # models.py:36
from parrot.memory.episodic.backends.sqlite import SQLiteEpisodeBackend
from parrot.memory.episodic.models import EpisodeOutcome, EpisodicMemory
from parrot.memory.episodic.store import EpisodicMemoryStore
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/memory/episodic/store.py
async def get_forgotten_derivations(self, namespace_filter: dict[str, Any], limit: int = 500) -> list[EpisodicMemory]: ...  # line 1504
async def mark_forgotten(self, episode_ids: list[str]) -> int: ...

# packages/ai-parrot/src/parrot/memory/dream/service.py
def _derived_page_ids(episode: EpisodicMemory) -> list[str]: ...   # line 175, staticmethod; finished and interrupted publications
async def list_pages(self, tenant_id: str, category: str | None = None) -> list[dict[str, Any]]: ...   # added by TASK-6408
async def read_page(self, tenant_id: str, page_id: str) -> dict[str, Any] | None: ...                   # added by TASK-6408

# the wiki store behind BrainStore._store: rows of both calls carry "concept_id", the page id
async def search_fts(self, query, category=None, limit=10) -> list[dict[str, Any]]: ...
async def list_pages(self, category=None, limit=100, origin=None) -> list[dict[str, Any]]: ...
```

### Does NOT Exist
- ~~an `exclude` argument on the wiki store~~ — filter in `BrainStore`
- ~~`FAISSBackend.get_forgotten_derivations`~~ — the store returns an empty list for it, so nothing is hidden there
- ~~`limit=None` or `limit=-1` for `get_forgotten_derivations`~~ — a negative limit raises `ValueError`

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
      "path": "packages/ai-parrot/src/parrot/memory/dream/toolkit.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/memory/dream/test_service.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/memory/dream/test_brain_reads.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/memory/dream/brain.py#BrainStore",
    "sym:packages/ai-parrot/src/parrot/memory/dream/service.py#BrainService",
    "sym:packages/ai-parrot/src/parrot/memory/dream/toolkit.py#BrainAdminToolkit"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- **Look the forgotten pages up before reading any page.** The drain clears the mark after it deletes the
  page; with the opposite order a drain in between would let the old text through.
- **Do not cap the lookup** at the drain's default of 500.
- Do not catch the lookup's error in `list_pages` or `read_page`: an administrator must see it.
- Line numbers in `service.py` and `toolkit.py` below are those after the previous task.

---

## Implementation Blueprint

### Steps (in order)
1. `brain.py`: the `exclude` parameter — *why*: the service passes it.
2. `service.py`: the lookup, then the three reads.
3. `toolkit.py`: the count.
4. Tests. `test_brain_reads.py` fails on the old code.

### `packages/ai-parrot/src/parrot/memory/dream/brain.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF -- 'from collections.abc import Sequence' packages/ai-parrot/src/parrot/memory/dream/brain.py)
# REPLACE this line (brain.py:15) with the block below
from collections.abc import Collection, Sequence
```
**Why**: type of the new parameter.

### `packages/ai-parrot/src/parrot/memory/dream/brain.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF -- 'max_tokens: int = 600,' packages/ai-parrot/src/parrot/memory/dream/brain.py)
# REPLACE these lines (brain.py:125-126)
        max_tokens: int = 600,
    ) -> str:
# WITH
        max_tokens: int = 600,
        exclude: Collection[str] = (),
    ) -> str:
```
**Why**: `BrainStore.search` signature.

### `packages/ai-parrot/src/parrot/memory/dream/brain.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF -- 'max_tokens: Token budget for the packed text.' packages/ai-parrot/src/parrot/memory/dream/brain.py)
# AFTER — insert below it (brain.py:135); keep the blank lines
            exclude: Page ids never returned; they do not use up ``top_k``.
```
**Why**: docstring.

### `packages/ai-parrot/src/parrot/memory/dream/brain.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF -- 'results = await self._store.search_fts(query, limit=top_k)' packages/ai-parrot/src/parrot/memory/dream/brain.py)
# REPLACE this line (brain.py:141) with the block below
            results = await self._store.search_fts(query, limit=top_k + len(exclude))
```
**Why**: ask for enough rows that the hidden ones cannot crowd out a readable page.

### `packages/ai-parrot/src/parrot/memory/dream/brain.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF -- 'if not results:' packages/ai-parrot/src/parrot/memory/dream/brain.py)
# BEFORE — insert above these lines (brain.py:146); keep the blank lines
        results = [page for page in results if page["concept_id"] not in exclude][:top_k]
```
**Why**: drop the hidden pages before packing.

### `packages/ai-parrot/src/parrot/memory/dream/brain.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF -- 'return await self._store.list_pages(category=category, limit=limit)' packages/ai-parrot/src/parrot/memory/dream/brain.py)
# REPLACE these lines (brain.py:155-159)
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """Return page stubs without bodies, or ``[]`` when the read fails."""
        try:
            return await self._store.list_pages(category=category, limit=limit)
# WITH
        limit: int = 100,
        exclude: Collection[str] = (),
    ) -> list[dict[str, Any]]:
        """Return page stubs without bodies, or ``[]`` when the read fails.

        Args:
            category: Optional category filter.
            limit: Maximum number of stubs returned.
            exclude: Page ids never returned; they do not use up ``limit``.
        """
        try:
            pages = await self._store.list_pages(category=category, limit=limit + len(exclude))
            return [page for page in pages if page["concept_id"] not in exclude][:limit]
```
**Why**: same rule for the listing.

### `packages/ai-parrot/src/parrot/memory/dream/service.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF -- 'import re' packages/ai-parrot/src/parrot/memory/dream/service.py)
# AFTER — insert below it (service.py:13); keep the blank lines
import sys
```
**Why**: `sys.maxsize` is the explicit "no limit" below.

### `packages/ai-parrot/src/parrot/memory/dream/service.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF -- '"""Return packed pages for one scope, or an empty string on any read failure."""' packages/ai-parrot/src/parrot/memory/dream/service.py)
# REPLACE these lines (service.py:158-162)
    async def search(self, query: str, tenant_id: str, max_tokens: int = 600) -> str:
        """Return packed pages for one scope, or an empty string on any read failure."""
        try:
            store = self._registry.get(tenant_id)
            return await store.search(query, max_tokens=max_tokens)
# WITH
    async def pending_forgotten_pages(self, tenant_id: str) -> frozenset[str]:
        """Return the pages derived from forgotten episodes that the drain has not removed yet.

        Every read of the brain leaves these pages out, so a forget takes effect on the next read and
        does not wait for the drain. A read must call this before it reads the pages: the drain clears
        the pending mark only after the page is gone.

        Args:
            tenant_id: The tenant scope to look in.

        Returns:
            The page ids still to be removed, without a limit.

        Raises:
            Exception: Whatever the episodic store raises; a caller must not read the pages then.
        """
        episodes = await self._episodic_store.get_forgotten_derivations(
            {"agent_id": self.agent_id, "tenant_id": tenant_id}, sys.maxsize
        )
        return frozenset(page_id for episode in episodes for page_id in self._derived_page_ids(episode))

    async def search(self, query: str, tenant_id: str, max_tokens: int = 600) -> str:
        """Return packed pages for one scope, or an empty string on any read failure.

        Pages derived from a forgotten episode are left out. If they cannot be listed, the search fails
        closed and returns an empty string.
        """
        try:
            store = self._registry.get(tenant_id)
            pending = await self.pending_forgotten_pages(tenant_id)
            return await store.search(query, max_tokens=max_tokens, exclude=pending)
```
**Why**: the existing `except` branches already turn a failed lookup into an empty result, which is the closed side.

### `packages/ai-parrot/src/parrot/memory/dream/service.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF -- '"""List the pages of an existing scope.' packages/ai-parrot/src/parrot/memory/dream/service.py)
# REPLACE this line (service.py:171) with the block below
        """List the pages of an existing scope, without the ones derived from a forgotten episode.
```
**Why**: docstring.

### `packages/ai-parrot/src/parrot/memory/dream/service.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF -- 'return await store.list_pages(category=category)' packages/ai-parrot/src/parrot/memory/dream/service.py)
# REPLACE this line (service.py:186) with the block below
        return await store.list_pages(category=category, exclude=await self.pending_forgotten_pages(tenant_id))
```
**Why**: the argument is evaluated before the read.

### `packages/ai-parrot/src/parrot/memory/dream/service.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF -- 'The page, or ``None`` when it or its scope does not exist.' packages/ai-parrot/src/parrot/memory/dream/service.py)
# REPLACE this line (service.py:196) with the block below
            The page, or ``None`` when it or its scope does not exist, or a forgotten episode produced it.
```
**Why**: docstring.

### `packages/ai-parrot/src/parrot/memory/dream/service.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF -- 'return await store.get_page(page_id)' packages/ai-parrot/src/parrot/memory/dream/service.py)
# REPLACE these lines (service.py:202-204)
        if store is None:
            return None
        return await store.get_page(page_id)
# WITH
        if store is None or page_id in await self.pending_forgotten_pages(tenant_id):
            return None
        return await store.get_page(page_id)
```
**Why**: a hidden page looks the same as an absent one.

### `packages/ai-parrot/src/parrot/memory/dream/toolkit.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF -- '"""Explicit tenant, else the request tenant (may be None)."""' packages/ai-parrot/src/parrot/memory/dream/toolkit.py)
# AFTER — insert below these lines (toolkit.py:36); keep the blank lines

    async def _pending_count(self, tenant_id: str) -> int | None:
        """Count a scope's forgotten pages still to delete; ``None`` when they cannot be listed."""
        try:
            return len(await self._service.pending_forgotten_pages(tenant_id))
        except Exception as exc:  # noqa: BLE001 - the rest of the status must stay readable
            self.logger.warning("Could not count forgotten pages for tenant %s: %s", tenant_id, exc)
            return None
```
**Why**: a broken episode store must not take the whole status down.

### `packages/ai-parrot/src/parrot/memory/dream/toolkit.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF -- "\"\"\"Lease holder flag, known tenants and each tenant's cycle state.\"\"\"" packages/ai-parrot/src/parrot/memory/dream/toolkit.py)
# REPLACE these lines (toolkit.py:70-72)
        """Lease holder flag, known tenants and each tenant's cycle state."""
        self._require_grant()
        scheduler = self._service.scheduler
# WITH
        """Lease holder flag, each tenant's cycle state and its count of forgotten pages still to delete.

        A forgotten page is never readable, but a count that stays above zero means its deletion keeps
        failing or no process runs the scheduler. ``None`` means the count could not be read.
        """
        self._require_grant()
        scheduler = self._service.scheduler
        tenants = self._service.registry.known_tenants()
```
**Why**: the count is the only sign that a deletion is stuck.

### `packages/ai-parrot/src/parrot/memory/dream/toolkit.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF -- 'tenant_id: scheduler.read_state(tenant_id).model_dump(mode="json")' packages/ai-parrot/src/parrot/memory/dream/toolkit.py)
# REPLACE these lines (toolkit.py:76-79)
            "tenants": {
                tenant_id: scheduler.read_state(tenant_id).model_dump(mode="json")
                for tenant_id in self._service.registry.known_tenants()
            },
# WITH
            "tenants": {tenant_id: scheduler.read_state(tenant_id).model_dump(mode="json") for tenant_id in tenants},
            "pending_forgotten_pages": {tenant_id: await self._pending_count(tenant_id) for tenant_id in tenants},
```
**Why**: a separate key, so each tenant's state keeps its shape.

### `packages/ai-parrot/tests/memory/dream/test_service.py` (MODIFY)
```python
# occurrences: 2 (verified: grep -cF -- 'assert "Cinder aurora" in await brain.search("cinder aurora", "test-tenant")' packages/ai-parrot/tests/memory/dream/test_service.py)
# REPLACE these lines (test_service.py:811-812)
        await store.mark_consolidated([episode.episode_id], page["page_id"])
        assert "Cinder aurora" in await brain.search("cinder aurora", "test-tenant")
# WITH
        await store.mark_consolidated([episode.episode_id], page["page_id"])
        assert await brain.search("cinder aurora", "test-tenant") == ""
```
**Why**: the old assertion pinned the gap.

### `packages/ai-parrot/tests/memory/dream/test_service.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF -- 'assert await brain.drain_forgotten() == []' packages/ai-parrot/tests/memory/dream/test_service.py)
# REPLACE these lines (test_service.py:819-820)
            assert await brain.drain_forgotten() == []
        assert "Cinder aurora" in await brain.search("cinder aurora", "test-tenant")
# WITH
            assert await brain.drain_forgotten() == []
        assert await tenant_brain.get_page(page["page_id"]) is not None
        assert await brain.search("cinder aurora", "test-tenant") == ""
```
**Why**: the page is still stored after the failed deletion, and still hidden.

### `packages/ai-parrot/tests/memory/dream/test_service.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF -- 'assert "Ember lattice" in await brain.search("ember lattice", "acme")' packages/ai-parrot/tests/memory/dream/test_service.py)
# REPLACE this line (test_service.py:857) with the block below
        assert await brain.registry.get("acme").get_page(pages["acme"]) is not None
        assert await brain.search("ember lattice", "acme") == ""
```
**Why**: same, for the tenant whose deletions keep failing.

### `packages/ai-parrot/tests/memory/dream/test_brain_reads.py` (CREATE)
```python
"""Brain reads never return a page derived from a forgotten episode, even before the drain deletes it."""

from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest

from parrot.memory.dream import BrainService
from parrot.memory.dream.models import brain_admin_grant
from parrot.memory.episodic.backends.sqlite import SQLiteEpisodeBackend
from parrot.memory.episodic.models import EpisodeOutcome, EpisodicMemory
from parrot.memory.episodic.store import EpisodicMemoryStore


@pytest.fixture
async def service(tmp_path: Path) -> AsyncIterator[BrainService]:
    """Return a brain on the SQLite episode backend, the only one that lists forgotten episodes."""
    backend = SQLiteEpisodeBackend(tmp_path / "episodes.sqlite3")
    await backend.configure()
    try:
        yield BrainService("agent-a", EpisodicMemoryStore(backend=backend), brain_root=tmp_path / "brains")
    finally:
        await backend.close()


@pytest.fixture
def granted() -> Iterator[None]:
    """Run the test as an authorised administrator request."""
    token = brain_admin_grant.set(True)
    yield
    brain_admin_grant.reset(token)


async def _page(service: BrainService, lesson: str, *, forgotten: bool, interrupted: bool = False) -> str:
    """Write one page of tenant acme from one episode; return the page id.

    ``interrupted`` leaves only the publication intent on the episode, as a cycle that died before it
    marked the episode consolidated does.
    """
    store = service._episodic_store
    episode = EpisodicMemory(
        tenant_id="acme",
        agent_id="agent-a",
        situation="Routing incident",
        action_taken="Applied the procedure",
        outcome=EpisodeOutcome.SUCCESS,
        lesson_learned=lesson,
    )
    await store._backend.store(episode)
    page_id = (await service.registry.get("acme").remember(lesson, title=lesson))["page_id"]
    if interrupted:
        await store._backend.update_metadata([episode.episode_id], {"consolidation_pending": [page_id]})
    else:
        await store.mark_consolidated([episode.episode_id], page_id)
    if forgotten:
        await store.mark_forgotten([episode.episode_id])
    return page_id


@pytest.mark.parametrize("interrupted", [False, True])
async def test_a_forgotten_page_is_hidden_from_every_read(
    service: BrainService, granted: None, interrupted: bool
) -> None:
    """Before any drain, neither the agent nor an administrator reads the page; another page stays readable."""
    hidden = await _page(service, "Saffron routing procedure", forgotten=True, interrupted=interrupted)
    kept = await _page(service, "Cobalt routing procedure", forgotten=False)
    toolkit = service.admin_toolkit()

    for text in (await service.search("routing procedure", "acme"), await toolkit.search("routing procedure", "acme")):
        assert "Cobalt" in text
        assert "Saffron" not in text
    assert [page["concept_id"] for page in await toolkit.list_pages("acme")] == [kept]
    assert await toolkit.read_page(hidden, "acme") is None
    assert (await toolkit.read_page(kept, "acme"))["concept_id"] == kept
    assert (await toolkit.cycle_status())["pending_forgotten_pages"] == {"acme": 1}

    assert await service.drain_forgotten() == [hidden]
    assert (await toolkit.cycle_status())["pending_forgotten_pages"] == {"acme": 0}


async def test_hidden_pages_do_not_use_up_the_result_limit(service: BrainService) -> None:
    """Hidden pages that rank first never push a readable page out of the results."""
    kept = await _page(
        service, "Cobalt note that mentions routing once among many other unrelated words", forgotten=False
    )
    for number in range(6):
        await _page(service, f"Routing routing routing {number}", forgotten=True)

    assert "Cobalt" in await service.search("routing", "acme")
    store = service.registry.get("acme")
    hidden = await service.pending_forgotten_pages("acme")
    assert len(hidden) == 6
    assert [page["concept_id"] for page in await store.list_pages(limit=1, exclude=hidden)] == [kept]


async def test_reads_fail_closed_when_forgotten_episodes_cannot_be_listed(
    service: BrainService, granted: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without the list of forgotten pages the agent reads nothing and an administrator read raises."""
    page_id = await _page(service, "Cobalt routing procedure", forgotten=False)
    toolkit = service.admin_toolkit()

    async def _unavailable(*_args: object) -> list[EpisodicMemory]:
        raise OSError("episode database is locked")

    monkeypatch.setattr(service._episodic_store, "get_forgotten_derivations", _unavailable)

    assert await service.search("cobalt", "acme") == ""
    with pytest.raises(OSError, match="locked"):
        await toolkit.list_pages("acme")
    with pytest.raises(OSError, match="locked"):
        await toolkit.read_page(page_id, "acme")
    status = await toolkit.cycle_status()
    assert set(status["tenants"]) == {"acme"}
    assert status["pending_forgotten_pages"] == {"acme": None}
```
**Why**: the SQLite backend is the only one that lists forgotten episodes, so these tests need their own fixture.

### FILL IN checklist
- None: every block was applied in this order and run against `fabca4b0f4`.

---

## Acceptance Criteria

- [ ] Before any drain, and while the deletion keeps failing, no agent or administrator read returns a page of a forgotten episode; other pages stay readable (spec AC1, AC2)
- [ ] When the forgotten episodes cannot be listed, `search` returns `""` and the administrator reads raise (AC3)
- [ ] Hidden pages do not reduce the number of readable pages returned (AC4)
- [ ] `cycle_status` reports the count per tenant, `None` when unreadable, with its other keys unchanged (AC5)
- [ ] In `test_service.py` only the three listed assertions change
- [ ] `ruff check` reports nothing new on the changed files

---

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/dream/test_brain_reads.py -q`
- `pytest packages/ai-parrot/tests/memory/dream/test_service.py -q`
- `pytest packages/ai-parrot/tests/memory/dream/test_admin_toolkit.py -q`
- `pytest tests/memory/dream/test_brain.py -q`
- `pytest tests/memory/dream/test_unified_brain.py -q`
- `pytest packages/ai-parrot/tests/memory/agent_memory/test_brain_contract.py -q`

---

## Test Specification

| Test | What it proves |
|---|---|
| `test_a_forgotten_page_is_hidden_from_every_read` | all four reads, for finished and interrupted publications; the count before and after the drain |
| `test_hidden_pages_do_not_use_up_the_result_limit` | six better-ranked hidden pages do not push out a readable one |
| `test_reads_fail_closed_when_forgotten_episodes_cannot_be_listed` | empty search, raised administrator reads, a status that still answers |
| two drain tests (changed) | a page whose deletion fails is stored but hidden |

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug dream-service-tech-debt --feature-id FEAT-1026`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/dream-service-tech-debt.json`
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every class/method in "Existing Signatures" still has the listed attributes
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/dream-service-tech-debt.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6409 dream-service-tech-debt verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6409
- Feature: dream-service-tech-debt
- Implementation SHA: a8ec9f32813193a36eb16cef1e1c5f8e95053ee2
- Closed at (UTC): 2026-12-14T17:00:47+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 230s · Tokens: 2374814 in / 10546 out |
