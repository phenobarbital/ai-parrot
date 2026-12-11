# TASK-6334: Plane schema models

**Feature**: FEAT-1008 — Planos de conocimiento para agentes ontológicos
**Spec**: `sdd/specs/ontology-knowledge-planes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

FEAT-1008 lets an ontology YAML declare knowledge **planes** (spec §2 Overview, Data Models). This task
adds the Pydantic models every other task builds on: `PlaneDef`, the `plane_ref` property type, the
optional `TraversalPattern.plane`, and the `planes` field on `OntologyDefinition` / `MergedOntology`.
It implements the model half of spec Module 1 (§3); merging and integrity rules are TASK-6336.

> **Cross-feature order.** FEAT-1007 (`declarative-ontology-agent`) modifies the same `schema.py` sites
> (`TraversalPattern`, `OntologyDefinition`, `MergedOntology`) and must be merged into `dev` before this
> feature's worktree is created (spec Worktree Strategy). Line numbers below were verified on `dev`
> before FEAT-1007 landed: re-run every `grep -c` in the blueprint and trust the anchor text, not the number.
>
> **FEAT-1007 is merged (PR #2347); re-verified 2026-12-11.** Every anchor count in the blueprint is unchanged
> (1, 1, 2, 2 and 1). Only line numbers moved: `PropertyDef` :18 and its `type` :30 (same), `EntityDef` :40 (same),
> `TraversalPattern` :400, `OntologyDefinition` :560, `MergedOntology` :599, `TenantContext` :683. FEAT-1007 added
> `ToolGrant`, `OperationDef`, `PrincipalDef`, `GovernanceDef` (:261–:399) and the fields
> `operations: dict[str, OperationDef]` / `governance: GovernanceDef | None = None`, which now follow `search_views`
> in both `OntologyDefinition` and `MergedOntology`. Insert `planes` directly below `search_views` as the blueprint
> says (above `operations`) and leave the FEAT-1007 fields untouched.

---

## Scope

**Ladder**: R6 · reuses `TraversalPattern` (`schema.py:261`), `PropertyDef.type` (`:30`), existing integrity exceptions; `PlaneDef` is new · est. ~100 LOC (shared with TASK-6336)

- Add `PlaneDef(BaseModel)` with exactly the fields of spec §2 Data Models and its validation rules.
- Add `"plane_ref"` to `PropertyDef.type`.
- Add `plane: str | None = None` to `TraversalPattern`.
- Add `planes: dict[str, PlaneDef]` (empty by default) to `OntologyDefinition` and `MergedOntology`.
- Create `test_plane_schema.py` with the model tests; extend `TestPropertyDef.test_valid_types`.

**NOT in scope**: `OntologyMerger` changes (`_merge_planes`, shared orchestration, integrity rules — TASK-6336);
`PlaneSkip` (lives in `federated_store.py`, TASK-6337); any import of `parrot.knowledge.wiki` in `schema.py`
(`PlaneDef.wiki` stays a plain mapping, validated later by TASK-6339).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py` | MODIFY | `PlaneDef`; `plane_ref`; `TraversalPattern.plane`; `planes` fields |
| `packages/ai-parrot/tests/knowledge/ontology/test_plane_schema.py` | CREATE | Model tests for planes |
| `packages/ai-parrot/tests/knowledge/test_ontology_schema.py` | MODIFY | Add `plane_ref` to the valid-type loop |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.knowledge.ontology.schema import (          # packages/ai-parrot/src/parrot/knowledge/ontology/schema.py
    PropertyDef, EntityDef, TraversalPattern,           # :18 :40 :261
    OntologyDefinition, MergedOntology, TenantContext,  # :421 :454 :531
)
# schema.py already imports (verified :7-13): from __future__ import annotations; re; datetime;
# from typing import Any, Literal; from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
import string  # stdlib — string.Formatter().parse() lists the placeholders of PlaneDef.tenant
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/ontology/schema.py
class PropertyDef(BaseModel):                                                      # :18
    type: Literal["string", "int", "float", "boolean", "date", "list", "dict"]      # :30
    model_config = ConfigDict(extra="forbid")
class EntityDef(BaseModel):                                                        # :40
    collection: str | None = None
    properties: list[dict[str, PropertyDef]] = Field(default_factory=list)          # each dict maps name -> PropertyDef
    def get_property_names(self) -> set[str]
class TraversalPattern(BaseModel):                                                 # :261, extra="forbid"
    description: str; trigger_intents: list[str]; query_template: str; query_templates: dict[str, str]
    post_action: Literal["vector_search", "tool_call", "none"] = "none"; post_query: str | None = None
    entity_extraction: dict[str, EntityExtractionRule]; authorization: AuthorizationSpec | None = None
    tool_call: ToolCallSpec | None = None                                           # last field, then model_config
class OntologyDefinition(BaseModel):                                               # :421, extra="forbid"
    name: str; version: str = "1.0"; extends: str | None; description: str | None
    entities: dict[str, EntityDef]; relations: dict[str, RelationDef]
    traversal_patterns: dict[str, TraversalPattern]
    search_views: dict[str, SearchViewDef] = Field(default_factory=dict)            # last field
class MergedOntology(BaseModel):                                                   # :454 (no extra="forbid")
    name: str; version: str; entities; relations; traversal_patterns
    search_views: dict[str, SearchViewDef] = Field(default_factory=dict)
    layers: list[str]; merge_timestamp: datetime
```

### Does NOT Exist
- ~~`PlaneDef`~~, ~~`OntologyDefinition.planes`~~, ~~`MergedOntology.planes`~~, ~~`TraversalPattern.plane`~~ — created here
- ~~`"plane_ref"` in `PropertyDef.type`~~ — created here
- ~~`PlaneSkip`~~ in `schema.py` — it belongs to `federated_store.py` (TASK-6337); do not add it here
- ~~a `dsn`, `database`, `arango_*`, `url` or `credentials_env` field on `PlaneDef`~~ — G8 forbids backend-specific fields; backend options go in `options` / `options_env`
- ~~`TenantContext.plane`~~ — the context carries no plane; do not add one

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/ontology/schema.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/ontology/test_plane_schema.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/knowledge/test_ontology_schema.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#PropertyDef",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#TraversalPattern",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#OntologyDefinition",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#MergedOntology"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `PlaneDef` must be defined **before** `OntologyDefinition`: the module uses postponed annotations and
  Pydantic resolves `dict[str, PlaneDef]` from the module namespace when the class is built.
- `schema.py` stays free of `parrot.knowledge.wiki` imports (spec §7 Patterns); `wiki` is `dict[str, Any] | None`.
- Defaults matter: an ontology YAML without `planes` must parse exactly as before (G7, AC1).
- Pydantic v2 only; `extra="forbid"` on `PlaneDef`.

### References in Codebase
- `schema.py:261` `TraversalPattern` — field + `model_config` layout to follow.
- Spec §2 Data Models — the authoritative field list of `PlaneDef`.

---

## Implementation Blueprint

### Steps (in order)
1. Insert `PlaneDef` just above `class OntologyDefinition(BaseModel):` — *why*: it must exist before the models that annotate it.
2. Extend `PropertyDef.type` with `"plane_ref"` and document it — *why*: G4, the typed reference to a page.
3. Add `plane` to `TraversalPattern` after `tool_call` — *why*: G3, a pattern may pin its plane.
4. Add `planes` to `OntologyDefinition` and `MergedOntology` after `search_views` — *why*: G1; default empty keeps G7.
5. Write `test_plane_schema.py` and extend `test_valid_types` — *why*: AC1 and the field-set lock of G8.

### `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'class OntologyDefinition(BaseModel):' schema.py)
# BEFORE — insert above `class OntologyDefinition(BaseModel):` (verified: schema.py:421)
class PlaneDef(BaseModel):
    """One knowledge plane declared by an ontology layer (FEAT-1008).

    kind 'graph': an ontology graph store (a registered backend name); several graph planes
    form owner layers ordered by `precedence`. kind 'wiki': a built wikitoolkit page plane,
    read-only, addressed like a WikiNamespaceConfig. kind 'schema': a schema plane directory.

    Raises:
        ValueError: a field of another kind differs from its default; kind 'wiki' without
            `wiki`; kind 'schema' without `path`; `tenant` with a placeholder other than
            {tenant}; a key present in both `options` and `options_env`.
    """

    kind: Literal["graph", "wiki", "schema"]
    owner: str
    required: bool = True
    # kind == "graph"
    backend: str = "sqlite"
    options: dict[str, Any] = Field(default_factory=dict)
    options_env: dict[str, str] = Field(default_factory=dict)
    tenant: str = "{tenant}"
    precedence: int = 0
    collections: list[str] | None = None
    writable: bool = False
    # kind == "wiki"
    wiki: dict[str, Any] | None = None
    # kind == "schema"
    path: str | None = None

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def _check_kind_fields(self) -> "PlaneDef":
        """Enforce the per-kind field rules of the class docstring."""
        # FILL IN: compare every field owned by another kind against its declared default
        #   (graph-only: backend, options, options_env, tenant, precedence, collections, writable;
        #   wiki-only: wiki; schema-only: path) — bounded by test_plane_def_kind_field_rules.
        # FILL IN: placeholders = {name for _, name, _, _ in string.Formatter().parse(self.tenant) if name is not None};
        #   anything other than {"tenant"} (including "" from "{}") raises ValueError — bounded by AC9.
        # FILL IN: set(self.options) & set(self.options_env) non-empty raises ValueError naming the keys.
        return self
```
**Why this shape**: the field list is fixed by spec §2 and locked by `test_plane_def_has_no_backend_specific_field`
(G8). Use `Field(default_factory=dict)` for the mutable defaults, as the rest of the module does.

```python
# occurrences: 1 (verified: grep -c '    type: Literal\["string", "int", "float", "boolean", "date", "list", "dict"\]' schema.py)
# REPLACE the line `    type: Literal["string", "int", "float", "boolean", "date", "list", "dict"]` (verified: schema.py:30)
    type: Literal["string", "int", "float", "boolean", "date", "list", "dict", "plane_ref"]
# and add to the PropertyDef docstring Args (verified block: schema.py:19-28):
#     type: Data type of the property. 'plane_ref' holds a str '<plane>::<reference>' naming a
#         page of a wiki or schema plane (FEAT-1008).
```

```python
# FILL IN: disambiguate — `    tool_call: ToolCallSpec | None = None` occurs 2 times (verified: schema.py:295 inside
#   TraversalPattern, :582 in a later runtime model). Insert ONLY in TraversalPattern, quoting its context:
#       entity_extraction: dict[str, EntityExtractionRule] = Field(default_factory=dict)
#       authorization: AuthorizationSpec | None = None
#       tool_call: ToolCallSpec | None = None
#   AFTER that third line:
    plane: str | None = None
# and document it in the TraversalPattern docstring Args:
#     plane: Graph plane this pattern runs in; None lets the federated store choose by precedence.
```

```python
# FILL IN: disambiguate — `    search_views: dict[str, SearchViewDef] = Field(default_factory=dict)` occurs 2 times
#   (verified: OntologyDefinition :446, MergedOntology :479). Insert below each, quoting its class context:
#   - inside OntologyDefinition (after `search_views`, before `model_config = ConfigDict(extra="forbid")`):
    planes: dict[str, PlaneDef] = Field(default_factory=dict)
#   - inside MergedOntology (after `search_views`, before `layers: list[str]`):
    planes: dict[str, PlaneDef] = Field(default_factory=dict)
# Add `planes` to both docstrings' Args: "Knowledge planes keyed by name (FEAT-1008)."
```
**Why**: both models carry planes so every merger entry point can hand them on (TASK-6336); the empty default
keeps YAML without `planes` byte-for-byte compatible (AC1).

### `packages/ai-parrot/tests/knowledge/ontology/test_plane_schema.py` (CREATE)
```python
"""Model tests for FEAT-1008 knowledge planes (PlaneDef, plane_ref, TraversalPattern.plane)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from parrot.knowledge.ontology.schema import OntologyDefinition, PlaneDef, PropertyDef, TraversalPattern

EXPECTED_PLANE_FIELDS = {
    "kind", "owner", "required", "backend", "options", "options_env", "tenant",
    "precedence", "collections", "writable", "wiki", "path",
}


def test_plane_def_has_no_backend_specific_field() -> None:
    """The field set is exactly the one of spec §2 Data Models (G8)."""
    assert set(PlaneDef.model_fields) == EXPECTED_PLANE_FIELDS


@pytest.mark.parametrize(
    "payload",
    [
        # FILL IN: one invalid dict per rule — wiki field on a graph plane, graph field on a wiki plane,
        #   wiki plane without `wiki`, schema plane without `path`, tenant "{org}" and "{}",
        #   key in both options and options_env, an unknown extra key.
    ],
)
def test_plane_def_kind_field_rules(payload: dict) -> None:
    with pytest.raises(ValidationError):
        PlaneDef(**payload)


def test_plane_def_valid_kinds() -> None:
    # FILL IN: a graph, a wiki and a schema plane from the spec §2 YAML example validate; defaults hold.
    ...


def test_plane_ref_property_type() -> None:
    assert PropertyDef(type="plane_ref").type == "plane_ref"


def test_traversal_pattern_plane_defaults_to_none() -> None:
    # FILL IN: TraversalPattern(description=..., query_template=...) has plane None; plane="shared" is kept.
    ...


def test_ontology_without_planes_unchanged() -> None:
    # FILL IN: OntologyDefinition(name="base") and a layer with entities but no `planes` have planes == {}.
    ...
```

### `packages/ai-parrot/tests/knowledge/test_ontology_schema.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'for t in ("string", "int", "float", "boolean", "date", "list", "dict"):' test_ontology_schema.py)
# REPLACE the loop header (verified: test_ontology_schema.py:28)
        for t in ("string", "int", "float", "boolean", "date", "list", "dict", "plane_ref"):
```

### FILL IN checklist
- [ ] `schema.py::PlaneDef._check_kind_fields` — per-kind default comparison, tenant placeholders, options/options_env overlap; bounded by AC1, AC9 and the parametrized rule test
- [ ] `schema.py` — both `planes` insertions placed in the right class (2 occurrences of the `search_views` anchor)
- [ ] `schema.py` — `plane` added to `TraversalPattern` only (2 occurrences of the `tool_call` anchor)
- [ ] `test_plane_schema.py` — parametrized invalid payloads and the three `...` test bodies

---

## Acceptance Criteria

- [ ] AC1 (model half): an `OntologyDefinition` with `planes` validates; one without has `planes == {}`.
- [ ] `PlaneDef` field set equals spec §2 exactly; every per-kind rule raises `ValidationError`.
- [ ] `PropertyDef(type="plane_ref")` validates; `TraversalPattern.plane` defaults to `None`.
- [ ] `schema.py` imports nothing from `parrot.knowledge.wiki`.
- [ ] `ruff check` passes on the touched files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/ontology/test_plane_schema.py -q`
- `pytest packages/ai-parrot/tests/knowledge/test_ontology_schema.py -q`

---

## Test Specification

See the `test_plane_schema.py` blueprint above: `test_plane_def_has_no_backend_specific_field`,
`test_plane_def_kind_field_rules`, `test_plane_def_valid_kinds`, `test_plane_ref_property_type`,
`test_traversal_pattern_plane_defaults_to_none`, `test_ontology_without_planes_unchanged`.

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
9. **Close the task** with `parrot sdd task close TASK-6334 ontology-knowledge-planes verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6334
- Feature: ontology-knowledge-planes
- Implementation SHA: eead074ac185914cc3ebeee220f84b4f5606bb25
- Closed at (UTC): 2026-12-11T15:16:05+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 138.8s · Tokens: 560037/7040 |
