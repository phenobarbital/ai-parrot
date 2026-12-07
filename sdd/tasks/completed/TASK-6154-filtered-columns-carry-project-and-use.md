# TASK-6154: Filtered table views state each column's project and use rights

**Feature**: FEAT-978 — Schema graph — FEAT-938 review gaps: SQL subset, column rights, legacy origin, demo and search_path proof
**Spec**: `sdd/specs/schema-graph-runtime-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

**Discovered-from**: `issue:da8bcf2c5f6c`

---

## Context

`_filter_table` keeps a column when the caller may project or use it, then drops the grant, so a use-only column
looks projectable and the model learns the rule only from a `projection_denied` failure (`issue:da8bcf2c5f6c`
item 3). Implements spec §3 Module 2, rule **R-C1**.

---

## Scope

**Ladder**: R2 · reuses the existing per-column `model_copy` (`graph_retrieval.py:509`) · est. ~15 LOC

- `ColumnFact` gains `project: bool | None = None` and `use: bool | None = None`.
- `_filter_table` sets both from the caller's grant.
- The toolkit's `describe_table` docstring explains the two flags.
- Tests: extend `test_hidden_support_never_leaks`; add a stored-facts test and a docstring test.

**NOT in scope**: `ConnectionSpec` (TASK-6155 edits the same file afterwards); exposing `sample`; any change to
structural hashes, the store or the adapters.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py` | MODIFY | two `ColumnFact` fields |
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py` | MODIFY | `_filter_table` update dict |
| `packages/ai-parrot-tools/src/parrot_tools/graph_database.py` | MODIFY | `describe_table` docstring |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py` | MODIFY | extend one test, add one (mid-file) |
| `packages/ai-parrot-tools/tests/test_graph_database.py` | MODIFY | one test appended at end of file |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.knowledge.wiki.schema.graph_models import ColumnFact, ColumnGrant  # graph_models.py:92, :399
from parrot_tools.graph_database import GraphDatabaseToolkit                    # test_graph_database.py:8 (already imported)
```

### Existing Signatures to Use
```python
# graph_models.py
class ColumnFact(BaseModel):  # :92 — docstring :93 "Physical catalog facts; values are never sampled implicitly."
    model_config = ConfigDict(extra="forbid", frozen=True)
    ref: ColumnRef; data_type: str; nullable: bool; ordinal: int
    comment: str | None = None
    default: str | None = None   # :102 (only occurrence of this line in the file)
class ColumnGrant(BaseModel):  # :399 — project: bool = False; use: bool = False; sample: bool = False

# graph_retrieval.py
def _filter_table(table, grants: dict[ColumnRef, ColumnGrant], category_ids, *, preserve_prose, preserve_comment) -> TableNode  # :496
    # :509  update={"ordinal": ordinal} | ({} if grants[column.ref].project else {"comment": None, "default": None})

# parrot_tools/graph_database.py
class GraphDatabaseToolkit:  # :19
    async def describe_table(self, table_id: str) -> TableNode:  # :41
        """Describe the columns visible to the subject without sampling rows."""  # :42

# test_graph_retrieval.py
def _table(name, columns=..., description=..., connection_id=...) -> TableNode
def _access(tables, *, use_only: set[tuple[str, str]] | None = None) -> GraphAccess  # :156 — project=not only_use, use=True
async def _publish(store, snapshot) -> None
async def test_hidden_support_never_leaks(store)  # :216 — `use_only_column` assertions end at :254
# the next test starts at :262 (`async def test_ambiguous_connection_and_paths`)
```

### Does NOT Exist
- ~~`ColumnFact.project`, `ColumnFact.use`~~ — new in this task.
- ~~A rights wrapper type (`DescribedTable`, `ColumnRights`)~~ — rejected by the spec; do not add one.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-tools/src/parrot_tools/graph_database.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-tools/tests/test_graph_database.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py#ColumnFact",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#_filter_table",
    "sym:packages/ai-parrot-tools/src/parrot_tools/graph_database.py#GraphDatabaseToolkit.describe_table"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Do NOT append to the end of `test_graph_retrieval.py`: FEAT-976 (unmerged) appends there. Insert after
  `test_hidden_support_never_leaks` as below.
- Measured on `origin/dev`: adding the two fields and setting them in `_filter_table` changes no result in the
  schema, agent and toolkit suites.
- Stored snapshots must keep `None`: never set the flags outside `_filter_table`.

---

## Implementation Blueprint

### `graph_models.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '    default: str | None = None' graph_models.py → :102)
# AFTER — insert below that line (inside ColumnFact):
    project: bool | None = None
    use: bool | None = None
```
Docstring of `ColumnFact` (:93) becomes:
`"""Physical catalog facts; values are never sampled implicitly. project/use are the caller's rights in a filtered view and None in stored facts."""`
(wrap to 120 columns as a two-line docstring).

### `graph_retrieval.py` (MODIFY)
```python
# occurrences: 1 (verified: :509)
# REPLACE:
            update={"ordinal": ordinal} | ({} if grants[column.ref].project else {"comment": None, "default": None})
# WITH:
            update={"ordinal": ordinal, "project": grants[column.ref].project, "use": grants[column.ref].use}
            | ({} if grants[column.ref].project else {"comment": None, "default": None})
```

### `parrot_tools/graph_database.py` (MODIFY)
```python
# occurrences: 1 (verified: :42)
# REPLACE the one-line docstring with:
        """Describe the columns visible to the subject without sampling rows.

        Each column carries the subject's rights: ``project`` true means it may be returned in the SELECT list;
        ``use`` true means it may appear in WHERE, JOIN ON, GROUP BY and ORDER BY. Never select a column whose
        ``project`` is false, even when ``use`` is true.
        """
```

### `test_graph_retrieval.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '    assert use_only_column.default is None' → :254)
# AFTER — insert below that line:
    assert (use_only_column.project, use_only_column.use) == (False, True)
    projectable = next(column for column in described.columns if column.ref.path == ("id",))
    assert (projectable.project, projectable.use) == (True, True)
```
```python
# occurrences: 1 (verified: grep -cF 'async def test_ambiguous_connection_and_paths(store: SchemaStore) -> None:' → :262)
# BEFORE — insert above that line:
async def test_published_facts_carry_no_caller_rights(store: SchemaStore) -> None:
    """Caller rights exist only in filtered views; the stored snapshot keeps None."""
    table = _table("public_orders", columns=("id", "tenant_key"))
    await _publish(store, _snapshot((table,)))
    retriever = GraphRetriever(store, _limits())

    described = await retriever.describe(table.node_id, _access((table,)))
    stored = await store.read_graph("warehouse")

    # FILL IN: every described column has project is True and use is True;
    #          every column of stored.tables[0] has project is None and use is None — bounded by AC4
```
(Check `_snapshot`'s signature in this file before calling it; it takes the tables tuple first.)

### `packages/ai-parrot-tools/tests/test_graph_database.py` (MODIFY — append at end of file)
```python
def test_describe_table_docstring_explains_column_rights() -> None:
    """The model-facing description names both column rights."""
    doc = GraphDatabaseToolkit.describe_table.__doc__ or ""
    assert "project" in doc and "use" in doc
```

### FILL IN checklist
- [ ] `test_published_facts_carry_no_caller_rights` assertions — bounded by AC4.

---

## Acceptance Criteria

- [ ] `describe`, `retrieve` (search_tables) and `plan_join` contexts carry `project`/`use` per column from the caller's grant (spec AC4).
- [ ] Stored snapshots carry `None` for both; `sample` is not exposed.
- [ ] The `describe_table` docstring explains both flags.
- [ ] `ruff check` clean on the five files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_models.py packages/ai-parrot-tools/tests/test_graph_database.py packages/ai-parrot/tests/bots/database/test_graph_agent.py -q`

---

## Test Specification

```python
# test_graph_retrieval.py
# - test_hidden_support_never_leaks (existing; flags asserted)
# - test_published_facts_carry_no_caller_rights (new)
# packages/ai-parrot-tools/tests/test_graph_database.py
# - test_describe_table_docstring_explains_column_rights (new)
```

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug schema-graph-runtime-fixes --feature-id FEAT-978`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/schema-graph-runtime-fixes.json`
4. **Verify the Codebase Contract** before writing any code; update it first if anything moved
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that file
6. **Implement** from the Implementation Blueprint, completing every `# FILL IN:` marker
7. **Verify** all acceptance criteria — run the Validation Commands with `PYTHONPATH` set to every `packages/*/src` of the worktree
8. **Commit the code** — stage only the files this task lists
9. **Close the task** with `parrot sdd task close TASK-6154 schema-graph-runtime-fixes verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6154
- Feature: schema-graph-runtime-fixes
- Implementation SHA: 52261cb533faded44c68b67339c5d6f9fa86cb21
- Closed at (UTC): 2026-12-05T21:41:01+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 294.9s · Tokens: n/a |
