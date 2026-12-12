# TASK-6358: Make bookstore walks opt-in

**Feature**: FEAT-1010 — PageIndex LLM Walk as a Bounded Guided Descent
**Spec**: `sdd/specs/pageindex-llm-walk-guided-descent.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6357
**Assigned-to**: unassigned
**Parallel**: true
**Parallelism notes**: Needs PageIndexToolkit(use_llm_walk=...) and search(use_llm_walk=None) inheritance from TASK-6357 (pageindex/toolkit.py); owns both bookstore files and their two tests.

## Context

Implement M5 and AC14. Configuring an LLM must no longer implicitly enable retrieval walks; bookstore-created toolkits need a real-LLM guard because _NullAdapter is non-null.

## Scope

**Ladder**: R6 · reuses `Bookstore._toolkit` (`bookstore/library.py:378`) and `LibraryPageIndexToolkit.search` (`bookstore/pageindex.py:334`; spec cites :340) · est. ~15 LOC

- Add keyword-only `use_llm_walk=False` to Bookstore and LibraryPageIndexToolkit constructors.
- Store and forward the flag, gating Bookstore's PageIndexToolkit flag with `has_llm`.
- Replace the four has_llm-based overrides with inherited None or the explicit caller value.
- Update docstrings and existing bookstore/facade tests. CLI/MCP configuration plumbing remains deferred.

**NOT in scope**: provider SDK changes, new dependencies, unrelated refactors, live-model benchmarking,
or files/public APIs beyond the approved spec. Source changes stay within this task's file table.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/bookstore/library.py` | MODIFY | Store flag and inherit in book/notebook search |
| `packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py` | MODIFY | Facade constructor and search/retrieve inheritance |
| `packages/ai-parrot/tests/knowledge/bookstore/test_library.py` | MODIFY | Real/no-LLM store behavior |
| `packages/ai-parrot/tests/knowledge/bookstore/test_pageindex_facade.py` | MODIFY | Facade overrides and propagation |

## Codebase Contract (Anti-Hallucination)

Verified against `536309abf916c70fb4aa43b4c66c2d536396a4b0` on `dev`. Future imports are explicitly identified below;
they must exist after dependencies land. Recheck anchors in the implementation worktree.

### Verified Imports

Standard-library imports are built in. Pydantic v2 is declared in
`packages/ai-parrot/pyproject.toml`; pytest and pytest-asyncio are already in the workspace.
Keep existing imports used by unchanged code. New imports in the blueprint are listed here.

```python
from typing import Any, Optional
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock
import pytest
from parrot.knowledge.bookstore.config import LibraryLocation, resolve_locations
from parrot.knowledge.bookstore.library import Bookstore
from parrot.knowledge.bookstore.pageindex import LibraryPageIndexToolkit
from parrot.knowledge.pageindex.toolkit import PageIndexToolkit
# TASK-6357 adds PageIndexToolkit(use_llm_walk=...); no new runtime imports required.
```

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/knowledge/bookstore/library.py:323
def __init__(self, locations: list[LibraryLocation], adapter: Optional[Any]=None, lightweight_model: Optional[str]=None, *, reindex_lock_timeout_s: float=5.0) -> None:

# packages/ai-parrot/src/parrot/knowledge/bookstore/library.py:359
def has_llm(self) -> bool:

# packages/ai-parrot/src/parrot/knowledge/bookstore/library.py:377
def _toolkit(self, scope: str) -> PageIndexToolkit:

# packages/ai-parrot/src/parrot/knowledge/bookstore/library.py:772
async def search_book(self, book_id: str, query: str, top_k: int=8) -> list[dict[str, Any]]:

# packages/ai-parrot/src/parrot/knowledge/bookstore/library.py:1163
async def find_books(self, query: str, top_k: int=5) -> dict[str, Any]:

# packages/ai-parrot/src/parrot/knowledge/bookstore/library.py:302
async def ask_structured(self, *args: Any, **kwargs: Any) -> Any:
# _NullAdapter raises RuntimeError("No LLM configured for the bookstore").

# packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py:132
def __init__(self, project_root: Optional[str | Path]=None, llm_client: Optional[Any]=None, lightweight_model: Optional[str]=None, max_result_chars: Optional[int]=None, **kwargs: Any) -> None:

# packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py:334
async def search(self, tree_name: str, query: str, top_k: int=10, use_bm25: bool=True, use_llm_walk: Optional[bool]=None, rerank: bool=False, categories: Optional[list[str]]=None, metadata_filter: Optional[dict[str, Any]]=None) -> list[dict[str, Any]]:

# packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py:373
async def retrieve(self, tree_name: str, query: str, top_k: int=5) -> str:

# packages/ai-parrot/src/parrot/knowledge/bookstore/config.py:33
class LibraryLocation():

# packages/ai-parrot/src/parrot/knowledge/bookstore/config.py:79
def resolve_locations(cwd: Optional[Path]=None, include_global: bool=True, require_exists: bool=False) -> list[LibraryLocation]:

# packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:303
def __init__(self, adapter: Optional[PageIndexLLMAdapter]=None, storage_dir: Optional[str | Path]=None, reranker: Optional[Any]=None, lightweight_model: Optional[str]=None, model: Optional[str]=None, default_bm25_k: int=20, folder_concurrency: int=4, content_cache_size: int=256, embedding_model: Optional[str]=None, embedding_dimension: int=256, embedding_backend: Optional[str]=None, use_vec_rank: bool=False, use_embedding_walk: bool=False, generation_grace_s: int=3600, lock_timeout_s: float=30.0, scan_injection: bool=True, injection_probability_threshold: float=0.98, read_max_chars: int=12000, agentic_client: Optional[AbstractClient]=None, agentic_budget_chars: int=40000, agentic_max_reads: int=12, agentic_max_tool_calls: int=20, agentic_timeout_s: float=120.0, optimize_on_import: bool=True, optimizer_settings: Optional['OptimizerSettings | dict']=None, *, llm_client: Optional[AbstractClient]=None, max_result_chars: Optional[int]=None, read_only: bool=False, **kwargs: Any):

# packages/ai-parrot/tests/knowledge/bookstore/test_library.py:53
def store(locations, fake_adapter) -> Bookstore:

# packages/ai-parrot/tests/knowledge/bookstore/test_pageindex_facade.py:73
def facade(tmp_path, two_scope_locations) -> LibraryPageIndexToolkit:

# packages/ai-parrot/src/parrot/knowledge/bookstore/library.py:309
class Bookstore():

# packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py:114
class LibraryPageIndexToolkit(AbstractToolkit):

# packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:224
class PageIndexToolkit(AbstractToolkit):
```

Exact existing symbol IDs (also used by the Complexity Contract):

- `sym:packages/ai-parrot/src/parrot/knowledge/bookstore/library.py#Bookstore.__init__`
- `sym:packages/ai-parrot/src/parrot/knowledge/bookstore/library.py#Bookstore.has_llm`
- `sym:packages/ai-parrot/src/parrot/knowledge/bookstore/library.py#Bookstore._toolkit`
- `sym:packages/ai-parrot/src/parrot/knowledge/bookstore/library.py#Bookstore.search_book`
- `sym:packages/ai-parrot/src/parrot/knowledge/bookstore/library.py#Bookstore.find_books`
- `sym:packages/ai-parrot/src/parrot/knowledge/bookstore/library.py#_NullAdapter.ask_structured`
- `sym:packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py#LibraryPageIndexToolkit.__init__`
- `sym:packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py#LibraryPageIndexToolkit.search`
- `sym:packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py#LibraryPageIndexToolkit.retrieve`
- `sym:packages/ai-parrot/src/parrot/knowledge/bookstore/config.py#LibraryLocation`
- `sym:packages/ai-parrot/src/parrot/knowledge/bookstore/config.py#resolve_locations`
- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit.__init__`
- `sym:packages/ai-parrot/tests/knowledge/bookstore/test_library.py#store`
- `sym:packages/ai-parrot/tests/knowledge/bookstore/test_pageindex_facade.py#facade`
- `sym:packages/ai-parrot/src/parrot/knowledge/bookstore/library.py#Bookstore`
- `sym:packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py#LibraryPageIndexToolkit`
- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit`

### Does NOT Exist

- Bookstore and LibraryPageIndexToolkit do not yet have a `use_llm_walk` constructor option.
- `_NullAdapter` is not a real LLM: the test `toolkit._adapter is not None` is insufficient in the bookstore.
- No bookstore CLI/MCP configuration switch is introduced by this spec; do not add one.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/bookstore/library.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/bookstore/test_library.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/bookstore/test_pageindex_facade.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/bookstore/library.py#Bookstore.__init__",
    "sym:packages/ai-parrot/src/parrot/knowledge/bookstore/library.py#Bookstore.has_llm",
    "sym:packages/ai-parrot/src/parrot/knowledge/bookstore/library.py#Bookstore._toolkit",
    "sym:packages/ai-parrot/src/parrot/knowledge/bookstore/library.py#Bookstore.search_book",
    "sym:packages/ai-parrot/src/parrot/knowledge/bookstore/library.py#Bookstore.find_books",
    "sym:packages/ai-parrot/src/parrot/knowledge/bookstore/library.py#_NullAdapter.ask_structured",
    "sym:packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py#LibraryPageIndexToolkit.__init__",
    "sym:packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py#LibraryPageIndexToolkit.search",
    "sym:packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py#LibraryPageIndexToolkit.retrieve",
    "sym:packages/ai-parrot/src/parrot/knowledge/bookstore/config.py#LibraryLocation",
    "sym:packages/ai-parrot/src/parrot/knowledge/bookstore/config.py#resolve_locations",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit.__init__",
    "sym:packages/ai-parrot/tests/knowledge/bookstore/test_library.py#store",
    "sym:packages/ai-parrot/tests/knowledge/bookstore/test_pageindex_facade.py#facade",
    "sym:packages/ai-parrot/src/parrot/knowledge/bookstore/library.py#Bookstore",
    "sym:packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py#LibraryPageIndexToolkit",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit"
  ]
}
```

## Implementation Notes

- Use async adapter calls, Pydantic v2 validation and existing logging patterns.
- No shared-state mutation outside declared files; this task is parallel-safe once dependencies finish.
- Preserve existing test coverage when changing old expectations; do not delete tests to obtain a pass.
- The spec's default budget values are fixed for this task; later real-corpus tuning is deferred.

## Implementation Blueprint

These are planning scaffolds, not a Delegation Contract. Complete each bounded FILL IN item;
no unfinished marker may remain in implementation files. Existing-file blocks are localized edits,
not replacements for the entire file. Anchor occurrence counts are substring counts; repeated
anchors are disambiguated by enclosing function/context below.

### Steps (in order)

1. Add/store the Bookstore switch and forward it as `self.use_llm_walk and self.has_llm` — _NullAdapter must never activate inherited walks.
2. Add the facade keyword-only option and forward it to Bookstore — callers need an in-process opt-in without changing older positional parameters.
3. Forward None/explicit overrides through all four search sites — the configured toolkit, not LLM presence, owns the default.
   Preserve the explicit-True/no-LLM RuntimeError at the facade boundary: the new walk catches adapter failures,
   so relying on `_NullAdapter.ask_structured` to propagate it would silently change this contract.
4. Update tests and descriptions — a configured adapter can still serve ingestion while search remains deterministic.

### `packages/ai-parrot/src/parrot/knowledge/bookstore/library.py` (MODIFY)

- `        reindex_lock_timeout_s: float = 5.0,` — packages/ai-parrot/src/parrot/knowledge/bookstore/library.py:329; occurrences: 1 (verified with `grep -Fc`).
- `                lightweight_model=self.lightweight_model,` — packages/ai-parrot/src/parrot/knowledge/bookstore/library.py:384; occurrences: 1 (verified with `grep -Fc`).
- `use_llm_walk=self.has_llm,` — packages/ai-parrot/src/parrot/knowledge/bookstore/library.py:785, 1198; occurrences: 2 (verified with `grep -Fc`). Change both search_book (tree_name=card.tree_name) and find_books (LIBRARY_NOTEBOOK) contexts.

```python
# Bookstore.__init__: AFTER the keyword-only reindex_lock_timeout_s parameter:
#     use_llm_walk: bool = False,
# In its body, retain every existing assignment and add:
#     self.use_llm_walk = use_llm_walk

# _toolkit: AFTER lightweight_model=self.lightweight_model, add:
#     use_llm_walk=self.use_llm_walk and self.has_llm,

# search_book: toolkit.search(tree_name=card.tree_name, ...):
#     REPLACE use_llm_walk=self.has_llm with use_llm_walk=None.
# find_books: toolkit.search(LIBRARY_NOTEBOOK, query, ...):
#     REPLACE use_llm_walk=self.has_llm with use_llm_walk=None.
# FILL IN: update Bookstore/search_book docstrings to state explicit opt-in.
```

**Why**: None delegates to the toolkit flag, which is already guarded by real LLM availability.

### `packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py` (MODIFY)

- `        max_result_chars: Optional[int] = None,` — packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py:137; occurrences: 1 (verified with `grep -Fc`).
- `        self._store = Bookstore(resolve_locations(cwd), adapter=adapter, lightweight_model=lightweight_model)` — packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py:149; occurrences: 1 (verified with `grep -Fc`).
- `            use_llm_walk = self._store.has_llm` — packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py:360; occurrences: 1 (verified with `grep -Fc`).
- `            use_llm_walk=self._store.has_llm,` — packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py:394; occurrences: 1 (verified with `grep -Fc`).

```python
# LibraryPageIndexToolkit.__init__: after max_result_chars, before **kwargs:
#     *,
#     use_llm_walk: bool = False,
# Keep all older parameters positional-compatible.
# REPLACE self._store construction with:
#     self._store = Bookstore(
#         resolve_locations(cwd), adapter=adapter,
#         lightweight_model=lightweight_model, use_llm_walk=use_llm_walk,
#     )

# search: REMOVE exactly this override block, forwarding the caller's value:
#     if use_llm_walk is None:
#         use_llm_walk = self._store.has_llm
# Retain use_llm_walk=use_llm_walk in the following toolkit.search call.
# AFTER toolkit = await self._toolkit_for(tree_name), before toolkit.search:
#     if use_llm_walk is True and top_k > 0 and not self._store.has_llm:
#         raise RuntimeError("No LLM configured for the bookstore")
# Keep the existing empty result for top_k <= 0 and existing tree routing first.
# retrieve: REPLACE use_llm_walk=self._store.has_llm with use_llm_walk=None.
# FILL IN: update constructor/search docstrings and stale retrieve comment.
```

**Why**: Forwarding None inherits the store configuration; explicit booleans retain their current override behavior.

### `packages/ai-parrot/tests/knowledge/bookstore/test_library.py` (MODIFY)

- `def test_toolkit_receives_grace(store: Bookstore) -> None:` — packages/ai-parrot/tests/knowledge/bookstore/test_library.py:62; occurrences: 1 (verified with `grep -Fc`).

```python
# Add stdlib mock import if needed:
from unittest.mock import AsyncMock, MagicMock

# AFTER the existing test_toolkit_receives_grace test:
@pytest.mark.asyncio
async def test_bookstore_walk_off_by_default(store: Bookstore, book_md: Path) -> None:
    """An LLM-configured store does not walk during default book search."""
    # FILL IN: ingest using existing fixtures; reset mocks before search_book (AC14).
    # FILL IN: assert lexical results and no retrieval walk calls.

@pytest.mark.asyncio
async def test_bookstore_walk_opt_in(
    locations: list[LibraryLocation], fake_adapter: MagicMock, book_md: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Store-level opt-in reaches book and notebook search with a real adapter."""
    # FILL IN: spy on hybrid _llm_rank for both search sites; no shared fixture edits.
    # FILL IN: no-LLM Bookstore(use_llm_walk=True) keeps toolkit switch False.
```

**Why**: Measure retrieval after ingestion; ingestion can legitimately call the same adapter.

### `packages/ai-parrot/tests/knowledge/bookstore/test_pageindex_facade.py` (MODIFY)

- `def facade(tmp_path, two_scope_locations) -> LibraryPageIndexToolkit:` — packages/ai-parrot/tests/knowledge/bookstore/test_pageindex_facade.py:73; occurrences: 1 (verified with `grep -Fc`).

```python
from unittest.mock import AsyncMock, MagicMock

# AFTER the existing facade fixture; preserve it and its callers:
@pytest.mark.asyncio
async def test_facade_walk_inheritance(
    tmp_path: Path, two_scope_locations: list,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Facade constructor and explicit search overrides reach the configured store."""
    # FILL IN: False/True constructor × None/False/True search override (AC14).
    # FILL IN: retrieve inherits None; default with LLM makes no walk calls.
    # FILL IN: explicit True/no-LLM raises RuntimeError with the existing message.
    # FILL IN: top_k <= 0 still returns [] without attempting a walk.
```

**Why**: Cover the facade boundary independently of the Bookstore flag; do not broaden CLI/MCP scope.

### FILL IN checklist

- [ ] Both keyword-only constructor options and Bookstore attribute.
- [ ] Null-adapter gate and all four inherited call sites.
- [ ] Updated user-facing method descriptions and local test assertions.

## Acceptance Criteria

- [ ] AC14: default Bookstore and facade searches with an LLM make zero walk calls.
- [ ] Constructor True enables the walk when a real adapter exists; per-call facade False disables and True enables.
- [ ] search_book, find_books and facade retrieve inherit the configured switch through None.
- [ ] Bookstore(use_llm_walk=True) without a real LLM keeps its underlying toolkit walk flag False.
- [ ] Explicit facade True with no LLM preserves existing failure behavior; ingestion, routing, write policies and output bounds remain intact.
- [ ] Black (120 columns) and Ruff pass for the changed Python files, when applicable.
- [ ] Scope satisfies spec AC17: no undeclared public API, file or dependency.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/bookstore/test_library.py packages/ai-parrot/tests/knowledge/bookstore/test_pageindex_facade.py -q`

## Test Specification

Add `test_bookstore_walk_off_by_default`; cover both book and notebook search sites with existing
local fixtures. Test default, constructor opt-in and explicit facade overrides. Assert actual
walk call counts after resetting ingestion calls. Shared bookstore conftest remains untouched;
use task-local mocks for opt-in walks. Retain the facade no-LLM filtering and bounded retrieve tests.

## Agent Instructions

1. Implement in the feature worktree provisioned by `$sdd-start`; never on `dev`.
2. Read the spec and confirm dependencies are done in `sdd/tasks/index/pageindex-llm-walk-guided-descent.json`.
3. Reverify this contract and anchors before editing. Report spec gaps instead of adding scope.
4. Update task state in the feature index, implement the blueprint and complete every FILL IN item.
5. Activate the shared main-checkout venv and use `PYTHONPATH=packages/ai-parrot/src` in the worktree.
   Never run `uv sync` there. Run the task validation commands; save logs under `artifacts/logs/FEAT-1010/`.
6. Stage and commit only declared implementation files. Finalize using `parrot sdd task finalize`
   with real `TaskCompletionEvidence` and the exact implementation HEAD. The finalizer owns the
   Completion Note and active-to-completed move; do not edit or move them manually.

## Completion Note


- Task: TASK-6358
- Feature: pageindex-llm-walk-guided-descent
- Implementation SHA: 57b4e6dbd199d06b00cee95afb81130f28bcc3a6
- Closed at (UTC): 2026-12-11T19:30:08+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 784s · Tokens: n/a |
