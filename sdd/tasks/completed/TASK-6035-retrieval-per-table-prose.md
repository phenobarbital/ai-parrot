# TASK-6035: Retrieval — per-table prose visibility from description provenance

**Feature**: FEAT-962 — Schema graph — description provenance, taxonomy refresh and join alternatives
**Spec**: `sdd/specs/schema-graph-enrichment-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6032
**Assigned-to**: unassigned
**Discovered-from**: `issue:eb4768ce4848`

---

## Context

Spec §3 Module 4 (rule R-R1). `_build_view` keeps stored table prose only when the caller can project
every column of every table in the partition (`full_view`), because the prose had no support
references. With `TableNode.description_evidence` (TASK-6032) the decision can be made per table: keep
the stored description when every support reference is visible to the caller.

---

## Scope

**Ladder**: R2 · reuses `_support_refs` (graph_retrieval.py:304), `_depends_on_hidden` (:325), `_filter_table` (:334) · est. 25 LOC

- In `_build_view`, compute `preserve_prose` per table: `full_view` OR (non-empty
  `description_evidence`, no `sample`/`comment` kind, and `not _depends_on_hidden(...)`).
- Split `_filter_table`'s single flag: the table `comment` keeps the full-view rule; the description
  follows the per-table rule.
- Sanitize `description_evidence` and `category_evidence` like relation evidence (detail replaced,
  `model`/`prompt_digest` cleared); clear `description_evidence` when the deterministic visible prose is
  used; keep only `category_evidence` keys for visible categories.
- Write the two M4 tests of spec §4.

**NOT in scope**: join alternatives (TASK-6036 — also edits this file, after this task), ranking/FTS
(spec Decision `retrieval-ranks-filtered-view`: no FTS), enrichment (TASK-6033).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py` | MODIFY | per-table prose in `_build_view`/`_filter_table` |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py` | MODIFY | 2 tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
# graph_retrieval.py already imports Evidence, TableNode, ColumnGrant, ColumnRef, ... from graph_models
# (verified: graph_retrieval.py:14-33). No new import is needed.
```

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py
def _build_view(snapshot: GraphSnapshot, access: GraphAccess) -> _View  # line 246
    #   support, hidden = _support_refs(snapshot, grants)              # line 259
    #   # Stored prose carries no provenance ...                        # line 266
    #   full_view = all(...)                                            # line 267-271
    #   tables = {table.node_id: _filter_table(table, grants[table.node_id], frozenset(categories), preserve_prose=full_view) ...}  # line 272-276
    #   evidence sanitization pattern for relations                     # line 292-298
def _support_refs(snapshot, grants) -> tuple[set[str], set[str]]  # line 304
def _depends_on_hidden(evidence: tuple[Evidence, ...], support: set[str], hidden: set[str]) -> bool  # line 325
def _filter_table(table, grants, category_ids, *, preserve_prose: bool) -> TableNode  # line 334
    #   "comment": table.comment if preserve_prose else None,                                   # line 360
    #   "description": table.description if preserve_prose else _visible_description(table, columns),  # line 361
    #   "category_ids": tuple(item for item in table.category_ids if item in category_ids),    # line 362
def _visible_description(table: TableNode, columns: Iterable[ColumnFact]) -> str  # line 367

# packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py
def _table(name, *, connection_id="warehouse", columns=("id",), description=None) -> TableNode  # line 53
def _snapshot(tables, relations=(), communities=(), *, revision=1) -> GraphSnapshot  # line 133
def _access(tables, *, use_only=None) -> GraphAccess  # line 155 — grants exactly the supplied tables/columns
store fixture  # line 174;  async def _publish(store, snapshot)  # line 180
async def test_hidden_support_never_leaks(store)  # line 215 — existing leak test; must keep passing
```

### Does NOT Exist

- ~~`TableNode.comment_evidence`~~ — the table comment has no provenance; it keeps the full-view rule.
- ~~`GraphAccess.full_view`~~ — `full_view` is a local in `_build_view`.
- ~~`search_fts` in graph_retrieval~~ — never call it (spec Decision `retrieval-ranks-filtered-view`).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#_build_view",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#_filter_table",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#_depends_on_hidden",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#_support_refs",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py#TableNode"
  ]
}
```

---

## Implementation Notes

### Key Constraints

- Fail closed: a table with empty `description_evidence` (every snapshot written before FEAT-962) keeps
  the old full-view rule exactly.
- `comment`-kind evidence means the prose may paraphrase a table comment that can name other objects
  (spec §7 Known Shortcuts) — never preserved for partial callers.
- Do not change `_score` or ranking.

---

## Implementation Blueprint

### Steps (in order)

1. Add `_prose_supported` next to `_depends_on_hidden` — *why*: one testable predicate for R-R1.
2. Change the `tables = {...}` comprehension in `_build_view` to pass both flags — *why*: per table.
3. Add the `preserve_comment` keyword to `_filter_table` and sanitize/clear evidence — *why*: the comment
   keeps the partition rule; evidence must not leak model, prompt digest or detail text.
4. Write the two tests; run the validation commands.

### `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -c 'def _filter_table(' graph_retrieval.py)
# BEFORE — insert above `def _filter_table(` (verified: graph_retrieval.py:334)
def _prose_supported(table: TableNode, support: set[str], hidden: set[str]) -> bool:
    """Whether every support reference of a table's stored description is visible to the caller."""
    evidence = table.description_evidence
    return (
        bool(evidence)
        and all(item.kind not in {"sample", "comment"} for item in evidence)
        and not _depends_on_hidden(evidence, support, hidden)
    )


```

```python
# occurrences: 1 (verified: grep -c 'preserve_prose=full_view)' graph_retrieval.py)
# REPLACE the comprehension at graph_retrieval.py:272-276 with:
    tables = {
        table.node_id: _filter_table(
            table,
            grants[table.node_id],
            frozenset(categories),
            preserve_prose=full_view or _prose_supported(table, support, hidden),
            preserve_comment=full_view,
        )
        for table in snapshot.tables
        if table.node_id in grants
    }
# and update the comment at line 266 to: "# Stored prose without provenance may summarize any table of the partition."
```

```python
# _filter_table (line 334): add keyword-only `preserve_comment: bool` after `preserve_prose: bool`, then:
# REPLACE line 360:
            "comment": table.comment if preserve_comment else None,
# AFTER line 362 (`"category_ids": ...`) add:
            "description_evidence": _sanitized(table.description_evidence) if preserve_prose else (),
            "category_evidence": {
                key: _sanitized(value) for key, value in sorted(table.category_evidence.items()) if key in category_ids
            },

# and add above `def _filter_table(` (below `_prose_supported`):
def _sanitized(evidence: tuple[Evidence, ...]) -> tuple[Evidence, ...]:
    """Strip detail text, model and prompt digest from evidence shown to a caller."""
    # FILL IN: same transformation as the relation evidence at lines 292-298 (detail ->
    # f"Visible {item.kind} metadata support.", model None, prompt_digest None, drop kind "sample") — bounded by R-R1
```

**Why this shape**: R-R1 verbatim; keeping the comment on the old flag avoids widening exposure of physical
comments, which have no support references.

### `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py` (MODIFY)

```python
# APPEND at end of file — FILL IN the two M4 tests of spec §4 (names verbatim):
#   test_partial_caller_keeps_supported_prose
#     two tables; table A's description has description_evidence=(Evidence(kind="llm", source_refs=(A.node_id,
#     *A column ids), detail="prompt=enrichment-v3", model="m", prompt_digest="d"),); grant all of A's columns
#     but nothing of B -> retrieved A keeps the stored description; its evidence has model/prompt_digest None.
#   test_partial_caller_falls_back_when_support_hidden_or_comment_derived
#     (a) a support ref naming B's column (hidden) -> "Visible table ..." prose and empty description_evidence;
#     (b) evidence containing kind "comment" -> fallback; (c) table comment still None for the partial caller.
# Build tables with _table(..., description="...") then model_copy(update={"description_evidence": ...}).
# — bounded by AC8
```

### FILL IN checklist

- [ ] `_sanitized`.
- [ ] Two tests.

---

## Acceptance Criteria

- [ ] Spec AC8 holds, covered by the two tests.
- [ ] Existing tests in `test_graph_retrieval.py` (notably `test_hidden_support_never_leaks`) pass unchanged.
- [ ] `ruff check` clean; `black --line-length 120` unchanged.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py -q`

---

## Test Specification

The two M4 tests of spec §4 in `test_graph_retrieval.py`, using `_table`, `_snapshot`, `_access`,
`_publish` and the `store` fixture.

---

## Agent Instructions

When you pick up this task:
1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug schema-graph-enrichment-fixes --feature-id FEAT-962`)
2. **Read the spec** (§3 Module 4)
3. **Check dependencies** — TASK-6032 must be `done`
4. **Verify the Codebase Contract** before writing any code
5. **Update status** in `sdd/tasks/index/schema-graph-enrichment-fixes.json` → `"in-progress"`
6. **Implement** from the blueprint, completing every `# FILL IN:`
7. **Verify** — run the Validation Commands
8. **Commit the code** — stage only the files listed above
9. **Close the task** with `parrot sdd task close TASK-6035 schema-graph-enrichment-fixes verified`
10. **Fill in the Completion Note**, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6035
- Feature: schema-graph-enrichment-fixes
- Implementation SHA: 6b96286d45821b37116fb8cc30c21df9b0c33922
- Closed at (UTC): 2026-12-04T11:24:37+00:00
- Fix commits: 6b96286d45821b37116fb8cc30c21df9b0c33922

| Metric | Value |
|---|---|
| validation_refs | 2 |
| fix_commits | 1 |
| review | Fixed: category_evidence exposed hidden column ids to partial callers (blueprint gap, no model feedback) |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 282.5s · Tokens: n/a |
| validation | merge tier green after review fix |
