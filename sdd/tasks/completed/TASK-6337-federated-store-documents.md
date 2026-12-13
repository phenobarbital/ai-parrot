# TASK-6337: FederatedGraphStore — layered document surface

**Feature**: FEAT-1008 — Planos de conocimiento para agentes ontológicos
**Spec**: `sdd/specs/ontology-knowledge-planes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6334
**Assigned-to**: unassigned

---

## Context

Spec Module 2 (§3) composes several ontology graph stores as owner layers. This task creates
`federated_store.py` with the exceptions, `PlaneSkip`, the constructor, tenant mapping, the availability
rule, the ONE shared winner-selection path (spec M2 "One document-selection path", steps 1–3) and all 14
`GraphDocumentStore` methods. TASK-6338 then adds the `OntologyTraversalStore` half (point read by id,
`find_by_field`, `search_by_name`, patterns, BFS reachability), the cross-plane edge write and the
`"federated"` factory branch.

Until TASK-6338 lands, the class inherits only `GraphDocumentStore`, and `create_edges` routes the batch
to the writable plane's ordinary `create_edges` (so a foreign endpoint fails with that backend's local check).

---

## Scope

**Ladder**: R7 · reuses `GraphDocumentStore` (`contracts.py:31`), the backend factory (`:187`), backend predicates (`sqlite_store.py` query methods), `resolve_setting` (`wiki/project.py:883`), the task-local skip precedent (`wiki/federation.py:625-629`); no existing graph composite · est. part of M2 ~450 LOC

- Create `PlaneUnavailableError`, `PlaneReadOnlyError`, `PlaneSkip` (fields of spec §2 Data Models).
- Create `FederatedGraphStore(GraphDocumentStore)` with the constructor, `dialect`, `last_skipped`, `scoped`
  exactly as the spec M2 skeleton fixes them.
- Private helpers: per-plane `TenantContext`, owners of a collection (precedence high→low), availability
  (required / optional / strict) with task-local skip notes, winner map, filtered selection with one global
  order and limit, writer resolution.
- Implement the 14 `GraphDocumentStore` methods with the read rules of spec §2 Overview.
- Create `test_federated_store.py` with the document-surface tests and the spec fixtures.

**NOT in scope**: `OntologyTraversalStore` methods and base class, external-endpoint `create_edges`,
the `"federated"` branch in `contracts.py` (all TASK-6338); page hydration (TASK-6339).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/ontology/federated_store.py` | CREATE | Exceptions, `PlaneSkip`, `FederatedGraphStore` document surface |
| `packages/ai-parrot/tests/knowledge/ontology/test_federated_store.py` | CREATE | Document-surface tests, `layered_planes` / `failing_store` fixtures |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.knowledge.ontology.contracts import (                    # contracts.py
    GraphDocumentStore, OntologyTraversalStore, create_ontology_graph_store,  # :31 :111 :187
)
from parrot.knowledge.ontology.schema import PlaneDef, TenantContext  # PlaneDef: TASK-6334 · TenantContext: schema.py:531
from parrot.knowledge.ontology.sqlite_store import SQLiteOntologyGraphStore  # tests only — sqlite_store.py:183
# inside a function only (keeps the wiki package out of the import graph — spec §7, AC21):
from parrot.knowledge.wiki.project import resolve_setting            # wiki/project.py:883
```

### Existing Signatures to Use
```python
# contracts.py
class GraphDocumentStore(ABC):                                                       # :31 — 14 abstract methods
    async def initialize_tenant(self, ctx: TenantContext) -> None                    # :35
    async def ensure_collection(self, ctx, name: str, edge: bool = False) -> None    # :39
    async def upsert_nodes(self, ctx, collection: str, nodes: list[dict[str, Any]], key_field: str, ...)  # :43 — copy the full signature
    async def create_edges(self, ctx, edge_collection: str, edges: list[dict[str, Any]]) -> int  # :53
    async def get_all_nodes(self, ctx, collection: str) -> list[dict[str, Any]]      # :57
    async def soft_delete_nodes(self, ctx, collection: str, keys: list[str]) -> None # :61
    async def get_document(self, ctx, collection: str, key: str) -> dict[str, Any] | None  # :65
    async def upsert_document(self, ctx, collection: str, doc: dict[str, Any]) -> None     # :69
    async def insert_document(self, ctx, collection: str, doc: dict[str, Any]) -> None     # :73
    async def remove_document(self, ctx, collection: str, key: str) -> bool          # :77
    async def query_documents(self, ctx, collection: str, filters: dict[str, Any] | None = None,
                              sort_desc: str | None = None, limit: int | None = None) -> list[dict[str, Any]]  # :81
    async def get_all_edges(self, ctx, collection: str) -> list[dict[str, Any]]      # :92
    async def edges_incident(self, ctx, collection: str, node_id: str) -> list[dict[str, Any]]  # :96
    async def remove_edge_by_triple(self, ctx, collection: str, source_id: str, target_id: str, kind: str) -> bool  # :100
class OntologyTraversalStore(ABC): dialect: ClassVar[str]                            # :111
def create_ontology_graph_store(backend: str, **options: Any) -> GraphDocumentStore  # :187 — sqlite: SQLiteOntologyGraphStore(root=...)

# schema.py:531
class TenantContext(BaseModel): tenant_id: str; arango_db: str; pgvector_schema: str; ontology: MergedOntology

# wiki/project.py:883
def resolve_setting(key: str, *, default: Any = None, explicit: Any = None,
                    project_defaults: Mapping[str, Any] | None = None) -> Any   # None = not provided

# wiki/federation.py:625-629 — precedent for task-local notes:
# _CALL_SKIPS: ContextVar[list[NamespaceSkip]] = ContextVar("wiki_call_skips"); last_skipped returns list(_CALL_SKIPS.get([]))

# sqlite_store.py — SQLiteOntologyGraphStore(root) keeps one file per ctx.tenant_id under root and ignores arango_db.
```

### Does NOT Exist
- ~~`parrot.knowledge.ontology.federated_store`~~ / ~~`FederatedGraphStore`~~ / ~~`PlaneSkip`~~ / ~~`PlaneUnavailableError`~~ / ~~`PlaneReadOnlyError`~~ — created here
- ~~reuse of `NamespaceSkip`~~ — deliberately not imported (wiki import cost, no `owner`; spec §2)
- ~~subclassing `FederatedWikiStore`~~ — forbidden (spec §7): graph `_id` shadowing differs from namespaced wiki ids
- ~~a `plane` argument on any store method~~, ~~`TenantContext.plane`~~ — none exist; none are added
- ~~a drop-tenant or close method on the store contracts~~ — stores open a connection per call
- ~~a `"federated"` backend~~ — added by TASK-6338

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/ontology/federated_store.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/knowledge/ontology/test_federated_store.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py#GraphDocumentStore",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py#OntologyTraversalStore",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py#create_ontology_graph_store",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#TenantContext",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/project.py#resolve_setting"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- **Tenant mapping** (AC9): `plane_tenant = plane.tenant.format(tenant=ctx.tenant_id)`;
  `ctx.model_copy(update={"tenant_id": plane_tenant, "arango_db": db})` where `db` is
  `database_template.format(tenant=plane_tenant)` when a template was given, else the caller's `arango_db` only
  when `plane_tenant == ctx.tenant_id`, else `""` — never the caller's database for another tenant; SQLite ignores
  the field and a server backend fails loudly instead of reading the wrong database.
- **Availability**: fan out with `asyncio.gather(..., return_exceptions=True)` and evaluate outcomes in the
  calling task. Required plane or strict collection → `PlaneUnavailableError` (chained, names plane and owner).
  Optional → `PlaneSkip` + `self.logger.warning(...)` with plane name and owner, never document contents.
- **Skip notes** are task-local (`ContextVar`). A top-level read resets them; a nested read (TASK-6338's BFS
  calls these methods) appends. Track nesting with a second `ContextVar[int]` depth counter.
- **Winner selection** (spec M2 steps 1–3, AC5, AC6): complete `get_all_nodes` per owning plane, winner map
  `_id -> (plane, doc)` in precedence order; second pass reuses the backend predicate
  (`query_documents(..., limit=None)`); keep a candidate only if the winner map says its plane owns its `_id`;
  order globally, apply the caller's limit once. If an optional plane fails in either pass, drop all its
  rows and recompute winners from the successful planes.
- **Strict point reads** check every owner before returning (AC11). Non-strict point reads stop at the first hit.
- **Argument errors are not outages** (parity with a single store): SQLite raises `ValueError` both for an
  uninitialized tenant / unknown collection (`sqlite_store.py:298`, `:338`) and for invalid arguments
  (`_validate_limit` `:131-145`, identifier checks). Validate `limit` before the fan-out with the same rule
  (positive `int`, `bool` rejected; `None` allowed only where the contract allows it). In `_select`, a plane whose
  first pass (`get_all_nodes`) succeeded but whose predicate pass raised `ValueError` failed because of the
  arguments: re-raise that `ValueError` unchanged instead of applying the availability rule.
- **`collections: None` means the plane owns every collection.** A backend error for a collection such a plane
  lacks is an availability failure like any other (fail closed). Partial planes declare `collections`; the
  documentation task (TASK-6344) states this.
- **Writes** (AC12): `initialize_tenant`, `ensure_collection`, `upsert_nodes`, `soft_delete_nodes`,
  `upsert_document`, `insert_document`, `remove_document`, `remove_edge_by_triple`, `create_edges` go to the one
  `writable` graph plane; none → `PlaneReadOnlyError`; a collection outside its `collections` → `PlaneReadOnlyError`.
- AC24: no test or source in this task names ArangoDB; every test uses SQLite stores under `tmp_path`.
- Use absolute `root` paths in tests (`tmp_path / "shared"`), never relative ones (spec §7 "Paths in options").

---

## Implementation Blueprint

### Steps (in order)
1. Write the module header, exceptions, `PlaneSkip` and the two `ContextVar`s — *why*: shared by TASK-6338/6339/6340.
2. Write the constructor (plane filtering, store creation, `options_env`, contract and dialect checks) — *why*: AC4, G8.
3. Write the private helpers in the order below — *why*: one selection/availability path for every method.
4. Implement the 14 document methods on top of the helpers — *why*: AC5, AC6, AC10–AC12.
5. Write `test_federated_store.py` — *why*: the M2 unit tests listed in the Test Specification.

### `packages/ai-parrot/src/parrot/knowledge/ontology/federated_store.py` (CREATE)
```python
"""Layered federation over ontology graph planes (FEAT-1008, spec Module 2)."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Collection, Mapping
from contextvars import ContextVar
from typing import Any, Literal

from pydantic import BaseModel

from parrot.knowledge.ontology.contracts import GraphDocumentStore, OntologyTraversalStore, create_ontology_graph_store
from parrot.knowledge.ontology.schema import PlaneDef, TenantContext


class PlaneUnavailableError(RuntimeError):
    """A required plane, or an owner of a strict collection, could not be read."""


class PlaneReadOnlyError(RuntimeError):
    """A write reached a federation with no writable plane, or a collection outside it."""


class PlaneSkip(BaseModel):
    """An optional plane omitted from the last read, and why (spec §2 Data Models)."""

    name: str
    owner: str
    reason: Literal["unbuilt", "unreachable", "invalid"]
    detail: str = ""
    hint: str = ""


_PLANE_SKIPS: ContextVar[list[PlaneSkip] | None] = ContextVar("ontology_plane_skips", default=None)
_READ_DEPTH: ContextVar[int] = ContextVar("ontology_plane_read_depth", default=0)


class FederatedGraphStore(GraphDocumentStore):
    """Layered view over graph planes. Rules: spec §2 Overview table. OntologyTraversalStore joins in TASK-6338."""

    def __init__(
        self,
        planes: Mapping[str, PlaneDef],
        *,
        strict_collections: Collection[str] = (),
        database_template: str | None = None,
        stores: Mapping[str, GraphDocumentStore] | None = None,
    ) -> None:
        """<copy the constructor docstring of spec M2 verbatim>"""
        self.logger = logging.getLogger(__name__)
        self._planes = {name: p for name, p in planes.items() if p.kind == "graph"}
        self._strict = frozenset(strict_collections)
        self._database_template = database_template
        # FILL IN: no graph plane -> ValueError; self._stores[name] = stores[name] if given, else
        #   create_ontology_graph_store(p.backend, **options) with options = p.options + resolve_setting(var) per
        #   p.options_env item (import resolve_setting HERE; a None value -> ValueError naming the variable);
        #   each store must be isinstance of GraphDocumentStore AND OntologyTraversalStore, else ValueError;
        #   all `dialect` values equal, else ValueError (test_mixed_dialects_rejected).
        #   self._order = plane names sorted by precedence, highest first.

    @property
    def dialect(self) -> str:
        """The dialect every plane shares."""
        # FILL IN: the common dialect computed in __init__.

    @property
    def last_skipped(self) -> list[PlaneSkip]:
        """Optional planes omitted by the most recent read on this task."""
        return list(_PLANE_SKIPS.get() or [])

    def scoped(self, plane: str) -> "FederatedGraphStore":
        """A federation over that single plane. Raises KeyError for an unknown name."""
        # FILL IN: FederatedGraphStore({plane: self._planes[plane]}, strict_collections=self._strict,
        #   database_template=self._database_template, stores={plane: self._stores[plane]}).

    # ── private helpers (one path for every method) ──
    def _plane_ctx(self, name: str, ctx: TenantContext) -> TenantContext: ...           # FILL IN — Key Constraints, AC9
    def _owners(self, collection: str) -> list[str]: ...                               # FILL IN — collections None = all
    async def _gather(self, collection: str, calls: dict[str, Awaitable[Any]]) -> dict[str, Any]: ...
        # FILL IN — run calls concurrently; return successes; apply the availability rule to failures here
    async def _winners(self, ctx: TenantContext, collection: str) -> dict[str, tuple[str, dict[str, Any]]]: ...
        # FILL IN — spec M2 step 1
    async def _select(self, ctx: TenantContext, collection: str,
                      call: Callable[[str, TenantContext, int], Awaitable[list[dict[str, Any]]]],
                      sort_key: Callable[[dict[str, Any]], Any], descending: bool, limit: int | None) -> list[dict[str, Any]]: ...
        # FILL IN — spec M2 steps 2–3; `call(plane, plane_ctx, active_count)`; recompute on optional failure
    def _writer(self, collection: str | None) -> tuple[str, GraphDocumentStore]: ...    # FILL IN — AC12
    # FILL IN: a small context manager (or try/finally) around every top-level read: depth 0 -> _PLANE_SKIPS.set([]).

    # ── GraphDocumentStore (signatures copied from contracts.py:35-100, unchanged) ──
    # FILL IN: the 14 methods. Reads: get_all_nodes (winners ordered by _id), get_document (owners top-down,
    #   strict -> all owners), query_documents (_select with the backend's query_documents(..., limit=None)),
    #   get_all_edges / edges_incident (union, dedup on (_from, _to, kind)). Writes: route through _writer.
```
**Why this shape**: spec M2 fixes the public surface; the private helpers make every method share one plane
selection, tenant mapping, availability and winner path (spec §7 "One private graph selection/availability path").

### `packages/ai-parrot/tests/knowledge/ontology/test_federated_store.py` (CREATE)
```python
"""FederatedGraphStore document-surface tests over real SQLite planes (FEAT-1008)."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from parrot.knowledge.ontology.federated_store import FederatedGraphStore, PlaneReadOnlyError, PlaneUnavailableError
from parrot.knowledge.ontology.schema import EntityDef, MergedOntology, PlaneDef, RelationDef, TenantContext
from parrot.knowledge.ontology.sqlite_store import SQLiteOntologyGraphStore


@pytest.fixture
def layered_planes(tmp_path: Path) -> dict[str, PlaneDef]:
    """'shared' (tenant literal, precedence 0) and 'tenant' (precedence 10, writable) SQLite planes."""
    return {
        "shared": PlaneDef(kind="graph", owner="platform", options={"root": str(tmp_path / "shared")}, tenant="shared"),
        "tenant": PlaneDef(kind="graph", owner="acme", options={"root": str(tmp_path / "tenant")},
                           precedence=10, writable=True),
    }


class FailingStore(SQLiteOntologyGraphStore):
    """Store double whose reads raise, injected through FederatedGraphStore(stores=...)."""
    # FILL IN: override get_all_nodes / get_document / query_documents / get_all_edges / edges_incident to raise.


@pytest.fixture
def failing_store(tmp_path: Path) -> FailingStore:
    return FailingStore(tmp_path / "broken")


def _make_ctx(tenant_id: str = "acme") -> TenantContext: ...   # FILL IN — people/policies/works_with ontology, as
                                                               #   test_sqlite_store.py:34 _make_ctx does
async def _seed(store: SQLiteOntologyGraphStore, ctx: TenantContext, collection: str, docs: list[dict]) -> None: ...
# FILL IN: initialize_tenant + ensure_collection + upsert_nodes on a single plane store.

# FILL IN: one async test per name in the Test Specification below (pytest.mark.asyncio).
```

### FILL IN checklist
- [ ] constructor — store creation, `options_env`, contract/dialect checks; bounded by AC4 and `test_options_env_*`, `test_mixed_dialects_rejected`
- [ ] `_plane_ctx` — bounded by AC9 and `test_plane_tenant_mapping`
- [ ] `_gather` + skip notes + depth counter — bounded by AC10, AC11
- [ ] `_winners` / `_select` — bounded by AC5, AC6 and the top-N / resurrection tests
- [ ] 14 document methods — bounded by spec §2 Overview table and AC12
- [ ] every test body

---

## Acceptance Criteria

- [ ] AC5: a document present in two planes is returned once, from the higher precedence.
- [ ] AC6 (`query_documents`): filtering applies to winners only; ordering and limit apply globally (shared A=100/B=90/C=80, tenant A=0/D=-1, descending limit 2 → B, C).
- [ ] AC9: each plane is queried with its own tenant id; database name from the template, never the caller's for another tenant.
- [ ] AC10: a failing required plane raises; a failing optional plane is skipped, logged with its owner and listed in `last_skipped`.
- [ ] AC11 (document reads): a strict collection read raises when any owner fails, including point reads with an earlier hit; concurrent top-level reads do not share notes.
- [ ] AC12: every write reaches only the writable plane; without one, or outside its collections, it raises.
- [ ] AC21/AC24: `federated_store.py` imports no concrete backend or wiki module at import time; nothing names ArangoDB.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/ontology/test_federated_store.py -q`

---

## Test Specification

`test_get_document_prefers_higher_precedence`, `test_get_all_nodes_shadows_by_id`,
`test_filters_never_resurrect_shadowed_documents` (query_documents equality and extra filters),
`test_limit_applies_after_merge` (query_documents), `test_sort_changing_shadow_preserves_global_top_n`,
`test_federated_predicates_match_single_store` (one-plane parity of `query_documents` for equality/null/JSON values,
missing sort values, ties, invalid field/limit), `test_optional_failure_in_second_pass_recomputes_winners`,
`test_edges_union_dedup`, `test_plane_tenant_mapping`, `test_options_env_resolved_and_missing_raises`
(`monkeypatch.setenv`), `test_mixed_dialects_rejected`, `test_required_plane_failure_raises`,
`test_optional_plane_failure_is_skipped`, `test_strict_collection_failure_always_raises`,
`test_strict_point_read_checks_every_owner`, `test_concurrent_reads_keep_task_local_skips`,
`test_writes_go_to_writable_plane_only`, `test_scoped_unknown_plane_raises_keyerror`,
`test_federated_store_imports_no_backend_at_import_time` (parse `federated_store.py` with `ast`: no module-level
import of `parrot.knowledge.wiki*`, `sqlite_store` or `graph_store` — AC21).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug ontology-knowledge-planes --feature-id FEAT-1008`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in
   `sdd/tasks/index/ontology-knowledge-planes.json`; FEAT-1007 must already be merged into `dev`
4. **Verify the Codebase Contract** — confirm every import and signature; update the contract first if anything moved
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks and complete every `# FILL IN:` marker
7. **Verify** all acceptance criteria — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the files this task lists
9. **Close the task** with `parrot sdd task close TASK-6337 ontology-knowledge-planes verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6337
- Feature: ontology-knowledge-planes
- Implementation SHA: c73c8b342ec0e45f5c4a06bde3e6ba4a49e8885b
- Closed at (UTC): 2026-12-11T15:28:10+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 547.9s · Tokens: n/a |
