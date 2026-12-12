# TASK-6354: Implement the bounded LLM tree walk

**Feature**: FEAT-1010 — PageIndex LLM Walk as a Bounded Guided Descent
**Spec**: `sdd/specs/pageindex-llm-walk-guided-descent.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Parallel**: true
**Parallelism notes**: No dependencies: uses existing adapter/framing/utilities; owns llm_walk.py, schemas.py, package exports and its new test file.

## Context

Implement spec M1 and AC1–AC6. The current retriever sends the complete tree; the new coroutine must bound the document outline/frontier sent to the adapter and preserve partial selections on failure.

## Scope

**Ladder**: R7 · reuses `PageIndexLLMAdapter.ask_structured` (`pageindex/llm_adapter.py:78`), `frame_text` (`pageindex/framing.py:39`), `find_node_by_id` (`pageindex/utils.py:358`), `TreeSearchResult` (`pageindex/schemas.py:107`), module shape of `embedding_tree_walk` (`pageindex/vector_walk.py:81`) · est. ~170 LOC

- Create `llm_tree_walk`, `LLMWalkSettings`, and the structured response `WalkStep`.
- Support the character-budget small-outline shortcut and capped seeded descent exactly as spec §2 describes.
- Export `LLMWalkSettings` and `llm_tree_walk` from the package, and add offline tests in the declared new file.
- Keep private rendering helpers private; no new public APIs beyond these three symbols.

**NOT in scope**: provider SDK changes, new dependencies, unrelated refactors, live-model benchmarking,
or files/public APIs beyond the approved spec. Source changes stay within this task's file table.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/pageindex/llm_walk.py` | CREATE | Walk coroutine and validated budgets |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/schemas.py` | MODIFY | WalkStep response model |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/__init__.py` | MODIFY | Export walk function and settings |
| `packages/ai-parrot/tests/knowledge/pageindex/test_llm_walk.py` | CREATE | Budget and failure regressions |

## Codebase Contract (Anti-Hallucination)

Verified against `536309abf916c70fb4aa43b4c66c2d536396a4b0` on `dev`. Future imports are explicitly identified below;
they must exist after dependencies land. Recheck anchors in the implementation worktree.

### Verified Imports

Standard-library imports are built in. Pydantic v2 is declared in
`packages/ai-parrot/pyproject.toml`; pytest and pytest-asyncio are already in the workspace.
Keep existing imports used by unchanged code. New imports in the blueprint are listed here.

```python
from __future__ import annotations
import logging
from typing import Any, Optional, Sequence
from unittest.mock import AsyncMock, MagicMock
from pydantic import BaseModel, Field, ValidationError
import pytest
from parrot.knowledge.pageindex.llm_adapter import PageIndexLLMAdapter
from parrot.knowledge.pageindex.framing import frame_text
from parrot.knowledge.pageindex.utils import find_node_by_id, structure_to_list
from parrot.knowledge.pageindex.schemas import TreeSearchResult
# Created within this task; import only after adding the model/module:
from parrot.knowledge.pageindex.schemas import WalkStep
from parrot.knowledge.pageindex.llm_walk import LLMWalkSettings, llm_tree_walk
# Relative equivalents in package source: .schemas, .llm_adapter, .framing, .utils, .llm_walk.
```

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/knowledge/pageindex/llm_adapter.py:17
class PageIndexLLMAdapter():

# packages/ai-parrot/src/parrot/knowledge/pageindex/llm_adapter.py:78
async def ask_structured(self, prompt: str, output_type: type, temperature: float=0.0, system_prompt: Optional[str]=None) -> Any:

# packages/ai-parrot/src/parrot/knowledge/pageindex/framing.py:39
def frame_text(text: str, *, source: str, flagged: bool=False) -> str:

# packages/ai-parrot/src/parrot/knowledge/pageindex/utils.py:358
def find_node_by_id(data: Any, node_id: str) -> Optional[dict]:

# packages/ai-parrot/src/parrot/knowledge/pageindex/utils.py:298
def structure_to_list(structure: Any) -> list[dict]:

# packages/ai-parrot/src/parrot/knowledge/pageindex/schemas.py:107
class TreeSearchResult(BaseModel):

# packages/ai-parrot/src/parrot/knowledge/pageindex/vector_walk.py:81
async def embedding_tree_walk(tree: dict, query_vec: np.ndarray, store: 'NodeEmbeddingStore', beam_width: int=3, max_depth: int=10, embed_fn=None, *, tree_name: Optional[str]=None, generation_id: int=0) -> list[str]:
```

Exact existing symbol IDs (also used by the Complexity Contract):

- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/llm_adapter.py#PageIndexLLMAdapter`
- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/llm_adapter.py#PageIndexLLMAdapter.ask_structured`
- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/framing.py#frame_text`
- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/utils.py#find_node_by_id`
- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/utils.py#structure_to_list`
- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/schemas.py#TreeSearchResult`
- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/vector_walk.py#embedding_tree_walk`

### Does NOT Exist

- `llm_walk.py`, `LLMWalkSettings`, `WalkStep`, `llm_tree_walk` and `test_llm_walk.py` do not yet exist; this task creates them.
- `PageIndexLLMAdapter.count_tokens` does not exist. Budget characters and nodes; do not add a tokenizer dependency.
- Nodes have child `nodes`, not parent pointers. Use tree structure and verified lookup utilities.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/pageindex/llm_walk.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/pageindex/schemas.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/pageindex/__init__.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/pageindex/test_llm_walk.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/llm_adapter.py#PageIndexLLMAdapter",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/llm_adapter.py#PageIndexLLMAdapter.ask_structured",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/framing.py#frame_text",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/utils.py#find_node_by_id",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/utils.py#structure_to_list",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/schemas.py#TreeSearchResult",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/vector_walk.py#embedding_tree_walk"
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

1. Add `WalkStep` and constrained settings — structured responses and invalid-budget rejection are the walk's boundary.
2. Implement compact rendering and the shortcut — omit node `text`, clip summaries, frame document data, and stop outline construction once the budget is exceeded.
3. Implement seeded frontier transitions — preserve seed/root order, filter response IDs against the shown frontier, and enforce every cap before issuing the next call.
4. Handle malformed responses and adapter errors locally — return prior selections with a warning so hybrid signals remain usable.
5. Export the two declared entry points and test with scripted adapters — no network or model credentials are required.

### `packages/ai-parrot/src/parrot/knowledge/pageindex/llm_walk.py` (CREATE)

```python
"""Bounded LLM-guided descent over a PageIndex tree."""
from __future__ import annotations

import logging
from typing import Optional, Sequence

from pydantic import BaseModel, Field
from .llm_adapter import PageIndexLLMAdapter
from .framing import frame_text
from .schemas import TreeSearchResult, WalkStep
from .utils import find_node_by_id, structure_to_list

logger = logging.getLogger("parrot.knowledge.pageindex.llm_walk")


class LLMWalkSettings(BaseModel):
    """Validated character, frontier and step budgets for one walk."""

    max_steps: int = Field(default=4, ge=1)
    max_frontier_nodes: int = Field(default=40, ge=1)
    max_expand_per_step: int = Field(default=4, ge=1)
    max_selected: int = Field(default=12, ge=1)
    max_seed_nodes: int = Field(default=8, ge=0)
    summary_chars: int = Field(default=160, ge=0)
    full_outline_max_chars: int = Field(default=6000, ge=0)


async def llm_tree_walk(
    tree: dict | list,
    query: str,
    adapter: PageIndexLLMAdapter,
    *,
    seeds: Sequence[str] = (),
    settings: Optional[LLMWalkSettings] = None,
    expert_knowledge: Optional[str] = None,
) -> TreeSearchResult:
    """Select ordered unique IDs by a compact shortcut or bounded descent.

    Only shown IDs may be selected or expanded. Never send node text.
    Adapter/parsing errors return selections collected before the failure.
    """
    settings = settings or LLMWalkSettings()
    # FILL IN: normalize tree/list roots and build compact lines (spec §2, AC2).
    # FILL IN: frame_text(outline_or_frontier, source="document") (AC2).
    # FILL IN: shortcut if enabled and compact outline fits (AC3).
    # FILL IN: seed-first roots, bounded expansion and ordered selections (AC1/4/5).
    # FILL IN: ask_structured(prompt, output_type=WalkStep), validate response.
    # FILL IN: warning + partial result on exception/invalid response (AC6).
```

**Why**: Keep one stateless coroutine like vector_walk. The adapter already owns provider calls and parsing; this layer owns traversal and bounds.

### `packages/ai-parrot/src/parrot/knowledge/pageindex/schemas.py` (MODIFY)

- `class TreeSearchResult(BaseModel):` — packages/ai-parrot/src/parrot/knowledge/pageindex/schemas.py:107; occurrences: 1 (verified with `grep -Fc`).

```python
# AFTER the complete TreeSearchResult class, before PageIndexNode:
class WalkStep(BaseModel):
    """Structured answer of one LLM walk step."""

    thinking: str = Field(description="Reasoning about the nodes shown")
    select: list[str] = Field(default_factory=list, description="node_id values that answer the query")
    expand: list[str] = Field(default_factory=list, description="node_id values whose children to inspect next")
```

**Why**: Keep the existing TreeSearchResult schema unchanged for callers.

### `packages/ai-parrot/src/parrot/knowledge/pageindex/__init__.py` (MODIFY)

- `from .hybrid_search import HybridPageIndexSearch` — packages/ai-parrot/src/parrot/knowledge/pageindex/__init__.py:19; occurrences: 1 (verified with `grep -Fc`).

```python
# AFTER the HybridPageIndexSearch import:
from .llm_walk import LLMWalkSettings, llm_tree_walk
# ADD "LLMWalkSettings" and "llm_tree_walk" to the existing __all__ list.
```

**Why**: Expose exactly the two package-level entry points declared by M1.

### `packages/ai-parrot/tests/knowledge/pageindex/test_llm_walk.py` (CREATE)

```python
"""Offline regression tests for bounded LLM-guided PageIndex descent."""
from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError
from parrot.knowledge.pageindex.llm_walk import LLMWalkSettings, llm_tree_walk
from parrot.knowledge.pageindex.schemas import TreeSearchResult, WalkStep


def make_tree(depth: int, branching: int) -> dict:
    """Build uniquely identified nodes with summaries and private text markers."""
    # FILL IN: deterministic hierarchy; combine/prune fixture trees to exactly 1,106 nodes.


class RecordingAdapter:
    """Record prompts and replay scripted WalkStep values or failures."""

    def __init__(self, responses: list[Any]) -> None:
        self.responses = iter(responses)
        self.prompts: list[str] = []

    async def ask_structured(
        self, prompt: str, output_type: type, temperature: float = 0.0,
        system_prompt: str | None = None,
    ) -> Any:
        """Capture the call and emit its scripted answer."""
        # FILL IN: record; assert output_type is WalkStep; raise scripted exceptions.


@pytest.mark.asyncio
async def test_walk_large_tree_is_bounded() -> None:
    """A 1,106-node tree respects call and frontier caps."""
    # FILL IN: scripted expansions with shortcut disabled; inspect every prompt.
# FILL IN: implement all named M1 tests and edge cases listed in Test Specification.
```

**Why**: Recording actual prompts verifies bounds and body exclusion independently of traversal internals.

### FILL IN checklist

- [ ] Compact renderer and framing; no `text` leakage; shortcut budget boundaries.
- [ ] Deduplicate valid seeds before roots, clip to settings, debug-log frontier truncation.
- [ ] Select/expand only shown IDs, de-duplicate, cap branches/selections/calls and stop correctly.
- [ ] Empty tree, invalid answers and adapter exceptions return appropriate partial/empty results.
- [ ] Complete deterministic fixtures and all M1 tests.

## Acceptance Criteria

- [ ] AC1: the 1,106-node descent emits at most `max_steps` adapter calls, each with at most `max_frontier_nodes` nodes.
- [ ] AC2/AC3: compact outline contains only id/title/clipped summary/child count, never body text; shortcut is one call when it fits, disabled at zero.
- [ ] AC4/AC5: returned and expanded IDs belong to that step's shown nodes; valid seed hits precede roots and unknown seeds are ignored.
- [ ] AC6: malformed response or adapter failure logs a warning and returns ordered unique prior selections.
- [ ] Positive and nonnegative Field constraints match §2 exactly; zero is accepted only for nonnegative budgets.
- [ ] Package imports expose `LLMWalkSettings` and `llm_tree_walk`; no provider dependency is added.
- [ ] Black (120 columns) and Ruff pass for the changed Python files, when applicable.
- [ ] Scope satisfies spec AC17: no undeclared public API, file or dependency.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/pageindex/test_llm_walk.py -q`

## Test Specification

Implement all nine spec M1 tests: `test_walk_small_tree_single_call`, `test_walk_large_tree_is_bounded`,
`test_walk_never_sends_node_text`, `test_walk_drops_ids_outside_frontier`, `test_walk_seeds_in_first_frontier`,
`test_walk_expand_cap_and_stop_conditions`, `test_walk_step_failure_returns_partial`,
`test_walk_frames_document_text`, `test_walk_settings_validation`.
Parameterize shortcut/descent body exclusion; test exactly-at/over outline budget, zero shortcut,
duplicate/unknown seeds, zero seed budget, duplicate selects, foreign expand IDs, empty tree,
empty expansion and malformed (not only raised) responses. Assert partial results after step 2 fails.
Count rendered node records rather than matching every incidental number in the prompt.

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


- Task: TASK-6354
- Feature: pageindex-llm-walk-guided-descent
- Implementation SHA: a1b73a3c9b9d4c9639d4cf0bfba4e0bd06759875
- Closed at (UTC): 2026-12-11T18:31:59+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 4 (kimi-k3 x3 salvaged/failed validation, then codex) · Duration: 1182s (kimi-k3 773s + codex 409s) · Tokens: n/a |
