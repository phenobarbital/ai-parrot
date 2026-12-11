# TASK-6342: OntologyAgent — build the federation and the page resolver from planes

**Feature**: FEAT-1008 — Planos de conocimiento para agentes ontológicos
**Spec**: `sdd/specs/ontology-knowledge-planes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6336, TASK-6338, TASK-6340, TASK-6341
**Assigned-to**: unassigned

---

## Context

Spec Module 5 (§3), agent part. FEAT-1007's `OntologyAgent.configure()` builds one graph store with
`create_ontology_graph_store(self.graph_backend, **graph_options)`. When the merged ontology declares graph planes,
this task makes it build `create_ontology_graph_store("federated", planes=..., strict_collections=...,
database_template=...)` instead, derives the strict collections from the governance entities (decision
`governance-reads-fail-closed`, AC27), builds a `PlanePageResolver` when wiki/schema planes exist, hands it to
`OntologyRAGMixin._ont_pages` (TASK-6340) and `PolicyCatalog(pages=...)` (TASK-6341), and closes it on shutdown.
With no planes nothing changes (AC18, G7).

> **Cross-feature dependency — FEAT-1007 (merged, PR #2347).** `bots/ontology.py` and
> `tests/bots/test_ontology_agent.py` are on `dev`. The anchors below were re-verified against the merged files on
> 2026-12-11 (`create_ontology_graph_store(` and the `shutdown` signature each occur once). Wherever a block below
> still says "UNVERIFIED", read it as verified on that date. Real names in `OntologyAgent.configure()`:
> - the merged ontology is the local `ontology = tenant_ctx.ontology` (the blueprint calls it `merged`); the tenant
>   manager is the local `manager`; the store is the local `store`, built by the single line
>   `store = create_ontology_graph_store(self.graph_backend, **self._graph_options)`;
> - `self._graph_options` is always a `dict` (empty when no options were passed);
> - the ontology directory is `self.assets_dir` (a `Path`; `TenantOntologyManager(ontology_dir=self.assets_dir, ...)`);
> - the catalog is built by the single line `policy_catalog = PolicyCatalog(store, tenant_ctx)`;
> - `configure()` assigns `self._ont_graph_store = store` and its sibling `self._ont_*` attributes together near the
>   end; set `self._ont_pages` there too;
> - `shutdown()` sets `self._ontology_configured = False`, so a later `configure()` rebuilds everything.
> - `GovernanceDef` also has `group_title_field: str = "title"` and `groups: dict[str, str]`.
>
> Tests: `governed_ontology_dir`, `bound_principal` and `recording_toolkit` are fixtures of `test_ontology_agent.py`;
> the builder is the module function `_agent(assets_dir, recording_toolkit, *, client=None, **kwargs)`, which always
> passes `graph_options={"root": assets_dir / "graph"}` — a test with graph planes must build `_TestOntologyAgent`
> itself (no `graph_options`), or pass them only in the "rejected" test. `_read_ontology` / `_write_ontology` edit the YAML.
>
> **Baseline is red on `dev` (issue:51995d235ae2).** Six existing tests of `test_ontology_agent.py` fail before this
> task with `TypeError: create_system_prompt() got multiple values for keyword argument 'vector_context'` (every
> governed `invoke()` turn). They are not caused by this task: do not fix them here and do not count them against it.
> If that issue is still open when you run, validate with your five new tests plus the tests that passed before,
> and say so in the Completion Note.

---

## Scope

**Ladder**: R6 · reuses `OntologyAgent.configure` / `shutdown` and the governance principal configuration (FEAT-1007 M7/M1) · est. ~65 LOC (shared with TASK-6340)

- In `configure()`: compute `strict_collections` = the collection of `governance.policy_entity`, plus the collection of
  `governance.principal.entity` when a principal is configured (entity → `collection` lookup, no hard-coded names).
- When `merged.planes` has any `kind == "graph"` plane: build the federated store; passing `graph_options` then raises
  `ValueError`. Otherwise keep the single-store path exactly.
- When `merged.planes` has any `wiki`/`schema` plane: `PlanePageResolver(merged, base_dir=<ontology dir>)`, set it on
  `self._ont_pages`, pass `pages=` to `PolicyCatalog`.
- `shutdown()`: close the resolver (once) before delegating to `super()`.
- Tests in `test_ontology_agent.py`.

**NOT in scope**: governed-turn behaviour on outages (end-to-end in TASK-6343); the mixin cache decision (TASK-6340);
changing `PrincipalResolver` (its existing `query_documents` calls get strict availability through the federation).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/ontology.py` | MODIFY | Planes branch in `configure()`; resolver shutdown |
| `packages/ai-parrot/tests/bots/test_ontology_agent.py` | MODIFY | Wiring tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.knowledge.ontology.contracts import create_ontology_graph_store      # contracts.py:187 ("federated": TASK-6338)
from parrot.knowledge.ontology.pages import PlanePageResolver                    # TASK-6339
from parrot.knowledge.ontology.federated_store import FederatedGraphStore        # TASK-6337 (tests only)
from parrot.knowledge.ontology.tenant import TenantOntologyManager               # tenant.py:29
# FEAT-1007 (unverified until it merges):
from parrot.bots.ontology import OntologyAgent
from parrot.knowledge.ontology.policy import PolicyCatalog
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/ontology/tenant.py
class TenantOntologyManager:                                                     # :29
    def __init__(self, ..., db_template: str | None = None, pgvector_schema_template: str | None = None, ...)  # :48
    #   self._db_template = db_template or ONTOLOGY_DB_TEMPLATE or "{tenant}_ontology"   (:82) — private; no public accessor
    #   resolve() / resolve_with_overlay() build TenantContext(arango_db=self._db_template.format(tenant=...))  (:167, :263)

# packages/ai-parrot/src/parrot/bots/ontology.py — FEAT-1007 M7 skeleton, UNVERIFIED
class OntologyAgent(OntologyTurnToolsMixin, IdentityMixin, IntentRouterMixin, OntologyRAGMixin, BasicAgent):
    ontology_file: str = "ontology.yaml"     # under assets_dir
    graph_backend: str = "sqlite"
    def __init__(self, *, tenant_id: str, graph_options: Mapping[str, Any] | None = None, ...) -> None
    async def configure(self, app: web.Application | None = None) -> None
        # builds TenantOntologyManager over assets_dir, the graph store (create_ontology_graph_store), seeds,
        # loads skills, builds resolver / catalog / tool builder, configures the router
    async def shutdown(self, **kwargs: Any) -> None

# FEAT-1007 M1 skeleton, UNVERIFIED — governance on the merged ontology
class PrincipalDef(BaseModel): entity: str; user_field: str = "user_id"; display_fields: list[str] = []
class GovernanceDef(BaseModel): policy_entity: str; knowledge_entity: str; group_entity: str | None; principal: PrincipalDef | None

# schema.py — MergedOntology.entities[name].collection (EntityDef :40); MergedOntology.planes (TASK-6334)
# mixin.py — OntologyRAGMixin._ont_pages (TASK-6340); _ont_graph_store (:134)
```

### Does NOT Exist
- ~~a public accessor for `TenantOntologyManager._db_template`~~ — none; do not add one (spec §5: no new public symbol)
- ~~hard-coded collection names such as `"policies"` / `"employees"`~~ — derive them from the governance entities
- ~~core `principal_aliases`~~ — rejected by FEAT-1007 v0.7; session roles stay authoritative
- ~~`OntologyAgent.planes`~~ (new public attribute) — planes come from the merged ontology only

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/bots/ontology.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/bots/test_ontology_agent.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py#create_ontology_graph_store",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/tenant.py#TenantOntologyManager"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Derive strict collections even when only one graph plane is declared: the federation uses them for every read.
- `database_template`: read the tenant manager's `_db_template` (private, same package family; documented gap) —
  SQLite ignores it, a future server backend needs it (spec §7 "Backend replacement").
- `base_dir` for the resolver is the directory holding the ontology YAML (FEAT-1007's `assets_dir` resolution).
- Keep `configure()` idempotent (FEAT-1007 contract): do not build a second resolver on a second call.
- `shutdown()` closes the resolver exactly once, then sets `self._ont_pages = None`, then delegates.

---

## Implementation Blueprint

### Steps (in order)
1. Verify the FEAT-1007 anchors; update this contract if any count is not 1 — *why*: the file is not on `dev` yet.
2. Add a private helper that returns `(store, strict_collections)` for the merged ontology — *why*: one place decides single vs federated.
3. Replace the store construction in `configure()` with the helper; build the resolver; pass `pages=` to `PolicyCatalog` — *why*: AC18, AC27.
4. Close the resolver in `shutdown()` — *why*: lifecycle.
5. Add the tests.

### `packages/ai-parrot/src/parrot/bots/ontology.py` (MODIFY)
```python
# occurrences: UNVERIFIED (run: grep -c 'create_ontology_graph_store(' packages/ai-parrot/src/parrot/bots/ontology.py)
# REPLACE the single-store construction inside configure() with a call to this new private method (place it
#   right after configure()):
    def _build_graph_store(self, merged: MergedOntology, manager: TenantOntologyManager) -> GraphDocumentStore:
        """Single store without graph planes; the federated store over them otherwise (FEAT-1008)."""
        graph_planes = {name: p for name, p in merged.planes.items() if p.kind == "graph"}
        if not graph_planes:
            return create_ontology_graph_store(self.graph_backend, **dict(self._graph_options or {}))
        if self._graph_options:
            raise ValueError("graph_options cannot be combined with graph planes declared in the ontology")
        strict = {merged.entities[merged.governance.policy_entity].collection}
        # FILL IN: add merged.entities[merged.governance.principal.entity].collection when principal is set;
        #   bind `self._graph_options` / `merged.governance` to FEAT-1007's real attribute names — AC27.
        return create_ontology_graph_store(
            "federated",
            planes=merged.planes,
            strict_collections=strict,
            database_template=manager._db_template,
        )

# In configure(), after the merged ontology is known and BEFORE PolicyCatalog is built:
        if any(p.kind in ("wiki", "schema") for p in merged.planes.values()) and self._ont_pages is None:
            self._ont_pages = PlanePageResolver(merged, base_dir=<directory of the ontology YAML>)
# and build the catalog with `PolicyCatalog(..., pages=self._ont_pages)`.
# FILL IN: bind <directory of the ontology YAML> to FEAT-1007's assets_dir resolution — AC18.
```

```python
# occurrences: UNVERIFIED (run: grep -c '    async def shutdown(self, \*\*kwargs: Any) -> None:' packages/ai-parrot/src/parrot/bots/ontology.py)
# AT THE START of OntologyAgent.shutdown's body:
        pages, self._ont_pages = self._ont_pages, None
        if pages is not None:
            await pages.close()
```

### `packages/ai-parrot/tests/bots/test_ontology_agent.py` (MODIFY)
```python
# APPEND at the end of the file (reuse FEAT-1007's governed_ontology_dir fixture and agent builder).
# FILL IN: an ontology dir whose YAML declares two SQLite graph planes under tmp_path and one wiki plane.
# FILL IN: one async test per name in the Test Specification below.
```

### FILL IN checklist
- [ ] anchors verified against FEAT-1007's real `bots/ontology.py`
- [ ] `_build_graph_store` — strict collections, attribute names; bounded by AC18, AC27
- [ ] resolver construction and `pages=`; `shutdown` close
- [ ] the five test bodies

---

## Acceptance Criteria

- [ ] AC18: with no `planes` declared, `OntologyAgent` builds the same single store as before.
- [ ] AC27 (agent half): strict collections come from the configured policy and principal entities; no principal → no extra collection.
- [ ] With graph planes, the agent's store is a `FederatedGraphStore`; `graph_options` is rejected.
- [ ] With wiki/schema planes, `_ont_pages` and `PolicyCatalog` share one resolver, closed once on shutdown.
- [ ] `ruff check` passes on the touched files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/bots/test_ontology_agent.py -q`

---

## Test Specification

`test_agent_builds_federation_from_planes` (federated store and resolver wired; `graph_options` rejected),
`test_agent_derives_strict_principal_collection` (custom policy/principal collection names resolved from entities),
`test_agent_without_principal_adds_no_strict_collection`, `test_agent_without_planes_builds_single_store`,
`test_shutdown_closes_page_resolver_once`.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug ontology-knowledge-planes --feature-id FEAT-1008`)
2. **Read the spec** at the path listed above for full context, and FEAT-1007's M1 and M7 sections
3. **Check dependencies** — every `Depends-on` task must be `"done"` in
   `sdd/tasks/index/ontology-knowledge-planes.json`; FEAT-1007 must already be merged into `dev`
4. **Verify the Codebase Contract** — the FEAT-1007 anchors are UNVERIFIED: grep them first and update the contract
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks and complete every `# FILL IN:` marker
7. **Verify** all acceptance criteria — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the files this task lists
9. **Close the task** with `parrot sdd task close TASK-6342 ontology-knowledge-planes verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6342
- Feature: ontology-knowledge-planes
- Implementation SHA: 7c3a23ffb8cc8b68b4099ce5ce0e1cd63f28d674
- Closed at (UTC): 2026-12-11T15:57:51+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 482.4s · Tokens: n/a |
