# TASK-6340: Mixin — page hydration and degraded-read cache guard

**Feature**: FEAT-1008 — Planos de conocimiento para agentes ontológicos
**Spec**: `sdd/specs/ontology-knowledge-planes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6337, TASK-6339
**Assigned-to**: unassigned

---

## Context

The ungoverned ontology pipeline builds its `EnrichedContext` in `OntologyRAGMixin._build_and_dispatch`
(`mixin.py:547`) and caches it (`mixin.py:655`). FEAT-1008 needs two changes there, both in the same method:
hydrate `graph_result` through the agent's `PlanePageResolver` (spec Module 4, mixin part) and suppress the cache
write when the read was degraded — a skipped graph plane, a degraded `HydrationResult`, a `page_unavailable` row,
or a caught hydration failure (spec Module 5, mixin part; AC23). Both parts touch one method, so they are one task.
The agent sets `_ont_pages` in TASK-6342.

---

## Scope

**Ladder**: R6 · reuses `_build_and_dispatch` (`mixin.py:547`), the existing cache write (`:655`) and TASK-6339's `HydrationResult` · est. part of M4 ~130 LOC and M5 ~65 LOC

- Add the class-level attribute `_ont_pages: PlanePageResolver | None = None` to `OntologyRAGMixin`.
- In `_build_and_dispatch`: snapshot graph degradation (`last_skipped` of the store, when it has one), then hydrate
  `graph_result` before post-action routing and `EnrichedContext`; on `PlaneUnavailableError` log it and use
  `HydrationResult(rows=graph_result, degraded=True)`; with no resolver use a healthy result over the rows.
- Replace the unconditional cache write with one eligibility decision: graph snapshot OR `degraded` OR any
  `page_unavailable` row suppresses `cache.set`.
- Tests in `test_ontology_mixin.py`.

**NOT in scope**: the vector-fallback cache writes at `mixin.py:464` and `:489` (no graph rows, no hydration);
the governed path (FEAT-1007 does not use the cache; TASK-6341 rejects degradation there); agent wiring (TASK-6342).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py` | MODIFY | `_ont_pages`; hydration; cache eligibility |
| `packages/ai-parrot/tests/knowledge/test_ontology_mixin.py` | MODIFY | Hydration and cache-guard tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.knowledge.ontology.mixin import OntologyRAGMixin                 # mixin.py:83
from parrot.knowledge.ontology.pages import HydrationResult, PlanePageResolver  # TASK-6339
from parrot.knowledge.ontology.federated_store import PlaneUnavailableError, PlaneSkip  # TASK-6337
from parrot.knowledge.ontology.cache import OntologyCache                    # cache.py:38
# mixin.py today (verified :61-80): from __future__ import annotations; logging; TYPE_CHECKING, Any;
#   relative imports .authorization/.cache/.contracts(DynamicQuery)/.entity_resolver/.intent/.schema/.tenant/.tool_dispatcher;
#   `if TYPE_CHECKING: from .contracts import OntologyTraversalStore` (:76-77); logger = logging.getLogger("Parrot.Ontology.Mixin") (:80)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py
class OntologyRAGMixin:                                                     # :83
    # class body after the docstring starts with the comment
    # `    # Level-3 degradation: doc_type values that qualify as authoritative docs.` (:116)
    def __init__(self, *, tenant_manager=None, graph_store=None, vector_store=None, cache=None,
                 llm_client=None, tool_manager=None, **kwargs) -> None       # :121 — sets self._ont_* (:133-138)
    async def _build_and_dispatch(self, *, query: str, intent: Any, pattern: Any, tenant_id: str, tenant_ctx: Any,
                                  merged_ctx: dict[str, Any], graph_result: list[dict[str, Any]],
                                  graph_source: str, cache_key: str) -> ContextEnvelope   # :547
    #   body: `        # Post-action routing` (:581) ... EnrichedContext(... graph_context=graph_result ...)
    #   `        # Cache the enriched context` (:654) / `        await self._ont_cache.set(cache_key, enriched)` (:655)
    #   then logger.info(...) and `return ContextEnvelope(state="ok", context=enriched, tool_result=tool_result)`

# tests/knowledge/test_ontology_mixin.py
def _make_mixin(tenant_mgr, graph_store, cache, vector_store=None, llm=None, tool_manager=None)   # :115 — uses __new__, never __init__
# fixtures: ontology (:44), tenant_ctx (:77), mock_tenant_mgr (:87), mock_graph_store (:94), mock_cache (:103), user_context (:111)
class TestGraphDialectForwarding:                                           # :793
```

### Does NOT Exist
- ~~`OntologyRAGMixin._ont_pages`~~ — created here (class-level default, because tests build the mixin with `__new__`)
- ~~a plane component in `OntologyCache.build_key`~~ — none; this task adds none
- ~~`last_skipped` on every graph store~~ — only `FederatedGraphStore` has it; read it with `getattr(..., None)` and
  accept only a `list` (an `AsyncMock(spec=...)` raises `AttributeError`; a bare `MagicMock` returns a mock)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/test_ontology_mixin.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py#OntologyRAGMixin",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py#OntologyRAGMixin._build_and_dispatch"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Snapshot `last_skipped` **before** hydration: the snapshot reflects the graph read that produced `graph_result`.
- The decision is turn-local by construction (local variables only); never store degradation on `self`.
- With `_ont_pages is None` and a store without `last_skipped`, behaviour is identical to today (G7): the existing
  `test_caches_result` must keep passing.
- Log a suppressed cache write at info level with tenant and pattern; never log document content.

---

## Implementation Blueprint

### Steps (in order)
1. Add the imports and the class attribute — *why*: `_ont_pages` must exist on instances built with `__new__`.
2. Insert the snapshot + hydration at the top of the method body — *why*: hydrated rows feed vector search, hints and `EnrichedContext`.
3. Replace the cache write with the eligibility decision — *why*: AC23.
4. Add the tests — *why*: M5's cache tests and the M4 mixin wiring.

### `packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py` (MODIFY)
```python
# occurrences: 1 each (verified: grep -c 'from .contracts import DynamicQuery' mixin.py; grep -c 'from .intent import OntologyIntentResolver' mixin.py)
# AFTER — insert below `from .contracts import DynamicQuery` (verified: mixin.py:70)
from .federated_store import PlaneUnavailableError
# and below `from .intent import OntologyIntentResolver` (verified: mixin.py:72):
from .pages import HydrationResult
# inside the existing `if TYPE_CHECKING:` block (verified: mixin.py:76-77) add:
    from .pages import PlanePageResolver
```

```python
# occurrences: 1 (verified: grep -c '    # Level-3 degradation: doc_type values that qualify as authoritative docs.' mixin.py)
# BEFORE — insert above that comment (verified: mixin.py:116)
    # FEAT-1008: page resolver set by the agent when the ontology declares wiki/schema planes.
    _ont_pages: PlanePageResolver | None = None

```

```python
# occurrences: 1 (verified: grep -c '        # Post-action routing' mixin.py)
# BEFORE — insert above `        # Post-action routing` inside _build_and_dispatch (verified: mixin.py:581)
        # FEAT-1008: snapshot graph degradation, then hydrate plane references.
        skipped = getattr(self._ont_graph_store, "last_skipped", None)
        graph_degraded = isinstance(skipped, list) and bool(skipped)
        hydration = HydrationResult(rows=list(graph_result or []))
        if self._ont_pages is not None and graph_result:
            try:
                hydration = await self._ont_pages.hydrate(graph_result)
            except PlaneUnavailableError as exc:
                logger.warning("Ontology: page hydration failed tenant=%s: %s", tenant_id, type(exc).__name__)
                hydration = HydrationResult(rows=list(graph_result), degraded=True)
        graph_result = hydration.rows
```

```python
# FILL IN: disambiguate — `        await self._ont_cache.set(cache_key, enriched)` occurs 3 times (:464, :489, :655).
#   Replace ONLY the one preceded by `        # Cache the enriched context` (verified: mixin.py:654-655):
        # Cache the enriched context — never a degraded read (FEAT-1008, AC23)
        page_unavailable = any(isinstance(row, dict) and row.get("page_unavailable") for row in graph_result)
        if graph_degraded or hydration.degraded or page_unavailable:
            logger.info("Ontology: degraded read not cached tenant=%s pattern=%s", tenant_id, intent.pattern)
        else:
            await self._ont_cache.set(cache_key, enriched)
```
**Why**: one eligibility decision combining the three degradation signals of spec M5; the vector-fallback writes stay untouched.

### `packages/ai-parrot/tests/knowledge/test_ontology_mixin.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'class TestGraphDialectForwarding:' test_ontology_mixin.py)
# BEFORE — insert above `class TestGraphDialectForwarding:` (verified: test_ontology_mixin.py:793)
class TestPlaneHydrationAndCache:
    """FEAT-1008: hydration before EnrichedContext and the degraded-read cache guard."""

    # FILL IN: a graph-store double WITHOUT an Arango spec (AsyncMock() with execute_pattern returning rows and
    #   a `last_skipped` list attribute) and a resolver double (AsyncMock with hydrate returning HydrationResult or
    #   raising PlaneUnavailableError); set mixin._ont_pages on the instance from _make_mixin.
    # FILL IN: one async test per name in the Test Specification below.
```
Add `HydrationResult` / `PlaneUnavailableError` / `PlaneSkip` imports to the file's import block.

### FILL IN checklist
- [ ] test doubles — no new reference to ArangoDB (AC24)
- [ ] the five test bodies below

---

## Acceptance Criteria

- [ ] AC23: a read that skipped a plane or left a page unavailable is not written to `OntologyCache`, including a caught
      required-page / missing-reference error; a subsequent healthy turn hydrates and may cache, independently of concurrent turns.
- [ ] AC14 (pipeline): hydrated rows reach `EnrichedContext.graph_context`.
- [ ] G7: without a resolver and without `last_skipped`, every existing test in `test_ontology_mixin.py` passes unchanged.
- [ ] `ruff check` passes on the touched files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/test_ontology_mixin.py -q`

---

## Test Specification

`test_hydrated_rows_reach_enriched_context`, `test_degraded_read_is_not_cached` (store `last_skipped` non-empty;
and `HydrationResult(degraded=True)`), `test_caught_hydration_error_is_not_cached` (resolver raises
`PlaneUnavailableError` with a healthy graph → no `cache.set`; the next healthy call caches),
`test_hydration_status_is_turn_local` (two concurrent `ontology_process` calls via `asyncio.gather`, one degraded,
one healthy → exactly one `cache.set`, for the healthy key), `test_no_resolver_keeps_legacy_cache_write`.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug ontology-knowledge-planes --feature-id FEAT-1008`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in
   `sdd/tasks/index/ontology-knowledge-planes.json`; FEAT-1007 must already be merged into `dev`
4. **Verify the Codebase Contract** — re-run every `grep -c` of the blueprint; update the contract first if anything moved
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks and complete every `# FILL IN:` marker
7. **Verify** all acceptance criteria — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the files this task lists
9. **Close the task** with `parrot sdd task close TASK-6340 ontology-knowledge-planes verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6340
- Feature: ontology-knowledge-planes
- Implementation SHA: 51656e343e1f187efc0f7be2a64f69fab03824ef
- Closed at (UTC): 2026-12-11T15:48:01+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 313.1s · Tokens: n/a |
