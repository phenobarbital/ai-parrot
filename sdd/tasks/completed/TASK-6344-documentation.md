# TASK-6344: Documentation — wiki/knowledge/ontology-knowledge-planes.md

**Feature**: FEAT-1008 — Planos de conocimiento para agentes ontológicos
**Spec**: `sdd/specs/ontology-knowledge-planes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6342
**Assigned-to**: unassigned

---

## Context

Spec §10 declares `docs.policy: required` with one page, `wiki/knowledge/ontology-knowledge-planes.md`, and three
API modules (`parrot.knowledge.ontology.federated_store`, `.pages`, `.contracts`). Spec Module 6 lists what the page
must cover. This is the feature's single documentation task (AC20); it depends on TASK-6342, which transitively
depends on every task that creates a documented symbol.

---

## Scope

**Ladder**: R6 · reuses `OntologyCache.subscribe_invalidation` (`cache.py:177`) and the existing `ontology:invalidate:<tenant>` publishers (`concept_catalog/worker.py:277`, `schema_overlay/worker.py:124`) as the documented republish step · est. 1 page

- Create the page from `sdd/templates/techwiki-page.md` (frontmatter `title` / `summary`; sections Purpose, Public API,
  Configuration & Parameters, Usage Examples, plus the topics below).
- Cover: the `planes` YAML reference (`PlaneDef` fields per kind, `options_env`, `tenant` template); layering
  (precedence, whole-document shadowing by `_id`, a layer adds planes and never redeclares them);
  winner → filter → order → limit and the two-pass read cost; tenant mapping per plane; `collections: None` means
  the plane owns every collection (a lacking collection is an outage — declare `collections` for partial planes);
  required / optional / strict availability, including the derived policy and principal collections;
  `last_skipped`; the opt-in `ExternalEndpointEdgeStore` and federated BFS; `plane_ref` properties and hydration
  (wiki, procedure, schema; non-overwrite; stored schema pages reused); optional-page behaviour in governed turns
  (`tool_failed`) and on the ungoverned path (shown, never cached); publication and cache invalidation (one
  `ontology:invalidate:<tenant>` message per tenant for a shared plane; the host must run `subscribe_invalidation`);
  tenant policy override by `policy_id` (no lock — deferred, spec §8 Q5).
- Public API links use `ref:<module>` targets for the three API modules.

**NOT in scope**: changing code; documenting FEAT-1007's governed operations (its own page).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/knowledge/ontology-knowledge-planes.md` | CREATE | Techwiki page for FEAT-1008 |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# Symbols the page documents (created by this feature): PlaneDef (schema.py, TASK-6334);
# FederatedGraphStore, PlaneSkip, PlaneUnavailableError, PlaneReadOnlyError (federated_store.py, TASK-6337/6338);
# ExternalEndpointEdgeStore (contracts.py, TASK-6335); PlanePageResolver, HydrationResult (pages.py, TASK-6339).
from parrot.knowledge.ontology.cache import OntologyCache   # cache.py:38 — subscribe_invalidation :177
```

### Existing Signatures to Use
```python
# knowledge/ontology/cache.py
class OntologyCache:                                                         # :38
    def build_key(tenant_id, user_id, pattern, resolved_entities=None) -> str   # :53 — no plane component
    async def subscribe_invalidation(self, manager) -> None                     # :177 — channel ontology:invalidate:<tenant_id>
# sdd/templates/techwiki-page.md — frontmatter title/summary; Purpose; Public API (ref:<module>); Configuration & Parameters; Usage Examples
# Existing sibling page for tone and structure: wiki/knowledge/ontology-sqlite-instance-store.md
```

### Does NOT Exist
- ~~a caller of `OntologyCache.subscribe_invalidation` in non-test code~~ — the host application must start it; say so
- ~~a per-plane invalidation channel~~, ~~tombstones~~, ~~a base-policy lock~~ — deferred (spec §1); document as limits
- ~~a Postgres or SurrealDB graph backend~~ — not available; the page says graph planes run on `sqlite` today

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/knowledge/ontology-knowledge-planes.md", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/cache.py#OntologyCache.subscribe_invalidation"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Write for an operator configuring planes and an engineer extending them; examples are copy-pasteable YAML/Python
  that match the implemented field names exactly (re-read `PlaneDef` before writing).
- Keep the deferred items visible as "Limits" so nobody assumes them.

---

## Implementation Blueprint

### Steps (in order)
1. Copy `sdd/templates/techwiki-page.md` to the target path — *why*: the techwiki check expects its structure.
2. Fill each section from the implemented code and spec §2/§7 — *why*: AC20.
3. Run `parrot sdd techwiki check --spec sdd/specs/ontology-knowledge-planes.spec.md --root .` — *why*: the real docs gate.

### `wiki/knowledge/ontology-knowledge-planes.md` (CREATE)
```markdown
---
title: Ontology knowledge planes
summary: Layered graph planes per owner, plane references to wiki/procedure/schema pages, and fail-closed governance reads.
---

# Ontology knowledge planes

## Purpose
<!-- FILL IN: what a plane is (graph / wiki / schema), why knowledge is layered by owner (FEAT-1008). -->

## Public API
- [`FederatedGraphStore`](ref:parrot.knowledge.ontology.federated_store) — layered view over graph planes
- [`PlanePageResolver`](ref:parrot.knowledge.ontology.pages) — hydrates `plane_ref` documents
- [`ExternalEndpointEdgeStore`](ref:parrot.knowledge.ontology.contracts) — opt-in cross-plane edge writer

## Configuration & Parameters
<!-- FILL IN: the `planes` YAML reference, per kind; options_env; tenant template; precedence; collections; writable. -->

## Usage Examples
<!-- FILL IN: base + client layer YAML (spec §2 example), a plane_ref property, create_ontology_graph_store("federated", ...). -->

## Layering, availability and hydration
<!-- FILL IN: the topics listed in this task's Scope, including the two-pass read cost and cache invalidation. -->

## Limits
<!-- FILL IN: deferred items of spec §1 and the single-dialect / sqlite-only constraints. -->
```

### FILL IN checklist
- [ ] every section, matching the implemented names; the techwiki check passes

---

## Acceptance Criteria

- [ ] AC20: the page declared in §10 exists under `wiki/` and `parrot sdd techwiki check --spec sdd/specs/ontology-knowledge-planes.spec.md --root .` passes.
- [ ] Every topic listed in Scope is covered; YAML examples use the implemented field names.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/test_ontology_schema.py -q`  (docs task: the real gate is `parrot sdd techwiki check --spec sdd/specs/ontology-knowledge-planes.spec.md --root .` — see AC20)

---

## Test Specification

No new tests. The YAML examples must validate against `PlaneDef` (covered by TASK-6334's `test_plane_schema.py`);
the techwiki check is the gate.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug ontology-knowledge-planes --feature-id FEAT-1008`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in
   `sdd/tasks/index/ontology-knowledge-planes.json`
4. **Verify the Codebase Contract** — confirm every documented symbol exists with the documented name
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint and complete every `FILL IN` marker
7. **Verify** — run the techwiki check and the Validation Commands
8. **Commit** — stage only the page
9. **Close the task** with `parrot sdd task close TASK-6344 ontology-knowledge-planes verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6344
- Feature: ontology-knowledge-planes
- Implementation SHA: 615819c4e649c8de02f478b98d555bad89b2c0d4
- Closed at (UTC): 2026-12-11T16:08:30+00:00
- Fix commits: 615819c4e649c8de02f478b98d555bad89b2c0d4

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: agy · Backend: google_coding · Model: gemini-4-neon-high · Attempts: 1 · Duration: 173.3s · Tokens: 155330/15456 · Feedback: coder-feedback:f84c2acc3b0811eacd3d7bf6 |
