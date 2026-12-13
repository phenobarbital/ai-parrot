# TASK-6032: Provenance fields on TableNode and GraphContext

**Feature**: FEAT-962 — Schema graph — description provenance, taxonomy refresh and join alternatives
**Spec**: `sdd/specs/schema-graph-enrichment-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:970e8fd2ce95` `issue:cc0f01a75368` `issue:eb4768ce4848` `issue:87b90bafb803`

---

## Context

Spec §3 Module 1. Every other FEAT-962 task needs somewhere to store provenance: `TableNode` gets
per-description and per-category `Evidence`, and `GraphContext` gets the alternative join paths of an
ambiguous pair. The fields are additive with empty defaults so every stored snapshot keeps loading
(AC1).

---

## Scope

**Ladder**: R2 · reuses `Evidence` (graph_models.py:105), `TableNode` (:142), `GraphContext` (:470) · est. 30 LOC

- Add `TableNode.description_evidence: tuple[Evidence, ...] = ()`.
- Add `TableNode.category_evidence: dict[str, tuple[Evidence, ...]] = Field(default_factory=dict)` and
  reject a key that is not in `category_ids`.
- Add `GraphContext.alternatives: tuple[tuple[str, ...], ...] = ()` and reject: a non-empty value unless
  `status == "needs_clarification"`, an empty path, or a relation id not in `relations`.
- Write the three model tests listed in the spec §4 for M1.

**NOT in scope**: producing evidence (TASK-6033), the service (TASK-6034), retrieval behavior
(TASK-6035, TASK-6036), any change to `Evidence` itself, any store/schema change (payloads are JSON
validated by these models).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py` | MODIFY | 3 fields + validator clauses |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_models.py` | MODIFY | 3 tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
# graph_models.py already imports (verified: graph_models.py:3-14):
from pydantic import BaseModel, ConfigDict, Field, model_validator
# tests (verified: test_graph_models.py) import the module as `models`:
# from parrot.knowledge.wiki.schema import graph_models as models   (check the file header and reuse its form)
```

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py
class Evidence(BaseModel):  # line 105 — frozen; kind: Literal["catalog","name","type","constraint","comment","llm","human","sample"]
    source_refs: tuple[str, ...]; detail: str; model: str | None = None; prompt_digest: str | None = None
class TableNode(BaseModel):  # line 142 — model_config frozen, extra="forbid"
    category_ids: tuple[str, ...]  # line 157
    enrichment_state: str          # line 158 (last field)
    @model_validator(mode="after")
    def _validate_column_partitions(self) -> "TableNode":  # line 161; raises at line 171, then `return self`
class GraphContext(BaseModel):  # line 470
    status: Literal["ready", "needs_clarification", "empty"]  # line 482
    clarification: str | None  # line 483
    truncated: bool            # line 484
    def _validate_partition_and_copy_members(self) -> "GraphContext":  # line 487
        relation_id_set = set(relation_ids)  # line 523

# packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_models.py
def _table_node(table: str, *, connection_id: str = "warehouse", category_ids: tuple[str, ...] = (),
                facets: dict[str, dict[str, str]] | None = None) -> models.TableNode  # line 162
def _snapshot(*, tables, relations=(), categories=(), communities=(), failed_objects=None) -> models.GraphSnapshot  # line 209
def test_context_state_and_result_shapes() -> None  # line 434 — existing GraphContext shape test, keep passing
```

### Does NOT Exist

- ~~`TableNode.description_evidence`~~, ~~`TableNode.category_evidence`~~ — added by this task.
- ~~`GraphContext.alternatives`~~ — added by this task (the word only appears as local variables in
  `graph_enrichment.py:229`).
- ~~`TableNode.provenance`~~, ~~`TableNode.annotations`~~, ~~`TableNode.human`~~ — never use these names.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_models.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py#Evidence",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py#TableNode",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py#GraphContext"
  ]
}
```

---

## Implementation Notes

### Key Constraints

- Defaults are mandatory: old JSON payloads in `graph_tables` must validate unchanged (AC1).
- Keep the models frozen; `dict` fields already exist on `TableNode` (`facets`), so the pattern is fine.
- Do not add the new fields to any digest or signature function here; TASK-6033/6034 decide that.

---

## Implementation Blueprint

### Steps (in order)

1. Add the two `TableNode` fields after `enrichment_state` — *why*: trailing defaulted fields keep
   positional/JSON compatibility.
2. Add the category-evidence check inside `_validate_column_partitions`, before `return self` — *why*:
   evidence for an unassigned category would let retrieval leak a hidden category label.
3. Add `GraphContext.alternatives` after `truncated` and its validator clauses after
   `relation_id_set = set(relation_ids)` — *why*: the validator must reference context relations,
   exactly like `join_paths`.
4. Write the three tests and run the validation command.

### `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -c '    enrichment_state: str' graph_models.py)
# AFTER — insert below `    enrichment_state: str` (verified: graph_models.py:158)
    description_evidence: tuple[Evidence, ...] = ()
    category_evidence: dict[str, tuple[Evidence, ...]] = Field(default_factory=dict)
```

```python
# occurrences: 1 (verified: grep -c 'raise ValueError("Table node_id must be the canonical identity of its table.")' graph_models.py)
# AFTER — insert below that raise (verified: graph_models.py:171), at the `if` indentation (8 spaces)
        if any(category_id not in self.category_ids for category_id in self.category_evidence):
            raise ValueError("Category evidence must reference an assigned category.")
```

```python
# occurrences of `    truncated: bool`: 2 (verified: lines 484, 592) — disambiguate with the GraphContext context:
#     status: Literal["ready", "needs_clarification", "empty"]
#     clarification: str | None
#     truncated: bool            <- graph_models.py:484
# AFTER — insert below that line 484
    alternatives: tuple[tuple[str, ...], ...] = ()
```

```python
# occurrences: 1 (verified: grep -c '        relation_id_set = set(relation_ids)' graph_models.py)
# AFTER — insert below `        relation_id_set = set(relation_ids)` (verified: graph_models.py:523)
        if self.alternatives and self.status != "needs_clarification":
            raise ValueError("Join alternatives are only offered with a clarification.")
        if any(not path for path in self.alternatives):
            raise ValueError("Join alternatives cannot be empty paths.")
        if any(relation_id not in relation_id_set for path in self.alternatives for relation_id in path):
            raise ValueError("Context join alternatives must reference context relations.")
```

**Why this shape**: implements spec §2 Data Models verbatim. Messages follow the existing validator
style. Do not change any existing field, default or message.

### `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_models.py` (MODIFY)

```python
# APPEND at end of file


def test_table_node_loads_without_provenance_fields() -> None:
    """Payloads written before FEAT-962 validate with empty provenance."""
    node = _table_node("orders")
    payload = node.model_dump(mode="json")
    payload.pop("description_evidence")
    payload.pop("category_evidence")
    restored = models.TableNode.model_validate(payload)
    assert restored.description_evidence == ()
    assert restored.category_evidence == {}


def test_table_node_rejects_category_evidence_for_unassigned_category() -> None:
    """Evidence may only describe a category the table actually carries."""
    # FILL IN: build an Evidence(kind="name", source_refs=(node.node_id,), detail="...") and assert
    # model_copy-then-validate (TableNode.model_validate({...payload, "category_evidence": {"missing": [ev]}}))
    # raises ValueError matching "assigned category"; and that an assigned id validates — bounded by M1


def test_graph_context_alternatives_require_clarification_and_known_relations() -> None:
    """Alternatives need a clarification status, non-empty paths and context relations."""
    # FILL IN: reuse the construction pattern of test_context_state_and_result_shapes (line 434) to build
    # (a) status="ready" with alternatives -> ValueError, (b) needs_clarification with an unknown relation
    # id -> ValueError, (c) needs_clarification with a valid relation path -> validates — bounded by M1
```

**Why**: one test per new rule; reuse the file's builders instead of new fixtures.

### FILL IN checklist

- [ ] `test_table_node_rejects_category_evidence_for_unassigned_category` — invalid and valid case.
- [ ] `test_graph_context_alternatives_require_clarification_and_known_relations` — three cases.

---

## Acceptance Criteria

- [ ] Fields and validators exactly as the blueprint; existing tests in `test_graph_models.py` still pass.
- [ ] AC1 (spec): a payload without the new fields validates.
- [ ] `ruff check` clean on both files; `black --line-length 120` leaves them unchanged.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_models.py -q`

---

## Test Specification

See the blueprint test block: `test_table_node_loads_without_provenance_fields`,
`test_table_node_rejects_category_evidence_for_unassigned_category`,
`test_graph_context_alternatives_require_clarification_and_known_relations`.

---

## Agent Instructions

When you pick up this task:
1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug schema-graph-enrichment-fixes --feature-id FEAT-962`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — none
4. **Verify the Codebase Contract** before writing any code
5. **Update status** in `sdd/tasks/index/schema-graph-enrichment-fixes.json` → `"in-progress"`
6. **Implement** from the blueprint, completing every `# FILL IN:`
7. **Verify** — run the Validation Commands
8. **Commit the code** — stage only the files listed above
9. **Close the task** with `parrot sdd task close TASK-6032 schema-graph-enrichment-fixes verified`
10. **Fill in the Completion Note**, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6032
- Feature: schema-graph-enrichment-fixes
- Implementation SHA: 7a8917d9c80e0476448893ba1ef1417d245e2100
- Closed at (UTC): 2026-12-04T11:09:23+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| review | No corrections |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 246.8s · Tokens: n/a |
| validation | merge tier: 104 passed, exit 0 |
