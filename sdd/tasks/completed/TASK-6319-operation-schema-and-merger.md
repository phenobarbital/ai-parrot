# TASK-6319: Operation schema — ToolGrant / OperationDef / GovernanceDef and merger support

**Feature**: FEAT-1007 — OntologyAgent declarativo
**Spec**: `sdd/specs/declarative-ontology-agent.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 1. The ontology YAML gains two sections — `governance` (which entities hold
policies, knowledge, optional group titles and the principal; which operation groups exist) and
`operations` (per operation: group, description, skill and the tools it grants, each with its
guards). The YAML becomes the single source of the operation contract (Decision
`operation-contract-in-yaml`). Every later module reads these models, so this task is the root of
the graph.

---

## Scope

**Ladder**: R7 · reuses `AuthorizationSpec` (schema.py:212) and `OntologyMerger._merge_search_views` as merge model (merger.py:403) · est. ~150 LOC

- Add four Pydantic v2 models to `schema.py`, after `ToolCallSpec` (before `class TraversalPattern`):
  `ToolGrant`, `OperationDef`, `PrincipalDef`, `GovernanceDef` (fields: spec §2 Data Models), all
  `model_config = ConfigDict(extra="forbid")`.
- `ToolGrant` validator: raise `ValueError` when the same argument name appears in more than one of
  `allowed_from` keys, `principal_argument`, `max_rows_argument`.
- `OperationDef` validator: raise `ValueError` on a duplicate `(toolkit, method)` pair in `tools`.
- Add `operations: dict[str, OperationDef] = Field(default_factory=dict)` and
  `governance: GovernanceDef | None = None` to both `OntologyDefinition` and `MergedOntology`.
- Add `OntologyMerger._merge_operations(result, layer, source)` — a later layer replaces a
  same-named operation whole (no field-level merge).
- Thread `operations` and `governance` (last non-None governance wins) through all three entry
  points — `merge()`, `merge_definitions()`, `merge_with_overlay()` — into the `MergedOntology(...)`
  constructions at merger.py:84, :136, :252.
- Extend `_validate_integrity` with the governance checks listed in the blueprint, including the
  cross-operation **shared-grant compatibility** rule (spec §2 "Guardas", AC40), on the final merged
  ontology.
- Write `packages/ai-parrot/tests/knowledge/ontology/test_operation_schema.py`.

**NOT in scope**: `GraphPolicy` (TASK-6321), any runtime use of the models (TASK-6320+), the
company YAML (TASK-6332), parser changes (the parser already validates into `OntologyDefinition`,
which gains the fields here).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py` | MODIFY | 4 new models; 2 fields on `OntologyDefinition` and `MergedOntology` |
| `packages/ai-parrot/src/parrot/knowledge/ontology/merger.py` | MODIFY | `_merge_operations`; operations/governance through 3 entry points; integrity checks |
| `packages/ai-parrot/tests/knowledge/ontology/test_operation_schema.py` | CREATE | unit tests for models, merge and integrity |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.knowledge.ontology.schema import (
    AuthorizationSpec, ToolCallSpec, OntologyDefinition, MergedOntology, EntityDef, RelationDef,
)  # schema.py:212, :229, :421, :454, :40, :114
from parrot.knowledge.ontology.exceptions import OntologyIntegrityError  # exceptions.py:18
from parrot.knowledge.ontology.merger import OntologyMerger              # merger.py:29
# schema.py already imports: from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator  (schema.py:13)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/ontology/schema.py
class EntityDef(BaseModel):                     # :40
    collection: str | None = None
    key_field: str | None = None
    properties: list[dict[str, PropertyDef]]    # each dict maps property name -> PropertyDef
    def get_property_names(self) -> set[str]:   # :72
class ToolCallSpec(BaseModel):                  # :229  (new models go after it, before :261)
class TraversalPattern(BaseModel):              # :261  (insertion anchor)
class OntologyDefinition(BaseModel):            # :421, extra="forbid"; fields name, version, extends,
    #   description, entities, relations, traversal_patterns, search_views (last field at ~:448)
class MergedOntology(BaseModel):                # :454; fields name, version, entities, relations,
    #   traversal_patterns, search_views, layers, merge_timestamp (no model_config line)

# packages/ai-parrot/src/parrot/knowledge/ontology/merger.py
class OntologyMerger:                                                         # :29
    def merge(self, yaml_paths: list[Path]) -> MergedOntology:                # :54  — MergedOntology( at :84
    def merge_definitions(self, definitions: list[OntologyDefinition]) -> MergedOntology:  # :106 — :136
    def merge_with_overlay(self, yaml_paths: list[Path], overlay_defs: list[OntologyDefinition]) -> MergedOntology:  # :150 — :252
    def _merge_patterns(...)                                                  # :380
    def _merge_search_views(self, target: dict[str, SearchViewDef], source: dict[str, SearchViewDef]) -> None:  # :403
    def _validate_integrity(self, merged: MergedOntology) -> None:            # :419
# merge_with_overlay merges the YAML chain itself (it does NOT call merge()), then loops
# `for overlay in overlay_defs:` calling the same _merge_* helpers (~:218-:249).
```

### Does NOT Exist
- ~~`ToolGrant`~~, ~~`OperationDef`~~, ~~`GovernanceDef`~~, ~~`PrincipalDef`~~ — created by this task (verified absent: `grep -rnw` over `packages/ai-parrot/src/parrot`)
- ~~`OperationDef.plane`~~, ~~`OperationDef.steps`~~ — dropped in spec 0.5; do not add
- ~~`GraphPolicy`~~ — TASK-6321, in `policy.py`, not in `schema.py`
- ~~`OntologyMerger._merge_governance`~~ — not required; "last non-None governance wins" is a one-liner in each entry point
- ~~a `chapters` default for `group_entity`~~ — no inference by collection name (Q10)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/ontology/schema.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/ontology/merger.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/ontology/test_operation_schema.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#OntologyDefinition",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#MergedOntology",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#EntityDef",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/merger.py#OntologyMerger.merge",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/merger.py#OntologyMerger.merge_definitions",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/merger.py#OntologyMerger.merge_with_overlay",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/merger.py#OntologyMerger._validate_integrity",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/exceptions.py#OntologyIntegrityError"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Every new model uses `extra="forbid"` (spec §7 Patterns): YAML typos must fail, not vanish.
- Existing ontology YAML files without the new sections must parse and merge exactly as before
  (AC1) — defaults are an empty dict and `None`.
- Integrity runs on the **final merged** ontology, so an overlay that replaces an operation cannot
  bypass the shared-grant check (AC40).
- `merge_with_overlay` must not let an overlay mutate framework entities (existing guard);
  operations from overlays are allowed and replace whole.

### References in Codebase
- `merger.py:403` `_merge_search_views` — whole-item replacement pattern to copy.
- `merger.py:419` `_validate_integrity` — raise `OntologyIntegrityError` with a message naming the
  offending operation/entity.

---

## Implementation Blueprint

### Steps (in order)
1. Insert the four models in `schema.py` above `class TraversalPattern(BaseModel):` — *why*: they must exist before `OntologyDefinition` references them (no forward-ref games).
2. Add the two fields to `OntologyDefinition` and `MergedOntology` — *why*: both the per-layer and merged models carry the contract (spec M1 skeleton).
3. Add `_merge_operations` next to `_merge_search_views` — *why*: one merge rule, reused by all three entry points.
4. In each of `merge`, `merge_definitions`, `merge_with_overlay`: keep a `result_operations: dict[str, OperationDef] = {}` and `result_governance: GovernanceDef | None = None`; per layer (and per overlay) call `_merge_operations(...)` and `if layer.governance is not None: result_governance = layer.governance`; pass `operations=` and `governance=` to `MergedOntology(...)` — *why*: spec requires all three entry points (AC1, test_merge_operation_later_layer_replaces).
5. Extend `_validate_integrity` (blueprint below) — *why*: AC2, AC40, AC41.
6. Write the tests, run them plus the existing merger/schema suites — *why*: AC1 regression guarantee.

### `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'class TraversalPattern(BaseModel):' schema.py)
# BEFORE — insert above `class TraversalPattern(BaseModel):` (verified: schema.py:261)
class ToolGrant(BaseModel):
    """One tool an operation grants, with its declarative guards.

    Args:
        toolkit: Name of a toolkit factory registered on the agent.
        method: Toolkit method name (matched on the tool's ``_method_name``).
        allowed_from: Argument name -> key of ``GraphPolicy.scope`` whose values bound it.
        principal_argument: Argument that must equal the caller's entity key (self-service).
        max_rows_argument: Argument bounded by ``GraphPolicy.max_rows``.
        guards: Named guards registered by the agent, run after the declarative ones.

    Raises:
        ValueError: When one argument appears in more than one of ``allowed_from``,
            ``principal_argument`` and ``max_rows_argument``.
    """

    toolkit: str
    method: str
    allowed_from: dict[str, str] = Field(default_factory=dict)
    principal_argument: str | None = None
    max_rows_argument: str | None = None
    guards: list[str] = Field(default_factory=list)

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def _one_guard_per_argument(self) -> "ToolGrant":
        """Reject an argument governed by two declarative guards."""
        # FILL IN: collect allowed_from keys + principal_argument + max_rows_argument (skip None);
        #          raise ValueError naming the argument when any name repeats — bounded by spec M1 skeleton
        return self


class OperationDef(BaseModel):
    """Contract of one governed operation (YAML ``operations.<id>``).

    Raises:
        ValueError: On a duplicate ``(toolkit, method)`` pair in ``tools``.
    """

    group: str
    description: str
    skill: str | None = None
    tools: list[ToolGrant] = Field(default_factory=list)  # empty = knowledge-only operation

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def _unique_grants(self) -> "OperationDef":
        """Reject the same toolkit method granted twice by one operation."""
        # FILL IN: raise ValueError on a repeated (toolkit, method) — bounded by test_operation_def_rejects_duplicate_grant
        return self


class PrincipalDef(BaseModel):
    """Which entity represents the authenticated caller and how to find it."""

    entity: str
    user_field: str = "user_id"
    display_fields: list[str] = Field(default_factory=list)

    model_config = ConfigDict(extra="forbid")


class GovernanceDef(BaseModel):
    """Entities for policies, knowledge and optional group titles, plus operation groups.

    ``group_entity=None`` means titles fall back to the YAML group id. When set, its entity's
    ``key_field`` stores that id and ``group_title_field`` names the declared title property.
    """

    policy_entity: str
    knowledge_entity: str
    group_entity: str | None = None
    group_title_field: str = "title"
    principal: PrincipalDef | None = None
    groups: dict[str, str] = Field(default_factory=dict)  # group id -> description

    model_config = ConfigDict(extra="forbid")
```
**Why this shape**: fields and defaults are fixed by spec §2 Data Models; `Field(default_factory=...)`
replaces the skeleton's literal `{}` / `[]` defaults (same semantics, no shared mutable default).
Do not add fields; `extra="forbid"` is mandatory.

```python
# occurrences: 1 each (verified: grep -c 'class OntologyDefinition(BaseModel):' / 'class MergedOntology(BaseModel):' schema.py)
# OntologyDefinition (schema.py:421): add after `search_views: dict[str, SearchViewDef] = Field(default_factory=dict)`
#   — that line occurs twice in schema.py (once per class): edit the one inside OntologyDefinition (above
#   its `model_config = ConfigDict(extra="forbid")`), then the one inside MergedOntology (above `layers: list[str]`).
    operations: dict[str, OperationDef] = Field(default_factory=dict)
    governance: GovernanceDef | None = None
```
**Why**: both models carry the contract; update both class docstrings' `Args:` with the two fields.

### `packages/ai-parrot/src/parrot/knowledge/ontology/merger.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    def _merge_search_views(' merger.py)
# BEFORE — insert above `    def _merge_search_views(` (verified: merger.py:403); add OperationDef and
# GovernanceDef to the existing `from .schema import (` block (merger.py:16).
    def _merge_operations(
        self, result: dict[str, OperationDef], layer: dict[str, OperationDef], source: str
    ) -> None:
        """Merge a layer's operations into ``result``.

        A later layer replaces an operation of the same name whole; no field-level merge.

        Args:
            result: Accumulated operations, mutated in place.
            layer: Operations declared by the layer being merged.
            source: Layer name or path, for the debug log.
        """
        for name, operation in layer.items():
            if name in result:
                logger.debug("Operation '%s' replaced by layer %s", name, source)
            result[name] = operation.model_copy(deep=True)
```

```python
# occurrences: 1 (verified: grep -c '    def _validate_integrity(self, merged: MergedOntology) -> None:' merger.py)
# AFTER — append at the end of `_validate_integrity` (verified: merger.py:419), after the search_views loop:
        self._validate_governance(merged)

    def _validate_governance(self, merged: MergedOntology) -> None:
        """Cross-check ``governance`` and ``operations`` (FEAT-1007 M1).

        Raises:
            OntologyIntegrityError: On any rule below.
        """
        if merged.operations and merged.governance is None:
            raise OntologyIntegrityError("Ontology declares operations but no governance section")
        governance = merged.governance
        if governance is None:
            return
        entity_names = set(merged.entities)
        # FILL IN: policy_entity, knowledge_entity, group_entity (when set) and principal.entity
        #          (when set) must be keys of merged.entities — AC2
        # FILL IN: when group_entity is set, that entity must declare key_field and declare
        #          group_title_field among get_property_names() — AC41
        # FILL IN: every operation.group must be a key of governance.groups — AC2
        # FILL IN: shared-grant compatibility — group every ToolGrant across ALL merged operations by
        #          (toolkit, method); all grants in a group must have identical allowed_from,
        #          principal_argument, max_rows_argument and ordered guards; a guarded grant next to an
        #          unguarded one (no allowed_from/principal_argument/max_rows_argument/guards) is also
        #          incompatible. Raise naming the toolkit.method and both operations — AC40
```
**Why**: `_validate_governance` is a private helper (no new public symbol); the "is this grant
guarded" predicate must match the one TASK-6323 uses for the same rule — define it as a
module-level private function `_grant_signature(grant)` returning the comparable tuple, so the
rule is stated once.

### `packages/ai-parrot/tests/knowledge/ontology/test_operation_schema.py` (CREATE)
```python
"""FEAT-1007 M1: operation/governance schema, merge and integrity."""

from __future__ import annotations

import pytest

from parrot.knowledge.ontology.exceptions import OntologyIntegrityError
from parrot.knowledge.ontology.merger import OntologyMerger
from parrot.knowledge.ontology.schema import OntologyDefinition, OperationDef, ToolGrant


def _layer(name: str, **extra) -> OntologyDefinition:
    """Minimal layer with Policy/Knowledge/Chapter/Employee entities; extra fields merged in."""
    # FILL IN: entities with collection + key_field; Chapter declares a `title` property
    raise NotImplementedError


def test_tool_grant_rejects_argument_in_two_guards() -> None: ...           # FILL IN
def test_operation_def_rejects_duplicate_grant() -> None: ...                # FILL IN
def test_merge_operation_later_layer_replaces() -> None: ...                 # FILL IN: merge_definitions, merge (tmp YAML) and merge_with_overlay
def test_merge_rejects_unknown_group_or_entity() -> None: ...                # FILL IN: one case per dangling reference + operations without governance
def test_merge_rejects_incompatible_shared_grants() -> None: ...             # FILL IN: each guard-field mismatch, guarded/unguarded pair, overlay conflict
def test_ontology_without_operations_loads_unchanged() -> None: ...         # FILL IN: operations == {} and governance is None
```

### FILL IN checklist
- [ ] `ToolGrant._one_guard_per_argument` — duplicate argument detection; bounded by spec M1 skeleton
- [ ] `OperationDef._unique_grants` — duplicate (toolkit, method); bounded by test_operation_def_rejects_duplicate_grant
- [ ] three merger entry points thread `operations`/`governance`; bounded by AC1
- [ ] `_validate_governance` four rule groups; bounded by AC2, AC40, AC41
- [ ] six tests above with real bodies

---

## Acceptance Criteria

- [ ] AC1: a YAML with `governance` and `operations` parses into `MergedOntology`; one without them parses exactly as before.
- [ ] AC2: the merger rejects a dangling group or entity reference, and operations without governance.
- [ ] AC40 (merger half): incompatible shared grants fail at merge, including overlay and guarded/unguarded conflicts.
- [ ] AC41 (schema half): an undeclared `group_title_field` or a group entity without `key_field` fails integrity.
- [ ] Existing ontology merger/schema suites still pass.
- [ ] `ruff check` clean on the three files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/ontology/test_operation_schema.py -q`
- `pytest packages/ai-parrot/tests/knowledge/test_ontology_merger.py -q`
- `pytest packages/ai-parrot/tests/knowledge/test_ontology_schema.py -q`
- `pytest packages/ai-parrot/tests/knowledge/ontology/test_merger_overlay.py -q`

---

## Test Specification

See the CREATE block above; each test name comes from spec §4 (M1 rows).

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
9. **Close the task** with `parrot sdd task close TASK-6319 declarative-ontology-agent verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6319
- Feature: declarative-ontology-agent
- Implementation SHA: fedf2455dab8ac322587d5f2770e197f75c9f89c
- Closed at (UTC): 2026-12-10T23:57:20+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 190s · Tokens: 1230058 in / 15912 out |
