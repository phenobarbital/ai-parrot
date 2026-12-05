# TASK-6137: annotate_table — restore the encode_column_id import and validate author and paragraphs

**Feature**: FEAT-976 — Schema graph — FEAT-962 follow-ups: annotation path, category support, table-cap alternatives
**Spec**: `sdd/specs/schema-graph-enrichment-fixes-2.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

**Discovered-from**: `issue:fce3580dcceb`
**Discovered-from**: `issue:c3652c8e1cec`
**Discovered-from**: `issue:3803d4472b92`

---

## Context

`DatabaseGraphService.annotate_table` is broken on `dev`: it calls `encode_column_id`
(`graph_service.py:157`, `:161`) but the module does not import it (merge `96c20d54a4` of FEAT-961 and
FEAT-962). Every call that passes the first checks raises `NameError`, so both `annotate_table` tests of
`test_graph_runtime.py` are red, and the `support_refs=()` guard (`:163`, issue `c3652c8e1cec`) is never reached.
The same method also collapses a multi-paragraph description instead of rejecting it and records `author`
unchecked (issue `3803d4472b92`, item 1). Implements spec §3 Module 1, rules **R-S1** and **R-S2**
(R-S3 is TASK-6140).

---

## Scope

**Ladder**: R2 · reuses `encode_column_id` (`graph_models.py:668`) · est. ~30 LOC (shared with TASK-6140)

- Add `encode_column_id` to the `graph_models` import block of `graph_service.py` (R-S1).
- Add the private module constant `_MAX_AUTHOR_CHARS = 64` and validate `author` in `annotate_table`:
  stripped, non-empty, at most 64 characters, `isprintable()`; record the stripped author in the evidence detail.
- Reject a description that contains a blank (whitespace-only) line between paragraphs; keep collapsing single
  line breaks inside one paragraph.
- Update the `annotate_table` docstring with the author and paragraph rules.
- Extend `test_annotate_table_rejects_invalid_input` and add
  `test_annotate_table_collapses_one_paragraph_and_strips_author`.

**NOT in scope**: renaming `_MAX_DESCRIPTION_CHARS` / `_snapshot_digest` or replacing
`DatabaseGraphService._enrichment_current` (TASK-6140); any `graph_enrichment.py` or `graph_retrieval.py`
change (TASK-6138, TASK-6139); changing `annotate_table`'s signature.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py` | MODIFY | import fix, `_MAX_AUTHOR_CHARS`, author/paragraph validation, docstring |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py` | MODIFY | extend the invalid-input test, add one test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.knowledge.wiki.schema.graph_models import encode_column_id  # verified: graph_models.py:668 (def)
# graph_service.py already imports from graph_models (block :14-27): Evidence, GraphError, TableNode, decode_table_id, ...
# graph_service.py already imports _MAX_DESCRIPTION_CHARS from graph_enrichment (:9) — keep using it here.
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py
class DatabaseGraphService:  # :31
    async def annotate_table(  # :99
        self, connection_id: str, table_id: str, *, author: str, description: str | None = None,
        category_ids: tuple[str, ...] | None = None, support_refs: tuple[str, ...] | None = None,
    ) -> RefreshReport:
        # :138-140 table lookup → GraphError("invalid_request", "The table is not in the published graph.")
        # :141 if description is None and not category_ids: → GraphError("invalid_request", ...)
        # :144-148 normalized_description block (collapses whitespace, length check)
        # :157 allowed_refs.update(encode_column_id(...))   ← NameError today
        # :163 if not refs or any(reference not in allowed_refs ...)  ← rejects support_refs=()
        # :166-170 Evidence(kind="human", source_refs=tuple(sorted(refs)), detail=f"host annotation by {author}")

# packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py
def encode_column_id(ref: ColumnRef) -> str  # :668 — returns "column:v2:<urlsafe b64>"
class GraphError(Exception)  # code attribute, used as GraphError("invalid_request", "<message>")

# packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py
def _table(name: str, columns: tuple[str, ...], *, structural_hash: str | None = None) -> TableNode  # :75
def _snapshot(...) -> GraphSnapshot  # :159
def _connection() -> ConnectionSpec  # :63 — connection_id "warehouse"
def _limits(**overrides: int) -> GraphLimits  # :43
class _Enricher  # :222 — taxonomy (SimpleNamespace), calls, client=None, model=None
async def _publish(store: SchemaStore, snapshot: GraphSnapshot) -> None  # :313
async def test_annotate_table_publishes_human_evidence(store)  # :979
async def test_annotate_table_rejects_invalid_input(store)  # :1011 — loop at :1036-1041
```

### Does NOT Exist
- ~~`encode_column_id` imported in `graph_service.py`~~ — only its two calls exist (`:157`, `:161`); this task adds the import.
- ~~`_MAX_AUTHOR_CHARS`~~ — new in this task.
- ~~`MAX_DESCRIPTION_CHARS` (public)~~ — introduced by TASK-6140; use `_MAX_DESCRIPTION_CHARS` here.
- ~~An `author` length/format check anywhere in the schema package~~ — none exists today.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py#DatabaseGraphService.annotate_table",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py#encode_column_id"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Error messages never echo the description or the author (FEAT-962 R-S3); keep the existing message strings.
- Validate the author before the `description is None and not category_ids` check, after the table lookup.
- Keep the existing whitespace collapse for a single paragraph: the published-evidence test expects
  `"  Host maintained orders.  "` → `"Host maintained orders."`.
- Line length 120; `self.logger` is not needed here.

### References in Codebase
- `graph_service.py:99-200` — the method being changed.
- `test_graph_runtime.py:979-1041` — the two tests that are red today.

---

## Implementation Blueprint

### Steps (in order)
1. Add the import — *why*: the two existing calls need it; this alone turns both red tests green.
2. Add `_MAX_AUTHOR_CHARS` and the author check — *why*: R-S2, the author ends up in stored evidence.
3. Replace the description block with the paragraph-aware version — *why*: the contract says "single paragraph".
4. Use the stripped author in the evidence detail and update the docstring — *why*: AC2.
5. Extend the tests, then run the Validation Commands.

### `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '    decode_table_id,' graph_service.py)
# AFTER — insert below `    decode_table_id,` (verified: graph_service.py:26)
    encode_column_id,
```
```python
# occurrences: 1 (verified: grep -cF 'from parrot.knowledge.wiki.schema.store import SchemaStore' graph_service.py)
# AFTER — insert below `from parrot.knowledge.wiki.schema.store import SchemaStore` (verified: graph_service.py:28)

_MAX_AUTHOR_CHARS = 64
```
```python
# occurrences: 1 (verified: grep -cF '        if description is None and not category_ids:' graph_service.py)
# BEFORE — insert above `        if description is None and not category_ids:` (verified: graph_service.py:141)
        author_label = author.strip()
        if not author_label or len(author_label) > _MAX_AUTHOR_CHARS or not author_label.isprintable():
            raise GraphError("invalid_request", "The author is invalid.")
```
```python
# occurrences: 1 (verified: grep -cF '            normalized_description = " ".join(description.split())' graph_service.py)
# REPLACE lines :144-148 (the whole `normalized_description = None` / `if description is not None:` block) with:
        normalized_description = None
        if description is not None:
            # A blank line separates paragraphs; the contract accepts exactly one paragraph.
            multi_paragraph = any(not line.strip() for line in description.strip().splitlines())
            normalized_description = " ".join(description.split())
            if (
                not normalized_description
                or multi_paragraph
                or len(normalized_description) > _MAX_DESCRIPTION_CHARS
            ):
                raise GraphError("invalid_request", "The description is invalid.")
```
```python
# occurrences: 1 (verified: grep -cF '            detail=f"host annotation by {author}",' graph_service.py)
# REPLACE `            detail=f"host annotation by {author}",` (verified: graph_service.py:169) with:
            detail=f"host annotation by {author_label}",
```
**Why**: the import fixes the merge regression; the checks implement R-S2 exactly. `description.strip().splitlines()`
has non-empty first and last lines, so any whitespace-only line inside it is a paragraph break.
Docstring (`:110-124`): in the summary paragraph add "that the author is 1–64 printable characters after
stripping" and change "a non-empty single paragraph" to "a non-empty single paragraph (no blank line)"; the
`author:` Args line becomes "Host-side author label (stripped, 1–64 printable characters) recorded in the human
evidence detail."

### `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '        {"table_id": table.node_id, "description": "Known description.", "support_refs": ()},' test_graph_runtime.py)
# AFTER — insert below that line (verified: test_graph_runtime.py:1034), inside the `invalid` tuple:
        {"table_id": table.node_id, "description": "First paragraph.\n\nSecond paragraph."},
        {"table_id": table.node_id, "description": "Known description.", "author": ""},
        {"table_id": table.node_id, "description": "Known description.", "author": "   "},
        {"table_id": table.node_id, "description": "Known description.", "author": "a" * 65},
        {"table_id": table.node_id, "description": "Known description.", "author": "oper\nator"},
```
```python
# occurrences: 1 (verified: grep -cF 'await service.annotate_table("warehouse", author="operator", **request)' test_graph_runtime.py)
# REPLACE that line (verified: test_graph_runtime.py:1038) with:
            await service.annotate_table("warehouse", **{"author": "operator", **request})
```
```python
# AFTER the end of test_annotate_table_rejects_invalid_input (its last line is
# `        assert (await store.read_graph("warehouse")).revision == 1` at :1041 — that text occurs twice in the
# file (:368, :1041); attach below the :1041 one, which is followed by the next test or end of file)


async def test_annotate_table_collapses_one_paragraph_and_strips_author(store: SchemaStore) -> None:
    """Single line breaks inside one paragraph collapse, and the recorded author is stripped."""
    table = _table("orders", ("id", "customer_id"))
    await _publish(store, _snapshot((table,)))
    service = DatabaseGraphService(store, (_connection(),), _limits(), _Enricher())  # type: ignore[arg-type]

    await service.annotate_table(
        "warehouse", table.node_id, author="  operator  ", description="Host maintained\norders."
    )

    annotated = await store.read_graph("warehouse")
    # FILL IN: assert description == "Host maintained orders." and
    #          description_evidence[0].detail == "host annotation by operator" — bounded by AC2
```
**Why**: the `invalid` loop must accept per-case authors, so the default author moves into the dict merge.
The new test proves the positive side of R-S2 (collapse kept, author stripped).

### FILL IN checklist
- [ ] `graph_service.py` docstring — wording per the note above; bounded by R-S2.
- [ ] `test_annotate_table_collapses_one_paragraph_and_strips_author` — the two assertions; bounded by AC2.

---

## Acceptance Criteria

- [ ] `encode_column_id` is imported; `test_annotate_table_publishes_human_evidence` passes (spec AC1).
- [ ] `support_refs=()`, a two-paragraph description, an empty/whitespace/65-character author and an author with
      a line break each raise `GraphError("invalid_request")`, publish nothing, and echo neither value (AC1, AC2).
- [ ] A single-paragraph description with line breaks is collapsed; the evidence detail carries the stripped author (AC2).
- [ ] `ruff check packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py` is clean.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py
# - test_annotate_table_publishes_human_evidence (existing; must pass again)
# - test_annotate_table_rejects_invalid_input (existing; five new cases, per-case author)
# - test_annotate_table_collapses_one_paragraph_and_strips_author (new)
```

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug schema-graph-enrichment-fixes-2 --feature-id FEAT-976`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/schema-graph-enrichment-fixes-2.json`
4. **Verify the Codebase Contract** before writing any code; update it first if anything moved
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that file
6. **Implement** from the Implementation Blueprint, completing every `# FILL IN:` marker
7. **Verify** all acceptance criteria — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the files this task lists
9. **Close the task** with `parrot sdd task close TASK-6137 schema-graph-enrichment-fixes-2 verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6137
- Feature: schema-graph-enrichment-fixes-2
- Implementation SHA: 09be257b7aa9c2bceedfb71f172c51a75ac268e5
- Closed at (UTC): 2026-12-05T13:25:04+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 251.8s · Tokens: n/a |
