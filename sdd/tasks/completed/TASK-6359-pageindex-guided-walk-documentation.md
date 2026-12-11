# TASK-6359: Documentation — wiki/knowledge/pageindex.md, wiki/knowledge/pageindex-local-mcp.md

**Feature**: FEAT-1010 — PageIndex LLM Walk as a Bounded Guided Descent
**Spec**: `sdd/specs/pageindex-llm-walk-guided-descent.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-6354, TASK-6355, TASK-6356, TASK-6357, TASK-6358
**Assigned-to**: unassigned
**Parallel**: true
**Parallelism notes**: Documents llm_tree_walk/LLMWalkSettings/WalkStep from TASK-6354, retriever seeds/settings from TASK-6355, hybrid walk options from TASK-6356, toolkit opt-in/settings from TASK-6357, and bookstore/facade opt-in from TASK-6358; these final APIs determine both wiki pages.

## Context

Implement M6, docs.policy=required and AC15. Users must understand that configured LLM availability no longer enables a retrieval walk by itself.

## Scope

**Ladder**: R6 · reuses `wiki/knowledge/pageindex.md` and `wiki/knowledge/pageindex-local-mcp.md:82` · est. ~0 LOC

- Update exactly the two spec §10 pages using the sections and reference-link rules in sdd/templates/techwiki-page.md.
- Explain compact shortcut, guided descent, seeds, bounded failure behavior, all settings defaults and opt-in entry points.
- Correct local MCP's claim that setting llm automatically enables search/retrieve walks.
- Link generated API modules declared by the spec; document the light-model rule and deferred bookstore configuration plumbing.

**NOT in scope**: provider SDK changes, new dependencies, unrelated refactors, live-model benchmarking,
or files/public APIs beyond the approved spec. Source changes stay within this task's file table.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/knowledge/pageindex.md` | MODIFY | Walk behavior, settings and opt-in examples |
| `wiki/knowledge/pageindex-local-mcp.md` | MODIFY | Deterministic defaults and configuration |

## Codebase Contract (Anti-Hallucination)

Verified against `536309abf916c70fb4aa43b4c66c2d536396a4b0` on `dev`. Future imports are explicitly identified below;
they must exist after dependencies land. Recheck anchors in the implementation worktree.

### Verified Imports

Standard-library imports are built in. Pydantic v2 is declared in
`packages/ai-parrot/pyproject.toml`; pytest and pytest-asyncio are already in the workspace.
Keep existing imports used by unchanged code. New imports in the blueprint are listed here.

```python
# Imports for documentation examples; existing definitions verified below:
from parrot.knowledge.pageindex.toolkit import PageIndexToolkit
from parrot.knowledge.bookstore.library import Bookstore
from parrot.knowledge.bookstore.config import resolve_locations
# Created by TASK-6354; documented after dependencies land:
from parrot.knowledge.pageindex import LLMWalkSettings, llm_tree_walk
# API reference modules: parrot.knowledge.pageindex.llm_walk,
# parrot.knowledge.pageindex.retriever, parrot.knowledge.pageindex.hybrid_search.
```

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:224
class PageIndexToolkit(AbstractToolkit):

# packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py:11
class PageIndexRetriever():

# packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py:57
class HybridPageIndexSearch():

# packages/ai-parrot/src/parrot/knowledge/bookstore/library.py:309
class Bookstore():

# packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py:114
class LibraryPageIndexToolkit(AbstractToolkit):

# packages/ai-parrot/src/parrot/knowledge/bookstore/config.py:79
def resolve_locations(cwd: Optional[Path]=None, include_global: bool=True, require_exists: bool=False) -> list[LibraryLocation]:
```

Exact existing symbol IDs (also used by the Complexity Contract):

- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit`
- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py#PageIndexRetriever`
- `sym:packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py#HybridPageIndexSearch`
- `sym:packages/ai-parrot/src/parrot/knowledge/bookstore/library.py#Bookstore`
- `sym:packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py#LibraryPageIndexToolkit`
- `sym:packages/ai-parrot/src/parrot/knowledge/bookstore/config.py#resolve_locations`

### Does NOT Exist

- No bookstore CLI/MCP configuration switch is added by this spec; do not document one as available.
- LLMWalkSettings and llm_tree_walk are new TASK-6354 exports, not available on the verified base.
- Automatic small-tree opt-in is not implemented: the shortcut only applies once a walk is requested.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/knowledge/pageindex.md",
      "action": "MODIFY"
    },
    {
      "path": "wiki/knowledge/pageindex-local-mcp.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/retriever.py#PageIndexRetriever",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py#HybridPageIndexSearch",
    "sym:packages/ai-parrot/src/parrot/knowledge/bookstore/library.py#Bookstore",
    "sym:packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py#LibraryPageIndexToolkit",
    "sym:packages/ai-parrot/src/parrot/knowledge/bookstore/config.py#resolve_locations"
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

1. Read the final implementations from all five dependencies — docs must describe delivered defaults/signatures.
2. Use the techwiki template's Purpose, Public API, Configuration & Parameters, Usage Examples, Gotchas and Related sections where appropriate — preserve existing useful content.
3. Replace stale retrieval/default statements and add settings/opt-in guidance — this default change affects existing users.
4. Add ref: links to defining modules and run the spec-scoped techwiki check — broken references or missing declared coverage must fail validation.

### `wiki/knowledge/pageindex.md` (MODIFY)

- `6. **Retrieval** — At query time, the LLM reasons over the tree structure to identify relevant nodes.` — wiki/knowledge/pageindex.md:83; occurrences: 1 (verified with `grep -Fc`).

```markdown
<!-- REPLACE Core Concepts retrieval item at the verified anchor. -->
6. **Retrieval** — Hybrid toolkit searches use BM25 and any enabled vector signal by default.
   An explicitly enabled LLM walk selects nodes through a compact outline or a bounded guided descent.

<!-- ADD a bounded-walk subsection near Tree Search Retriever and update the TOC. -->
### Bounded LLM walk

A direct `PageIndexRetriever.search` uses the bounded walk. Hybrid search, `PageIndexToolkit`
and `Bookstore` disable it by default. Toolkit `search(use_llm_walk=None)` inherits the
constructor flag; explicit `True` or `False` overrides it.

| Setting | Default | Minimum |
|---|---|---|
| `max_steps` | 4 | 1 |
| `max_frontier_nodes` | 40 | 1 |
| `max_expand_per_step` | 4 | 1 |
| `max_selected` | 12 | 1 |
| `max_seed_nodes` | 8 | 0 |
| `summary_chars` | 160 | 0 |
| `full_outline_max_chars` | 6000 | 0 (disables shortcut) |

<!-- FILL IN: compact one-call shortcut vs descent; BM25-then-vector seeds; no body text;
     framed document content; selected IDs only; partial results on failed steps. -->
<!-- FILL IN: examples with surrounding adapter context for toolkit constructor opt-in,
     per-call enable/disable, dict/model llm_walk_settings, Bookstore opt-in. -->
<!-- FILL IN: light adapter wins, main fallback, and unchanged direct retriever behavior. -->
<!-- FILL IN: Public API/ref links and Gotchas/Related per techwiki template. -->
```

**Why**: Keep direct retriever examples accurate: they still request a walk explicitly by calling the retriever, while toolkit defaults change.

### `wiki/knowledge/pageindex-local-mcp.md` (MODIFY)

- ``search` / `retrieve` also run the LLM tree walk.` — wiki/knowledge/pageindex-local-mcp.md:82; occurrences: 1 (verified with `grep -Fc`).

```markdown
<!-- REPLACE the two-sentence llm:-availability/default claim surrounding the anchor. -->
With `llm:` set, the hidden tools become available (the agentic tool still needs removal
from `exclude:`). Default `search` and `retrieve` use BM25 plus any enabled vector signal.
The LLM walk is opt-in through `kwargs.use_llm_walk: true` for the plain PageIndex toolkit,
or through `search(use_llm_walk=True)` for one call.

<!-- ADD constructor-option rows: -->
| `use_llm_walk` | `False` | Enable bounded walks in search, retrieve and agentic stage-1. |
| `llm_walk_settings` | default budgets | Model or dictionary of LLMWalkSettings budgets. |

<!-- FILL IN: existing llm: configuration + kwargs example; distinguish the plain
     PageIndex toolkit from deferred bookstore CLI/MCP switch plumbing. -->
<!-- FILL IN: link to main PageIndex bounded-walk section for settings and light model. -->
<!-- FILL IN: retain no-LLM sole-walk ValueError and exclude: policy descriptions. -->
```

**Why**: Model availability and walk selection are separate controls; do not imply that disabling a search walk removes other LLM-dependent tools.

### FILL IN checklist

- [ ] Explain all seven settings and shortcut/descent behavior with exact delivered defaults.
- [ ] Complete executable examples with context and verify signatures against final code.
- [ ] Correct stale default claims in both pages, including nearby prose.
- [ ] Add declaring-module ref links, template sections and relevant gotchas.

## Acceptance Criteria

- [ ] AC15: both declared wiki pages are updated and the spec-scoped techwiki checker passes.
- [ ] Readers can enable walks at toolkit/store construction or per search, and disable per-call despite constructor opt-in.
- [ ] Docs distinguish direct retriever walks from hybrid default-off behavior and describe lightweight_model preference.
- [ ] All seven budgets, zero shortcut disable, seeded descent, body exclusion and partial-failure semantics match implementation.
- [ ] No unsupported bookstore CLI/MCP setting or automatic small-tree opt-in is advertised.
- [ ] Black (120 columns) and Ruff pass for the changed Python files, when applicable.
- [ ] Scope satisfies spec AC17: no undeclared public API, file or dependency.

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/pageindex-llm-walk-guided-descent.spec.md --root .`

## Test Specification

Documentation validation is the declared spec-scoped `parrot sdd techwiki check` command.
Check both pages and all three declared API modules. Review examples against the final signatures;
do not call a live model to validate prose. The feature-wide pytest contract is cached in the index
and is run at feature verification, not duplicated in this documentation task.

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


- Task: TASK-6359
- Feature: pageindex-llm-walk-guided-descent
- Implementation SHA: 03a0b13a5f1a125f83124603e1be0cd9b03eb354
- Closed at (UTC): 2026-12-11T19:38:13+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 374s · Tokens: n/a |
