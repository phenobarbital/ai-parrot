# TASK-6439: SQLite keeps the newest source date, the body and the edge attributes

**Feature**: FEAT-1022 — GraphIndex: source-dated versions, queryable attributes, working vectors and entity crossing
**Spec**: `sdd/specs/graphindex-attributes-temporal-crossing.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6430, TASK-6431
**Assigned-to**: unassigned

---

## Context

SQLite is the second backend of this feature: no history and no vectors, but the same answer to "which version is
current". Today the last write always wins, each save with `persist_graph` empties the text index of everything saved
before, and the other write paths leave duplicated entries (spec §1; probe `spec_probe` 9). Implements the write part of
spec §3 Module 7 (goals G2, G3 and G4).

The blocks below were run with the 131 existing SQLite tests and the conformance cases.

---

## Scope

**Ladder**: R7 · reuses `_MIGRATION_COLUMNS` and `_insert_nodes_fts` (`knowledge/graphindex/persist_sqlite.py:110`, `:240`) and `json_each` of SQLite; two private helpers replace three copies · part of the 150 LOC of Module 7

- New nullable columns through `_MIGRATION_COLUMNS`.
- `_write_nodes` and `_write_edges` replace the three copies of `INSERT OR REPLACE`.
- `_insert_nodes_fts` receives ids and reads from the `nodes` table.
- `replace_document_slice` removes only what the new slice does not bring.
- `body`, `source_date` and edge `domain_tags` in the reads.

**NOT in scope**: `find_by_entities` (TASK-6440); history; vectors; rebuilding the text index of databases that already exist.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_sqlite.py` | MODIFY | columns, dated upserts, text index, document slices, reads |
| `packages/ai-parrot/tests/knowledge/graphindex/test_persist_sqlite.py` | MODIFY | text index, old databases, late loads |
| `packages/ai-parrot/tests/knowledge/graphindex/test_graph_backends.py` | MODIFY | connect `DATED_CASES` |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: verified against `dev` @ `4bf2afef54`. Use these imports, names and signatures verbatim. Anything not
> listed here must be checked with `grep` or `read` before use. Lines in files that an earlier task of this feature also
> edits may have moved: search the quoted text, not the number.

### Verified Imports
```python
from collections.abc import Mapping                                        # new in persist_sqlite.py
from datetime import datetime, timezone                                    # already imported
import orjson                                                              # already imported
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/graphindex/persist_sqlite.py
_MIGRATION_COLUMNS: dict[str, list[tuple[str, str]]] = {                                       # :110
def _tags_json(node: UniversalNode) -> str: ...                                                # :122
def _assertion_json(item) -> Optional[str]: ...
class SQLitePersistence:                                                                       # :139
    def _connect(self, ctx) -> AsyncIterator[aiosqlite.Connection]: ...                        # :174 — row_factory is aiosqlite.Row
    async def _insert_nodes_fts(self, conn, nodes) -> None: ...                                # :240
    async def persist_graph(...)                                                               # :260
    async def replace_document_slice(...)                                                      # :338
    def _row_to_node(row) / _row_to_edge(row)                                                  # :527, :561
    async def apply_update(...)                                                                # :622
    async def revert_commit(...)                                                               # :846 — restores an index entry by hand
# tables: nodes(node_id PRIMARY KEY, ...), edges(PRIMARY KEY (source_id, target_id, kind)), nodes_fts(node_id UNINDEXED, title, summary)
```

### Does NOT Exist
- ~~`nodes_fts.body`~~ — the virtual table keeps its three columns; `summary` receives summary and body.
- ~~the operators `->` and `->>`~~ — they need SQLite 3.38 and Ubuntu 22.04 has 3.37. Use `json_extract`.
- ~~versions in SQLite~~ — an older load is ignored, not stored.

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
      "path": "packages/ai-parrot/tests/knowledge/graphindex/test_persist_sqlite.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/graphindex/test_graph_backends.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/persist_sqlite.py#SQLitePersistence.persist_graph",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/persist_sqlite.py#SQLitePersistence.replace_document_slice",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/persist_sqlite.py#SQLitePersistence.apply_update",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/persist_sqlite.py#SQLitePersistence._insert_nodes_fts",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/persist_sqlite.py#SQLitePersistence.revert_commit"
  ]
}
```

---

## Implementation Notes

- `valid_from` is `min(source_date or now, now)` in UTC with six decimals, so the order of the text is the order of the
  dates. Rows written before this task have none and lose to any write.
- The upsert has `WHERE ... valid_from IS NULL OR excluded.valid_from >= ...`: on equal dates the last write wins.
- The text index is refreshed from the table, not from the argument: when the upsert kept the stored row, the index must
  keep its text too.
- One `DELETE` for all the ids: `node_id` is not indexed in the virtual table, so each separate `DELETE` reads it whole.
- A relation that another document has with a node that stays is kept. Today the whole document is deleted first and the
  orphan cleanup removes those relations.

---

## Implementation Blueprint

> **CRITICAL — Executor-ready starting point.** Write each block to its declared path nearly verbatim, then complete
> every `# FILL IN:` marker. Never change a signature, class name or file path the blueprint fixes.

### Steps (in order)
1. Columns and module helpers.
2. The three write helpers — *why*: the three public methods call them.
3. `persist_graph`, `apply_update` and `replace_document_slice`.
4. The reads and the entry that `revert_commit` restores by hand.
5. Connect the cases and write the tests.

### `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_sqlite.py` (MODIFY) — columns and SQL
```python
# occurrences: 1 each — in _MIGRATION_COLUMNS (:110) REPLACE the entries of nodes and edges with:
    "nodes": [("assertion", "TEXT"), ("body", "TEXT"), ("source_date", "TEXT"), ("valid_from", "TEXT")],
    "edges": [("assertion", "TEXT"), ("domain_tags", "TEXT"), ("source_date", "TEXT"), ("valid_from", "TEXT")],

# occurrences: 1 — BEFORE `def _now_iso() -> str:` insert:
_NODE_COLUMNS = (
    "node_id",
    "kind",
    "title",
    "source_uri",
    "parent_id",
    "summary",
    "content_ref",
    "embedding_ref",
    "provenance",
    "domain_tags",
    "assertion",
    "body",
    "source_date",
    "valid_from",
)
_EDGE_COLUMNS = (
    "source_id",
    "target_id",
    "kind",
    "provenance",
    "confidence",
    "source_uri",
    "assertion",
    "domain_tags",
    "source_date",
    "valid_from",
)


def _dated_upsert(table: str, key: tuple[str, ...], columns: tuple[str, ...]) -> str:
    """Upsert that keeps the stored row when it has a newer date. Rows without a date lose to any write."""
    updates = ", ".join(f"{column} = excluded.{column}" for column in columns if column not in key)
    return (
        f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join('?' for _ in columns)})"
        f" ON CONFLICT ({', '.join(key)}) DO UPDATE SET {updates}"
        f" WHERE {table}.valid_from IS NULL OR excluded.valid_from >= {table}.valid_from"
    )


def _utc_text(date: datetime) -> str:
    """UTC with a fixed width, so that text order is date order."""
    return date.astimezone(timezone.utc).isoformat(timespec="microseconds")


def _dates(item: UniversalNode | UniversalEdge, now: datetime) -> tuple[Optional[str], str]:
    """Return ``(source_date, valid_from)``: the date as given and the one that decides, never in the future."""
    given = item.source_date
    return (given.isoformat() if given else None, _utc_text(min(given or now, now)))

# occurrences: 1 — REPLACE `_tags_json` (:122) with:
def _tags_json(item: UniversalNode | UniversalEdge) -> str:
    """Serialize the domain_tags of a node or an edge to a JSON string via orjson."""
    return orjson.dumps(item.domain_tags).decode()
```
**Why**: the two column lists are the only place where a column is named, so the insert and the update cannot differ.

### `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_sqlite.py` (MODIFY) — write helpers
```python
# occurrences: 1 — REPLACE the whole method `_insert_nodes_fts` (:240) with:
    async def _insert_nodes_fts(self, conn: aiosqlite.Connection, node_ids: list[str]) -> None:
        """Replace the text index entries of ``node_ids`` with what the ``nodes`` table holds now.

        ``summary`` receives summary and body, so the virtual table keeps its columns. One statement deletes all the
        entries: ``node_id`` is not indexed there, and each separate ``DELETE`` would read the whole index.
        """
        ids = orjson.dumps(node_ids).decode()
        await conn.execute("DELETE FROM nodes_fts WHERE node_id IN (SELECT value FROM json_each(?))", (ids,))
        await conn.execute(
            "INSERT INTO nodes_fts(node_id, title, summary)"
            " SELECT node_id, title, trim(coalesce(summary, '') || ' ' || coalesce(body, ''))"
            " FROM nodes WHERE node_id IN (SELECT value FROM json_each(?))",
            (ids,),
        )

    async def _write_nodes(self, conn: aiosqlite.Connection, nodes: list[UniversalNode]) -> None:
        """Dated upsert: an older ``valid_from`` never replaces a newer row. Refreshes the text index of those ids."""
        now = datetime.now(tz=timezone.utc)
        await conn.executemany(
            _dated_upsert("nodes", ("node_id",), _NODE_COLUMNS),
            [
                (
                    n.node_id,
                    n.kind.value,
                    n.title,
                    n.source_uri,
                    n.parent_id,
                    n.summary,
                    n.content_ref,
                    n.embedding_ref,
                    n.provenance.value,
                    _tags_json(n),
                    _assertion_json(n),
                    n.body,
                    *_dates(n, now),
                )
                for n in nodes
            ],
        )
        await self._insert_nodes_fts(conn, [n.node_id for n in nodes])

    async def _write_edges(
        self, conn: aiosqlite.Connection, edges: list[UniversalEdge], uri_by_id: Mapping[str, str] | None = None
    ) -> None:
        """Dated upsert of edges with their attributes.

        Args:
            conn: Open connection (within the caller's transaction).
            edges: The edges to write.
            uri_by_id: Source URI of each node of the document that owns the edges (``replace_document_slice``).
        """
        now = datetime.now(tz=timezone.utc)
        await conn.executemany(
            _dated_upsert("edges", ("source_id", "target_id", "kind"), _EDGE_COLUMNS),
            [
                (
                    e.source_id,
                    e.target_id,
                    e.kind.value,
                    e.provenance.value,
                    e.confidence,
                    (uri_by_id or {}).get(e.source_id),
                    _assertion_json(e),
                    _tags_json(e),
                    *_dates(e, now),
                )
                for e in edges
            ],
        )
```
**Why**: `uri_by_id` is how `replace_document_slice` marks the edges that the document owns; the other callers leave it empty,
as today.

### `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_sqlite.py` (MODIFY) — persist_graph and apply_update
```python
# persist_graph (:260): REPLACE from the first `            await conn.executemany(` to the line
# `            await self._insert_nodes_fts(conn, nodes)`, both included, with:
            await self._write_nodes(conn, nodes)
            await self._write_edges(conn, edges)

# apply_update (:622): REPLACE from `            # --- apply writes -----------------------------------------` up to, and not
# including, `            for src, tgt, kind in sorted(removed_edge_set):` with:
            # --- apply writes -----------------------------------------
            await self._write_nodes(conn, update.nodes)
            await self._write_edges(conn, update.edges)
```
**Why**: this removes the statement (:325) that emptied the index of everything saved before.

### `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_sqlite.py` (MODIFY) — replace_document_slice
```python
# occurrences: 1 — REPLACE from `        async with self._connect(ctx) as conn:` + `            # Count what we're replacing`
# to the `await conn.commit()` of the method, both included, with:
        async with self._connect(ctx) as conn:
            async with conn.execute(
                "SELECT node_id FROM nodes WHERE source_uri = ? AND source_uri NOT LIKE 'odoo-model://%'",
                (document_uri,),
            ) as cur:
                old_ids = {row["node_id"] for row in await cur.fetchall()}

            # Remove only what the new slice does not bring: the relations that other documents have with the nodes
            # that stay are kept.
            removed = orjson.dumps(sorted(old_ids - {n.node_id for n in nodes})).decode()
            in_removed = "IN (SELECT value FROM json_each(?))"
            await conn.execute(f"DELETE FROM nodes WHERE node_id {in_removed}", (removed,))
            await conn.execute(f"DELETE FROM nodes_fts WHERE node_id {in_removed}", (removed,))
            await conn.execute(
                f"DELETE FROM edges WHERE source_id {in_removed} OR target_id {in_removed}", (removed, removed)
            )
            kept = orjson.dumps([[e.source_id, e.target_id, e.kind.value] for e in edges]).decode()
            await conn.execute(
                "DELETE FROM edges WHERE source_uri = ? AND (source_id, target_id, kind) NOT IN"
                " (SELECT json_extract(value, '$[0]'), json_extract(value, '$[1]'), json_extract(value, '$[2]')"
                " FROM json_each(?))",
                (document_uri, kept),
            )

            await self._upsert_files(conn, nodes)
            await self._write_nodes(conn, nodes)
            await self._write_edges(conn, edges, {n.node_id: n.source_uri for n in nodes})
            await conn.commit()
# and in the returned dict: `"nodes_replaced": old_node_count,` -> `"nodes_replaced": len(old_ids),`
```
**Why**: `json_extract` over one JSON parameter avoids the limit of 999 variables with large documents.

### `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_sqlite.py` (MODIFY) — reads and revert
```python
# _row_to_node (:527), AFTER `                embedding_ref=row["embedding_ref"],` (occurrences: 1):
                body=row["body"],
                source_date=row["source_date"],

# _row_to_edge (:561), AFTER `                assertion=assertion,` (occurrences: 2 — the second one, :577, inside `UniversalEdge(`):
                domain_tags=orjson.loads(row["domain_tags"]) if row["domain_tags"] else {},
                source_date=row["source_date"],

# revert_commit (:846): REPLACE the whole `await conn.execute(...)` whose SQL is "INSERT OR REPLACE INTO nodes_fts"
# (occurrences: 2 — the second one, :931; the first one left with the old `_insert_nodes_fts`), same indentation, with:
                        await self._insert_nodes_fts(conn, [item["item_key"]])
```
**Why**: the restored node may have a body, and only `_insert_nodes_fts` knows what is indexed.

### FILL IN checklist
- [ ] Docstrings of the new helpers
- [ ] `revert_commit` restores the pre-image of the new columns: the pre-image is built from the row, verify it and add a test
- [ ] `test_sqlite_conformance` in `test_graph_backends.py`: parametrize with `[*ALL_CASES, *DATED_CASES]`
- [ ] test bodies below

---

## Acceptance Criteria

- [ ] `ALL_CASES` and `DATED_CASES` pass on SQLite
- [ ] After two saves of different nodes both are found by text, and no id appears twice in the index
- [ ] A word that is only in the body is found, with or without accents
- [ ] A database created by `dev` opens, its rows load with `body` and `source_date` empty, and lose to the first dated write
- [ ] `replace_document_slice` keeps the relations that other documents have with the nodes that stay
- [ ] The existing SQLite tests pass
- [ ] `ruff check` is clean on the files of this task, and no file outside the table above changes
- [ ] No public symbol, file or dependency beyond the ones this task declares

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_persist_sqlite.py -q`
- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_graph_backends.py -q`
- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_persist_commit_protocol.py -q`
- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_sqlite_reader.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/knowledge/graphindex/test_persist_sqlite.py — new class TestDatedWrites, with the fixtures persistence and ctx
async def test_text_index_survives_second_persist(self, persistence, ctx): ...   # COUNT(*) per node_id == 1
async def test_opens_database_of_previous_version(self, persistence, ctx): ...   # create the old tables with sqlite3, insert, load
async def test_late_load_keeps_row_and_index(self, persistence, ctx): ...        # MATCH finds only the newer text
async def test_body_is_searchable(self, persistence, ctx): ...                   # body "Pokémon", MATCH '"pokemon"'
async def test_revert_restores_body_and_dates(self, persistence, ctx): ...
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
9. **Close the task** with `parrot sdd task close TASK-6439 graphindex-attributes-temporal-crossing verified`; never move the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6439
- Feature: graphindex-attributes-temporal-crossing
- Implementation SHA: 0bc70fbc1861500c5a516f19586f3706aa4a086b
- Closed at (UTC): 2026-12-14T22:03:51+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 370.77s · Tokens: n/a |
