# TASK-6339: PlanePageResolver and HydrationResult

**Feature**: FEAT-1008 — Planos de conocimiento para agentes ontológicos
**Spec**: `sdd/specs/ontology-knowledge-planes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6334, TASK-6337
**Assigned-to**: unassigned

---

## Context

Spec Module 4 (§3): an entity may declare a `plane_ref` property whose value is `"<plane>::<reference>"`.
When such a document has no `body`, it receives `title`, `body` and `source` from a page of a `wiki` plane
(pages or procedures) or of the `schema` plane. This task creates `pages.py` with the explicit availability
outcome `HydrationResult` and the resolver. Its two consumers are wired later: the ungoverned mixin pipeline
(TASK-6340) and the governed `PolicyCatalog` (TASK-6341). Decision: `reuse-stored-pages-and-hydration-outcome`.

---

## Scope

**Ladder**: R6 · reuses `open_namespace_store` (`wiki/federation.py:368`), `split_namespaced_id` (`wiki/context.py:55`), `WikiNamespaceConfig` (`wiki/project.py:188`), `BaseWikiStore.get_page` (`wiki/store.py:940`), `SchemaPlaneService.from_dir` / `.store` / `.lookup` (`wiki/schema/service.py:72`, `:86`, `:247`); no existing ontology page hydrator; no new renderer · est. ~130 LOC (shared with TASK-6340)

- Create `HydrationResult(BaseModel)` (`rows`, `degraded=False`).
- Create `PlanePageResolver(ontology, *, base_dir)` with `hydrate(rows) -> HydrationResult` and `close()`.
- One `get_page(ref, include_body=True)` path for wiki, procedure and schema planes; schema shorthand resolved
  through `lookup` only to obtain the `page_id`.
- Create `test_plane_pages.py` (resolver unit tests, real SQLite wiki and schema planes in `tmp_path`).

**NOT in scope**: the mixin wiring and cache decision (TASK-6340); `PolicyCatalog` (TASK-6341); agent wiring
(TASK-6342); search over wiki planes or `FederatedWikiStore` (deferred non-goal).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/ontology/pages.py` | CREATE | `HydrationResult`, `PlanePageResolver` |
| `packages/ai-parrot/tests/knowledge/ontology/test_plane_pages.py` | CREATE | Resolver tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.knowledge.ontology.schema import MergedOntology, PlaneDef      # schema.py:454 · PlaneDef: TASK-6334
from parrot.knowledge.ontology.federated_store import PlaneUnavailableError  # TASK-6337
# inside functions only (spec §7: pages.py imports no wiki module at import time — AC21):
from parrot.knowledge.wiki.federation import open_namespace_store, StalePlaneError   # wiki/federation.py:368, :139
from parrot.knowledge.wiki.project import WikiNamespaceConfig              # wiki/project.py:188
from parrot.knowledge.wiki.context import split_namespaced_id              # wiki/context.py:55
from parrot.knowledge.wiki.schema.service import SchemaPlaneService        # wiki/schema/service.py:46
```

### Existing Signatures to Use
```python
# wiki/federation.py
async def open_namespace_store(name: str, cfg: WikiNamespaceConfig, *, base_dir: Path,
                               read_only: bool = True, arango_timeout: float = ...) -> tuple[BaseWikiStore, Path | None]  # :368
#   resolves relative store/path/vault against base_dir (:197 _resolve_dir); FileNotFoundError when read_only and absent
class StalePlaneError(RuntimeError)                                              # :139
# wiki/project.py
class WikiNamespaceConfig(BaseModel)                                             # :188, extra="forbid"; exactly one of path/store/database/vault
# wiki/context.py
def split_namespaced_id(page_id: str) -> tuple[str | None, str]                  # :55 — splits on the first '::'
# wiki/store.py
class BaseWikiStore(ABC):                                                        # :872
    async def get_page(self, concept_id: str, include_body: bool = True) -> Optional[dict[str, Any]]  # :940
#   SQLiteWikiStore.get_page (:2920) keys include title, summary, body (when include_body). No close() on
#   SQLiteWikiStore/SchemaStore (verified: no `def close` in wiki/store.py); arango/postgres stores define async close().
# wiki/schema/service.py
class SchemaPlaneService:                                                        # :46
    @classmethod
    def from_dir(cls, plane_dir: Path, *, config=None, read_only: bool = True) -> "SchemaPlaneService"  # :72
    @property
    def store(self) -> SchemaStore                                               # :86 — public backing page store
    async def lookup(self, ref: str, *, annotation_store=None) -> LookupResult | list[str]  # :247 — list = candidates ([] none)
# wiki/schema/models.py:60 — LookupResult has page_id, frontmatter, ddl, columns, relations, annotations, age_days, stale;
#   NO title/body. The stored page already contains DDL/columns/relations (schema/render.py:142-160).

# schema.py — EntityDef.collection; EntityDef.properties: list[dict[str, PropertyDef]]; PropertyDef.type
```

### Does NOT Exist
- ~~`parrot.knowledge.ontology.pages`~~ / ~~`PlanePageResolver`~~ / ~~`HydrationResult`~~ — created here
- ~~a schema renderer built from `LookupResult`~~ — forbidden; reuse the stored page
- ~~`ProcedurePlane.from_dir`~~ — not real; the procedure plane is read as a `wiki` plane (`store` = its directory with `wiki.db`)
- ~~`Document.pageindex_tree_id` handling~~ — hydration never reads or modifies it
- ~~`SQLiteWikiStore.close`~~ — does not exist; close only stores that define `close`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/ontology/pages.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/knowledge/ontology/test_plane_pages.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/federation.py#open_namespace_store",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/context.py#split_namespaced_id",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/project.py#WikiNamespaceConfig",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/store.py#BaseWikiStore.get_page",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py#SchemaPlaneService.from_dir",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py#SchemaPlaneService.store",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py#SchemaPlaneService.lookup",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#MergedOntology"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- A row is considered only when its `_id` (`<collection>/<key>`) belongs to a collection whose entity declares a
  `plane_ref` property, that property holds a `str`, and `body` is absent or empty (AC14).
- Copy rows (`dict(row)`); never mutate input (AC15). Never overwrite a non-empty `title`/`body`/`source`.
- `body` = page `body`, or `summary` when `body` is empty; read with `row.get()` (key parity of other wiki stores is unverified).
- Failure rules: unknown plane name, a value with no plane part, a missing page, an ambiguous schema shorthand, or a
  failing **required** plane → `PlaneUnavailableError`. `FileNotFoundError` / `StalePlaneError` from the opener count
  as a failing plane. A failing **optional** plane leaves the row's content unchanged, sets `page_unavailable=True`
  on it and `degraded=True` on the result.
- Open each plane lazily, once, and cache the handle; `close()` closes each opened handle exactly once
  (`getattr(store, "close", None)`), including `service.store` for schema planes (AC17: everything read-only).
- Validate each `wiki` mapping as `WikiNamespaceConfig` in `__init__` (`ValueError` on failure); open nothing there.
- Relative `path` of a schema plane resolves against `base_dir` (wiki stores resolve theirs inside `open_namespace_store`).

---

## Implementation Blueprint

### Steps (in order)
1. Write the models and constructor — *why*: the map collection → `plane_ref` property names is computed once.
2. Write the lazy openers for wiki and schema planes — *why*: one handle per plane, read-only (AC17).
3. Write `hydrate` on one shared `get_page` projection — *why*: AC14, AC15, AC22, AC28.
4. Write `close` and the tests — *why*: lifecycle and the M4 unit tests.

### `packages/ai-parrot/src/parrot/knowledge/ontology/pages.py` (CREATE)
```python
"""Hydrate graph documents from wiki, procedure and schema plane pages (FEAT-1008, spec Module 4)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from parrot.knowledge.ontology.federated_store import PlaneUnavailableError
from parrot.knowledge.ontology.schema import MergedOntology, PlaneDef


class HydrationResult(BaseModel):
    """Hydrated rows and their availability outcome, consumed by both callers."""

    rows: list[dict[str, Any]] = Field(default_factory=list)
    degraded: bool = False


class PlanePageResolver:
    """Fill documents whose entity declares a `plane_ref` property from page planes."""

    def __init__(self, ontology: MergedOntology, *, base_dir: Path) -> None:
        """<copy the docstring of spec M4 PlanePageResolver.__init__ verbatim>"""
        self.logger = logging.getLogger(__name__)
        self._base_dir = Path(base_dir)
        self._planes: dict[str, PlaneDef] = {
            name: p for name, p in ontology.planes.items() if p.kind in ("wiki", "schema")
        }
        self._handles: dict[str, Any] = {}   # plane name -> opened page store (or schema service)
        # FILL IN: self._ref_props: dict[str, list[str]] = collection -> property names with type "plane_ref"
        #   (iterate ontology.entities; entity.collection; entity.properties is a list of {name: PropertyDef}).
        # FILL IN: validate each wiki plane's `wiki` mapping with WikiNamespaceConfig (import inside __init__);
        #   ValueError naming the plane on failure. Open nothing.

    async def _open(self, name: str) -> Any:
        """Open (once) and return the read-only page source of a plane."""
        # FILL IN: wiki -> (store, _) = await open_namespace_store(name, cfg, base_dir=self._base_dir, read_only=True);
        #   schema -> SchemaPlaneService.from_dir(<path resolved against base_dir>, read_only=True). Cache in _handles.

    async def _read_page(self, name: str, ref: str) -> dict[str, Any] | None:
        """One get_page(ref, include_body=True) path for every plane kind."""
        # FILL IN: wiki -> store.get_page(ref, include_body=True); schema -> service.store.get_page(ref, ...);
        #   if None and the plane is schema: found = await service.lookup(ref); a LookupResult -> get_page(found.page_id);
        #   a list (none or ambiguous) -> None / PlaneUnavailableError for ambiguity — bounded by AC28.

    async def hydrate(self, rows: list[dict[str, Any]]) -> HydrationResult:
        """<copy the docstring of spec M4 PlanePageResolver.hydrate verbatim>"""
        # FILL IN: per considered row: plane, ref = split_namespaced_id(value) (import inside); plane None or not in
        #   self._planes -> PlaneUnavailableError; try _open/_read_page; on exception or missing page apply the
        #   required/optional rule of Key Constraints; fill title/body/source without overwriting — AC14–AC16, AC22.

    async def close(self) -> None:
        """Close each opened backing store exactly once, including schema service.store."""
        # FILL IN: pop each handle; close = getattr(<store>, "close", None); await it when present; log failures at
        #   warning level and continue.
```
**Why this shape**: spec M4 fixes `HydrationResult`, the constructor and `hydrate`; `_open` / `_read_page` keep wiki,
procedure and schema on one projection path (spec §7 "one page projection").

### `packages/ai-parrot/tests/knowledge/ontology/test_plane_pages.py` (CREATE)
```python
"""PlanePageResolver tests over real SQLite wiki and schema planes built in tmp_path (FEAT-1008)."""

from __future__ import annotations

import pytest

from parrot.knowledge.ontology.federated_store import PlaneUnavailableError
from parrot.knowledge.ontology.pages import HydrationResult, PlanePageResolver

# FILL IN: fixtures — a MergedOntology with entity Knowledge (collection "knowledge", property page: plane_ref)
#   and planes handbook (wiki), runbooks (wiki, procedure-style wiki.db), catalog (schema); a SQLite wiki store
#   created writable in tmp_path with one page, then reopened read-only by the resolver; a schema plane built with
#   SchemaPlaneService.from_dir(tmp_path / "schema", read_only=False) and one synced table.
#   Find the existing builders by reading packages/ai-parrot/tests/knowledge/wiki/ (schema/ and procedure tests)
#   before writing new ones.
# FILL IN: one async test per name in the Test Specification below.
```

### FILL IN checklist
- [ ] constructor — `_ref_props` map and `WikiNamespaceConfig` validation; bounded by AC14
- [ ] `_open` / `_read_page` — read-only, once per plane, shorthand via `lookup` only for `page_id`; bounded by AC17, AC28
- [ ] `hydrate` — copy, non-overwrite, failure rules, degraded flag; bounded by AC14–AC16, AC22
- [ ] `close` — exactly once; bounded by `test_resolver_closes_each_backing_store_once`
- [ ] fixtures and test bodies

---

## Acceptance Criteria

- [ ] AC14: a document of an entity declaring `plane_ref`, with a reference and no body, is returned with the page's title and body; others unchanged.
- [ ] AC15: hydration never overwrites a non-empty field and never mutates its input.
- [ ] AC17: wiki and schema planes are opened read-only.
- [ ] AC22: a `plane_ref` resolves against a page plane, a procedure plane and a schema plane.
- [ ] AC28: schema hydration reuses the stored title/body; canonical ids need no lookup; shorthand resolves `page_id`; no new renderer.
- [ ] AC21: `pages.py` imports no wiki or concrete backend module at import time; `ruff check` passes.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/ontology/test_plane_pages.py -q`

---

## Test Specification

`test_hydrate_fills_title_body_source`, `test_hydrate_only_declared_plane_ref_properties`,
`test_hydrate_from_schema_plane`, `test_schema_hydration_reuses_stored_page` (canonical id never calls `lookup`
— patch it to fail; shorthand resolves then reads the same page; ambiguous shorthand raises),
`test_hydrate_from_procedure_plane`, `test_hydrate_unknown_plane_or_missing_page_raises`,
`test_hydrate_optional_plane_marks_unavailable` (healthy batch → `degraded=False`),
`test_resolver_closes_each_backing_store_once`, `test_pages_module_imports_no_wiki_at_import_time`
(parse `pages.py` with `ast`: no module-level `import`/`from` of `parrot.knowledge.wiki*`, `sqlite_store` or
`graph_store` — a source check, because the ontology package itself may import other modules).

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
9. **Close the task** with `parrot sdd task close TASK-6339 ontology-knowledge-planes verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6339
- Feature: ontology-knowledge-planes
- Implementation SHA: 4a9e2540978cf16d78c53efb2ef86ce01be53dee
- Closed at (UTC): 2026-12-11T15:40:58+00:00
- Fix commits: 4a9e2540978cf16d78c53efb2ef86ce01be53dee

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 417.9s · Tokens: n/a · Delivery commit: fec5c26ba6 · Feedback: coder-feedback:65c4348a8f4bf030ea215551 |
