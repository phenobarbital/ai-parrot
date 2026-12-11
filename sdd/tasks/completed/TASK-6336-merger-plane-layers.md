# TASK-6336: Merger — plane layers and shared orchestration

**Feature**: FEAT-1008 — Planos de conocimiento para agentes ontológicos
**Spec**: `sdd/specs/ontology-knowledge-planes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6334
**Assigned-to**: unassigned

---

## Context

Spec Module 1 (§3) requires `planes` to survive every merge entry point and adds plane integrity rules.
The three entry points of `OntologyMerger` (`merge`, `merge_definitions`, `merge_with_overlay`) each repeat
the same accumulation loop and `MergedOntology(...)` construction (`merger.py:67-99`, `:114-146`, `:204-268`).
Instead of adding planes to three copies, this task replaces them with ONE private layer-application /
finalization path (spec review recommendation 7, AC29) and adds `_merge_planes` plus the new
`_validate_integrity` rules (AC2, AC3).

> **Cross-feature order.** FEAT-1007 changes `merger.py` at `_merge_search_views` (:403) and
> `_validate_integrity` (:419) — it adds the merge of `operations` / `governance`. That feature must be
> merged before this task runs. Re-read `merger.py` first: the shared path must carry **every** field
> FEAT-1007 added (and its validation), not only the fields listed below.
>
> **FEAT-1007 is merged (PR #2347); re-verified 2026-12-11.** Every `grep -c` anchor of the blueprint still counts 1;
> line numbers moved (`class OntologyMerger` :55, `merge` :80, `merge_definitions` :139, `merge_with_overlay` :190,
> `_merge_patterns` :430, `_merge_search_views` :470, `_validate_integrity` :486) — trust the anchor text. What it
> added, which resolves the three "FEAT-1007" FILL INs below:
> - `.schema` imports now also bring `GovernanceDef`, `OperationDef`, `ToolGrant`; a module function `_grant_signature`
>   sits above the class.
> - Each of the three loops accumulates `result_operations: dict[str, OperationDef] = {}` and
>   `result_governance: GovernanceDef | None = None`, and after `_merge_search_views(...)` runs
>   `self._merge_operations(result_operations, layer.operations, <label>)` then
>   `if layer.governance is not None: result_governance = layer.governance` (the last declaring layer wins).
>   `<label>` is `str(path)` in `merge` and the YAML loop of `merge_with_overlay`, `layer.name` in
>   `merge_definitions`, `overlay.name` for overlays — the same value `_apply_layer` receives as `label`.
> - `_merge_operations(self, result, layer, source: str)` (:453) lives between `_merge_patterns` and
>   `_merge_search_views`; keep it unchanged.
> - Every `MergedOntology(...)` passes `operations=result_operations, governance=result_governance`.
> - `_validate_integrity` now ends with `self._validate_governance(merged)`, and `_validate_governance` (:537) follows
>   it to the end of the file. Add the plane rules inside `_validate_integrity` (before or after that call), never
>   inside `_validate_governance`.
>
> So: `_MergeAccumulator` gains `operations: dict[str, OperationDef]` and `governance: GovernanceDef | None = None`;
> `_apply_layer` runs entities, relations, patterns, search views, operations, governance, then planes; `_finalize`
> passes `operations=` and `governance=`. FEAT-1007's merger tests
> (`packages/ai-parrot/tests/knowledge/ontology/test_operation_schema.py`) must stay green: add
> `pytest packages/ai-parrot/tests/knowledge/ontology/test_operation_schema.py -q` to your validation run.

---

## Scope

**Ladder**: R6 · reuses field merge helpers (`merger.py:278-416`) and consolidates accumulation/finalization (`:67-99`, `:114-146`, `:204-268`) · est. ~100 LOC (shared with TASK-6334)

- Add one private accumulator and two private methods (`_apply_layer`, `_finalize`) that every entry point uses;
  `_finalize` calls `_validate_integrity` and constructs `MergedOntology` once.
- Add `_merge_planes`: a later layer adds planes; redeclaring an earlier name raises `OntologyMergeError`.
- `_merge_patterns` carries `plane` when the later layer sets it.
- `_validate_integrity` raises `OntologyIntegrityError` for: >1 writable graph plane; two graph planes with
  the same precedence; a `plane_ref` property with no wiki/schema plane; a `TraversalPattern.plane` that is
  not a declared graph plane; a plane `collections` entry that is not an entity `collection` or relation
  `edge_collection`.
- Keep public signatures, provenance (`layers`), last-name rules, logging, the framework-overlay guard
  (it runs BEFORE applying each overlay, overlays only) and empty-overlay equivalence.

**NOT in scope**: new public methods; changing `OntologyParser`; changing `TenantOntologyManager`
(both `resolve` and `resolve_with_overlay` inherit planes through these entry points).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/ontology/merger.py` | MODIFY | Shared orchestration, `_merge_planes`, pattern plane, integrity rules |
| `packages/ai-parrot/tests/knowledge/ontology/test_plane_schema.py` | MODIFY | Plane merge and integrity tests |
| `packages/ai-parrot/tests/knowledge/test_ontology_merger.py` | MODIFY | Provenance regression for the shared path |
| `packages/ai-parrot/tests/knowledge/ontology/test_merger_overlay.py` | MODIFY | Overlay guard and empty-overlay equivalence with planes |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.knowledge.ontology.merger import OntologyMerger                     # merger.py:29
from parrot.knowledge.ontology.exceptions import (                              # exceptions.py
    OntologyMergeError, OntologyIntegrityError, FrameworkOverrideError,         # :8 :18 (FrameworkOverrideError imported by merger.py:12)
)
from parrot.knowledge.ontology.schema import (
    EntityDef, MergedOntology, OntologyDefinition, PlaneDef, PropertyDef, RelationDef, TraversalPattern,
)   # PlaneDef created by TASK-6334
# merger.py imports today (verified :7-23): logging; datetime, timezone; Path; FrameworkOverrideError,
#   OntologyIntegrityError, OntologyMergeError; OntologyParser; EntityDef, MergedOntology, OntologyDefinition,
#   RelationDef, SearchViewDef, TraversalPattern, merge_link_field
from dataclasses import dataclass, field  # stdlib — the private accumulator
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/ontology/merger.py
logger = logging.getLogger("Parrot.Ontology.Merger")
class OntologyMerger:                                                                    # :29
    def merge(self, yaml_paths: list[Path]) -> MergedOntology:                           # :54 — OntologyParser.load(path); label str(path); logs info
    def merge_definitions(self, definitions: list[OntologyDefinition]) -> MergedOntology:  # :106 — label layer.name; path Path(layer.name); no log
    def merge_with_overlay(self, yaml_paths: list[Path], overlay_defs: list[OntologyDefinition]) -> MergedOntology:  # :150
    #   framework keys from yaml_paths[0] (entities/relations/traversal_patterns), parse failure -> warning, guard off;
    #   YAML loop as merge(); then per overlay: FrameworkOverrideError guard BEFORE applying;
    #   overlay label overlay.name; last_name = overlay.name or last_name; logs its own info line
    #   MergedOntology(...) constructions today at :84, :136, :252
    def _merge_entities(self, target, source, source_path: Path) -> None
    def _merge_relations(self, target, source, entities, source_path: Path) -> None
    def _merge_patterns(self, target: dict[str, TraversalPattern], source: dict[str, TraversalPattern]) -> None  # :380
    def _merge_search_views(self, target, source) -> None                                # :403
    def _validate_integrity(self, merged: MergedOntology) -> None:                       # :419
# exceptions: OntologyMergeError(OntologyError) / OntologyIntegrityError(OntologyError) take a plain message.

# tests
# test_ontology_merger.py: fixtures base_ontology / domain_ontology / merger (:20, :70, :124); class TestMergedOntologyMetadata: (:327)
# test_merger_overlay.py: fixtures merger, base_yaml(tmp_path), base_yaml_paths (:14, :19, :55);
#   class TestMergeWithOverlayEmptyOverlay: (:60); class TestMergeWithOverlayFrameworkGuard: (:121)
```

### Does NOT Exist
- ~~`OntologyMerger._merge_planes`~~, ~~`_apply_layer`~~, ~~`_finalize`~~, ~~`_MergeAccumulator`~~ — created here (private)
- ~~a fourth merge loop~~ — the spec forbids adding one; all three entry points share one path
- ~~a framework guard for planes~~ — not needed: `_merge_planes` already rejects any redeclared plane name
- ~~`OntologyMerger.merge_planes`~~ (public) — no public symbol is added

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/ontology/merger.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/ontology/test_plane_schema.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/test_ontology_merger.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/ontology/test_merger_overlay.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/merger.py#OntologyMerger",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/merger.py#OntologyMerger.merge",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/merger.py#OntologyMerger.merge_definitions",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/merger.py#OntologyMerger.merge_with_overlay",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/merger.py#OntologyMerger._merge_patterns",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/merger.py#OntologyMerger._validate_integrity"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Parse errors of `merge(yaml_paths)` must still surface in path order (load each path inside the loop, as now).
- Keep the info log lines of `merge` and `merge_with_overlay` (counts and names unchanged).
- `merge_timestamp` is the only field allowed to differ between `merge(p)` and `merge_with_overlay(p, [])`.
- Plane precedence and writable checks apply to `kind == "graph"` planes only.
- `collections` validation: allowed names = `{e.collection for e in entities if e.collection} | {r.edge_collection for r in relations}`.

---

## Implementation Blueprint

### Steps (in order)
1. Add the private accumulator dataclass above `class OntologyMerger` — *why*: one state object shared by all entry points.
2. Add `_apply_layer` and `_finalize` methods; rewrite the three entry points on top of them — *why*: AC29, no fourth loop.
3. Add `_merge_planes` next to `_merge_search_views` and call it from `_apply_layer` — *why*: AC2.
4. Carry `plane` in `_merge_patterns` — *why*: a later layer may pin a pattern's plane.
5. Append the plane rules to `_validate_integrity` — *why*: AC3.
6. Write the tests — *why*: AC2, AC3, AC29 regressions.

### `packages/ai-parrot/src/parrot/knowledge/ontology/merger.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '^class OntologyMerger' merger.py)
# BEFORE — insert above `class OntologyMerger:` (verified: merger.py:29); add `from dataclasses import dataclass, field`
#   to the stdlib imports and `PlaneDef` to the `.schema` import block (:14-22).
@dataclass
class _MergeAccumulator:
    """Running state of one merge, shared by every public entry point."""

    entities: dict[str, EntityDef] = field(default_factory=dict)
    relations: dict[str, RelationDef] = field(default_factory=dict)
    patterns: dict[str, TraversalPattern] = field(default_factory=dict)
    search_views: dict[str, SearchViewDef] = field(default_factory=dict)
    planes: dict[str, PlaneDef] = field(default_factory=dict)
    layers: list[str] = field(default_factory=list)
    last_name: str = "unnamed"
    # FILL IN: one field per collection FEAT-1007 added to the merge (operations, governance, ...) — bounded by
    #   the merger.py you read after FEAT-1007 merged; omit nothing it accumulates.

# Inside OntologyMerger (place both methods after merge_with_overlay):
    def _apply_layer(self, acc: _MergeAccumulator, layer: OntologyDefinition, source_path: Path, label: str) -> None:
        """Apply one layer's content in the existing order: entities, relations, patterns, search views, planes."""
        acc.layers.append(label)
        self._merge_entities(acc.entities, layer.entities, source_path)
        self._merge_relations(acc.relations, layer.relations, acc.entities, source_path)
        self._merge_patterns(acc.patterns, layer.traversal_patterns)
        self._merge_search_views(acc.search_views, layer.search_views)
        self._merge_planes(acc.planes, layer.planes)
        # FILL IN: the FEAT-1007 merge calls, in the order FEAT-1007 placed them.

    def _finalize(self, acc: _MergeAccumulator) -> MergedOntology:
        """Construct the MergedOntology once and run the final integrity validation."""
        merged = MergedOntology(
            name=acc.last_name,
            version="1.0",
            entities=acc.entities,
            relations=acc.relations,
            traversal_patterns=acc.patterns,
            search_views=acc.search_views,
            planes=acc.planes,
            layers=acc.layers,
            merge_timestamp=datetime.now(timezone.utc),
            # FILL IN: the FEAT-1007 fields
        )
        self._validate_integrity(merged)
        return merged

# Rewrite the bodies (signatures and docstrings unchanged):
#   merge:              acc = _MergeAccumulator(); for path: layer = OntologyParser.load(path);
#                       self._apply_layer(acc, layer, path, str(path)); acc.last_name = layer.name;
#                       merged = self._finalize(acc); keep the logger.info(...) call; return merged
#   merge_definitions:  same with self._apply_layer(acc, layer, Path(layer.name), layer.name); acc.last_name = layer.name
#   merge_with_overlay: keep Step 1 (framework keys, warning on parse failure) verbatim; YAML loop as merge();
#                       per overlay: run the three FrameworkOverrideError checks FIRST (verbatim), then
#                       self._apply_layer(acc, overlay, Path(overlay.name), overlay.name);
#                       acc.last_name = overlay.name or acc.last_name; merged = self._finalize(acc); keep its log.
# FILL IN: the three rewritten bodies — bounded by AC29 and the existing merger/overlay tests staying green.
```

```python
# occurrences: 1 (verified: grep -c '    def _merge_search_views(' merger.py)
# BEFORE — insert above `    # ── Integrity validation ──` that follows _merge_search_views (verified: merger.py:403-417)
    def _merge_planes(self, target: dict[str, PlaneDef], source: dict[str, PlaneDef]) -> None:
        """A later layer adds planes. Redeclaring a name from an earlier layer raises OntologyMergeError."""
        for name, plane in source.items():
            if name in target:
                raise OntologyMergeError(
                    f"Plane '{name}' is already declared by an earlier layer; a layer may only add planes."
                )
            target[name] = plane.model_copy(deep=True)
```

```python
# occurrences: 1 (verified: grep -c '                if pattern.post_query is not None:' merger.py)
# AFTER — insert below the two lines `if pattern.post_query is not None:` / `existing.post_query = pattern.post_query`
#   inside _merge_patterns (verified: merger.py:396-397)
                if pattern.plane is not None:
                    existing.plane = pattern.plane
```

```python
# occurrences: 1 (verified: grep -c '    def _validate_integrity(self, merged: MergedOntology) -> None:' merger.py)
# APPEND at the end of _validate_integrity's body (after the search_views loop, verified: merger.py:452-466, end of file);
#   extend its docstring "Checks:" list with item 4 (planes).
        graph_planes = {name: p for name, p in merged.planes.items() if p.kind == "graph"}
        # FILL IN: writable count > 1 -> OntologyIntegrityError naming the planes;
        #   duplicate precedence among graph_planes -> OntologyIntegrityError naming both planes;
        #   any entity property with type == "plane_ref" while no plane has kind in ("wiki", "schema") -> error;
        #   any pattern.plane not in graph_planes -> error naming pattern and plane;
        #   any plane.collections entry outside entity collections | relation edge_collections -> error.
        #   Bounded by AC3 and test_merge_rejects_* below.
```

### `packages/ai-parrot/tests/knowledge/ontology/test_plane_schema.py` (MODIFY)
```python
# APPEND at the end of the file created by TASK-6334 (anchor: the last test function it defines).
from parrot.knowledge.ontology.exceptions import OntologyIntegrityError, OntologyMergeError
from parrot.knowledge.ontology.merger import OntologyMerger

# FILL IN: move these two imports up into the import block.

def test_merge_planes_later_layer_adds_and_cannot_redeclare() -> None: ...      # FILL IN — AC2
def test_planes_survive_all_merge_entry_points(tmp_path) -> None: ...          # FILL IN — merge (YAML in tmp_path),
                                                                                #   merge_definitions, merge_with_overlay
def test_merge_rejects_two_writable_or_equal_precedence() -> None: ...          # FILL IN — AC3
def test_merge_rejects_unknown_plane_reference() -> None: ...                   # FILL IN — pattern.plane unknown
def test_plane_ref_property_requires_page_plane() -> None: ...                  # FILL IN — rejected with no wiki/schema plane
def test_plane_collections_must_be_declared() -> None: ...                      # FILL IN
def test_later_layer_sets_pattern_plane() -> None: ...                          # FILL IN — _merge_patterns carries plane
```

### `packages/ai-parrot/tests/knowledge/test_ontology_merger.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'class TestMergedOntologyMetadata:' test_ontology_merger.py)
# BEFORE — insert above `class TestMergedOntologyMetadata:` (verified: test_ontology_merger.py:327)
class TestSharedMergePath:
    def test_shared_merge_preserves_provenance_and_last_name(self, merger, base_ontology, domain_ontology):
        # FILL IN: merge_definitions keeps layers == ["base", "field_services"], name == last layer,
        #   planes == {} with no planes declared, and integrity errors still raise from the final validation.
        ...
```

### `packages/ai-parrot/tests/knowledge/ontology/test_merger_overlay.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'class TestMergeWithOverlayFrameworkGuard:' test_merger_overlay.py)
# BEFORE — insert above `class TestMergeWithOverlayFrameworkGuard:` (verified: test_merger_overlay.py:121)
class TestMergeWithOverlayPlanes:
    def test_empty_overlay_equivalent_including_planes(self, merger, base_yaml_paths) -> None:
        # FILL IN: merge(p) and merge_with_overlay(p, []) agree on every field except merge_timestamp
        #   (model_dump(exclude={"merge_timestamp"})).
        ...

    def test_guard_runs_before_overlay_and_only_for_overlays(self, merger, base_yaml_paths) -> None:
        # FILL IN: an overlay redefining a framework entity raises FrameworkOverrideError and nothing of it is
        #   applied; a second YAML layer extending the same entity (extend: true) is still accepted by merge().
        ...
```

### FILL IN checklist
- [ ] `_MergeAccumulator` / `_apply_layer` / `_finalize` — FEAT-1007 fields included; bounded by AC29
- [ ] the three rewritten entry points — provenance, last-name rules, guard order, logs; bounded by AC29
- [ ] `_validate_integrity` plane rules — bounded by AC3
- [ ] every `...` test body above

---

## Acceptance Criteria

- [ ] AC2: a later layer adds a plane; redeclaring raises `OntologyMergeError`; planes survive all three entry points.
- [ ] AC3: two writable graph planes, equal precedences and dangling plane references are rejected.
- [ ] AC29: the three entry points share one layer-application/finalization path; provenance, ordering,
      final validation, framework overlay protection and no-plane behaviour are preserved.
- [ ] Every pre-existing test in `test_ontology_merger.py` and `test_merger_overlay.py` passes unchanged.
- [ ] `ruff check` passes on the touched files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/ontology/test_plane_schema.py -q`
- `pytest packages/ai-parrot/tests/knowledge/test_ontology_merger.py -q`
- `pytest packages/ai-parrot/tests/knowledge/ontology/test_merger_overlay.py -q`

---

## Test Specification

See the blueprint test blocks: seven plane merge/integrity tests in `test_plane_schema.py`,
`TestSharedMergePath` in `test_ontology_merger.py`, `TestMergeWithOverlayPlanes` in `test_merger_overlay.py`.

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
9. **Close the task** with `parrot sdd task close TASK-6336 ontology-knowledge-planes verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6336
- Feature: ontology-knowledge-planes
- Implementation SHA: c73c8b342ec0e45f5c4a06bde3e6ba4a49e8885b
- Closed at (UTC): 2026-12-11T15:28:08+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 299.2s · Tokens: 1626172/11810 |
