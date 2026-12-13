# TASK-6357: Make toolkit walks opt-in and route the light adapter

**Feature**: FEAT-1010 — PageIndex LLM Walk as a Bounded Guided Descent
**Spec**: `sdd/specs/pageindex-llm-walk-guided-descent.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6356
**Assigned-to**: unassigned
**Parallel**: true
**Parallelism notes**: Needs HybridPageIndexSearch(walk_adapter=..., walk_settings=...) from TASK-6356 (pageindex/hybrid_search.py); retriever seeded/settings API and LLMWalkSettings are available transitively.

## Context

Implement M4 and AC11–AC13. Toolkit search, retrieve and agentic stage-1 search inherit an explicit off-by-default flag; direct scoped retriever search remains available and bounded.

## Scope

**Ladder**: R6 · reuses `OptimizerSettings` validation pattern (`pageindex/toolkit.py:373`) and `_light_adapter` (`pageindex/toolkit.py:351`) · est. ~35 LOC

- Add keyword-only `use_llm_walk=False` and model-or-dict `llm_walk_settings` options.
- Make per-call search tri-state: None inherits, explicit True/False overrides.
- Pass the light adapter and settings through both hybrid constructors; use light adapter/model=None in scoped retrievers.
- Gate retrieve and agentic stage-1 walks; cover end-to-end opt-in and scoped bounded search in existing toolkit tests.
- Do not suppress the separate agentic reasoning/read phase: AC11 concerns only its stage-1 search.

**NOT in scope**: provider SDK changes, new dependencies, unrelated refactors, live-model benchmarking,
or files/public APIs beyond the approved spec. Source changes stay within this task's file table.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py` | MODIFY | Default/settings and five integration call sites |
| `packages/ai-parrot/tests/knowledge/pageindex/test_toolkit.py` | MODIFY | Configuration, integration and scoped regressions |
| `packages/ai-parrot/tests/knowledge/pageindex/test_toolkit_no_llm.py` | MODIFY | No-LLM tri-state behavior |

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
from parrot.knowledge.pageindex.llm_adapter import PageIndexLLMAdapter
from parrot.knowledge.pageindex.retriever import PageIndexRetriever
from parrot.knowledge.pageindex.hybrid_search import HybridPageIndexSearch
from parrot.knowledge.pageindex.toolkit import PageIndexToolkit
from parrot.knowledge.pageindex.schemas import TreeSearchResult
# TASK-6354 supplies these; TASK-6356 supplies hybrid walk kwargs:
from parrot.knowledge.pageindex.llm_walk import LLMWalkSettings
from parrot.knowledge.pageindex.schemas import WalkStep
# Source uses relative .llm_walk; keep unchanged imports.
```

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:303
def __init__(self, adapter: Optional[PageIndexLLMAdapter]=None, storage_dir: Optional[str | Path]=None, reranker: Optional[Any]=None, lightweight_model: Optional[str]=None, model: Optional[str]=None, default_bm25_k: int=20, folder_concurrency: int=4, content_cache_size: int=256, embedding_model: Optional[str]=None, embedding_dimension: int=256, embedding_backend: Optional[str]=None, use_vec_rank: bool=False, use_embedding_walk: bool=False, generation_grace_s: int=3600, lock_timeout_s: float=30.0, scan_injection: bool=True, injection_probability_threshold: float=0.98, read_max_chars: int=12000, agentic_client: Optional[AbstractClient]=None, agentic_budget_chars: int=40000, agentic_max_reads: int=12, agentic_max_tool_calls: int=20, agentic_timeout_s: float=120.0, optimize_on_import: bool=True, optimizer_settings: Optional['OptimizerSettings | dict']=None, *, llm_client: Optional[AbstractClient]=None, max_result_chars: Optional[int]=None, read_only: bool=False, **kwargs: Any):

# packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:628
def _search_for(self, tree_name: str) -> HybridPageIndexSearch:

# packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:1253
def _agentic_search(self, tree_name: str, tree: dict[str, Any]) -> HybridPageIndexSearch:

# packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:1798
async def search(self, tree_name: str, query: str, top_k: int=10, use_bm25: bool=True, use_llm_walk: bool=True, rerank: bool=False, categories: Optional[list[str]]=None, metadata_filter: Optional[dict[str, Any]]=None) -> list[dict[str, Any]]:

# packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:1868
async def retrieve(self, tree_name: str, query: str, top_k: int=5) -> str:

# packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:1370
async def agentic_retrieve(self, tree_name: str, query: str, top_k: int=5, draft_answer: bool=True, budget_chars: Optional[int]=None, max_reads: Optional[int]=None, timeout_s: Optional[float]=None) -> dict[str, Any]:

# packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:1906
async def search_documents_scoped(self, tree_names: list[str], query: str, include_tree_context: bool=False, max_trees: int=_MAX_TREES_HARD_CAP) -> dict[str, Any]:

# packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py:79
def __init__(self, tree: dict[str, Any], adapter: Optional[PageIndexLLMAdapter]=None, reranker: Optional[Any]=None, model: Optional[str]=None, default_bm25_k: int=20, content_loader: Optional[Callable[[str], Optional[str]]]=None, embedding_store: Optional['NodeEmbeddingStore']=None, embed_fn: Optional[Callable[[list[str]], 'np.ndarray']]=None, use_vec_rank: bool=False, use_embedding_walk: bool=False, *, tree_name: Optional[str]=None, generation_id: int=0):

# packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py:19
def __init__(self, tree: dict | list, adapter: PageIndexLLMAdapter, expert_knowledge: Optional[str]=None, model: Optional[str]=None):

# packages/ai-parrot/src/parrot/knowledge/pageindex/llm_adapter.py:17
class PageIndexLLMAdapter():

# packages/ai-parrot/tests/knowledge/pageindex/test_toolkit.py:69
def toolkit(tmp_path: Path) -> PageIndexToolkit:

# packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py:11
class PageIndexRetriever():

# packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py:57
class HybridPageIndexSearch():

# packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:224
class PageIndexToolkit(AbstractToolkit):

# packages/ai-parrot/src/parrot/knowledge/pageindex/schemas.py:107
class TreeSearchResult(BaseModel):
```

Exact existing symbol IDs (also used by the Complexity Contract):

- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit.__init__`
- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit._search_for`
- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit._agentic_search`
- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit.search`
- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit.retrieve`
- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit.agentic_retrieve`
- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit.search_documents_scoped`
- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py#HybridPageIndexSearch.__init__`
- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py#PageIndexRetriever.__init__`
- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/llm_adapter.py#PageIndexLLMAdapter`
- `sym:packages/ai-parrot/tests/knowledge/pageindex/test_toolkit.py#toolkit`
- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py#PageIndexRetriever`
- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py#HybridPageIndexSearch`
- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit`
- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/schemas.py#TreeSearchResult`

### Does NOT Exist

- PageIndexToolkit currently has no constructor use_llm_walk or llm_walk_settings parameter.
- `_use_llm_walk` and `_llm_walk_settings` are new attributes in this task.
- Hybrid `walk_adapter`/`walk_settings` kwargs arrive from TASK-6356; no `light_adapter` constructor keyword exists.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/pageindex/test_toolkit.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/pageindex/test_toolkit_no_llm.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit.__init__",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit._search_for",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit._agentic_search",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit.search",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit.retrieve",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit.agentic_retrieve",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit.search_documents_scoped",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py#HybridPageIndexSearch.__init__",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py#PageIndexRetriever.__init__",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/llm_adapter.py#PageIndexLLMAdapter",
    "sym:packages/ai-parrot/tests/knowledge/pageindex/test_toolkit.py#toolkit",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py#PageIndexRetriever",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py#HybridPageIndexSearch",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/schemas.py#TreeSearchResult"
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

1. Add settings beside the existing embedding flags and validate once — follow the existing OptimizerSettings model-or-dict pattern.
2. Wire cached and request-local hybrid constructors — otherwise normal and agentic retrieval would diverge.
3. Resolve the tri-state search flag before the existing no-LLM check — explicit False must override constructor True.
4. Gate retrieve and agentic stage-1, and route scoped search through the light adapter without a heavy model override — preserve both default cost and model identity.
5. Update toolkit-local test doubles and cover real walk integration — mocks alone would miss wrong adapter routing.

### `packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py` (MODIFY)

- `        read_only: bool = False,` — packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:333; occurrences: 1 (verified with `grep -Fc`).
- `        self._use_embedding_walk = use_embedding_walk` — packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:365; occurrences: 1 (verified with `grep -Fc`).
- `                use_embedding_walk=self._use_embedding_walk,` — packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:643; occurrences: 1 (verified with `grep -Fc`).
- `            use_embedding_walk=self._use_embedding_walk,` — packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:643, 1266; occurrences: 2 (verified with `grep -Fc`). Use `def _agentic_search` → `return HybridPageIndexSearch(`; the more-indented occurrence belongs to `_search_for`.
- `        use_llm_walk: bool = True,` — packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:1804; occurrences: 1 (verified with `grep -Fc`).
- `        llm_walk = use_llm_walk and self._adapter is not None` — packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:1823; occurrences: 1 (verified with `grep -Fc`).
- `use_llm_walk=self._adapter is not None,` — packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:1459, 1886; occurrences: 2 (verified with `grep -Fc`). Change both: agentic_retrieve uses `_agentic_search(...).search` within wait_for; retrieve uses `candidates = await engine.search`.
- `            retriever = PageIndexRetriever(` — packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:1976; occurrences: 1 (verified with `grep -Fc`).

```python
from .llm_walk import LLMWalkSettings

# __init__: AFTER read_only, before **kwargs (all existing parameters unchanged):
#     use_llm_walk: bool = False,
#     llm_walk_settings: Optional["LLMWalkSettings | dict"] = None,
# AFTER self._use_embedding_walk assignment:
#     self._use_llm_walk = use_llm_walk
#     self._llm_walk_settings = (
#         LLMWalkSettings.model_validate(llm_walk_settings or {})
#         if isinstance(llm_walk_settings, dict) or llm_walk_settings is None
#         else llm_walk_settings
#     )

# _search_for: inside engine = HybridPageIndexSearch(...), after embedding-walk kwarg:
#     walk_adapter=self._light_adapter,
#     walk_settings=self._llm_walk_settings,
# _agentic_search: inside return HybridPageIndexSearch(...), add the same kwargs.

# search: change the signature's flag to:
#     use_llm_walk: Optional[bool] = None,
# REPLACE llm_walk assignment with:
#     use_llm_walk = self._use_llm_walk if use_llm_walk is None else use_llm_walk
#     llm_walk = use_llm_walk and self._adapter is not None
# Preserve the following no-LLM check and filtering/overfetch logic.

# agentic_retrieve: candidates = await asyncio.wait_for(
#     self._agentic_search(tree_name, tree).search(...
#         use_llm_walk=self._use_llm_walk and self._adapter is not None,
# retrieve: candidates = await engine.search(...
#         use_llm_walk=self._use_llm_walk and self._adapter is not None,

# search_documents_scoped: REPLACE the retriever constructor block with:
#     retriever = PageIndexRetriever(
#         tree=tree,
#         adapter=self._light_adapter if self._light_adapter is not None else self._adapter,
#         model=None if self._light_adapter is not None else self._model,
#         walk_settings=self._llm_walk_settings,
#     )
# FILL IN: complete constructor/search docstrings for settings and tri-state semantics.
```

**Why**: The two repeated anchors refer to different enclosing methods; change both explicitly. Scoped search is an explicit direct LLM surface and is not gated by the hybrid default.

### `packages/ai-parrot/tests/knowledge/pageindex/test_toolkit.py` (MODIFY)

- `def toolkit(tmp_path: Path) -> PageIndexToolkit:` — packages/ai-parrot/tests/knowledge/pageindex/test_toolkit.py:69; occurrences: 1 (verified with `grep -Fc`).

```python
from parrot.knowledge.pageindex.llm_walk import LLMWalkSettings
from parrot.knowledge.pageindex.schemas import WalkStep

# Preserve toolkit fixture; append new tests after it and update old fake_search
# signatures to accept seeds when called through HybridPageIndexSearch.
@pytest.mark.asyncio
async def test_toolkit_search_tristate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """None inherits constructor configuration while explicit booleans win."""
    # FILL IN: constructor False/True × call None/False/True; inspect engine flag.

@pytest.mark.asyncio
async def test_toolkit_retrieve_walk_off_by_default(tmp_path: Path) -> None:
    """Default retrieval avoids the walk despite a configured adapter."""
    # FILL IN: prebuild a tree; reset ingestion mocks before measuring search calls.

def test_toolkit_walk_settings_from_dict(tmp_path: Path) -> None:
    """A settings dictionary validates once and reaches both engine constructors."""
    # FILL IN: dict/model/invalid budgets, cached and _agentic_search engines.

@pytest.mark.asyncio
async def test_toolkit_search_walk_enabled_end_to_end(tmp_path: Path) -> None:
    """A real walk plus BM25 returns fused results over a multilevel tree."""
    # FILL IN: scripted WalkStep adapter; test light adapter.model stays light.

@pytest.mark.asyncio
async def test_search_documents_scoped_bounded(tmp_path: Path) -> None:
    """Scoped search obeys configured walk budgets on a large tree."""
    # FILL IN: local 1,106-node fixture, no imports from another task's test module.
# FILL IN: assert agentic stage-1 off/on independently of its later reasoning calls.
```

**Why**: Integration tests live in this existing file as required by the R6 module scope; no new test file or shared conftest is needed.

### `packages/ai-parrot/tests/knowledge/pageindex/test_toolkit_no_llm.py` (MODIFY)

- `async def test_llm_walk_only_without_adapter_raises(tmp_path: Path) -> None:` — packages/ai-parrot/tests/knowledge/pageindex/test_toolkit_no_llm.py:163; occurrences: 1 (verified with `grep -Fc`).

```python
# Preserve test_llm_walk_only_without_adapter_raises, then add a parameterized neighbor:
@pytest.mark.asyncio
@pytest.mark.parametrize("flag", [None, False, True])
async def test_no_llm_walk_tristate(
    tmp_path: Path, flag: bool | None,
) -> None:
    """Default/overridden flags preserve BM25 fallback without an adapter."""
    # FILL IN: create/insert the existing DOC fixture and assert search results (AC11/12).
    # FILL IN: explicit True plus all non-LLM signals off still raises ValueError.
```

**Why**: Preserve the current no-LLM fallback and sole-signal error rather than widening this feature into error-policy changes.

### FILL IN checklist

- [ ] Constructor settings validation and docstrings.
- [ ] Both hybrid constructors, both implicit walk sites, and the scoped retriever.
- [ ] Tri-state search including no-LLM behavior.
- [ ] Complete local tests, real opt-in walk and bounded scoped integration; verify light model preservation.

## Acceptance Criteria

- [ ] AC11: defaults issue no walk calls from search, retrieve or agentic stage-1 with an adapter present.
- [ ] AC12: constructor True enables all three, and per-call explicit True/False wins over either default.
- [ ] AC13: cached/request-local engines and scoped retrievers use the light adapter when present; its model never changes to the main model.
- [ ] Dict/model settings reach all walk paths; invalid field values are rejected during construction.
- [ ] No-LLM BM25 fallback and explicit sole-walk ValueError are preserved.
- [ ] Named end-to-end opt-in and large scoped-search integration tests pass offline.
- [ ] Black (120 columns) and Ruff pass for the changed Python files, when applicable.
- [ ] Scope satisfies spec AC17: no undeclared public API, file or dependency.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/pageindex/test_toolkit.py packages/ai-parrot/tests/knowledge/pageindex/test_toolkit_no_llm.py -q`

## Test Specification

Implement all three named M4 tests and both spec integration tests in test_toolkit.py.
Exercise six tri-state combinations. Inspect both cached `_search_for` and request-local
`_agentic_search`; separate stage-1 adapter calls from the agentic client's intentional reasoning.
Use fake scripted `WalkStep` responses, with distinct heavy/light models. Existing `_adapter()`
mocks client.ask for ingest; lightweight ask_structured uses client.invoke, so configure an
AsyncMock there or the light adapter itself for walk tests. Never call a live provider.
Keep no-LLM tests in test_toolkit_no_llm.py and do not modify shared fixtures.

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


- Task: TASK-6357
- Feature: pageindex-llm-walk-guided-descent
- Implementation SHA: cda2e3f95d2ad04144fbfb4ccf65dba3c6b8d699
- Closed at (UTC): 2026-12-11T19:00:01+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 587s · Tokens: n/a |
