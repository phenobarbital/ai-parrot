# TASK-6356: Seed and configure the opt-in hybrid walk

**Feature**: FEAT-1010 — PageIndex LLM Walk as a Bounded Guided Descent
**Spec**: `sdd/specs/pageindex-llm-walk-guided-descent.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6355
**Assigned-to**: unassigned
**Parallel**: true
**Parallelism notes**: Needs PageIndexRetriever.__init__(walk_settings=...) and search(query, seeds=...) from TASK-6355 (pageindex/retriever.py); settings arrive transitively from TASK-6354.

## Context

Implement M3 and AC8–AC10: run lexical/vector candidate discovery before the optional walk and select its adapter without mutating the light model.

## Scope

**Ladder**: R6 · reuses `HybridPageIndexSearch._llm_rank` (`pageindex/hybrid_search.py:286`) and `search` (`pageindex/hybrid_search.py:311`) · est. ~30 LOC

- Add keyword-only `walk_adapter` and `walk_settings` constructor options and seeded `_llm_rank`.
- Default `search(use_llm_walk=False)`; gather BM25 then vector candidates before the walk, deduplicate then cap seeds.
- Preserve RRF ranking-list order, embedding beam behavior, reranking and existing generation/content loading.
- Update existing hybrid test doubles for the seeded retriever API and add adapter-selection regressions.

**NOT in scope**: provider SDK changes, new dependencies, unrelated refactors, live-model benchmarking,
or files/public APIs beyond the approved spec. Source changes stay within this task's file table.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py` | MODIFY | Optional adapter, seeds and default |
| `packages/ai-parrot/tests/knowledge/pageindex/test_hybrid_search.py` | MODIFY | Hybrid default/seed/model regressions |

## Codebase Contract (Anti-Hallucination)

Verified against `536309abf916c70fb4aa43b4c66c2d536396a4b0` on `dev`. Future imports are explicitly identified below;
they must exist after dependencies land. Recheck anchors in the implementation worktree.

### Verified Imports

Standard-library imports are built in. Pydantic v2 is declared in
`packages/ai-parrot/pyproject.toml`; pytest and pytest-asyncio are already in the workspace.
Keep existing imports used by unchanged code. New imports in the blueprint are listed here.

```python
from typing import Any, Optional, Sequence
from unittest.mock import AsyncMock, MagicMock
import pytest
from parrot.knowledge.pageindex.hybrid_search import HybridPageIndexSearch
from parrot.knowledge.pageindex.llm_adapter import PageIndexLLMAdapter
from parrot.knowledge.pageindex.retriever import PageIndexRetriever
from parrot.knowledge.pageindex.schemas import TreeSearchResult
# TASK-6354 creates settings; TASK-6355 extends retriever constructor/search:
from parrot.knowledge.pageindex.llm_walk import LLMWalkSettings
# Source uses relative .llm_walk; retain asyncio and all existing imports.
```

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py:57
class HybridPageIndexSearch():

# packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py:79
def __init__(self, tree: dict[str, Any], adapter: Optional[PageIndexLLMAdapter]=None, reranker: Optional[Any]=None, model: Optional[str]=None, default_bm25_k: int=20, content_loader: Optional[Callable[[str], Optional[str]]]=None, embedding_store: Optional['NodeEmbeddingStore']=None, embed_fn: Optional[Callable[[list[str]], 'np.ndarray']]=None, use_vec_rank: bool=False, use_embedding_walk: bool=False, *, tree_name: Optional[str]=None, generation_id: int=0):

# packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py:286
async def _llm_rank(self, query: str) -> list[str]:

# packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py:311
async def search(self, query: str, top_k: int=10, use_bm25: bool=True, use_llm_walk: bool=True, use_vec: Optional[bool]=None, use_embedding_walk: Optional[bool]=None, rerank: bool=False) -> list[dict[str, Any]]:

# packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py:19
def __init__(self, tree: dict | list, adapter: PageIndexLLMAdapter, expert_knowledge: Optional[str]=None, model: Optional[str]=None):

# packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py:38
async def search(self, query: str) -> TreeSearchResult:

# packages/ai-parrot/src/parrot/knowledge/pageindex/llm_adapter.py:17
class PageIndexLLMAdapter():

# packages/ai-parrot/src/parrot/knowledge/pageindex/schemas.py:107
class TreeSearchResult(BaseModel):

# packages/ai-parrot/tests/knowledge/pageindex/test_hybrid_search.py:44
def _adapter() -> MagicMock:

# packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py:11
class PageIndexRetriever():
```

Exact existing symbol IDs (also used by the Complexity Contract):

- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py#HybridPageIndexSearch`
- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py#HybridPageIndexSearch.__init__`
- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py#HybridPageIndexSearch._llm_rank`
- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py#HybridPageIndexSearch.search`
- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py#PageIndexRetriever.__init__`
- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py#PageIndexRetriever.search`
- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/llm_adapter.py#PageIndexLLMAdapter`
- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/schemas.py#TreeSearchResult`
- `sym:packages/ai-parrot/tests/knowledge/pageindex/test_hybrid_search.py#_adapter`
- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py#PageIndexRetriever`

### Does NOT Exist

- `walk_adapter` / `walk_settings` constructor arguments do not exist on HybridPageIndexSearch yet.
- `PageIndexRetriever.search(..., seeds=...)` is introduced by TASK-6355; do not assume the base signature already supports it.
- `light_adapter=` is not the hybrid constructor option; the approved name is `walk_adapter=`.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/pageindex/test_hybrid_search.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py#HybridPageIndexSearch",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py#HybridPageIndexSearch.__init__",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py#HybridPageIndexSearch._llm_rank",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py#HybridPageIndexSearch.search",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py#PageIndexRetriever.__init__",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py#PageIndexRetriever.search",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/llm_adapter.py#PageIndexLLMAdapter",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/schemas.py#TreeSearchResult",
    "sym:packages/ai-parrot/tests/knowledge/pageindex/test_hybrid_search.py#_adapter",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py#PageIndexRetriever"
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

1. Add and store the keyword-only walk options — old positional constructors remain valid.
2. Route `_llm_rank` through the selected adapter with `model=None` for a dedicated adapter — the retriever otherwise overwrites its model.
3. Run vector ranking before the walk and construct ordered capped seeds — candidates found by independent signals must be shown first.
4. Set the default off and retain fusion-list order — changing signal execution order must not alter RRF tie behavior.
5. Update fake search signatures and test seed order and adapter identity — a passing mocked ranking alone cannot verify model preservation.

### `packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py` (MODIFY)

- `        use_embedding_walk: bool = False,` — packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py:90; occurrences: 1 (verified with `grep -Fc`).
- `    async def _llm_rank(self, query: str) -> list[str]:` — packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py:286; occurrences: 1 (verified with `grep -Fc`).
- `            llm_ranking = await self._llm_rank(query)` — packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py:362; occurrences: 1 (verified with `grep -Fc`).

```python
# Add Sequence to typing imports; add:
from .llm_walk import LLMWalkSettings

# In __init__, append after generation_id (keyword-only):
#     walk_adapter: Optional[PageIndexLLMAdapter] = None,
#     walk_settings: Optional[LLMWalkSettings] = None,
# Add -> None to __init__, retain existing parameters/body and initialize:
#     self._walk_adapter = walk_adapter
#     self._walk_settings = walk_settings or LLMWalkSettings()

# REPLACE _llm_rank:
async def _llm_rank(self, query: str, seeds: Sequence[str] = ()) -> list[str]:
    """Use the walk adapter or main adapter; require one to be configured."""
    adapter = self._walk_adapter if self._walk_adapter is not None else self._adapter
    if adapter is None:
        raise ValueError("LLM walk requested but no LLM is configured for this toolkit")
    retriever = PageIndexRetriever(
        tree=self._tree,
        adapter=adapter,
        model=None if self._walk_adapter is not None else self._model or adapter.model,
        walk_settings=self._walk_settings,
    )
    result = await retriever.search(query, seeds=seeds)
    return list(result.node_list or [])

# Change search's use_llm_walk default to False.
# MOVE the existing if use_vec block ahead of if use_llm_walk; preserve its body.
# REPLACE the LLM invocation inside if use_llm_walk with:
#     seeds = list(dict.fromkeys([*bm25_ranking, *vec_ranking]))[:self._walk_settings.max_seed_nodes]
#     llm_ranking = await self._llm_rank(query, seeds=seeds)
# FILL IN: update docstrings for off-by-default and seed order; preserve all fusion code.
```

**Why**: A non-null dedicated adapter takes precedence; model=None prevents constructor mutation. Reorder computations but keep the fusion inputs in their original order.

### `packages/ai-parrot/tests/knowledge/pageindex/test_hybrid_search.py` (MODIFY)

- `def _adapter() -> MagicMock:` — packages/ai-parrot/tests/knowledge/pageindex/test_hybrid_search.py:44; occurrences: 1 (verified with `grep -Fc`).
- `async def test_llm_only_returns_walk_order(monkeypatch):` — packages/ai-parrot/tests/knowledge/pageindex/test_hybrid_search.py:82; occurrences: 1 (verified with `grep -Fc`).

```python
# Add dependency-created settings import:
from parrot.knowledge.pageindex.llm_walk import LLMWalkSettings

# Extend existing fake_search(self, query) functions with seeds=(); retain results.
# AFTER the existing test_llm_only_returns_walk_order test, add:
@pytest.mark.asyncio
async def test_hybrid_llm_walk_default_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """Default search returns lexical results with no adapter call."""
    # FILL IN: fake BM25 rank, fail if the adapter is invoked (AC8).

@pytest.mark.asyncio
async def test_hybrid_walk_seeded_from_bm25_and_vec(monkeypatch: pytest.MonkeyPatch) -> None:
    """Seeds preserve BM25-first order, remove duplicates, and honor the cap."""
    # FILL IN: record execution order and seeded retriever call (AC9).

@pytest.mark.asyncio
async def test_hybrid_walk_uses_walk_adapter(monkeypatch: pytest.MonkeyPatch) -> None:
    """The dedicated adapter's model survives a different main model."""
    # FILL IN: real retriever construction; fake only its search/adapter call (AC10).
```

**Why**: Use existing _fixture_tree and _adapter; avoid loading embeddings or making network calls.

### FILL IN checklist

- [ ] Add keyword-only options and seeded method; resolve the correct model.
- [ ] Reorder vector computation; deduplicate BM25/vector candidates before slicing; zero seed limit yields no seeds.
- [ ] Retain fusion/reranker/beam semantics and complete regression tests.

## Acceptance Criteria

- [ ] AC8: default search makes no adapter calls even with an adapter configured.
- [ ] AC9: seeds are deduplicated BM25 then vector IDs, capped by max_seed_nodes; neither signal means empty seeds.
- [ ] AC10: walk_adapter wins, including without a main adapter; its model is unchanged. Main fallback retains existing model resolution.
- [ ] Explicit walk with neither adapter still raises ValueError; all-disabled signals retain the existing error.
- [ ] Fusion ordering, reranker and embedding walk behavior are unchanged; partial/empty LLM results leave other rankings usable.
- [ ] Black (120 columns) and Ruff pass for the changed Python files, when applicable.
- [ ] Scope satisfies spec AC17: no undeclared public API, file or dependency.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/pageindex/test_hybrid_search.py -q`

## Test Specification

Add the three named M3 tests with duplicate candidates, cap=0, BM25-only/vector-only/neither signal,
two distinct adapter models and a main model override. Verify actual constructor behavior does not
mutate the dedicated adapter. Retain all RRF, beam, generation and reranker tests; update test-local
`fake_search(self, query)` to accept seeds wherever the hybrid path calls it.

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


- Task: TASK-6356
- Feature: pageindex-llm-walk-guided-descent
- Implementation SHA: 44d516bf33fdb06a454dbb9b187901daec906ca6
- Closed at (UTC): 2026-12-11T18:41:15+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 131s · Tokens: 580k/6.2k |
