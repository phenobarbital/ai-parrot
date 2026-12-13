# TASK-6335: Opt-in external-endpoint edge writer

**Feature**: FEAT-1008 — Planos de conocimiento para agentes ontológicos
**Spec**: `sdd/specs/ontology-knowledge-planes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

In a layered federation an edge stored in the tenant plane may point at a node that lives only in the
shared plane (spec §2 "Capas por dueño", M2 "External endpoint writes"). Today
`SQLiteOntologyGraphStore.create_edges` rejects any endpoint missing from its own file
(`sqlite_store.py:907-915`). This task adds the **opt-in** writer capability `ExternalEndpointEdgeStore`
and implements it in SQLite over the *same* transaction as `create_edges` — decision
`external-endpoints-use-opt-in-writer`. The federation (TASK-6338) is its only caller.

---

## Scope

**Ladder**: R7 · reuses the existing SQLite edge transaction (`sqlite_store.py:863-940`) and the factory registry (`contracts.py:177`, `:187`); no existing external-endpoint capability · est. part of M2 ~450 LOC

- Add the ABC `ExternalEndpointEdgeStore` to `contracts.py` with one abstract method,
  `create_edges_with_external_endpoints` (signature fixed by spec M2).
- Make `SQLiteOntologyGraphStore` implement it. Extract ONE private transactional writer used by both
  `create_edges` (empty external set) and the new method.
- Tests: the capability is a separate ABC (neither existing ABC changes); SQLite default behaviour is intact;
  explicit external ids bypass only the failed local-existence check; dedup, counts and rollback hold.

**NOT in scope**: the `"federated"` branch of `create_ontology_graph_store` (TASK-6338); any federation-side
endpoint validation (TASK-6338); implementing the capability in the ArangoDB store (not required — opt-in).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py` | MODIFY | New ABC `ExternalEndpointEdgeStore` |
| `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py` | MODIFY | Implement the capability over one shared private writer |
| `packages/ai-parrot/tests/knowledge/ontology/test_contracts.py` | MODIFY | Capability is opt-in; existing ABCs unchanged |
| `packages/ai-parrot/tests/knowledge/ontology/test_sqlite_store.py` | MODIFY | External-endpoint batch behaviour |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.knowledge.ontology.contracts import (       # packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py
    GraphDocumentStore, OntologyTraversalStore,          # :31 :111
    create_ontology_graph_store, register_ontology_backend,  # :187 :177
)
from parrot.knowledge.ontology.schema import TenantContext  # schema.py:531
from parrot.knowledge.ontology.sqlite_store import SQLiteOntologyGraphStore  # sqlite_store.py:183
# contracts.py already imports: ABC, abstractmethod (abc); Mapping; Any, Callable, ClassVar; TenantContext (:5-11)
# sqlite_store.py imports from contracts (verified :34-39): DynamicQuery, GraphDocumentStore, OntologyTraversalStore, UpsertResult
```

### Existing Signatures to Use
```python
# contracts.py
class GraphDocumentStore(ABC):                                             # :31
    async def create_edges(self, ctx: TenantContext, edge_collection: str, edges: list[dict[str, Any]]) -> int  # :53
class OntologyTraversalStore(ABC):                                         # :111
_ONTOLOGY_BACKENDS: dict[str, Callable[..., GraphDocumentStore]] = {}      # :174

# sqlite_store.py
class SQLiteOntologyGraphStore(GraphDocumentStore, OntologyTraversalStore):  # :183
    dialect: ClassVar[str] = "sqlite"
    def __init__(self, root: Path | str) -> None                            # one file per ctx.tenant_id
    async def create_edges(self, ctx, edge_collection, edges) -> int        # :863
    #   body: _validate_identifier; empty -> 0; path = await self._require_initialized(ctx);
    #   db = await self._connect(path); await self._require_collection(db, edge_collection, kind="edge");
    #   BEGIN IMMEDIATE; per edge: mapping check, _from/_to required, kind = edge.get("kind") or edge_collection,
    #   in-batch dedup on (from, to, kind); endpoint check :907-915
    #   ("SELECT 1 FROM _documents WHERE _id = ?" -> ValueError f"create_edges: endpoint {endpoint!r} does not exist");
    #   existing-triple dedup; INSERT INTO _edges ...; commit; rollback on BaseException; db.close() in finally.

# tests/knowledge/ontology/test_sqlite_store.py
def _make_ctx(tenant_id: str) -> TenantContext                              # :34 — people/works_with ontology
async def _make_store(tmp_path: Path, tenant_id: str = "tenant-a") -> tuple[SQLiteOntologyGraphStore, TenantContext]  # :60
async def test_edges_and_reachability(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # :148
```

### Does NOT Exist
- ~~`ExternalEndpointEdgeStore`~~ / ~~`create_edges_with_external_endpoints`~~ — created here
- ~~a new abstract method on `GraphDocumentStore` or `OntologyTraversalStore`~~ — neither ABC changes (AC, spec §5)
- ~~a flag/kwarg on `create_edges` that disables endpoint validation~~ — rejected alternative; the default stays strict
- ~~placeholder vertices for external endpoints~~ — never inserted

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/ontology/test_contracts.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/ontology/test_sqlite_store.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py#GraphDocumentStore",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py#OntologyTraversalStore",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py#SQLiteOntologyGraphStore",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py#SQLiteOntologyGraphStore.create_edges"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- One insertion loop only: move the body of `create_edges` into `_create_edges_tx(...)` unchanged except for the
  endpoint check, then make both public methods thin wrappers (spec §7 "one existing SQLite insertion transaction").
- The exception path, counts (`created`), in-batch and stored-triple dedup, and `BEGIN IMMEDIATE` / rollback stay
  byte-for-byte equivalent for `create_edges`.
- An id in `external_endpoint_ids` that DOES exist locally is fine; the set only forgives a *missing* local row.
- Every endpoint not in the set keeps the ordinary local-existence check (spec M2 docstring).

---

## Implementation Blueprint

### Steps (in order)
1. Add `ExternalEndpointEdgeStore` to `contracts.py` above the backend registry — *why*: a separate opt-in ABC, so existing backends are unaffected.
2. Add it to the imports and bases of `SQLiteOntologyGraphStore` — *why*: the federation checks `isinstance(writer, ExternalEndpointEdgeStore)`.
3. Extract `_create_edges_tx` from `create_edges` and route both public methods through it — *why*: one atomic writer, no second loop.
4. Add the tests — *why*: AC25 (SQLite half) and the opt-in AC of spec §5.

### `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '_ONTOLOGY_BACKENDS: dict\[str, Callable\[..., GraphDocumentStore\]\] = {}' contracts.py)
# BEFORE — insert above `_ONTOLOGY_BACKENDS: dict[str, Callable[..., GraphDocumentStore]] = {}` (verified: contracts.py:174)
class ExternalEndpointEdgeStore(ABC):
    """Opt-in writer capability for edges whose external endpoints a federation verified (FEAT-1008).

    Not part of GraphDocumentStore or OntologyTraversalStore: existing backends need not implement it
    for local-edge writes.
    """

    @abstractmethod
    async def create_edges_with_external_endpoints(
        self,
        ctx: TenantContext,
        edge_collection: str,
        edges: list[dict[str, Any]],
        *,
        external_endpoint_ids: frozenset[str],
    ) -> int:
        """Atomically create edges, accepting the explicitly verified external endpoints.

        The caller has resolved these ids through the federation. Every endpoint not in this set must
        pass the backend's ordinary local-existence check. No placeholder vertices are inserted.
        Collection, shape, duplicate and rollback rules remain those of create_edges. This is a
        trusted writer capability, not a YAML bypass.
        """
```

### `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    OntologyTraversalStore,' sqlite_store.py — inside the import at :34-39)
# AFTER — insert below `    DynamicQuery,` in that import block (keep alphabetical order):
    ExternalEndpointEdgeStore,

# occurrences: 1 (verified: grep -c 'class SQLiteOntologyGraphStore(GraphDocumentStore, OntologyTraversalStore):' sqlite_store.py)
# REPLACE the class line (verified: sqlite_store.py:183)
class SQLiteOntologyGraphStore(GraphDocumentStore, OntologyTraversalStore, ExternalEndpointEdgeStore):

# occurrences: 1 (verified: grep -c '    async def create_edges(self, ctx: TenantContext, edge_collection: str, edges: list\[dict\[str, Any\]\]) -> int:' sqlite_store.py)
# REPLACE the body of create_edges (verified: sqlite_store.py:863-940) with a delegation, keeping its docstring:
    async def create_edges(self, ctx: TenantContext, edge_collection: str, edges: list[dict[str, Any]]) -> int:
        """<keep the existing docstring verbatim>"""
        return await self._create_edges_tx(ctx, edge_collection, edges, external_endpoint_ids=frozenset())

    async def create_edges_with_external_endpoints(
        self,
        ctx: TenantContext,
        edge_collection: str,
        edges: list[dict[str, Any]],
        *,
        external_endpoint_ids: frozenset[str],
    ) -> int:
        """Create edges as one atomic batch, forgiving a missing local row only for the listed ids."""
        return await self._create_edges_tx(ctx, edge_collection, edges, external_endpoint_ids=external_endpoint_ids)

    async def _create_edges_tx(
        self,
        ctx: TenantContext,
        edge_collection: str,
        edges: list[dict[str, Any]],
        *,
        external_endpoint_ids: frozenset[str],
    ) -> int:
        """Shared transactional edge writer behind both public entry points."""
        # FILL IN: paste the former create_edges body (from `_validate_identifier(edge_collection, ...)` to the
        #   final `await db.close()`) unchanged, except the endpoint check at the old :913, which becomes
        #   `if exists is None and endpoint not in external_endpoint_ids:` — bounded by AC25 and
        #   test_edges_and_reachability / test_atomicity_and_active_views staying green.
```
**Why**: both entry points share one transaction, so atomicity, dedup and counts cannot diverge (AC25).

### `packages/ai-parrot/tests/knowledge/ontology/test_contracts.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'def test_dynamic_query_defaults_and_custom_backend_registry() -> None:' test_contracts.py)
# BEFORE — insert above `def test_dynamic_query_defaults_and_custom_backend_registry() -> None:` (verified: test_contracts.py:37)
def test_external_endpoint_capability_is_separate_abc() -> None:
    """The capability is opt-in: neither existing contract gains an abstract method."""
    # FILL IN: assert ExternalEndpointEdgeStore.__abstractmethods__ == {"create_edges_with_external_endpoints"};
    #   assert "create_edges_with_external_endpoints" not in GraphDocumentStore.__abstractmethods__ | OntologyTraversalStore.__abstractmethods__;
    #   assert not issubclass(GraphDocumentStore, ExternalEndpointEdgeStore).
# Add ExternalEndpointEdgeStore and OntologyTraversalStore to this file's contracts import (verified: test_contracts.py:7-12).
```

### `packages/ai-parrot/tests/knowledge/ontology/test_sqlite_store.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'async def test_edges_and_reachability(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:' test_sqlite_store.py)
# BEFORE — insert above the `@pytest.mark.asyncio` decorator of `test_edges_and_reachability` (verified: test_sqlite_store.py:147-148)
@pytest.mark.asyncio
async def test_external_edge_batch_reuses_atomic_writer(tmp_path: Path) -> None:
    """Default create_edges still rejects absent local endpoints; explicit ids forgive only themselves."""
    store, ctx = await _make_store(tmp_path)
    # FILL IN: upsert people a, b; create_edges a->ghost raises ValueError (unchanged default);
    #   create_edges_with_external_endpoints a->ghost with {"people/ghost"} creates 1;
    #   a batch [a->ghost2 (listed), a->phantom (not listed)] raises and inserts nothing (rollback);
    #   repeating a listed edge returns 0 (dedup); no row appears in people for ghost (no placeholder);
    #   isinstance(store, ExternalEndpointEdgeStore).
# Import ExternalEndpointEdgeStore from parrot.knowledge.ontology.contracts in this file's import block (verified: test_sqlite_store.py:13-17).
```

### FILL IN checklist
- [ ] `sqlite_store.py::_create_edges_tx` — moved body with the one-line endpoint change; bounded by AC25
- [ ] `test_contracts.py::test_external_endpoint_capability_is_separate_abc` — abstract-method assertions
- [ ] `test_sqlite_store.py::test_external_edge_batch_reuses_atomic_writer` — the five behaviours listed

---

## Acceptance Criteria

- [ ] `ExternalEndpointEdgeStore` exists in `contracts.py`; `GraphDocumentStore` / `OntologyTraversalStore` abstract-method sets are unchanged.
- [ ] `SQLiteOntologyGraphStore` implements it; both entry points use one private writer.
- [ ] Ordinary `create_edges` still rejects a missing local endpoint; the existing SQLite tests pass unchanged.
- [ ] Listed external ids are accepted without placeholder rows; an unlisted missing endpoint rolls back the batch.
- [ ] `ruff check` passes on the touched files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/ontology/test_contracts.py -q`
- `pytest packages/ai-parrot/tests/knowledge/ontology/test_sqlite_store.py -q`
- `pytest packages/ai-parrot/tests/knowledge/ontology/test_sqlite_ontology_integration.py -q`

---

## Test Specification

`test_external_endpoint_capability_is_separate_abc` (test_contracts.py) and
`test_external_edge_batch_reuses_atomic_writer` (test_sqlite_store.py), as sketched in the blueprint.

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
9. **Close the task** with `parrot sdd task close TASK-6335 ontology-knowledge-planes verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6335
- Feature: ontology-knowledge-planes
- Implementation SHA: eead074ac185914cc3ebeee220f84b4f5606bb25
- Closed at (UTC): 2026-12-11T15:16:07+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 300.2s · Tokens: n/a |
