---
type: feature
base_branch: dev
projects: [ai-parrot]  # FEAT-576 — only core files are touched (knowledge/pageindex, knowledge/bookstore)
tags: [pageindex, retrieval, llm-walk, bookstore, token-budget]  # FEAT-576
docs:
  policy: required
  pages: [wiki/knowledge/pageindex.md, wiki/knowledge/pageindex-local-mcp.md]
  api_modules: [parrot.knowledge.pageindex.llm_walk, parrot.knowledge.pageindex.retriever, parrot.knowledge.pageindex.hybrid_search]
---

# Feature Specification: PageIndex LLM Walk as a Bounded Guided Descent

**Feature ID**: FEAT-1010
**Date**: 2026-12-11
**Author**: Jesus Lara (with Claude)
**Status**: approved
**Target version**: 2.4.0

---

## 1. Motivation & Business Requirements

### Problem Statement

`use_llm_walk` does not walk. `PageIndexRetriever.search` serializes the **entire** tree with
`json.dumps(self.structure, indent=2)` and sends it to the LLM in one call
(`retriever.py:40`), for every query. Each node travels complete — `summary`, page ranges,
metadata and, for trees that keep text inline, the `text` too.

The cost of a search therefore grows with the size of the corpus, not with the question. An
external evaluation of an agent over a 1,106-node tree (`agent-connection`) reported this as
the slowest search path. It is also on by default: `PageIndexToolkit.search` has
`use_llm_walk=True` (`toolkit.py:1804`), `retrieve` / `agentic_retrieve` enable it whenever an
adapter exists (`toolkit.py:1886`, `:1459`), and the bookstore enables it whenever it has an
LLM (`bookstore/library.py:785`, `:1198`, `bookstore/pageindex.py:360`, `:394`). Callers that
search trees they do not control pay it without asking.

It is also redundant: the same engine already has BM25, dense cosine and an embedding beam
walk that locate candidates without an LLM. The LLM should judge a bounded set of nodes, not
re-read the whole index.

### Goals

- **G1** — `use_llm_walk` performs a real step-by-step guided descent: each LLM call sees only
  a bounded frontier of nodes (id, title, clipped summary, child count), chooses which
  branches to open and which nodes answer the query.
- **G2** — The cost of one walk is bounded by settings (LLM calls, nodes per call, summary
  length), independent of tree size.
- **G3** — The descent starts seeded with the BM25 / vector candidates when those signals ran,
  so a wrong discard at the top cannot prune a branch the lexical search already found.
- **G4** — A tree whose whole compact outline fits a small character budget is resolved in a
  single call (small-tree shortcut).
- **G5** — The walk is **off by default** in `PageIndexToolkit` (`search`, `retrieve`,
  `agentic_retrieve`), in `HybridPageIndexSearch.search` and in the bookstore. It runs only
  when a caller or the toolkit configuration asks for it.
- **G6** — Walk steps use the toolkit's `lightweight_model` adapter when one is configured,
  and the main adapter otherwise.
- **G7** — Every direct user of `PageIndexRetriever.search` (`search_documents_scoped`,
  `parrot_tools.navigator.prompt`, `IntentRouterMixin`) gets the bounded behaviour without
  code changes on their side.

### Non-Goals (explicitly out of scope)

- Renaming `use_llm_walk`. The name stays; the behaviour is made to match it.
- Changing BM25, vector rank, the embedding beam walk, RRF fusion or the reranker.
- Changing `PageIndexRetriever.get_tree_context` (system-prompt outline; a different surface).
- Fixing `PageIndexRetriever.__init__` mutating a shared adapter's `model`
  (`retriever.py:33-34`); this spec only avoids triggering it (§7).
- Deferred: bookstore CLI / MCP-server / config plumbing for a walk switch — build it when a
  bookstore deployment needs the walk on; `Bookstore(use_llm_walk=True)` and the per-call
  `LibraryPageIndexToolkit.search(use_llm_walk=True)` already enable it.
- Deferred: a live-LLM quality comparison harness (old full-tree mode vs descent) — build it
  if the walk is proposed as default-on again; this spec ships default-off.
- Deferred: removing `use_llm_walk` from the LLM-facing schema of `PageIndexToolkit.search` —
  the cost is now bounded, so an agent setting it is no longer a hazard.
- Deferred: an automatic "enable when the tree is small" default — an explicit flag is enough.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:69c152344afc6e7fa8cb17dfc1e26322081de5f1b37519181d31e5219b48f99b evaluation_digest=sha256:00615b8573d0bde7b255d26977b6660612867d0d2bed9f13ac4cdac9d267ece3 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

A new module `pageindex/llm_walk.py` holds one coroutine, `llm_tree_walk`, the LLM twin of the
existing `vector_walk.embedding_tree_walk`. `PageIndexRetriever.search` delegates to it, so
every caller of the retriever is covered.

**The walk**

1. **Shortcut.** Render the whole tree as a compact outline — one line per node,
   `[node_id] title — summary (N children)`, summary clipped to `summary_chars`, no JSON, no
   `text`. If it fits `full_outline_max_chars`, send it in **one** call and return the
   selected ids.
2. **Initial frontier.** Otherwise the first frontier is the seed nodes (marked as search
   hits) followed by the root nodes in document order, capped at `max_frontier_nodes`.
3. **Step.** The LLM answers with a `WalkStep`: `select` (nodes that answer the query) and
   `expand` (branches to open). Ids that were not in the frontier it was shown are dropped.
   At most `max_expand_per_step` branches are opened.
4. **Next frontier.** The children of the expanded nodes, capped at `max_frontier_nodes`.
5. **Stop** when `expand` is empty, `max_steps` calls were made, or `max_selected` nodes were
   selected. The result is the selected ids in selection order, de-duplicated.

A step that fails (adapter exception or an unparseable answer) ends the walk with what was
selected so far and logs a warning; the walk never raises into hybrid search, so the other
signals still answer.

**Text shown to the LLM is document content.** Every frontier and outline is wrapped with
`framing.frame_text(..., source="document")`, the wrapper the builder already uses for
document text in prompts.

**Defaults.** The walk is opt-in at three levels, all `False` by default:
`HybridPageIndexSearch.search(use_llm_walk=False)`, `PageIndexToolkit(use_llm_walk=False)` and
`Bookstore(use_llm_walk=False)`. `PageIndexToolkit.search(use_llm_walk=None)` inherits the
toolkit flag; an explicit `True`/`False` wins.

**Seeding.** In `HybridPageIndexSearch.search` the vector rank now runs before the LLM walk,
and the first `max_seed_nodes` ids of BM25-then-vector (de-duplicated) are passed as seeds.
With both signals off the walk starts from the roots only.

**Model.** `HybridPageIndexSearch` receives an optional `walk_adapter`; the toolkit passes its
`_light_adapter`. `None` falls back to the main adapter with today's model resolution.

### Component Diagram

```
PageIndexToolkit.search / retrieve / agentic_retrieve      Bookstore / LibraryPageIndexToolkit
        │ (toolkit flag, default off)                              │ (Bookstore flag, default off)
        └──────────────► HybridPageIndexSearch.search ◄────────────┘
                              │ bm25 ─┐
                              │ vec ──┼─► seeds
                              ▼       │
                         _llm_rank(query, seeds) ── walk_adapter (light) or adapter
                              │
PageIndexToolkit.search_documents_scoped ─┐
parrot_tools.navigator.prompt ────────────┼─► PageIndexRetriever.search(query, seeds)
IntentRouterMixin (retriever.retrieve) ───┘            │
                                                       ▼
                                          llm_walk.llm_tree_walk  ──► adapter.ask_structured(WalkStep)
                                             (shortcut | bounded descent)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `PageIndexRetriever.search` | modified | delegates to `llm_tree_walk`; return type unchanged |
| `HybridPageIndexSearch` | modified | seeds, `walk_adapter`, `walk_settings`, default off |
| `PageIndexToolkit` | modified | constructor flag + settings; `search` tri-state; three call sites |
| `Bookstore` / `LibraryPageIndexToolkit` | modified | constructor flag; four call sites stop forcing the walk |
| `PageIndexLLMAdapter.ask_structured` | uses | one call per walk step |
| `framing.frame_text` | uses | frames outline / frontier text |
| `vector_walk.embedding_tree_walk` | pattern | same module shape; not modified |

### Data Models

```python
class WalkStep(BaseModel):          # schemas.py — structured answer of one walk step
    thinking: str
    select: list[str]               # node_ids that answer the query
    expand: list[str]               # node_ids whose children to show next

class LLMWalkSettings(BaseModel):   # llm_walk.py
    max_steps: int = 4              # LLM calls per walk, hard cap (>= 1)
    max_frontier_nodes: int = 40    # nodes shown per call (>= 1)
    max_expand_per_step: int = 4    # branches opened per step (>= 1)
    max_selected: int = 12          # stop once this many nodes are selected (>= 1)
    max_seed_nodes: int = 8         # search candidates used as seeds (>= 0)
    summary_chars: int = 160        # per-node summary clip (>= 0)
    full_outline_max_chars: int = 6000  # at or under this, one call with the whole outline (>= 0; 0 disables the shortcut)
```

### New Public Interfaces

```python
async def llm_tree_walk(tree, query, adapter, *, seeds=(), settings=None, expert_knowledge=None) -> TreeSearchResult
class LLMWalkSettings(BaseModel): ...
class WalkStep(BaseModel): ...
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: LLM walk | R7 | `PageIndexLLMAdapter.ask_structured` — verified: `pageindex/llm_adapter.py:78`; `frame_text` — verified: `pageindex/framing.py:39`; `find_node_by_id` — verified: `pageindex/utils.py:358`; `TreeSearchResult` — verified: `pageindex/schemas.py:107`; module shape of `embedding_tree_walk` — verified: `pageindex/vector_walk.py:81`. Nothing covers an LLM-guided descent: Does NOT Exist `parrot.knowledge.pageindex.llm_walk` (query: `grep -rnE "llm_tree_walk\|LLMWalkSettings\|WalkStep" packages/*/src`) | G1, G2, G3, G4, AC1–AC6 | 1 function, 1 settings model, 1 schema model, private render helpers | ~170 |
| M2: Retriever delegation | R6 | `PageIndexRetriever.search` — verified: `pageindex/retriever.py:38` | G7, AC7 | replaces the body of one method; two optional parameters | ~25 |
| M3: Hybrid search wiring | R6 | `HybridPageIndexSearch._llm_rank` — verified: `pageindex/hybrid_search.py:286`; `search` — verified: `pageindex/hybrid_search.py:311` | G3, G5, G6, AC8–AC10 | two constructor kwargs, seeds argument, signal order, default | ~30 |
| M4: Toolkit defaults | R6 | `OptimizerSettings` validation pattern — verified: `pageindex/toolkit.py:373`; `_light_adapter` — verified: `pageindex/toolkit.py:351` | G5, G6, AC11–AC13 | two constructor kwargs, tri-state `search`, five call sites | ~35 |
| M5: Bookstore defaults | R6 | `Bookstore._toolkit` — verified: `bookstore/library.py:378`; `LibraryPageIndexToolkit.search` — verified: `bookstore/pageindex.py:340` | G5, AC14 | one constructor kwarg each, four call sites | ~15 |
| M6: Documentation | R6 | `wiki/knowledge/pageindex.md`, `wiki/knowledge/pageindex-local-mcp.md:82` | AC15 | prose | ~0 |

Totals: 6 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 5 · new 1 · deferred 4 · est. new LOC 275

- This table is binding downstream. A task that needs a public symbol, a file
  or a dependency that is not here goes back to the spec; it is not added
  during implementation.
- "Est. LOC" is new non-test lines, rough. An implementation well above it
  (around twice) is a review finding to explain, not a failure.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: LLM walk | no | — | prompt wording and frontier-cap ordering need judgement while writing |
| M2: Retriever delegation | yes | signature and delegation fixed in the skeleton | — |
| M3: Hybrid search wiring | yes | kwargs, seed rule and signal order fixed in §2 and the skeleton | — |
| M4: Toolkit defaults | yes | kwargs, tri-state rule and call sites fixed in §6 Edit Sites | — |
| M5: Bookstore defaults | yes | kwargs and call sites fixed in §6 Edit Sites | — |
| M6: Documentation | yes | pages and content listed in §10 | — |

### Module 1: LLM walk
- **Path**: `packages/ai-parrot/src/parrot/knowledge/pageindex/llm_walk.py` (new),
  `packages/ai-parrot/src/parrot/knowledge/pageindex/schemas.py`,
  `packages/ai-parrot/src/parrot/knowledge/pageindex/__init__.py`
- **Responsibility**: the bounded guided descent and its small-tree shortcut.
- **Depends on**: existing `PageIndexLLMAdapter`, `framing.frame_text`, `utils`.
- **Interface Skeleton** *(signatures + docstrings only)*:
  ```python
  # pageindex/schemas.py  (modifies — add after TreeSearchResult, verified: schemas.py:107)
  class WalkStep(BaseModel):
      """Structured answer of one LLM walk step."""
      thinking: str = Field(description="Reasoning about the nodes shown")
      select: list[str] = Field(default_factory=list, description="node_id values that answer the query")
      expand: list[str] = Field(default_factory=list, description="node_id values whose children to inspect next")

  # pageindex/llm_walk.py  (new)
  class LLMWalkSettings(BaseModel):
      """Budgets of one LLM walk. Fields and defaults as in spec §2 Data Models; every
      field is a non-negative int and max_steps / max_frontier_nodes / max_expand_per_step /
      max_selected are >= 1 (validated by Field constraints)."""

  async def llm_tree_walk(
      tree: dict | list,
      query: str,
      adapter: PageIndexLLMAdapter,          # verified: pageindex/llm_adapter.py:17
      *,
      seeds: Sequence[str] = (),
      settings: Optional[LLMWalkSettings] = None,
      expert_knowledge: Optional[str] = None,
  ) -> TreeSearchResult:                      # verified: pageindex/schemas.py:107
      """Select the nodes of ``tree`` likely to answer ``query`` by a bounded guided descent.

      Sends the whole compact outline in one call when it fits
      ``settings.full_outline_max_chars``; otherwise descends step by step, showing at most
      ``max_frontier_nodes`` nodes per call and making at most ``max_steps`` calls. Never
      sends a node's ``text``. ``seeds`` are node ids shown in the first frontier, marked as
      search hits; unknown seed ids are ignored. Ids the model returns that were not in the
      frontier it was shown are dropped. All tree text is wrapped with ``frame_text``.

      Returns a ``TreeSearchResult`` whose ``node_list`` holds the selected ids in selection
      order without duplicates. A failed step ends the walk and returns what was selected so
      far (possibly empty); this function does not raise for adapter or parsing errors.
      """
  ```
  `__init__.py` exports `LLMWalkSettings` and `llm_tree_walk`.

### Module 2: Retriever delegation
- **Path**: `packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py`
- **Responsibility**: `PageIndexRetriever.search` stops serializing the tree and delegates.
- **Depends on**: Module 1 (`llm_tree_walk`, `LLMWalkSettings`).
- **Interface Skeleton**:
  ```python
  # pageindex/retriever.py  (modifies retriever.py:19 and retriever.py:38)
  class PageIndexRetriever:
      def __init__(
          self,
          tree: dict | list,
          adapter: PageIndexLLMAdapter,
          expert_knowledge: Optional[str] = None,
          model: Optional[str] = None,
          walk_settings: Optional[LLMWalkSettings] = None,
      ): ...

      async def search(self, query: str, seeds: Optional[Sequence[str]] = None) -> TreeSearchResult:
          """Run the bounded LLM walk over this tree (delegates to ``llm_tree_walk`` with this
          retriever's adapter, ``expert_knowledge`` and ``walk_settings``)."""
  ```

### Module 3: Hybrid search wiring
- **Path**: `packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py`
- **Responsibility**: seed the walk, pick its adapter, default it off.
- **Depends on**: Module 2.
- **Interface Skeleton**:
  ```python
  # pageindex/hybrid_search.py  (modifies hybrid_search.py:79, :286, :311)
  class HybridPageIndexSearch:
      def __init__(
          self, tree, adapter=None, reranker=None, model=None, default_bm25_k=20, content_loader=None,
          embedding_store=None, embed_fn=None, use_vec_rank=False, use_embedding_walk=False,
          *, tree_name=None, generation_id=0,
          walk_adapter: Optional[PageIndexLLMAdapter] = None,
          walk_settings: Optional[LLMWalkSettings] = None,
      ): ...

      async def _llm_rank(self, query: str, seeds: Sequence[str] = ()) -> list[str]:
          """Run the LLM walk with ``walk_adapter`` (falling back to ``adapter``); raises
          ValueError when neither is configured, as today."""

      async def search(
          self, query: str, top_k: int = 10, use_bm25: bool = True, use_llm_walk: bool = False,
          use_vec: Optional[bool] = None, use_embedding_walk: Optional[bool] = None, rerank: bool = False,
      ) -> list[dict[str, Any]]:
          """Unchanged contract except: ``use_llm_walk`` defaults to False; the vector rank
          runs before the walk; the walk is seeded with the first ``max_seed_nodes`` ids of
          the BM25 ranking followed by the vector ranking, de-duplicated."""
  ```

### Module 4: Toolkit defaults
- **Path**: `packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py`
- **Responsibility**: toolkit-level switch and settings; route the light adapter.
- **Depends on**: Module 3.
- **Interface Skeleton**:
  ```python
  # pageindex/toolkit.py  (modifies toolkit.py:303, :628, :1253, :1798, :1459, :1886, :1976)
  class PageIndexToolkit(AbstractToolkit):
      def __init__(
          self, ...,                              # existing parameters unchanged
          *, llm_client=None, max_result_chars=None, read_only=False,
          use_llm_walk: bool = False,
          llm_walk_settings: Optional["LLMWalkSettings | dict"] = None,
          **kwargs: Any,
      ): ...

      async def search(
          self, tree_name: str, query: str, top_k: int = 10, use_bm25: bool = True,
          use_llm_walk: Optional[bool] = None, rerank: bool = False,
          categories: Optional[list[str]] = None, metadata_filter: Optional[dict[str, Any]] = None,
      ) -> list[dict[str, Any]]:
          """``use_llm_walk=None`` uses the toolkit's ``use_llm_walk`` flag; True/False wins.
          An explicit True with no LLM and no other signal still raises ValueError."""
  ```
  `retrieve` and `agentic_retrieve` use `self._use_llm_walk and self._adapter is not None`.
  `_search_for` and `_agentic_search` pass `walk_adapter=self._light_adapter` and the
  settings. `search_documents_scoped` builds its retriever with the light adapter when one
  exists (and `model=None` in that case, §7) and the settings.

### Module 5: Bookstore defaults
- **Path**: `packages/ai-parrot/src/parrot/knowledge/bookstore/library.py`,
  `packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py`
- **Responsibility**: the bookstore stops forcing the walk on.
- **Depends on**: Module 4.
- **Interface Skeleton**:
  ```python
  # bookstore/library.py  (modifies library.py:323)
  class Bookstore:
      def __init__(
          self, locations: list[LibraryLocation], adapter: Optional[Any] = None,
          lightweight_model: Optional[str] = None, *,
          reindex_lock_timeout_s: float = 5.0, use_llm_walk: bool = False,
      ) -> None: ...

  # bookstore/pageindex.py  (modifies the constructor at pageindex.py:136-149)
  class LibraryPageIndexToolkit(AbstractToolkit):
      def __init__(self, ..., use_llm_walk: bool = False, ...): ...   # keyword-only, forwarded to Bookstore
  ```
  `Bookstore._toolkit` passes `use_llm_walk=self.use_llm_walk and self.has_llm` to
  `PageIndexToolkit`. The four call sites pass `use_llm_walk=None` (or forward the caller's
  value) instead of `has_llm`.

### Module 6: Documentation
- **Path**: `wiki/knowledge/pageindex.md`, `wiki/knowledge/pageindex-local-mcp.md`
- **Responsibility**: describe the descent, its budgets, the default and how to enable it.
- **Depends on**: Modules 1–5.

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_walk_small_tree_single_call` | M1 | outline within `full_outline_max_chars` → exactly one adapter call |
| `test_walk_large_tree_is_bounded` | M1 | synthetic 1,106-node tree → calls ≤ `max_steps`; no prompt lists more than `max_frontier_nodes` nodes |
| `test_walk_never_sends_node_text` | M1 | a node `text` marker never appears in any prompt, shortcut or descent |
| `test_walk_drops_ids_outside_frontier` | M1 | `select` / `expand` ids not shown in that step are ignored |
| `test_walk_seeds_in_first_frontier` | M1 | seed ids appear in the first prompt; unknown seeds are ignored |
| `test_walk_expand_cap_and_stop_conditions` | M1 | honours `max_expand_per_step`, `max_selected`, empty `expand` |
| `test_walk_step_failure_returns_partial` | M1 | adapter raises on step 2 → ids selected in step 1 are returned, no exception |
| `test_walk_frames_document_text` | M1 | prompts carry the `<document_text` frame |
| `test_walk_settings_validation` | M1 | negative / zero budgets are rejected |
| `test_retriever_search_delegates_to_walk` | M2 | passes seeds, settings and `expert_knowledge`; returns `TreeSearchResult` |
| `test_hybrid_llm_walk_default_off` | M3 | `search()` without the flag makes zero adapter calls |
| `test_hybrid_walk_seeded_from_bm25_and_vec` | M3 | seeds = BM25 then vector ids, de-duplicated, capped |
| `test_hybrid_walk_uses_walk_adapter` | M3 | the walk calls `walk_adapter`, not `adapter`, when both are set |
| `test_toolkit_search_tristate` | M4 | `None` inherits the toolkit flag; explicit True / False wins |
| `test_toolkit_retrieve_walk_off_by_default` | M4 | `retrieve` makes zero LLM search calls on a default toolkit |
| `test_toolkit_walk_settings_from_dict` | M4 | a dict is validated into `LLMWalkSettings` |
| `test_bookstore_walk_off_by_default` | M5 | `search_book` on a store with an LLM does not call the walk |

### Integration Tests
| Test | Description |
|---|---|
| `test_toolkit_search_walk_enabled_end_to_end` | toolkit with `use_llm_walk=True` and a fake adapter returns fused results over a multi-level tree |
| `test_search_documents_scoped_bounded` | scoped search over a large tree stays within the walk budgets |

### Validation Contract

tests:
- packages/ai-parrot/tests/knowledge/pageindex/test_llm_walk.py
- packages/ai-parrot/tests/knowledge/pageindex/test_retriever.py
- packages/ai-parrot/tests/knowledge/pageindex/test_hybrid_search.py
- packages/ai-parrot/tests/knowledge/pageindex/test_toolkit.py
- packages/ai-parrot/tests/knowledge/pageindex/test_toolkit_no_llm.py
- packages/ai-parrot/tests/knowledge/pageindex/test_agentic_retrieval.py
- packages/ai-parrot/tests/knowledge/pageindex/test_generation_integration.py
- packages/ai-parrot/tests/knowledge/pageindex/test_segment_integration.py
- packages/ai-parrot/tests/knowledge/bookstore/test_library.py
- packages/ai-parrot/tests/knowledge/bookstore/test_pageindex_facade.py
- packages/ai-parrot/tests/knowledge/bookstore/test_agentic_retrieval.py
- packages/ai-parrot-tools/tests/procedures/test_retrieval.py
markers: none

### Test Data / Fixtures
```python
def make_tree(depth: int, branching: int) -> dict:
    """Synthetic PageIndex tree with unique node_ids, titles, summaries and a ``text``
    marker per node; (depth, branching) chosen to reach 1,106 nodes for the bound test."""

class RecordingAdapter:
    """Fake PageIndexLLMAdapter: records every prompt, replays scripted WalkStep answers."""
```

---

## 5. Acceptance Criteria

- [ ] **AC1** — On a tree of 1,106 nodes, one walk makes at most `max_steps` LLM calls and no
      call lists more than `max_frontier_nodes` nodes.
- [ ] **AC2** — No walk prompt contains a node's `text`, and `PageIndexRetriever.search` no
      longer calls `json.dumps` on the tree structure.
- [ ] **AC3** — A tree whose compact outline is within `full_outline_max_chars` is resolved in
      exactly one LLM call; `full_outline_max_chars=0` disables the shortcut.
- [ ] **AC4** — Ids returned by the model that were not in the frontier shown in that step are
      discarded.
- [ ] **AC5** — Seed ids appear in the first frontier; unknown seed ids are ignored.
- [ ] **AC6** — A failing step returns the ids selected so far and does not raise.
- [ ] **AC7** — `PageIndexRetriever.search` keeps returning `TreeSearchResult`; existing
      callers (`search_documents_scoped`, `parrot_tools.navigator.prompt`,
      `IntentRouterMixin`) work unmodified outside §6 Edit Sites.
- [ ] **AC8** — `HybridPageIndexSearch.search()` without `use_llm_walk` makes zero LLM calls.
- [ ] **AC9** — With BM25 or vector enabled, the walk is seeded with their top candidates.
- [ ] **AC10** — With a `walk_adapter` set, walk steps use it; otherwise the main adapter.
- [ ] **AC11** — A default `PageIndexToolkit` makes zero LLM calls in `search`, `retrieve` and
      the stage-1 search of `agentic_retrieve`.
- [ ] **AC12** — `PageIndexToolkit(use_llm_walk=True)` enables the walk for those three;
      `search(use_llm_walk=False)` still disables it per call and `search(use_llm_walk=True)`
      enables it on a default toolkit.
- [ ] **AC13** — With `lightweight_model` configured, walk steps run on the light adapter.
- [ ] **AC14** — A default `Bookstore` / `LibraryPageIndexToolkit` with an LLM configured does
      not run the walk; `use_llm_walk=True` enables it.
- [ ] **AC15** — Documentation pages declared in §10 are updated (`parrot sdd techwiki check`).
- [ ] **AC16** — All tests in the Validation Contract pass.
- [ ] **AC17** — No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit
      Sites and §7 External Dependencies (the §3 Necessity Ladder holds).

---

## 6. Codebase Contract

> Paths below are relative to `packages/ai-parrot/src/parrot/knowledge/` unless they start
> with `packages/` or `wiki/`.

### Verified Imports
```python
from parrot.knowledge.pageindex.llm_adapter import PageIndexLLMAdapter  # verified: pageindex/llm_adapter.py:17
from parrot.knowledge.pageindex.schemas import TreeSearchResult         # verified: pageindex/schemas.py:107
from parrot.knowledge.pageindex.framing import frame_text               # verified: pageindex/framing.py:39
from parrot.knowledge.pageindex.utils import find_node_by_id, structure_to_list  # verified: pageindex/utils.py:358, :298
from parrot.knowledge.pageindex.retriever import PageIndexRetriever     # verified: pageindex/retriever.py:11
from parrot.knowledge.pageindex.hybrid_search import HybridPageIndexSearch  # verified: pageindex/hybrid_search.py:57
```

### Existing Class Signatures
```python
# pageindex/llm_adapter.py
class PageIndexLLMAdapter:                                   # line 17
    def __init__(self, client: AbstractClient, model: Optional[str] = None,
                 max_retries: int = 3, retry_delay: float = 1.0): ...   # line 24
    model: Optional[str]                                     # line 36
    async def ask_structured(self, prompt: str, output_type: type, temperature: float = 0.0,
                             system_prompt: Optional[str] = None) -> Any: ...  # line 78

# pageindex/framing.py
def frame_text(text: str, *, source: str, flagged: bool = False) -> str: ...  # line 39

# pageindex/schemas.py
class TreeSearchResult(BaseModel):                           # line 107
    thinking: str
    node_list: list[str]

# pageindex/retriever.py
class PageIndexRetriever:                                    # line 11
    def __init__(self, tree: dict | list, adapter: PageIndexLLMAdapter,
                 expert_knowledge: Optional[str] = None, model: Optional[str] = None): ...  # line 19
    # lines 33-34: `if model and getattr(self.adapter, "model", None) != model: self.adapter.model = model`
    self.structure                                           # line 28 / 31 — list of root nodes
    async def search(self, query: str) -> TreeSearchResult: ...   # line 38 (full-tree prompt, lines 40-78)
    async def retrieve(self, query: str, pdf_pages=None) -> str: ...  # line 81 (calls self.search(query))
    def get_tree_context(self, include_summaries: bool = True) -> str: ...  # line 125 (NOT modified)

# pageindex/hybrid_search.py
class HybridPageIndexSearch:                                 # line 57
    def __init__(self, tree, adapter=None, reranker=None, model=None, default_bm25_k=20,
                 content_loader=None, embedding_store=None, embed_fn=None,
                 use_vec_rank=False, use_embedding_walk=False, *, tree_name=None, generation_id=0): ...  # line 79
    async def _llm_rank(self, query: str) -> list[str]: ...  # line 286 (builds PageIndexRetriever, model=self._model or self._adapter.model)
    async def search(self, query, top_k=10, use_bm25=True, use_llm_walk=True, use_vec=None,
                     use_embedding_walk=None, rerank=False) -> list[dict[str, Any]]: ...  # line 311
    # signal order today: bm25 (line 359) → llm (line 361-362) → vec (line 363)

# pageindex/toolkit.py
class PageIndexToolkit(AbstractToolkit):
    def __init__(self, adapter=None, storage_dir=None, reranker=None, lightweight_model=None, model=None, ...,
                 optimizer_settings=None, *, llm_client=None, max_result_chars=None, read_only=False, **kwargs): ...  # line 303
    self._adapter                                            # line 344
    self._light_adapter: Optional[PageIndexLLMAdapter]       # line 351 (None unless lightweight_model and adapter)
    self._model                                              # line 361
    self._use_vec_rank / self._use_embedding_walk            # lines 364-365
    self._optimizer_settings = OptimizerSettings.model_validate(...)  # line 373 (dict-or-model pattern)
    def _search_for(self, tree_name: str) -> HybridPageIndexSearch: ...          # line 628
    def _agentic_search(self, tree_name, tree) -> HybridPageIndexSearch: ...     # line 1253
    async def search(self, tree_name, query, top_k=10, use_bm25=True, use_llm_walk=True, rerank=False,
                     categories=None, metadata_filter=None) -> list[dict[str, Any]]: ...  # line 1798
    async def retrieve(self, tree_name: str, query: str, top_k: int = 5) -> str: ...  # line 1868
    async def search_documents_scoped(self, tree_names, query, include_tree_context=False, max_trees=...) -> dict: ...  # line 1906

# bookstore/library.py
class Bookstore:
    def __init__(self, locations: list[LibraryLocation], adapter: Optional[Any] = None,
                 lightweight_model: Optional[str] = None, *, reindex_lock_timeout_s: float = 5.0) -> None: ...  # line 323
    @property
    def has_llm(self) -> bool: ...                           # line 359
    def _toolkit(self, scope: str) -> PageIndexToolkit: ...  # line 378 (adapter is `_NullAdapter()` when no LLM)

# bookstore/pageindex.py
class LibraryPageIndexToolkit(AbstractToolkit):              # line 114
    # search(..., use_llm_walk: Optional[bool] = None, ...)  # line 340
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `llm_tree_walk` | `PageIndexLLMAdapter.ask_structured` | one call per step, `output_type=WalkStep` | `pageindex/llm_adapter.py:78` |
| `llm_tree_walk` | `frame_text` | wraps outline / frontier text | `pageindex/framing.py:39` |
| `PageIndexRetriever.search` | `llm_tree_walk` | delegation | `pageindex/retriever.py:38` |
| `HybridPageIndexSearch._llm_rank` | `PageIndexRetriever.search` | `seeds=` | `pageindex/hybrid_search.py:286` |
| `PageIndexToolkit._search_for` | `HybridPageIndexSearch(...)` | `walk_adapter=`, `walk_settings=` | `pageindex/toolkit.py:633` |
| `Bookstore._toolkit` | `PageIndexToolkit(...)` | `use_llm_walk=` | `bookstore/library.py:381` |

### Does NOT Exist (Anti-Hallucination)
- ~~`parrot.knowledge.pageindex.llm_walk`~~ — does not exist yet (this spec creates it)
- ~~`LLMWalkSettings`, `WalkStep`, `llm_tree_walk`~~ — no such symbols anywhere in `packages/*/src`
- ~~`PageIndexToolkit(use_llm_walk=...)`~~ — the constructor has no such parameter today; only `search` has it
- ~~`HybridPageIndexSearch(walk_adapter=...)` / `(light_adapter=...)`~~ — no such parameter today
- ~~`Bookstore(use_llm_walk=...)`~~ — no such parameter today
- ~~`PageIndexRetriever.search(query, seeds=...)`~~ — `search` takes only `query` today
- ~~`PageIndexLLMAdapter.count_tokens`~~ — not a method; `utils.count_tokens(text, model)` exists (`pageindex/utils.py:63`) but this feature budgets in characters
- ~~a parent pointer on tree nodes~~ — nodes carry `nodes` (children) only; ancestry must be derived from the structure
- ~~`tests/knowledge/pageindex/test_llm_walk.py`~~ — does not exist yet (this spec creates it)

### Edit Sites (Blueprint Anchors)

Verified against: `38755cdbeb` (origin/dev)

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/pageindex/llm_walk.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/knowledge/pageindex/test_llm_walk.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/schemas.py` | MODIFY | `class TreeSearchResult(BaseModel):` | `schemas.py:107` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/__init__.py` | MODIFY | `from .hybrid_search import HybridPageIndexSearch` | `__init__.py:19` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py` | MODIFY | `    async def search(self, query: str) -> TreeSearchResult:` | `retriever.py:38` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py` | MODIFY | `        use_embedding_walk: bool = False,` | `hybrid_search.py:90` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py` | MODIFY | `    async def _llm_rank(self, query: str) -> list[str]:` | `hybrid_search.py:286` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py` | MODIFY | `            llm_ranking = await self._llm_rank(query)` | `hybrid_search.py:362` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py` | MODIFY | `        self._use_embedding_walk = use_embedding_walk` | `toolkit.py:365` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py` | MODIFY | `                use_embedding_walk=self._use_embedding_walk,` | `toolkit.py:643` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py` | MODIFY | `            use_embedding_walk=self._use_embedding_walk,` inside `def _agentic_search(` | `toolkit.py:1266` | 2 (also matches line 643 as a substring — attach by the enclosing `_agentic_search` at `toolkit.py:1253`) |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py` | MODIFY | `        use_llm_walk: bool = True,` | `toolkit.py:1804` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py` | MODIFY | `        llm_walk = use_llm_walk and self._adapter is not None` | `toolkit.py:1823` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py` | MODIFY | `use_llm_walk=self._adapter is not None,` | `toolkit.py:1459`, `toolkit.py:1886` | 2 (both are changed: `agentic_retrieve` and `retrieve`) |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py` | MODIFY | `            retriever = PageIndexRetriever(` | `toolkit.py:1976` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/bookstore/library.py` | MODIFY | `        reindex_lock_timeout_s: float = 5.0,` | `library.py:329` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/bookstore/library.py` | MODIFY | `                lightweight_model=self.lightweight_model,` | `library.py:384` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/bookstore/library.py` | MODIFY | `use_llm_walk=self.has_llm,` | `library.py:785`, `library.py:1198` | 2 (both are changed) |
| `packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py` | MODIFY | `            use_llm_walk = self._store.has_llm` | `pageindex.py:360` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py` | MODIFY | `            use_llm_walk=self._store.has_llm,` | `pageindex.py:394` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py` | MODIFY | `        self._store = Bookstore(resolve_locations(cwd), adapter=adapter, lightweight_model=lightweight_model)` | `pageindex.py:149` | 1 |
| `wiki/knowledge/pageindex.md` | MODIFY | `6. **Retrieval** — At query time, the LLM reasons over the tree structure to identify relevant nodes.` | `pageindex.md:83` | 1 |
| `wiki/knowledge/pageindex-local-mcp.md` | MODIFY | `` `search` / `retrieve` also run the LLM tree walk. `` | `pageindex-local-mcp.md:82` | 1 |

Existing tests that pin the old behaviour and are updated by the module that changes it:
`tests/knowledge/pageindex/test_retriever.py` (M2), `test_hybrid_search.py` (M3),
`test_toolkit.py`, `test_toolkit_no_llm.py` (M4), `tests/knowledge/bookstore/test_library.py`,
`test_pageindex_facade.py` (M5).

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- `vector_walk.py` is the template for `llm_walk.py`: one module-level coroutine, a module
  logger (`logging.getLogger("parrot.knowledge.pageindex.llm_walk")`), no class state.
- Settings follow the `optimizer_settings` pattern in the toolkit: accept a model or a dict,
  validate once in the constructor.
- Structured output goes through `PageIndexLLMAdapter.ask_structured`; never call a provider
  SDK directly.
- Budgets are in characters and node counts, like the toolkit's `max_chars` limits; no
  tokenizer call on the search path.

### Known Risks / Gotchas
- **Shared-adapter model mutation.** `PageIndexRetriever.__init__` overwrites
  `adapter.model` when `model` differs (`retriever.py:33-34`). Building a retriever with the
  light adapter **and** `model=self._model` would silently switch the light adapter to the
  heavy model. Pass `model=None` whenever the walk adapter is the light adapter (M3, M4).
- **Bookstore `_NullAdapter`.** `Bookstore._toolkit` gives the toolkit a non-`None`
  `_NullAdapter` when no LLM is configured (`library.py:382`), so `self._adapter is not None`
  is true there. The bookstore must pass `use_llm_walk=self.use_llm_walk and self.has_llm`.
- **Ranking change.** Callers that relied on the implicit walk now get BM25 (plus vector when
  enabled) only. This is the decided default; the wiki page must say how to turn it back on.
- **Wrong discard at the top.** A branch the LLM does not expand is never seen. Seeds and RRF
  fusion with BM25 are the mitigation; with BM25 and vector both off the walk has none.
- **Thin intermediate nodes.** Descent quality depends on titles and summaries of non-leaf
  nodes. Nodes without a summary are shown by title only.
- **Wide roots.** A tree with more roots than `max_frontier_nodes` has its first frontier
  truncated (seeds first, then roots in order); log the truncation at debug level.
- **Tests that asserted the full-tree prompt** (`test_retriever.py`) must be rewritten against
  the walk, not deleted.
- `LibraryPageIndexToolkit.search(use_llm_walk=True)` on a store without an LLM fails exactly
  as it does today; this spec does not change that.

### External Dependencies
None.

---

## Decisions

```yaml
schema_version: 1
document_id: pageindex-llm-walk-guided-descent
entries:
  - id: llm-walk-is-a-bounded-guided-descent
    statement: The PageIndex LLM walk never sends a whole tree; each call shows a bounded frontier of nodes (id, title, clipped summary, child count) and the number of calls per query is capped, except that a tree whose compact outline fits a small character budget is resolved in one call.
    relation: requires
    about: [knowledge-pageindex]
    targets: ["file:packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py", "file:packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py"]
    contradicts: []
    supersedes: []
    rationale: Serializing the full structure made search cost grow with the corpus instead of the question and was the slowest path on a 1,106-node tree; lexical and vector search already locate candidates without an LLM.
    rejected_alternatives: ["Keep the full-tree call behind a node-count threshold", "Rename the flag and keep the behaviour", "Remove the LLM signal entirely"]
  - id: llm-walk-is-opt-in
    statement: The LLM walk is disabled by default in HybridPageIndexSearch, PageIndexToolkit and the bookstore; it runs only when a caller or the toolkit configuration enables it.
    relation: constrains
    about: [knowledge-pageindex]
    targets: ["file:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py", "file:packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py", "file:packages/ai-parrot/src/parrot/knowledge/bookstore/library.py"]
    contradicts: []
    supersedes: []
    rationale: A default search over a tree the caller does not control must not spend LLM calls it did not ask for.
    rejected_alternatives: ["On whenever an LLM adapter is configured", "Automatic by tree size"]
```

## Consequences

<!-- decision-audit: input_digest=sha256:69c152344afc6e7fa8cb17dfc1e26322081de5f1b37519181d31e5219b48f99b evaluation_digest=sha256:00615b8573d0bde7b255d26977b6660612867d0d2bed9f13ac4cdac9d267ece3 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: llm-walk, retrieval, token-budget
- Targets resolved: 4/4
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "skills",
      "tools"
    ],
    "targets_resolved": 4,
    "targets_total": 4,
    "unmapped_tags": [
      "llm-walk",
      "retrieval",
      "token-budget"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:00615b8573d0bde7b255d26977b6660612867d0d2bed9f13ac4cdac9d267ece3",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:69c152344afc6e7fa8cb17dfc1e26322081de5f1b37519181d31e5219b48f99b",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:a4be6a14c66660b8a1fb41021f2ff2918cd9ed971fdc96cb07bd6503dabee01a",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] What happens to the current full-tree mode? — *Resolved by the user (2026-12-11)*: kept
      only as a shortcut for trees whose compact outline fits a small budget; above it, always
      descent.
- [x] Default of `use_llm_walk` in `search`, `retrieve`, `agentic_retrieve` and the bookstore?
      — *Resolved by the user (2026-12-11)*: off by default.
- [x] Does the descent start seeded? — *Resolved by the user (2026-12-11)*: seeded with the
      BM25 / vector candidates; roots only when those signals are off.
- [x] Which model runs the steps? — *Resolved by the user (2026-12-11)*: `lightweight_model`
      when configured, main model otherwise.
- [ ] Are the default budgets (`max_steps=4`, `max_frontier_nodes=40`, `summary_chars=160`,
      `full_outline_max_chars=6000`) right for real trees such as `agent-connection`? Tune
      after the first run against it; they are settings, not constants. — *Owner: Jesus Lara*

---

## 9. Design Research Cross-Check

> Status: skipped (no accepted exploration document and no intake run — the spec was written
> from the conversation that preceded `/sdd-spec` and one clarifying batch)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/knowledge/pageindex.md` — update: what the LLM walk does now (shortcut + descent),
    `LLMWalkSettings` budgets, that it is off by default, how to enable it
    (`PageIndexToolkit(use_llm_walk=True)`, per-call `search(use_llm_walk=True)`,
    `Bookstore(use_llm_walk=True)`), and the light-model rule.
  - `wiki/knowledge/pageindex-local-mcp.md` — update: line 82 no longer holds; a default
    `search` / `retrieve` is BM25 (plus vector when enabled).
- **API modules** (informational):
  - `parrot.knowledge.pageindex.llm_walk`
  - `parrot.knowledge.pageindex.retriever`
  - `parrot.knowledge.pageindex.hybrid_search`

---

## Worktree Strategy

- **Isolation**: one feature worktree for the spec; the `sdd-coder` engine gives each task its
  own sub-worktree inside it.
- **Module dependency graph**:
  - M2 → M1 (`retriever.py` imports `llm_tree_walk`, `LLMWalkSettings`)
  - M3 → M2 (`_llm_rank` calls `PageIndexRetriever.search(query, seeds=...)`)
  - M4 → M3 (`_search_for` passes `walk_adapter=` / `walk_settings=` to `HybridPageIndexSearch`)
  - M5 → M4 (`Bookstore._toolkit` passes `use_llm_walk=` to `PageIndexToolkit`)
  - M6 → M1–M5 (documents the final behaviour)
  The graph is a chain; no two modules are expected to run concurrently.
- **Shared files**: none — each source file is modified by exactly one module.
- **Exclusive resources**: none (no lockfile, migration or native build).
- **Cross-feature dependencies**: none.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-11 | Jesus Lara (with Claude) | Initial draft |
