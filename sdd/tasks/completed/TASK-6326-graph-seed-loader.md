# TASK-6326: Graph seed loader — GraphSeedLoader and StaleSeedError

**Feature**: FEAT-1007 — OntologyAgent declarativo
**Spec**: `sdd/specs/declarative-ontology-agent.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6321
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 10 (Goal G7). The example validates and seeds its graph with company-specific
Pydantic models and a hand-written batch list (`agents/ontology_agent_support/bootstrap.py:
_validated_assets` :563, `_seed_company_graph` :670). This task adds a generic loader that validates
any seed file against the **merged ontology** (entities, relations, governance) and writes it
idempotently, with the revision/checksum/ready marker protocol the example already uses — plus the
review corrections: verify persisted nodes and edges before publishing `ready=True` (Arango writes
can partially fail without raising — `graph_store.py:564-584`, `:648-667`), confirm each marker
write by reading it back, and reject edge payloads that would deduplicate differently across
backends (SQLite keys edges by `(collection, _from, _to, kind)` — `sqlite_store.py:95`; Arango by
endpoints).

---

## Scope

**Ladder**: R7 · reuses `GraphDocumentStore.initialize_tenant` / `ensure_collection` / `upsert_nodes` / `create_edges` / `get_document` / `upsert_document` / `get_all_edges` (contracts.py:35, :39, :43, :53, :65, :69, :92) · est. ~220 LOC

- Create `packages/ai-parrot/src/parrot/knowledge/ontology/seed.py` with `StaleSeedError` and
  `GraphSeedLoader` (`__init__`, `load`) exactly as the spec skeleton; private helpers allowed.
- Create `packages/ai-parrot/tests/knowledge/ontology/test_graph_seed.py`.

**NOT in scope**: the example's stale-database recreation and cross-process lock (stay in the
example — TASK-6332); calling the loader from the agent (TASK-6328); migrating the company seed
(TASK-6332).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/ontology/seed.py` | CREATE | `StaleSeedError`, `GraphSeedLoader` |
| `packages/ai-parrot/tests/knowledge/ontology/test_graph_seed.py` | CREATE | unit tests with a contract fake and the SQLite store |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.knowledge.ontology.contracts import GraphDocumentStore      # contracts.py:31
from parrot.knowledge.ontology.schema import TenantContext              # schema.py:531
from parrot.knowledge.ontology.policy import GraphPolicy                # TASK-6321
# tests only (AC21 restricts modules under parrot/, not tests):
from parrot.knowledge.ontology.sqlite_store import SQLiteOntologyGraphStore  # sqlite_store.py:183; __init__(self, root: Path | str) :198
```

### Existing Signatures to Use
```python
# knowledge/ontology/contracts.py — class GraphDocumentStore(ABC) :31
async def initialize_tenant(self, ctx: TenantContext) -> None                                  # :35
async def ensure_collection(self, ctx: TenantContext, name: str, edge: bool = False) -> None   # :39
async def upsert_nodes(self, ctx, collection: str, nodes: list[dict[str, Any]], key_field: str) -> UpsertResult  # :43
#   stores each node with _key = node[key_field] (sqlite_store.py:508; graph_store.py:571)
async def create_edges(self, ctx, edge_collection: str, edges: list[dict[str, Any]]) -> int    # :53 — existing edges are not re-created
async def get_document(self, ctx, collection: str, key: str) -> dict[str, Any] | None          # :65
async def upsert_document(self, ctx, collection: str, doc: dict[str, Any]) -> None             # :69 — doc carries "_key"
async def get_all_edges(self, ctx, collection: str) -> list[dict[str, Any]]                    # :92

# knowledge/ontology/schema.py
class PropertyDef(BaseModel): required: bool = False                                          # :18, :31
class EntityDef(BaseModel):                                                                    # :40
    collection: str | None = None; key_field: str | None = None                                # :56, :58
    properties: list[dict[str, PropertyDef]]                                                   # :59 — list of {name: PropertyDef}
class RelationDef(BaseModel):                                                                  # :114
    from_entity: str = Field(alias="from"); to_entity: str = Field(alias="to"); edge_collection: str   # :127-129
class MergedOntology(BaseModel):                                                               # :454
    entities; relations; layers: list[str]; merge_timestamp: datetime                          # :476-483
    # + governance / operations (TASK-6319): GovernanceDef.policy_entity; OperationDef.tools[].allowed_from

# Protocol being generalized (read, do not import): agents/ontology_agent_support/bootstrap.py:670-718
#   state collection "bootstrap_state", key "seed", {revision, checksum, ready}; ready=True last.
```

### Does NOT Exist
- ~~`parrot.knowledge.ontology.seed`~~ / ~~`GraphSeedLoader`~~ / ~~`load_graph_seed`~~ — created here (only the class)
- ~~a drop-tenant method on `GraphDocumentStore`~~ — never delete data; stale seeds raise
- ~~a transaction API on `GraphDocumentStore`~~ — no atomicity is claimed
- ~~`UpsertResult` counts as proof of persistence~~ — verify by read-back only
- ~~import of `sqlite_store` / `graph_store` in `seed.py`~~ — AC21

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/ontology/seed.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/knowledge/ontology/test_graph_seed.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py#GraphDocumentStore",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#TenantContext",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#EntityDef",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#RelationDef"
  ]
}
```

---

## Implementation Notes

### Key Constraints (validation — all before any store call)
- Top level is a JSON object; `revision` is an int ≥ 1 (not bool); `relations` (optional) maps an
  edge collection to a list; every other key is the `collection` of a declared entity.
- The key `bootstrap_state` is rejected (reserved), as a node or edge collection.
- Each document has its entity's `key_field` (str or int value), unique within its collection,
  and every property whose `PropertyDef.required` is true.
- Each relations key is the `edge_collection` of a declared relation; each edge has str `_from` /
  `_to` of the form `<collection>/<key>` naming a seeded document of the relation's from/to
  entity's collection.
- Exact duplicate edges collapse to one; two edges with the same `(edge_collection, _from, _to)`
  and different payloads raise.
- With `governance`: each document of `governance.policy_entity`'s collection validates as
  `GraphPolicy` (ValidationError → ValueError), its `operation_id` is declared and unique in the
  seed, and every `ToolGrant.allowed_from` value of its operation is a key of its `scope`.

### Protocol (after validation)
`checksum = sha256(canonical JSON of {seed, ontology.model_dump(mode="json", by_alias=True,
exclude={"layers", "merge_timestamp"}), extra_checksum})` with `sort_keys=True` and compact
separators. Then: `initialize_tenant`; `ensure_collection("bootstrap_state")`; read the marker →
different revision/checksum → `StaleSeedError` (no further call); same + `ready is True` → `return
False`; otherwise write `ready=False` and read it back (mismatch → ValueError); ensure entity
collections and relation edge collections (`edge=True`); `upsert_nodes` per collection with its
`key_field`; `create_edges` per edge collection; verify every node via `get_document(collection,
str(key))` and every edge via `get_all_edges` (endpoints and each seed-supplied field equal;
extra backend fields ignored); write `ready=True` last, read it back; return `True`.

---

## Implementation Blueprint

### Steps (in order)
1. Write the module skeleton below — *why*: names fixed by the spec.
2. Fill `_validate` — *why*: AC27 (no write on any failure).
3. Fill `_checksum` and the protocol in `load` — *why*: AC28, AC29.
4. Fill `_verify` and marker read-backs — *why*: AC30.
5. Write the tests — *why*: a contract fake can drop/alter writes silently, which SQLite never does.

### `packages/ai-parrot/src/parrot/knowledge/ontology/seed.py` (CREATE)
```python
"""Validated, idempotent graph seeding for governed ontologies (FEAT-1007 M10)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from parrot.knowledge.ontology.contracts import GraphDocumentStore
from parrot.knowledge.ontology.policy import GraphPolicy
from parrot.knowledge.ontology.schema import TenantContext

logger = logging.getLogger(__name__)

_STATE_COLLECTION = "bootstrap_state"
_STATE_KEY = "seed"


class StaleSeedError(ValueError):
    """The tenant graph was seeded from another revision or checksum."""


class GraphSeedLoader:
    """Validate a seed file against the merged ontology and publish it once."""

    def __init__(self, documents: GraphDocumentStore, tenant_ctx: TenantContext) -> None:
        self._documents = documents
        self._ctx = tenant_ctx
        self._ontology = tenant_ctx.ontology

    async def load(self, seed_path: Path, *, extra_checksum: str | None = None) -> bool:
        """Seed the tenant graph; return False when this seed was already published.

        Raises:
            ValueError: On any validation or persistence-verification failure.
            StaleSeedError: When the graph holds another revision or checksum.
        """
        text = await asyncio.to_thread(seed_path.read_text, encoding="utf-8")
        seed = json.loads(text)
        nodes, edges = self._validate(seed)
        checksum = self._checksum(seed, extra_checksum)
        await self._documents.initialize_tenant(self._ctx)
        await self._documents.ensure_collection(self._ctx, _STATE_COLLECTION)
        # FILL IN: marker check / ready=False write + read-back; ensure collections; upsert nodes;
        #          create edges; await self._verify(nodes, edges); ready=True write + read-back — Protocol
        raise NotImplementedError

    def _validate(
        self, seed: Any
    ) -> tuple[dict[str, tuple[str, list[dict[str, Any]]]], dict[str, list[dict[str, Any]]]]:
        """Return ({collection: (key_field, documents)}, {edge_collection: deduplicated edges}).

        Raises:
            ValueError: For every rule in Key Constraints.
        """
        # FILL IN — bounded by AC27 and test_seed_rejects_* tests
        raise NotImplementedError

    def _checksum(self, seed: dict[str, Any], extra_checksum: str | None) -> str:
        """sha256 over canonical seed, ontology (no layers / merge_timestamp) and extra_checksum."""
        # FILL IN — bounded by Protocol
        raise NotImplementedError

    async def _write_marker(self, revision: int, checksum: str, *, ready: bool) -> None:
        """Upsert the marker, read it back, raise ValueError unless all three fields match."""
        # FILL IN
        raise NotImplementedError

    async def _verify(
        self, nodes: dict[str, tuple[str, list[dict[str, Any]]]], edges: dict[str, list[dict[str, Any]]]
    ) -> None:
        """Read back every node and edge; raise ValueError on a missing or divergent one."""
        # FILL IN — bounded by AC30; never compare return counts
        raise NotImplementedError
```
**Why this shape**: the public surface is exactly the skeleton. `_validate` returns the normalized
batches so the write and verify phases use the same data. A marker that does not read back is a
failure, because a silent write loss would let a half-seeded graph look ready.

### `packages/ai-parrot/tests/knowledge/ontology/test_graph_seed.py` (CREATE)
```python
"""FEAT-1007 M10: graph seed loader."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from parrot.knowledge.ontology.seed import GraphSeedLoader, StaleSeedError
from parrot.knowledge.ontology.sqlite_store import SQLiteOntologyGraphStore


class _ContractFakeStore:
    """In-memory duck-typed store with knobs to drop or alter node, edge and marker writes silently."""
    # FILL IN: initialize_tenant, ensure_collection, upsert_nodes, create_edges, get_document,
    #          upsert_document, get_all_edges; record every call so tests can assert "no write"


# FILL IN: tenant ctx with a governed ontology (Employee/Policy/Knowledge + one relation) via OntologyMerger


async def test_seed_rejects_unknown_collection_and_dangling_edge(tmp_path: Path) -> None: ...  # FILL IN: one case per rule; no store call
async def test_seed_rejects_policy_missing_scope_key(tmp_path: Path) -> None: ...             # FILL IN
async def test_seed_is_idempotent(tmp_path: Path) -> None: ...                                # FILL IN: SQLite store; second load False, nothing written
async def test_seed_stale_revision_or_checksum_raises(tmp_path: Path) -> None: ...            # FILL IN: revision, seed, ontology, extra_checksum; no seed/state mutation
async def test_seed_interrupted_run_resumes(tmp_path: Path) -> None: ...                      # FILL IN: ready=False marker, same checksum -> seeds again
async def test_seed_verifies_persisted_nodes_and_edges(tmp_path: Path) -> None: ...           # FILL IN: dropped/altered node and edge -> ValueError, ready stays False; retry ok
async def test_seed_confirms_markers_and_accepts_existing_edges(tmp_path: Path) -> None: ...  # FILL IN: lost marker writes detected; zero new edges on replay is valid
async def test_seed_rejects_conflicting_endpoint_payloads(tmp_path: Path) -> None: ...        # FILL IN: before provisioning or writes
```

### FILL IN checklist
- [ ] `_validate`; bounded by AC27
- [ ] `_checksum`, protocol in `load`, `_write_marker`; bounded by AC28, AC29
- [ ] `_verify`; bounded by AC30
- [ ] fake store and eight tests with real bodies

---

## Acceptance Criteria

- [ ] AC27: `load` writes nothing when any validation rule fails.
- [ ] AC28: loading the same seed twice leaves the graph unchanged and returns `False` the second time.
- [ ] AC29: a changed revision, seed, ontology or `extra_checksum` raises `StaleSeedError` without mutating seed/state documents or edges.
- [ ] AC30: `ready=True` is published only after verifying all persisted nodes and edges, is the last write, and is read back.
- [ ] AC21: `seed.py` imports neither `sqlite_store` nor `graph_store`.
- [ ] `ruff check` clean.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/ontology/test_graph_seed.py -q`

---

## Test Specification

See the CREATE block above (spec §4, M10 rows).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug declarative-ontology-agent --feature-id FEAT-1007`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in `sdd/tasks/index/declarative-ontology-agent.json`
4. **Verify the Codebase Contract** before writing any code; update it first if anything moved
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that index file
6. **Implement** from the Implementation Blueprint; complete every `# FILL IN:`; never change a fixed signature or path
7. **Verify** all acceptance criteria — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the files this task lists
9. **Close the task** with `parrot sdd task close TASK-6326 declarative-ontology-agent verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6326
- Feature: declarative-ontology-agent
- Implementation SHA: a77ef383c5f8019de7fada70d229f862243ac6c3
- Closed at (UTC): 2026-12-11T00:27:21+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 233s · Tokens: 1543750 in / 12987 out |
