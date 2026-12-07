# TASK-5889: Categorías, joins inferidos y communities reproducibles

**Feature**: FEAT-938 — DatabaseToolkit con grafo ontológico y SQL gobernado
**Spec**: `sdd/specs/graph-databasetoolkit.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-5883
**Assigned-to**: unassigned

## Context

Implement the approved spec revision 0.2, module(s) M4. This task is a bounded implementation deliverable, not permission to redesign the spec.
Baseline verified: `77c3b1cfe5fb1a699d6c40bdde2b7ebebe1c1306`. No live Navigator connection or real LLM request was made while authoring.

## Scope

**Ladder**: R7 · reuses `detect_communities` `packages/ai-parrot/src/parrot/knowledge/graphindex/communities.py:623`, RapidFuzz manifest `packages/ai-parrot/pyproject.toml:70`; gap N4 · est. 350 LOC (M4 total; shared module estimate, not repeated scope).
Original module row: | M4 Enrichment | R7 | `detect_communities` `packages/ai-parrot/src/parrot/knowledge/graphindex/communities.py:623`, RapidFuzz manifest `packages/ai-parrot/pyproject.toml:70`; gap N4 | G2, AC7–AC9 | Inferencia/evidencia/LLM y proyección canónica | 350 |

- Use fuzzy token/alias matching threshold 85. LLM only through AbstractClient.ask with structured_output and no tools; max one repair within explicit input/call/output budget.
- Build bounded key candidates by physical partition, names and compatible types, including integer/bigint. Score 0.45 name +0.20 type +0.20 PK/UNIQUE +0.10 comment +0.05 category; eligible >=0.80 with margin >=0.15.
- Preserve ordered composite pairs, uncertainty and human overrides. Category alone cannot authorize a join; unresolved fan-out requires clarification.
- Project canonical tables/eligible edges to existing detect_communities with algorithm=louvain, seed=42, resolution=1 and write_back_to_nodes=False; map to existing NodeKind.CONCEPT rather than invent TABLE enum.
- Deduplicate weights, handle isolated/empty graphs and stable IDs; cache by structure/taxonomy/prompt/model/support. LLM failure keeps deterministic descriptions and enrichment_pending.
- Samples are optional input from the authorized service, never fetched here. Persist only provenance/support and non-value descriptions; downstream visibility must check support.

**NOT in scope**: any file/public API/dependency outside the table and spec; production migration/live exploration; unrelated refactoring. Earlier model declarations and legacy non-graph consumers remain intact.

**Parallelism**: `true`. TASK-5883: consume packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py` | CREATE | Metadata-first enrichment and deterministic inference/community projection. |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py` | CREATE | Evidence, ambiguity, budgets and determinism. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Imports below are from the read source anchors, declared dependency manifests, Python stdlib, or explicitly marked outputs of this feature. A planned import is not claimed to exist on the baseline.

```python
from __future__ import annotations
from typing import Any
from rapidfuzz import fuzz
import rustworkx
from parrot.clients.base import AbstractClient
from parrot.knowledge.graphindex.communities import detect_communities
from parrot.knowledge.graphindex.schema import UniversalNode, NodeKind
from parrot.knowledge.wiki.schema.graph_models import Taxonomy, GraphLimits, GraphSnapshot, TableNode, RelationRecord, CommunityRecord
import pytest
from parrot.knowledge.wiki.schema.graph_enrichment import GraphEnricher, infer_relations, build_communities
```

Import evidence: core Pydantic `packages/ai-parrot/pyproject.toml:54`, RapidFuzz `:70`, SQLGlot `:192`, asyncdb `:137`, graph/SQLite `:206–209`; semantic SQLGlot range `packages/ai-parrot-semantic/pyproject.toml:12`. Pytest is the existing repository test runner. Standard-library imports require no package addition. Imports of files created by this feature are planned outputs: use only this task or its dependency providers, and reverify after they land.

### Existing Signatures to Use

`packages/ai-parrot/src/parrot/knowledge/graphindex/communities.py:623` — `sym:packages/ai-parrot/src/parrot/knowledge/graphindex/communities.py#detect_communities`
```python
def detect_communities(
    graph: rustworkx.PyDiGraph,
    nodes: list[UniversalNode],
    resolution: float = 1.0,
    seed: int = 42,
    signal_config: SignalRelevanceConfig | None = None,
    embedder: object | None = None,
    write_back_to_nodes: bool = True,
    algorithm: str = "leiden",
) -> CommunitiesResult:
```
`packages/ai-parrot/src/parrot/knowledge/graphindex/schema.py:149` — `sym:packages/ai-parrot/src/parrot/knowledge/graphindex/schema.py#UniversalNode`
```python
class UniversalNode(BaseModel):
```
`packages/ai-parrot/src/parrot/knowledge/graphindex/schema.py:36` — `sym:packages/ai-parrot/src/parrot/knowledge/graphindex/schema.py#NodeKind`
```python
class NodeKind(str, Enum):
```
`packages/ai-parrot/src/parrot/clients/base.py:2016` — `sym:packages/ai-parrot/src/parrot/clients/base.py#AbstractClient.ask`
```python
    async def ask(
        self,
        prompt: str,
        model: str,
        max_tokens: Optional[int] = None,
        temperature: float = 0.7,
        files: Optional[List[Union[str, Path]]] = None,
        system_prompt: Optional[str] = None,
        history: Optional[Sequence[HistoryMessage]] = None,
        structured_output: Union[type, StructuredOutputConfig, None] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        use_tools: Optional[bool] = None,
        deep_research: bool = False,
        background: bool = False,
        lazy_loading: bool = False,
    ) -> MessageResponse:
```

### Does NOT Exist

- **N4 (M4)**: `rg -n '(infer_relations|build_communities|GraphEnricher)' packages/ai-parrot/src/parrot/knowledge/wiki/schema` → sin coincidencias (exit 1). RapidFuzz/Louvain/AbstractClient se reutilizan; falta evidencia de claves, taxonomía y contexto de datos autorizado. No basta un cambio único R6; R3–R5 aportan primitivas, no esta semántica.

New graph APIs are absent at the baseline. Imports supplied by preceding tasks must be reverified after those tasks land; never substitute a similarly named historical toolkit or assume graph support already exists.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/communities.py#detect_communities",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/schema.py#UniversalNode",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/schema.py#NodeKind",
    "sym:packages/ai-parrot/src/parrot/clients/base.py#AbstractClient.ask"
  ]
}
```

## Implementation Notes

- Async I/O, Google-style docstrings and type hints. Use private helpers for implementation details; do not invent a public registry, base class or tool.
- No provider SDK LLM calls, no modification of clients/base.py, no regex fallback for SQL authorization. Errors/logs must not include secrets or sampled/query values.
- Model validation and tests are part of each slice. Blueprint gaps are planning notation only: final code must contain no FILL IN/NotImplementedError stubs.
- In a worktree activate the shared main-checkout venv and set PYTHONPATH to changed package src roots; never uv sync the shared environment. Save validation logs in artifacts/logs/.
- Existing regression test files listed by commands are read-only unless explicitly in this task table. New test files are declared outputs, not available during planning.

## Implementation Blueprint

### Steps (in order)

1. Use fuzzy token/alias matching threshold 85. LLM only through AbstractClient.ask with structured_output and no tools; max one repair within explicit input/call/output budget. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
2. Build bounded key candidates by physical partition, names and compatible types, including integer/bigint. Score 0.45 name +0.20 type +0.20 PK/UNIQUE +0.10 comment +0.05 category; eligible >=0.80 with margin >=0.15. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
3. Preserve ordered composite pairs, uncertainty and human overrides. Category alone cannot authorize a join; unresolved fan-out requires clarification. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
4. Project canonical tables/eligible edges to existing detect_communities with algorithm=louvain, seed=42, resolution=1 and write_back_to_nodes=False; map to existing NodeKind.CONCEPT rather than invent TABLE enum. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
5. Deduplicate weights, handle isolated/empty graphs and stable IDs; cache by structure/taxonomy/prompt/model/support. LLM failure keeps deterministic descriptions and enrichment_pending. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.
6. Samples are optional input from the authorized service, never fetched here. Persist only provenance/support and non-value descriptions; downstream visibility must check support. — Why: preserve this task’s scoped behavior and the corresponding spec acceptance boundary.

### `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py` (CREATE)

```python
"""AC7–AC9/AC17 implementation boundary."""
from __future__ import annotations
from typing import Any
from rapidfuzz import fuzz
import rustworkx
from parrot.clients.base import AbstractClient
from parrot.knowledge.graphindex.communities import detect_communities
from parrot.knowledge.graphindex.schema import UniversalNode, NodeKind
from parrot.knowledge.wiki.schema.graph_models import Taxonomy, GraphLimits, GraphSnapshot, TableNode, RelationRecord, CommunityRecord
class GraphEnricher:
    """Enriquecer hechos comprobados; jamás cambiar identidad, permisos o columnas."""
    def __init__(self, taxonomy: Taxonomy, limits: GraphLimits, client: AbstractClient | None, model: str | None) -> None:
        """LLM mediante AbstractClient; sin proveedor directo ni sesiones propias."""
        # FILL IN: implement this contract and failure paths — AC7–AC9/AC17.
        raise NotImplementedError
    async def enrich(self, candidate: GraphSnapshot, previous: GraphSnapshot | None, *, samples: dict[str, list[dict[str, Any]]] | None = None) -> GraphSnapshot:
        """Preservar humanos, cachear sin cambios, registrar incertidumbre y pending por fallo LLM."""
        # FILL IN: implement this contract and failure paths — AC7–AC9/AC17.
        raise NotImplementedError
def infer_relations(tables: tuple[TableNode, ...], taxonomy: Taxonomy, limits: GraphLimits) -> tuple[RelationRecord, ...]:
    """Pares tipados, score/margen y claves compuestas; ambiguos no ejecutables."""
    # FILL IN: implement this contract and failure paths — AC7–AC9/AC17.
    raise NotImplementedError
def build_communities(snapshot: GraphSnapshot) -> tuple[CommunityRecord, ...]:
    """Proyección canónica a detect_communities(..., algorithm='louvain', write_back_to_nodes=False)."""
    # FILL IN: implement this contract and failure paths — AC7–AC9/AC17.
    raise NotImplementedError
# shortcut: recompute communities for the bounded affected connection; no new job subsystem.
```

**Why this shape**: Metadata-first enrichment and deterministic inference/community projection. This is the whole-file starting scaffold; finish bounded logic and tests before committing implementation.

### `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py` (CREATE)

```python
"""Behavioral acceptance tests for the declared FEAT-938 slice."""
from __future__ import annotations
import pytest
from parrot.knowledge.wiki.schema.graph_enrichment import GraphEnricher, infer_relations, build_communities
async def test_sales_category_and_llm_failure() -> None:
    """epson.sales maps to Sales; invalid LLM output falls back without inventing facts."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
async def test_inferred_composite_keys_and_ambiguity() -> None:
    """No-FK composite keys/types infer with evidence; tied alternatives require clarification."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
async def test_community_order_restart_and_empty() -> None:
    """Input shuffle/restart/isolated/empty graphs preserve version-pinned results."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
async def test_enrichment_is_bounded_and_idempotent() -> None:
    """Unchanged input calls no LLM; candidate and call/token budgets are respected."""
    # FILL IN: arrange real boundary/isolated fixture; assert this behavior and failure outcome.
    raise NotImplementedError
```

**Why this shape**: Evidence, ambiguity, budgets and determinism. This is the whole-file starting scaffold; finish bounded logic and tests before committing implementation.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py` — complete only its declared behavior, invariants and failure tests; preserve the fixed signatures and fields.
- [ ] `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py` — complete only its declared behavior, invariants and failure tests; preserve the fixed signatures and fields.

## Acceptance Criteria

- [ ] Use fuzzy token/alias matching threshold 85. LLM only through AbstractClient.ask with structured_output and no tools; max one repair within explicit input/call/output budget.
- [ ] Build bounded key candidates by physical partition, names and compatible types, including integer/bigint. Score 0.45 name +0.20 type +0.20 PK/UNIQUE +0.10 comment +0.05 category; eligible >=0.80 with margin >=0.15.
- [ ] Preserve ordered composite pairs, uncertainty and human overrides. Category alone cannot authorize a join; unresolved fan-out requires clarification.
- [ ] Project canonical tables/eligible edges to existing detect_communities with algorithm=louvain, seed=42, resolution=1 and write_back_to_nodes=False; map to existing NodeKind.CONCEPT rather than invent TABLE enum.
- [ ] Deduplicate weights, handle isolated/empty graphs and stable IDs; cache by structure/taxonomy/prompt/model/support. LLM failure keeps deterministic descriptions and enrichment_pending.
- [ ] Samples are optional input from the authorized service, never fetched here. Persist only provenance/support and non-value descriptions; downstream visibility must check support.
- [ ] Every listed validation command passes; private helpers and error paths have meaningful behavioral coverage.
- [ ] No unfinished placeholders; black/ruff checks for touched Python files pass; no new undeclared public symbol/path/dependency.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py -q`

## Test Specification

The test file blueprints above identify behavioral cases, not implementation-mirroring assertions. Use isolated temporary state and deterministic transport/client doubles. Do not weaken existing regression expectations to make the new implementation pass. Production-path connector cases must exercise the actual adapters.

## Agent Instructions

1. Work in the feature worktree provisioned by `$sdd-start TASK-5889`; never implement on dev.
2. Read `sdd/specs/graph-databasetoolkit.spec.md` and require all Depends-on entries done in `sdd/tasks/index/graph-databasetoolkit.json`.
3. Reverify source/import/attachment contracts, including dependency-produced anchors. If a baseline anchor disappeared, stop and report drift.
4. Commit only scoped implementation files after completing and testing every blueprint gap.
5. Close with `parrot sdd task finalize` using real TaskCompletionEvidence and the exact implementation HEAD; the finalizer owns the Completion Note and active-to-completed move. Do not use legacy close_task or manually mark done.

## Completion Note


- Task: TASK-5889
- Feature: graph-databasetoolkit
- Implementation SHA: 1dafeddeb4a4da81911102584a978feda950fbc0
- Closed at (UTC): 2026-12-03T15:51:07+00:00
- Fix commits: 1dafeddeb4a4da81911102584a978feda950fbc0

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 686.46s · Tokens: n/a |
