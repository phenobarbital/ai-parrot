# TASK-6355: Delegate retriever search to the bounded walk

**Feature**: FEAT-1010 — PageIndex LLM Walk as a Bounded Guided Descent
**Spec**: `sdd/specs/pageindex-llm-walk-guided-descent.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-6354
**Assigned-to**: unassigned
**Parallel**: true
**Parallelism notes**: Needs llm_tree_walk, LLMWalkSettings and WalkStep from TASK-6354 (pageindex/llm_walk.py and schemas.py); modifies only retriever.py and its tests.

## Context

Implement M2 and AC7. All direct retriever consumers must receive bounded behavior without edits to their call sites.

## Scope

**Ladder**: R6 · reuses `PageIndexRetriever.search` (`pageindex/retriever.py:38`) · est. ~25 LOC

- Add the optional constructor `walk_settings` and optional `search(..., seeds=None)` argument.
- Replace only search prompt construction with delegation; preserve retrieval, JSON export and tree-context behavior.
- Update existing retriever tests to WalkStep responses and assert argument forwarding.

**NOT in scope**: provider SDK changes, new dependencies, unrelated refactors, live-model benchmarking,
or files/public APIs beyond the approved spec. Source changes stay within this task's file table.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py` | MODIFY | Store settings and delegate search |
| `packages/ai-parrot/tests/knowledge/pageindex/test_retriever.py` | MODIFY | Delegation and compatibility regressions |

## Codebase Contract (Anti-Hallucination)

Verified against `536309abf916c70fb4aa43b4c66c2d536396a4b0` on `dev`. Future imports are explicitly identified below;
they must exist after dependencies land. Recheck anchors in the implementation worktree.

### Verified Imports

Standard-library imports are built in. Pydantic v2 is declared in
`packages/ai-parrot/pyproject.toml`; pytest and pytest-asyncio are already in the workspace.
Keep existing imports used by unchanged code. New imports in the blueprint are listed here.

```python
from typing import Optional, Sequence
from unittest.mock import AsyncMock, MagicMock, patch
import pytest
from parrot.knowledge.pageindex.llm_adapter import PageIndexLLMAdapter
from parrot.knowledge.pageindex.schemas import TreeSearchResult
from parrot.knowledge.pageindex.retriever import PageIndexRetriever
# Created by TASK-6354 (verify after dependency lands):
from parrot.knowledge.pageindex.llm_walk import LLMWalkSettings, llm_tree_walk
from parrot.knowledge.pageindex.schemas import WalkStep
# Source uses relative .llm_walk and .schemas imports.
```

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py:11
class PageIndexRetriever():

# packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py:19
def __init__(self, tree: dict | list, adapter: PageIndexLLMAdapter, expert_knowledge: Optional[str]=None, model: Optional[str]=None):

# packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py:38
async def search(self, query: str) -> TreeSearchResult:

# packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py:81
async def retrieve(self, query: str, pdf_pages: Optional[list[tuple[str, int]]]=None) -> str:

# packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py:125
def get_tree_context(self, include_summaries: bool=True) -> str:

# packages/ai-parrot/src/parrot/knowledge/pageindex/schemas.py:107
class TreeSearchResult(BaseModel):

# packages/ai-parrot/tests/knowledge/pageindex/test_retriever.py:57
def _make_mock_adapter(search_result: TreeSearchResult):

# packages/ai-parrot/src/parrot/knowledge/pageindex/llm_adapter.py:17
class PageIndexLLMAdapter():
```

Exact existing symbol IDs (also used by the Complexity Contract):

- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py#PageIndexRetriever`
- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py#PageIndexRetriever.__init__`
- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py#PageIndexRetriever.search`
- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py#PageIndexRetriever.retrieve`
- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py#PageIndexRetriever.get_tree_context`
- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/schemas.py#TreeSearchResult`
- `sym:packages/ai-parrot/tests/knowledge/pageindex/test_retriever.py#_make_mock_adapter`
- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/llm_adapter.py#PageIndexLLMAdapter`

### Does NOT Exist

- `PageIndexRetriever.search` currently accepts only query; this task adds seeds.
- `PageIndexRetriever.walk_settings` and the constructor parameter do not exist yet.
- The walk symbols are not present on the verified base; TASK-6354 supplies them, not an external package.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/pageindex/test_retriever.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py#PageIndexRetriever",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py#PageIndexRetriever.__init__",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py#PageIndexRetriever.search",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py#PageIndexRetriever.retrieve",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py#PageIndexRetriever.get_tree_context",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/schemas.py#TreeSearchResult",
    "sym:packages/ai-parrot/tests/knowledge/pageindex/test_retriever.py#_make_mock_adapter",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/llm_adapter.py#PageIndexLLMAdapter"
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

1. Append `walk_settings` after `model` and save it — existing positional callers remain compatible.
2. Replace `search` with the exact forwarding block — all direct callers inherit bounded behavior.
3. Convert mock adapter responses to `WalkStep` and retain every retrieval/context regression — the public result stays `TreeSearchResult`.
4. Test delegation with explicit seeds/settings/expert knowledge and legacy `search(query)` — argument compatibility is the key boundary.

### `packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py` (MODIFY)

- `    async def search(self, query: str) -> TreeSearchResult:` — packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py:38; occurrences: 1 (verified with `grep -Fc`).
- `        model: Optional[str] = None,` — packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py:24, 162; occurrences: 2 (verified with `grep -Fc`). Use the __init__ block beginning `self, tree: dict | list, adapter: PageIndexLLMAdapter`; do not modify the from_json occurrence at line 162.

```python
# Extend the existing typing import and add:
from typing import Optional, Sequence
from .llm_walk import LLMWalkSettings, llm_tree_walk

# In PageIndexRetriever.__init__ only (NOT from_json), append after model:
#     walk_settings: Optional[LLMWalkSettings] = None,
# Annotate __init__ -> None; retain the complete existing body and add:
#     self.walk_settings = walk_settings

# REPLACE the complete search method:
async def search(self, query: str, seeds: Optional[Sequence[str]] = None) -> TreeSearchResult:
    """Run the bounded walk with this retriever's adapter, knowledge and settings."""
    return await llm_tree_walk(
        self.structure,
        query,
        self.adapter,
        seeds=seeds if seeds is not None else (),
        settings=self.walk_settings,
        expert_knowledge=self.expert_knowledge,
    )
# Keep json: get_tree_context(False) and from_json still use it.
```

**Why**: The search result type and downstream retrieve contract stay intact; do not change constructor model mutation in this task.

### `packages/ai-parrot/tests/knowledge/pageindex/test_retriever.py` (MODIFY)

- `def _make_mock_adapter(search_result: TreeSearchResult):` — packages/ai-parrot/tests/knowledge/pageindex/test_retriever.py:57; occurrences: 1 (verified with `grep -Fc`).
- `class TestPageIndexRetriever:` — packages/ai-parrot/tests/knowledge/pageindex/test_retriever.py:65; occurrences: 1 (verified with `grep -Fc`).

```python
# Extend imports with dependency-created types:
from parrot.knowledge.pageindex.llm_walk import LLMWalkSettings
from parrot.knowledge.pageindex.schemas import WalkStep

# REPLACE _make_mock_adapter's response construction; preserve callers:
def _make_mock_adapter(search_result: TreeSearchResult) -> MagicMock:
    """Return a walk-compatible adapter for an expected public result."""
    adapter = MagicMock()
    adapter.ask_structured = AsyncMock(return_value=WalkStep(
        thinking=search_result.thinking, select=search_result.node_list, expand=[]
    ))
    adapter.ask = AsyncMock(return_value="mocked response")
    return adapter

# APPEND to TestPageIndexRetriever:
@pytest.mark.asyncio
async def test_retriever_search_delegates_to_walk(self) -> None:
    """Forward seeds, settings, adapter and expert knowledge without serializing the tree."""
    # FILL IN: patch retriever.llm_tree_walk with AsyncMock and assert awaited args.
    # FILL IN: test omitted seeds and unchanged result object identity.
# FILL IN: update prompt expectation to the bounded framed prompt, retaining its assertion.
```

**Why**: Existing text/PDF/summary fallbacks must still execute the actual walk using the new structured step type.

### FILL IN checklist

- [ ] Store constructor settings without changing model/expert knowledge behavior.
- [ ] Replace search body and preserve JSON/context methods.
- [ ] Complete forwarding assertions and retain existing retrieval cases.

## Acceptance Criteria

- [ ] AC2/AC7: `search` no longer serializes the tree and returns `TreeSearchResult` via `llm_tree_walk`.
- [ ] Seeds, adapter, expert knowledge and the same settings object reach the walk; omitted seeds become empty.
- [ ] Existing positional construction and `search(query)` remain valid.
- [ ] Body/PDF/summary retrieval, `from_json`, tree JSON and `get_tree_context(False)` tests remain green.
- [ ] Black (120 columns) and Ruff pass for the changed Python files, when applicable.
- [ ] Scope satisfies spec AC17: no undeclared public API, file or dependency.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/pageindex/test_retriever.py -q`

## Test Specification

Retain `TestPageIndexRetriever` coverage; adapt `_make_mock_adapter` to `WalkStep`.
Add `test_retriever_search_delegates_to_walk` with an AsyncMock at the module-local walk symbol;
verify explicit and omitted seeds, settings identity and expert knowledge. Keep actual-walk search
tests to cover `TreeSearchResult` compatibility independently of the mocked delegation assertion.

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


- Task: TASK-6355
- Feature: pageindex-llm-walk-guided-descent
- Implementation SHA: 1c408cd7788fc40f24940e12af1236c6ff94988a
- Closed at (UTC): 2026-12-11T18:36:19+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 107s · Tokens: 372k/3.8k |
