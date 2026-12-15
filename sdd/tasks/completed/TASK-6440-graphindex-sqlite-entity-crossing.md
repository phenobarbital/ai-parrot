# TASK-6440: Exhaustive entity crossing on SQLite

**Feature**: FEAT-1022 — GraphIndex: source-dated versions, queryable attributes, working vectors and entity crossing
**Spec**: `sdd/specs/graphindex-attributes-temporal-crossing.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6439
**Assigned-to**: unassigned

---

## Context

The same request must give the same answer on both backends. Implements the crossing part of spec §3 Module 7 (G5).

---

## Scope

**Ladder**: R7 · reuses `json_each` of SQLite and `_row_to_node` (`knowledge/graphindex/persist_sqlite.py:527`); `SQLitePersistence.find_by_entities` does not exist · part of the 150 LOC of Module 7

- `_attribute_condition` at module level and `find_by_entities` in the class.
- Connect `CROSSING_CASES`, and add one test for booleans and nested objects.

**NOT in scope**: indexes on JSON attributes (spec §7 Known Shortcuts).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_sqlite.py` | MODIFY | `find_by_entities` and `_attribute_condition` |
| `packages/ai-parrot/tests/knowledge/graphindex/test_graph_backends.py` | MODIFY | connect `CROSSING_CASES` |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: verified against `dev` @ `4bf2afef54`. Use these imports, names and signatures verbatim. Anything not
> listed here must be checked with `grep` or `read` before use. Lines in files that an earlier task of this feature also
> edits may have moved: search the quoted text, not the number.

### Verified Imports
```python
import re                                                                  # new in persist_sqlite.py
from parrot.knowledge.graphindex.crossing import (                         # from TASK-6430
    AttributeValue, EntityHit, EntityPage, EntityQuery, decode_cursor, encode_cursor,
)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/graphindex/persist_sqlite.py
def _db_path(self, ctx) -> Path: ...                                        # :162
def _connect(self, ctx) -> AsyncIterator[aiosqlite.Connection]: ...         # :174 — creates the file when it is missing
def _row_to_node(row) -> Optional[UniversalNode]: ...                       # :527
def _utc_text(date: datetime) -> str: ...                                   # from TASK-6439
```

### Does NOT Exist
- ~~a `REGEXP` or `LIKE` search for the text condition~~ — use `nodes_fts MATCH`.
- ~~`EntityQuery.attributes` with any name~~ — `AttributeName` (TASK-6430) only allows letters, digits, `_`, `.` and `-`, so the
  name fits inside a quoted JSON path.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/graphindex/persist_sqlite.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/graphindex/test_graph_backends.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/persist_sqlite.py#SQLitePersistence._row_to_node",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/persist_sqlite.py#SQLitePersistence._connect",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/persist_sqlite.py#SQLitePersistence._db_path"
  ]
}
```

---

## Implementation Notes

- `_connect` creates the database, so check `_db_path(ctx).exists()` first: a question must not create a tenant.
- `json_each` gives 1 for `true`. Without the test of the type, `{"read": 1}` would match `true`.
- `json_each` over an object iterates its members: `{"a": {"b": "x"}}` must not match `{"a": "x"}`.
- Each word of the text is quoted, so `AND`, `OR`, `*` and `"` of the request are never operators of FTS5. The default
  tokenizer already removes accents.
- `BEGIN` gives one snapshot for the count and the page.

---

## Implementation Blueprint

> **CRITICAL — Executor-ready starting point.** Write each block to its declared path nearly verbatim, then complete
> every `# FILL IN:` marker. Never change a signature, class name or file path the blueprint fixes.

### Steps (in order)
1. The module helper, then the method.
2. Connect the cases.

### `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_sqlite.py` (MODIFY)
```python
# BEFORE `class SQLitePersistence:` (:139, occurrences: 1) insert:
#: Date of the rows written before source dates existed.
_NO_DATE = datetime.min.replace(tzinfo=timezone.utc)


def _attribute_condition(column: str, name: str, value: AttributeValue) -> tuple[str, list[Any]]:
    """SQL and parameters for "a scalar equal to ``value``, or a list that contains it".

    ``json_each`` gives 1 for ``true``, so booleans are compared by type; the members of an object never match.
    """
    path = f'$."{name}"'
    if isinstance(value, bool):
        match, bound = "type = ?", ["true" if value else "false"]
    else:
        match, bound = "type NOT IN ('true', 'false') AND value = ?", [value]
    clause = f"(json_type({column}, ?) <> 'object'" f" AND EXISTS (SELECT 1 FROM json_each({column}, ?) WHERE {match}))"
    return clause, [path, path, *bound]

# BEFORE the comment block that contains `# Agent write path` (occurrences: 1) insert:
    async def find_by_entities(self, ctx: TenantContext, query: EntityQuery) -> EntityPage:
        """Return the nodes that satisfy every part of ``query``, newest first, with the exact total.

        Args:
            ctx: Tenant context. An unknown tenant reads as an empty page.
            query: The validated request. Every value travels as a parameter, attribute names included.

        Raises:
            ValueError: When ``query.cursor`` is not valid.
        """
        after = decode_cursor(query.cursor) if query.cursor else None
        if not self._db_path(ctx).exists():
            return EntityPage(total=0)

        date = f"coalesce(n.valid_from, '{_utc_text(_NO_DATE)}')"
        where: list[str] = ["1"]
        params: list[Any] = []
        for condition in query.entities:
            ids = orjson.dumps(condition.any_of).decode()
            extra, values = "", []
            if condition.relation:
                extra, values = " AND e.kind = ?", [condition.relation.value]
            for name, value in condition.attributes.items():
                clause, bound = _attribute_condition("e.domain_tags", name, value)
                extra, values = f"{extra} AND {clause}", [*values, *bound]
            where.append(
                "n.node_id IN ("
                f"SELECT e.source_id FROM edges e WHERE e.target_id IN (SELECT value FROM json_each(?)){extra}"
                f" UNION SELECT e.target_id FROM edges e WHERE e.source_id IN (SELECT value FROM json_each(?)){extra})"
            )
            params += [ids, *values, ids, *values]
        for name, value in query.attributes.items():
            clause, bound = _attribute_condition("n.domain_tags", name, value)
            where.append(clause)
            params += bound
        if query.text:
            words = re.findall(r"\w+", query.text)
            where.append("n.node_id IN (SELECT node_id FROM nodes_fts WHERE nodes_fts MATCH ?)" if words else "0")
            params += [" AND ".join(f'"{word}"' for word in words)] if words else []
        for operator, limit in ((">=", query.since), ("<", query.until)):
            if limit:
                where.append(f"{date} {operator} ?")
                params.append(_utc_text(limit))
        matches = f"FROM nodes n WHERE {' AND '.join(where)}"
        page, page_params = (
            ("", []) if after is None else (f" AND ({date}, n.node_id) < (?, ?)", [_utc_text(after[0]), after[1]])
        )

        async with self._connect(ctx) as conn:
            await conn.execute("BEGIN")  # one snapshot for the total and the page
            async with conn.execute(f"SELECT count(*) {matches}", params) as cur:
                total = (await cur.fetchone())[0]
            async with conn.execute(
                f"SELECT n.*, {date} AS date {matches}{page} ORDER BY date DESC, n.node_id DESC LIMIT ?",
                [*params, *page_params, query.limit + 1],
            ) as cur:
                rows = list(await cur.fetchall())
        more, rows = len(rows) > query.limit, rows[: query.limit]
        hits = [
            EntityHit(node=node, date=datetime.fromisoformat(row["date"]))
            for row in rows
            if (node := self._row_to_node(row)) is not None
        ]
        cursor = encode_cursor(datetime.fromisoformat(rows[-1]["date"]), rows[-1]["node_id"]) if more else None
        return EntityPage(total=total, hits=hits, next_cursor=cursor)
```
**Why**: `n.*` gives `_row_to_node` the same columns that it reads in `load_graph`. A row without date sorts last.

### FILL IN checklist
- [ ] Put `# shortcut: json_each reads the candidate nodes; index an attribute when a crossing shows up in profiling` above
      the attribute conditions
- [ ] `test_sqlite_conformance`: add `*CROSSING_CASES`
- [ ] `test_attribute_types`

---

## Acceptance Criteria

- [ ] `CROSSING_CASES` pass on SQLite
- [ ] A question for an unknown tenant returns an empty page and creates no file
- [ ] `isinstance(persistence, EntityCrossingPersistence)` is true
- [ ] `{"read": True}` matches `true` only, `{"read": 1}` matches `1` only, and a nested object never matches
- [ ] `ruff check` is clean on the files of this task, and no file outside the table above changes
- [ ] No public symbol, file or dependency beyond the ones this task declares

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_graph_backends.py -q`
- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_persist_sqlite.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/knowledge/graphindex/test_graph_backends.py
async def test_attribute_types(tmp_path): ...          # AC4
async def test_crossing_unknown_tenant_creates_no_file(tmp_path): ...
```

---

## Agent Instructions

1. **Work in the feature worktree** — never on `dev`
   (`parrot sdd worktree ensure --slug graphindex-attributes-temporal-crossing --feature-id FEAT-1022`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in `sdd/tasks/index/graphindex-attributes-temporal-crossing.json`
4. **Verify the Codebase Contract** before writing code; if something changed, update the contract first
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that file
6. **Implement** — start from the blueprint blocks, complete every `# FILL IN:` marker
7. **Verify** the acceptance criteria — run the Validation Commands with
   `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src` inside the worktree
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6440 graphindex-attributes-temporal-crossing verified`; never move the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6440
- Feature: graphindex-attributes-temporal-crossing
- Implementation SHA: c2533a25846c022b54d11408c0338462f3ec46dd
- Closed at (UTC): 2026-12-14T22:15:00+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: agy · Backend: google_coding · Model: gemini-4-neon-high · Attempts: 1 · Duration: 153.42s · Tokens: 108060 in / 10735 out |
