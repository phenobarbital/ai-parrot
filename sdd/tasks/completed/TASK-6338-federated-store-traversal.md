# TASK-6338: FederatedGraphStore — traversal surface, cross-plane edges and factory branch

**Feature**: FEAT-1008 — Planos de conocimiento para agentes ontológicos
**Spec**: `sdd/specs/ontology-knowledge-planes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6335, TASK-6337
**Assigned-to**: unassigned

---

## Context

Second half of spec Module 2. TASK-6337 created `FederatedGraphStore(GraphDocumentStore)` with the shared
selection/availability helpers. This task makes it an `OntologyTraversalStore` too (AC4), adds the
cross-plane edge write over TASK-6335's opt-in `ExternalEndpointEdgeStore` (AC25), the federated BFS
`is_reachable` (AC7, AC26), `execute_pattern` / `execute_query` plane selection (AC8, G3) and the built-in
`"federated"` branch of `create_ontology_graph_store` (spec §7 Patterns).

---

## Scope

**Ladder**: R7 · reuses `OntologyTraversalStore` (`contracts.py:111`), the factory (`:187`), TASK-6337's selection helpers, TASK-6335's writer capability; the SQLite CTE (`sqlite_store.py:1102-1105`) is NOT used for federated reachability · est. part of M2 ~450 LOC

- Add `OntologyTraversalStore` to the bases of `FederatedGraphStore` and implement its six methods.
- `get_document_by_id`: owners of the id's collection, top-down; strict collections check every owner.
- `find_by_field` / `search_by_name`: TASK-6337's `_select` with the backend predicate and
  `limit=max(1, active_row_count_for_that_plane)`; global order (`_id`; `search_by_name`: field length then `_id`); caller's limit once.
- `execute_pattern`: `pattern.plane` set → only that plane (unknown name → `KeyError`/`ValueError`); otherwise
  every graph plane top-down, first non-empty result wins, never mixed. `execute_query`: same rule.
- `is_reachable`: one BFS over `edges_incident` + `get_document_by_id` for active endpoints, even with one edge owner.
- `create_edges`: validate every endpoint through the layered view; absent → `ValueError` before any write;
  endpoints not present in the writable plane form `external_endpoint_ids`; none → ordinary `create_edges`;
  otherwise the writer must be an `ExternalEndpointEdgeStore` (else `NotImplementedError` before mutation) and is called once.
- Add `if backend == "federated":` to `create_ontology_graph_store` (lazy import) and list it in the error message.

**NOT in scope**: changes to the SQLite store (TASK-6335); page hydration; agent wiring.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/ontology/federated_store.py` | MODIFY | Traversal surface, BFS, cross-plane `create_edges` |
| `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py` | MODIFY | Built-in `"federated"` backend branch |
| `packages/ai-parrot/tests/knowledge/ontology/test_federated_store.py` | MODIFY | Traversal, edge-write and pattern tests |
| `packages/ai-parrot/tests/knowledge/ontology/test_contracts.py` | MODIFY | Factory branch test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.knowledge.ontology.contracts import (                         # contracts.py
    DynamicQuery, ExternalEndpointEdgeStore, OntologyTraversalStore,       # :22 · TASK-6335 · :111
    create_ontology_graph_store,                                           # :187
)
from parrot.knowledge.ontology.schema import TraversalPattern, TenantContext  # schema.py:261 :531
from parrot.knowledge.ontology.federated_store import (                   # TASK-6337
    FederatedGraphStore, PlaneReadOnlyError, PlaneUnavailableError,
)
from parrot.knowledge.ontology.exceptions import QueryDialectMismatch, QueryValidationError, TraversalPatternUnavailable
```

### Existing Signatures to Use
```python
# contracts.py — OntologyTraversalStore (:111), signatures to copy unchanged
async def is_reachable(self, ctx, start_id: str, target_id: str, *, edge_collection: str,
                       max_depth: int, direction: str = "outbound") -> bool             # :117
async def get_document_by_id(self, ctx, doc_id: str) -> dict[str, Any] | None           # :130
async def find_by_field(self, ctx, collection: str, field: str, value: Any, *,
                        filters: Mapping[str, Any] | None = None, limit: int = 2) -> list[dict[str, Any]]   # :134
async def search_by_name(self, ctx, collection: str, needle: str, *, field: str = "name",
                         filters: Mapping[str, Any] | None = None, limit: int = 10) -> list[dict[str, Any]]  # :147
async def execute_pattern(self, ctx, pattern: TraversalPattern, params: Mapping[str, Any],
                          collection_binds: Mapping[str, str] | None = None) -> list[dict[str, Any]]          # :160
async def execute_query(self, ctx, query: DynamicQuery) -> list[dict[str, Any]]          # :170
def create_ontology_graph_store(backend: str, **options: Any) -> GraphDocumentStore      # :187
#   registered factories first (:203-205), then `if backend == "sqlite":` (:206), "arangodb" (:210),
#   then `known = ", ".join(repr(name) for name in (*_ONTOLOGY_BACKENDS, "sqlite", "arangodb"))` and ValueError (:214-215)

# sqlite_store.py (behaviour to stay compatible with)
#   is_reachable :1050 — CTE over local active nodes; validates direction and depth
#   find_by_field :1168 — ORDER BY _id LIMIT; search_by_name :1215 — ORDER BY length(field) ASC, _id ASC LIMIT
#   execute_pattern :1389 — TraversalPatternUnavailable when the pattern has no template for the dialect
#   execute_query :1424 — QueryDialectMismatch / QueryValidationError

# TASK-6335 — contracts.ExternalEndpointEdgeStore.create_edges_with_external_endpoints(
#     ctx, edge_collection, edges, *, external_endpoint_ids: frozenset[str]) -> int
```

### Does NOT Exist
- ~~delegating `is_reachable` to a plane's native traversal~~ — forbidden: SQLite's CTE needs local nodes (`sqlite_store.py:1102-1105`)
- ~~placeholder vertices~~ or ~~copying shared vertices into the writable plane~~ — rejected alternatives
- ~~`register_ontology_backend("federated", ...)`~~ — the branch is built in (spec §7: registrations need an import side effect)
- ~~mixing rows of two planes in `execute_pattern` / `execute_query`~~ — non-goal (spec §1)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/ontology/federated_store.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/ontology/test_federated_store.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/ontology/test_contracts.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py#OntologyTraversalStore",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py#create_ontology_graph_store",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py#DynamicQuery"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Deterministic query errors (`TraversalPatternUnavailable`, `QueryValidationError`, `QueryDialectMismatch`) are
  not outages: they propagate unchanged, as from a single store. Only connectivity/missing-plane failures follow
  the availability rule (same rule as TASK-6337, including "argument errors are not outages").
- BFS: validate `direction` ∈ {outbound, inbound, any} and `max_depth` like the single store; track visited ids;
  an absent or inactive node cannot bridge a path; `start_id == target_id` behaves as in `test_edges_and_reachability`
  ("cero salto no basta"). BFS reads are nested reads: they accumulate skip notes (TASK-6337 depth counter).
- `create_edges` treats a collection the writable plane does not own as non-local; local collection/storage errors
  are never mistaken for an external endpoint (spec M2 "External endpoint writes").
- Endpoint verification and insertion are not a cross-plane transaction (documented limitation).

---

## Implementation Blueprint

### Steps (in order)
1. Change the class bases and add the six traversal methods — *why*: AC4.
2. Replace TASK-6337's `create_edges` routing with the cross-plane version — *why*: AC25.
3. Add the factory branch — *why*: `create_ontology_graph_store("federated", planes=...)` is the public entry (spec §2 New Public Interfaces).
4. Write the tests — *why*: AC7, AC8, AC25, AC26.

### `packages/ai-parrot/src/parrot/knowledge/ontology/federated_store.py` (MODIFY)
```python
# occurrences: 1 (verified after TASK-6337: grep -c '^class FederatedGraphStore(GraphDocumentStore):' federated_store.py)
# REPLACE the class line
class FederatedGraphStore(GraphDocumentStore, OntologyTraversalStore):
# and the contracts import gains ExternalEndpointEdgeStore and DynamicQuery; schema import gains TraversalPattern.

    # ── OntologyTraversalStore (signatures copied from contracts.py:117-170, unchanged) ──
    async def get_document_by_id(self, ctx: TenantContext, doc_id: str) -> dict[str, Any] | None:
        """Layered point read by full id; strict collections check every owner."""
        # FILL IN: collection = doc_id.split("/", 1)[0]; owners top-down; reuse TASK-6337's point-read helper.

    async def find_by_field(self, ctx, collection, field, value, *, filters=None, limit=2):   # FILL IN — full annotations
        # FILL IN: self._select(..., call=lambda plane, pctx, n: store.find_by_field(pctx, collection, field, value,
        #   filters=filters, limit=max(1, n)), sort_key=_id, descending=False, limit=limit) — AC6

    async def search_by_name(self, ctx, collection, needle, *, field="name", filters=None, limit=10):  # FILL IN — annotations
        # FILL IN: same with store.search_by_name; sort key (len(str(doc.get(field) or "")), doc["_id"]) — AC6

    async def execute_pattern(self, ctx, pattern, params, collection_binds=None):            # FILL IN — annotations
        # FILL IN: pattern.plane -> that plane only; else every graph plane top-down, first non-empty wins — AC8

    async def execute_query(self, ctx: TenantContext, query: DynamicQuery) -> list[dict[str, Any]]:
        # FILL IN: same selection rule as execute_pattern (no plane pin is possible on a DynamicQuery).

    async def is_reachable(self, ctx, start_id, target_id, *, edge_collection, max_depth, direction="outbound") -> bool:
        """One BFS over edges_incident and get_document_by_id, across planes (AC7, AC26)."""
        # FILL IN: validate args; frontier = {start_id} if active; per hop read edges_incident for each frontier node,
        #   follow _to (outbound) / _from (inbound) / both (any); accept a neighbour only if get_document_by_id
        #   returns an active document; stop at max_depth; True when target reached.

    # REPLACE TASK-6337's create_edges body:
    async def create_edges(self, ctx: TenantContext, edge_collection: str, edges: list[dict[str, Any]]) -> int:
        """Validate endpoints through the layered view, then write once to the writable plane."""
        # FILL IN: (1) collect every _from/_to; (2) get_document_by_id for each; any None -> ValueError, no write;
        #   (3) writer = self._writer(edge_collection); external = ids not present in the writer's plane
        #   (read the writer plane alone; a collection it does not own is external);
        #   (4) not external -> await writer.create_edges(...); else isinstance(writer, ExternalEndpointEdgeStore)
        #   or NotImplementedError; await writer.create_edges_with_external_endpoints(..., external_endpoint_ids=frozenset(external)).
```

### `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    if backend == "sqlite":' contracts.py)
# BEFORE — insert above `    if backend == "sqlite":` (verified: contracts.py:206)
    if backend == "federated":
        from parrot.knowledge.ontology.federated_store import FederatedGraphStore

        return FederatedGraphStore(**options)

# occurrences: 1 (verified: grep -c 'for name in (\*_ONTOLOGY_BACKENDS, "sqlite", "arangodb"))' contracts.py)
# REPLACE (verified: contracts.py:214) so the error lists the new built-in:
    known = ", ".join(repr(name) for name in (*_ONTOLOGY_BACKENDS, "federated", "sqlite", "arangodb"))
# Update the docstring: backend may be "federated" (options: planes, strict_collections, database_template, stores).
```

### `packages/ai-parrot/tests/knowledge/ontology/test_federated_store.py` (MODIFY)
```python
# APPEND after the tests of TASK-6337 (reuse its layered_planes / failing_store fixtures and helpers).
# FILL IN: one async test per name in the Test Specification below.
```

### `packages/ai-parrot/tests/knowledge/ontology/test_contracts.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'def test_dynamic_query_defaults_and_custom_backend_registry() -> None:' test_contracts.py)
# BEFORE — insert above that test (TASK-6335 inserted its own test above the same anchor; keep both)
def test_federated_backend_is_built_in(tmp_path) -> None:
    # FILL IN: create_ontology_graph_store("federated", planes={"p": PlaneDef(kind="graph", owner="o",
    #   options={"root": str(tmp_path)})}) is a FederatedGraphStore and an OntologyTraversalStore;
    #   an unknown backend's ValueError message lists 'federated'.
    ...
```

### FILL IN checklist
- [ ] six traversal methods — bounded by AC4, AC6, AC8, AC11
- [ ] `is_reachable` BFS — bounded by AC7, AC26
- [ ] cross-plane `create_edges` — bounded by AC25
- [ ] factory branch test and every traversal test body

---

## Acceptance Criteria

- [ ] AC4: `FederatedGraphStore` implements every abstract method of both contracts with unchanged signatures.
- [ ] AC6 (`find_by_field`, `search_by_name`): winners only, global order and limit.
- [ ] AC7 / AC26: reachability across planes and with one edge owner; direction, depth and cycles preserved; absent/inactive endpoints never bridge.
- [ ] AC8: `execute_pattern` never mixes rows from two planes; a pinned plane is honoured.
- [ ] AC25 (federation half): foreign-only endpoint edges are written without copied vertices; an absent endpoint or an unsupported writer fails before mutation.
- [ ] `create_ontology_graph_store("federated", ...)` builds the store; `ruff check` passes.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/ontology/test_federated_store.py -q`
- `pytest packages/ai-parrot/tests/knowledge/ontology/test_contracts.py -q`

---

## Test Specification

`test_find_and_search_never_resurrect_shadowed_documents`, `test_find_and_search_limit_after_merge`
(incl. name-length ranking over all candidates), `test_get_document_by_id_layered_and_strict`,
`test_is_reachable_across_planes`, `test_reachability_with_one_edge_owner_and_foreign_node`
(inbound/outbound/any, depth bounds, cycles, missing/inactive nodes),
`test_bfs_nested_reads_accumulate_skips`, `test_execute_pattern_first_non_empty_and_explicit_plane`,
`test_execute_query_never_mixes_planes`, `test_query_errors_propagate_unchanged`,
`test_external_edge_capability_is_opt_in` (all-local batch uses ordinary `create_edges`; an unsupported writer
with a foreign endpoint raises `NotImplementedError` before mutation), `test_missing_external_endpoint_aborts_batch`,
`test_federated_backend_is_built_in` (test_contracts.py).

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
9. **Close the task** with `parrot sdd task close TASK-6338 ontology-knowledge-planes verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6338
- Feature: ontology-knowledge-planes
- Implementation SHA: 5b838cab75e80c34b954e55cf2079758e07b4ad2
- Closed at (UTC): 2026-12-11T15:39:40+00:00
- Fix commits: 5b838cab75e80c34b954e55cf2079758e07b4ad2

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 (salvaged) · Duration: 394.4s · Tokens: 3974713/25315 · Feedback: coder-feedback:a790a8b2ede7a86675ba0744 |
