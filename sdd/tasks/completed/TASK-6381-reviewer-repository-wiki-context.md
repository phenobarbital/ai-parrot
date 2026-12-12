# TASK-6381: Wiki context and refresh lifecycle per repository

**Feature**: FEAT-1014 - GitHubReviewer watches several repositories through its single multi-repo GitToolkit
**Spec**: `sdd/specs/multirepo-git-toolkit-agent.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6380
**Assigned-to**: unassigned
**Parallel**: true
**Parallelism notes**: TASK-6380 must land first because both tasks modify packages/ai-parrot/src/parrot/bots/github_reviewer.py and packages/ai-parrot/tests/bots/test_github_reviewer_multirepo.py; serialize overlapping writers in ID order. Consumes repositories and watched lookup helpers created by TASK-6379 through that dependency path.

## Context

Implement module M3 of the approved spec, retaining the legacy single-repository contract. See the module-specific acceptance criteria below.

## Scope

**Ladder**: R7 · reuses `RepoWikiCache.ensure_fresh` / `read_lease` / `paths_for` — verified: `packages/ai-parrot/src/parrot/knowledge/wiki/repo_cache.py:181`, `:222`, `:138`; `create_wiki_store` — verified: `github_reviewer.py:1465`. No per-repository state: Does NOT Exist `_WikiPlane`, `_wiki_planes` (query: `grep -cF '_wiki_planes' github_reviewer.py` → 0) · est. ~90 LOC

- Introduce the private _WikiPlane record from the approved M3 skeleton and replace scalar wiki state with dictionaries keyed by lower-cased repository — because concurrently reviewed repositories must not share store metadata.
- Refresh configured canonical slugs only; attach model-callable wiki tools solely for the primary and open a store for other watched planes — because their prompt context must come from their own clone.
- Register the single warm-up task as in-flight for every watched slug, reuse in-flight refreshes, and cancel/await each distinct task at shutdown — because startup and deliveries can overlap.
- Change _wiki_review_lease to accept repository; update all three review call sites to pass their local repo and select the payload plane in _build_wiki_context — because a lease on the primary cannot protect a second repository.
- Migrate _attach_wiki_toolkits and every scalar wiki read/write in the reviewer and declared existing test file, preserving the minimal stand-in state/bindings already added by M1/M2 — because old fixtures bypass the real constructor.
- Add the five M3 regression cases and keep the unwatched-repository rejection, token budget, failure fallback and cancellation checks — because enrichment must remain optional and bounded.
- Update the full-review _Reviewer._wiki_review_lease stub to accept repository while preserving lease-enter/lease-exit observations — because _gather_full_review_context now supplies its local repo.

**NOT in scope**: toolkit registry/HTTP changes, ToolManager changes, RepoWikiCache changes, new dependencies, shared webhook route changes, or deployment-owned agents/ files. Implement only this module and its declared test/doc edits.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/github_reviewer.py` | MODIFY | Module implementation |
| `packages/ai-parrot/tests/bots/test_github_reviewer_multirepo.py` | MODIFY | Scoped tests and fixture migration |
| `packages/ai-parrot/tests/bots/test_github_reviewer.py` | MODIFY | Scoped tests and fixture migration |
| `packages/ai-parrot/tests/bots/test_github_reviewer_pr_review.py` | MODIFY | Scoped tests and fixture migration |

## Codebase Contract (Anti-Hallucination)

Verified at `d1e013b1159b1ffcc9fc4633832d0d82bd1a931f`. Spec anchor counts were rerun with `grep -cF`; current locations below supersede old spec line numbers. Recheck after prerequisites land.

### Verified Imports

```python
from __future__ import annotations
import asyncio
from dataclasses import dataclass
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, AsyncIterator, Dict, Optional
from parrot.knowledge.wiki.repo_cache import RepoWikiCache
from parrot.knowledge.wiki.search import WikiCombinedSearch
from parrot.knowledge.wiki.store import create_wiki_store, estimate_tokens
from parrot.knowledge.wiki.structural.toolkit import CodeStructuralToolkit
from parrot.knowledge.wiki.toolkit import LLMWikiToolkit
import pytest
from unittest.mock import AsyncMock, MagicMock
from parrot.bots import github_reviewer
from parrot.bots.github_reviewer import GitHubReviewer
```

Production imports above are present in the reviewer/conf sources or their referenced definitions; standard-library imports are runtime-provided. pytest/unittest mocks are used by the existing reviewer tests; pytest, navconfig and Pydantic are declared in the workspace/package manifests. Imports of new symbols must wait for their owning prerequisite, not be treated as existing today.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/bots/github_reviewer.py:749` — `class GitHubReviewer(Agent)`
- `packages/ai-parrot/src/parrot/bots/github_reviewer.py:1441` — `async def _schedule_wiki_warmup(self) -> None`
- `packages/ai-parrot/src/parrot/bots/github_reviewer.py:1463` — `async def _shutdown_wiki_warmup(self) -> None`
- `packages/ai-parrot/src/parrot/bots/github_reviewer.py:1481` — `async def _refresh_wiki_context(self, repository: str) -> Optional[Path]`
- `packages/ai-parrot/src/parrot/bots/github_reviewer.py:1502` — `def _start_wiki_refresh(self, repository: str) -> Optional[asyncio.Task[Optional[Path]]]`
- `packages/ai-parrot/src/parrot/bots/github_reviewer.py:1526` — `async def _await_wiki_refresh(self, task: Optional[asyncio.Task[Optional[Path]]]) -> bool`
- `packages/ai-parrot/src/parrot/bots/github_reviewer.py:1540` — `async def _wiki_review_lease(self) -> AsyncIterator[bool]`
- `packages/ai-parrot/src/parrot/bots/github_reviewer.py:1553` — `def _attach_wiki_toolkits(self, clone_root: Path) -> None`
- `packages/ai-parrot/src/parrot/bots/github_reviewer.py:2653` — `async def _build_wiki_context(self, payload: Dict[str, Any], diff_text: str, *, enabled: bool=True) -> Optional[str]`
- `packages/ai-parrot/src/parrot/knowledge/wiki/repo_cache.py:138` — `def paths_for(self, repository: str) -> RepoCachePaths`
- `packages/ai-parrot/src/parrot/knowledge/wiki/repo_cache.py:181` — `async def ensure_fresh(self, repository: str) -> Optional[RepoCachePaths]`
- `packages/ai-parrot/src/parrot/knowledge/wiki/repo_cache.py:222` — `async def read_lease(self, repository: str, *, timeout: float=0.0) -> AsyncIterator[Optional[RepoCachePaths]]`
- `packages/ai-parrot/src/parrot/knowledge/wiki/store.py:3339` — `def create_wiki_store(storage_dir: str | Path, wiki_name: str='', backend: str='sqlite', **kwargs: Any) -> BaseWikiStore`
- `packages/ai-parrot/src/parrot/knowledge/wiki/store.py:481` — `def estimate_tokens(text: str) -> int`
- `packages/ai-parrot/src/parrot/knowledge/wiki/search.py:91` — `async def search(self, query: str, mode: str='combined', top_k: int=10, tree_name: Optional[str]=None, weights: Optional[dict[str, float]]=None, include_archived: bool=False) -> list[WikiSearchResult]`
- `packages/ai-parrot/tests/bots/test_github_reviewer.py:59` — `class _MinimalReviewer()`
- `packages/ai-parrot/tests/bots/test_github_reviewer.py:331` — `async def test_enrichment_ignores_foreign_payload_repository(self) -> None`
- `packages/ai-parrot/tests/bots/test_github_reviewer_pr_review.py:45` — `class _Reviewer()`
- `packages/ai-parrot/tests/bots/test_github_reviewer_pr_review.py:93` — `async def _wiki_review_lease(self)`
- `packages/ai-parrot/tests/bots/test_github_reviewer_pr_review.py:235` — `class _DispatchReviewer()`

Consumes watched-set helpers from TASK-6379 through TASK-6380. _wiki_toolkits_attached and _wiki_warmup_task remain. The approved spec explicitly defines a private @dataclass _WikiPlane; preserve that skeleton. Primary availability remains tied to attached toolkits; secondary availability requires an opened store plus known branch/build timestamp. Preserve the existing wait budget and token-packing implementation. The one warm-up task returns None; do not assume every reused task returns a Path. Do not change RepoWikiCache. Scope amendment approved by Jesus Lara on 2026-12-12 after the task-time fixture audit: update test_github_reviewer_pr_review.py in M1/M3/M4 and assign existing test_github_reviewer.py fixture migration to the module that changes each contract. This explicitly extends the spec edit-site ownership for tests only; production scope is unchanged.

### Does NOT Exist

- `_WikiPlane` — absent at verification; introduced by this module or explicitly outside scope.
- `GitHubReviewer._wiki_planes` — absent at verification; introduced by this module or explicitly outside scope.
- `GitHubReviewer._wiki_refresh_tasks` — absent at verification; introduced by this module or explicitly outside scope.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/bots/github_reviewer.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/bots/test_github_reviewer_multirepo.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/bots/test_github_reviewer.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/bots/test_github_reviewer_pr_review.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/github_reviewer.py#GitHubReviewer",
    "sym:packages/ai-parrot/src/parrot/bots/github_reviewer.py#GitHubReviewer._schedule_wiki_warmup",
    "sym:packages/ai-parrot/src/parrot/bots/github_reviewer.py#GitHubReviewer._shutdown_wiki_warmup",
    "sym:packages/ai-parrot/src/parrot/bots/github_reviewer.py#GitHubReviewer._refresh_wiki_context",
    "sym:packages/ai-parrot/src/parrot/bots/github_reviewer.py#GitHubReviewer._start_wiki_refresh",
    "sym:packages/ai-parrot/src/parrot/bots/github_reviewer.py#GitHubReviewer._await_wiki_refresh",
    "sym:packages/ai-parrot/src/parrot/bots/github_reviewer.py#GitHubReviewer._wiki_review_lease",
    "sym:packages/ai-parrot/src/parrot/bots/github_reviewer.py#GitHubReviewer._attach_wiki_toolkits",
    "sym:packages/ai-parrot/src/parrot/bots/github_reviewer.py#GitHubReviewer._build_wiki_context",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/repo_cache.py#RepoWikiCache.paths_for",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/repo_cache.py#RepoWikiCache.ensure_fresh",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/repo_cache.py#RepoWikiCache.read_lease",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/store.py#create_wiki_store",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/store.py#estimate_tokens",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/search.py#WikiCombinedSearch.search",
    "sym:packages/ai-parrot/tests/bots/test_github_reviewer.py#_MinimalReviewer",
    "sym:packages/ai-parrot/tests/bots/test_github_reviewer.py#TestWikiLifecycle.test_enrichment_ignores_foreign_payload_repository",
    "sym:packages/ai-parrot/tests/bots/test_github_reviewer_pr_review.py#_Reviewer",
    "sym:packages/ai-parrot/tests/bots/test_github_reviewer_pr_review.py#_Reviewer._wiki_review_lease",
    "sym:packages/ai-parrot/tests/bots/test_github_reviewer_pr_review.py#_DispatchReviewer"
  ]
}
```

## Implementation Notes

Use async I/O and self.logger. Preserve existing authentication changes and unrelated behavior. Retain the approved signatures and public surface. Fill blueprint gaps during implementation; completed files must contain no placeholders. No dependency manifest edits or global fixture changes. Format changed Python with black and lint with ruff.

## Implementation Blueprint

### Steps (in order)

1. Introduce the private _WikiPlane record from the approved M3 skeleton and replace scalar wiki state with dictionaries keyed by lower-cased repository — because concurrently reviewed repositories must not share store metadata.
2. Refresh configured canonical slugs only; attach model-callable wiki tools solely for the primary and open a store for other watched planes — because their prompt context must come from their own clone.
3. Register the single warm-up task as in-flight for every watched slug, reuse in-flight refreshes, and cancel/await each distinct task at shutdown — because startup and deliveries can overlap.
4. Change _wiki_review_lease to accept repository; update all three review call sites to pass their local repo and select the payload plane in _build_wiki_context — because a lease on the primary cannot protect a second repository.
5. Migrate _attach_wiki_toolkits and every scalar wiki read/write in the reviewer and declared existing test file, preserving the minimal stand-in state/bindings already added by M1/M2 — because old fixtures bypass the real constructor.
6. Add the five M3 regression cases and keep the unwatched-repository rejection, token budget, failure fallback and cancellation checks — because enrichment must remain optional and bounded.
7. Update the full-review _Reviewer._wiki_review_lease stub to accept repository while preserving lease-enter/lease-exit observations — because _gather_full_review_context now supplies its local repo.

The three lease anchors intentionally all change: they belong to `review_pull_request`, `strict_review_pull_request`, and `_gather_full_review_context`; each already computes its own local `repo`. Do not replace every primary-repository use globally.

### `packages/ai-parrot/src/parrot/bots/github_reviewer.py` (MODIFY)

| Verbatim anchor | Current lines | Occurrences (`grep -cF`) |
|---|---|---|
| `    async def _schedule_wiki_warmup(self) -> None:` | 1441 | 1 |
| `    async def _shutdown_wiki_warmup(self) -> None:` | 1463 | 1 |
| `    async def _refresh_wiki_context(self, repository: str) -> Optional[Path]:` | 1481 | 1 |
| `    def _start_wiki_refresh(self, repository: str) -> Optional[asyncio.Task[Optional[Path]]]:` | 1502 | 1 |
| `    async def _wiki_review_lease(self) -> AsyncIterator[bool]:` | 1540 | 1 |
| `    async def _build_wiki_context(` | 2653 | 1 |
| `async with self._wiki_review_lease() as wiki_leased:` | 2103, 3525, 4114 | 3 |
| `    def _attach_wiki_toolkits(self, clone_root: Path) -> None:` | 1553 | 1 |

```python
# MODIFY at `    async def _schedule_wiki_warmup(self) -> None:`; occurrences: 1 (verified: packages/ai-parrot/src/parrot/bots/github_reviewer.py:1441; grep -cF).
# ADD the stdlib import beside existing imports and record before GitHubReviewer:
from dataclasses import dataclass

@dataclass
class _WikiPlane:
    """Wiki state of one watched repository."""
    store: Any = None
    branch: Optional[str] = None
    built_at: Optional[datetime] = None
    available: bool = False

# REPLACE constructor scalar state, retaining _wiki_warmup_task/_wiki_toolkits_attached:
self._wiki_planes: Dict[str, _WikiPlane] = {}
self._wiki_refresh_tasks: Dict[str, asyncio.Task[Optional[Path]]] = {}

async def _schedule_wiki_warmup(self) -> None:
    """Own one primary-first warm-up task and register it for every watched repository."""
    # FILL IN: refresh all watched planes; retain failure callback (AC12).
    ...

async def _shutdown_wiki_warmup(self) -> None:
    """Cancel and await every distinct warm-up or refresh task."""
    # FILL IN: deduplicate task objects before cancellation and clear state (AC12).
    ...

async def _refresh_wiki_context(self, repository: str) -> Optional[Path]:
    """Refresh a watched plane using its configured slug; contain enrichment failures."""
    # FILL IN: store/metadata per slug; attach primary tools only (AC9/10/11).
    ...

def _start_wiki_refresh(self, repository: str) -> Optional[asyncio.Task[Optional[Path]]]:
    """Start or reuse this watched repository's in-flight refresh."""
    # FILL IN: canonical slug in I/O, lower-case key in state (AC9/12).
    ...

@asynccontextmanager
async def _wiki_review_lease(self, repository: str) -> AsyncIterator[bool]:
    """Hold that watched repository's read lease for one review."""
    # FILL IN: unavailable or unwatched planes yield False; retain AsyncExitStack (AC9/10).
    ...

async def _build_wiki_context(
    self, payload: Dict[str, Any], diff_text: str, *, enabled: bool = True
) -> Optional[str]:
    """Build token-bounded context from the payload repository's available plane."""
    # FILL IN: replace scalar reads with selected plane; preserve packing/search (AC10).
    ...

# At all three verified review call sites, use the local repo:
async with self._wiki_review_lease(repo) as wiki_leased:
    # Retain the existing review body verbatim.
    ...
# In _attach_wiki_toolkits, record the primary store in _wiki_planes instead of _wiki_store.
```

**Why**: This block fixes the approved interface and wiring while leaving bounded behavior/test details to the executor. Modify only the selected methods/sections; preserve surrounding implementation.

### `packages/ai-parrot/tests/bots/test_github_reviewer_multirepo.py` (MODIFY)

This file does not exist on the current base: TASK-6379 creates it. Planned prerequisite anchor: `"""Multi-repository GitHubReviewer regression tests (FEAT-1014)."""` (one occurrence required after dependencies land). Verify that exact line and append the module tests without replacing earlier tests. It is not claimed as a current source anchor.

```python
# APPEND after verifying the TASK-6379 module docstring; retain all existing tests/imports.
@pytest.mark.asyncio
async def test_refresh_uses_configured_slug(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify refresh uses configured slug."""
    # FILL IN: implement the exact test matrix below; bounded by M3 acceptance criteria.
    ...

@pytest.mark.asyncio
async def test_refresh_refuses_unwatched_repository(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify refresh refuses unwatched repository."""
    # FILL IN: implement the exact test matrix below; bounded by M3 acceptance criteria.
    ...

@pytest.mark.asyncio
async def test_wiki_context_selected_by_payload_repository(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify wiki context selected by payload repository."""
    # FILL IN: implement the exact test matrix below; bounded by M3 acceptance criteria.
    ...

@pytest.mark.asyncio
async def test_wiki_tools_attached_for_primary_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify wiki tools attached for primary only."""
    # FILL IN: implement the exact test matrix below; bounded by M3 acceptance criteria.
    ...

@pytest.mark.asyncio
async def test_warmup_refreshes_every_watched_repository(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify warmup refreshes every watched repository."""
    # FILL IN: implement the exact test matrix below; bounded by M3 acceptance criteria.
    ...
```

**Why**: These are the spec-named regressions, colocated in its sole new test file. Complete bodies with fake I/O; no real GitHub, Jira, Telegram or LLM calls. Test execution must reach the production path under test, not only a stub that duplicates it.

### `packages/ai-parrot/tests/bots/test_github_reviewer.py` (MODIFY)

| Verbatim anchor | Current lines | Occurrences (`grep -cF`) |
|---|---|---|
| `class _MinimalReviewer:` | 59 | 1 |
| `    async def test_enrichment_ignores_foreign_payload_repository(self) -> None:` | 331 | 1 |

```python
# MODIFY at `class _MinimalReviewer:`; occurrences: 1 (verified: packages/ai-parrot/tests/bots/test_github_reviewer.py:59; grep -cF).
# MODIFY _MinimalReviewer at its verified class/state anchors.
# FILL IN: initialize single-repository watched state, bind the M1/M2 helpers, and replace
# scalar wiki attributes with _wiki_planes/_wiki_refresh_tasks (AC9-12, legacy compatibility).
# Use github_reviewer._WikiPlane once the production record exists; do not add a duplicate record.
# Migrate every scalar wiki fixture/assertion in this file, preserving budgets and failure cases.

# RETAIN the test name at the verified anchor; use a genuinely unwatched repository:
async def test_enrichment_ignores_foreign_payload_repository(self) -> None:
    """Unwatched payloads cannot refresh or lease a repository cache entry."""
    # FILL IN: assert the cache was never called, and the review stays diff-only (AC9/10).
    ...

# FILL IN: adapt lease calls/mocks to accept repository, while retaining warm-up cancellation
# and bounded-wait assertions. Preserve all unrelated tests and their stand-in bindings.
```

**Why**: This block fixes the approved interface and wiring while leaving bounded behavior/test details to the executor. Modify only the selected methods/sections; preserve surrounding implementation.

### `packages/ai-parrot/tests/bots/test_github_reviewer_pr_review.py` (MODIFY)

| Verbatim anchor | Current lines | Occurrences (`grep -cF`) |
|---|---|---|
| `class _Reviewer:` | 45 | 1 |
| `    async def _wiki_review_lease(self):  # noqa: ANN202 - test double` | 93 | 1 |
| `class _DispatchReviewer:` | 235 | 1 |

```python
# MODIFY at `class _Reviewer:`; occurrences: 1 (verified: packages/ai-parrot/tests/bots/test_github_reviewer_pr_review.py:45; grep -cF).
# MODIFY _Reviewer at the verified no-argument lease stub; retain existing imports.
@asynccontextmanager
async def _wiki_review_lease(self, repository: str) -> AsyncIterator[bool]:
    '''Expose the lease lifecycle while accepting the review repository.'''
    self.events.append("lease-enter")
    self.lease_held = True
    try:
        yield True
    finally:
        self.lease_held = False
        self.events.append("lease-exit")
# FILL IN: assert the supplied repository matches the gathered context without weakening
# the existing lifecycle/event-order checks (AC9/10). Keep all external operations mocked.
```

**Why**: This block fixes the approved interface and wiring while leaving bounded behavior/test details to the executor. Modify only the selected methods/sections; preserve surrounding implementation.

### FILL IN checklist

- [ ] Introduce the private _WikiPlane record from the approved M3 skeleton and replace scalar wiki state with dictionaries keyed by lower-cased repository — because concurrently reviewed repositories must not share store metadata.
- [ ] Refresh configured canonical slugs only; attach model-callable wiki tools solely for the primary and open a store for other watched planes — because their prompt context must come from their own clone.
- [ ] Register the single warm-up task as in-flight for every watched slug, reuse in-flight refreshes, and cancel/await each distinct task at shutdown — because startup and deliveries can overlap.
- [ ] Change _wiki_review_lease to accept repository; update all three review call sites to pass their local repo and select the payload plane in _build_wiki_context — because a lease on the primary cannot protect a second repository.
- [ ] Migrate _attach_wiki_toolkits and every scalar wiki read/write in the reviewer and declared existing test file, preserving the minimal stand-in state/bindings already added by M1/M2 — because old fixtures bypass the real constructor.
- [ ] Add the five M3 regression cases and keep the unwatched-repository rejection, token budget, failure fallback and cancellation checks — because enrichment must remain optional and bounded.
- [ ] Update the full-review _Reviewer._wiki_review_lease stub to accept repository while preserving lease-enter/lease-exit observations — because _gather_full_review_context now supplies its local repo.

## Acceptance Criteria

- [ ] **AC9** — `RepoWikiCache` receives the configured `owner/name` slug for every watched repository and is never called for an unwatched one.
- [ ] **AC10** — The review prompt of a watched repository carries the context block built from that repository's plane; a failed refresh leaves the review diff-only.
- [ ] **AC11** — Wiki toolkits are attached once, for the primary repository only.
- [ ] **AC12** — The warm-up refreshes every watched repository in one owned task that shutdown cancels.

- [ ] No changes beyond the declared files; preserve AC25/AC26 scope. Complete all blueprint gaps and run the task validation commands.

## Validation Commands

- `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src pytest packages/ai-parrot/tests/bots/test_github_reviewer_multirepo.py -q`
- `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src pytest packages/ai-parrot/tests/bots/test_github_reviewer.py -q`
- `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src pytest packages/ai-parrot/tests/bots/test_github_reviewer_pr_review.py -q`

## Test Specification

| Test | Required assertion / cases |
|---|---|
| `test_refresh_uses_configured_slug` | `ensure_fresh` receives the configured spelling for a watched repository given in another case |
| `test_refresh_refuses_unwatched_repository` | an unwatched payload repository cannot select a cache entry |
| `test_wiki_context_selected_by_payload_repository` | the context block comes from the plane of the PR's repository |
| `test_wiki_tools_attached_for_primary_only` | refreshing a non-primary repository opens a store and attaches no toolkit |
| `test_warmup_refreshes_every_watched_repository` | one warm-up task covers every watched repository, primary first |

## Agent Instructions

1. Work in the feature worktree provisioned by `parrot sdd worktree ensure --slug multirepo-git-toolkit-agent --feature-id FEAT-1014`, never directly on dev.
2. Read the spec and confirm dependencies are done in `sdd/tasks/index/multirepo-git-toolkit-agent.json`.
3. Reverify this contract, including prerequisite-created test anchors, before implementation. Stop on undeclared scope or missing anchors.
4. Implement only declared files, complete every FILL IN item, and run narrow validation with both source roots on PYTHONPATH. Save logs under `artifacts/logs/FEAT-1014/`.
5. Commit only task implementation files. Finalize using `parrot sdd task finalize` with real TaskCompletionEvidence and the exact implementation HEAD; let it own completion notes and the active-to-completed move.

## Completion Note


- Task: TASK-6381
- Feature: multirepo-git-toolkit-agent
- Implementation SHA: 5e60376bdb394292d715015e511a411b86b1956f
- Closed at (UTC): 2026-12-12T01:22:08+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 2 · Duration: 785s · Tokens: 4828480 in / 24805 out |
