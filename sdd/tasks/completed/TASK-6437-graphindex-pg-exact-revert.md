# TASK-6437: Reverting a commit restores the exact previous ranges

**Feature**: FEAT-1022 — GraphIndex: source-dated versions, queryable attributes, working vectors and entity crossing
**Spec**: `sdd/specs/graphindex-attributes-temporal-crossing.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6436
**Assigned-to**: unassigned

---

## Context

`revert_commit` writes a copy of the old version that starts now and loses its vectors. With dated versions that is no
longer enough: the copy would take a place that the old version never had. Each commit now records the ranges that it moved
and the revert puts them back, or refuses and changes nothing. Implements the revert of spec §3 Module 5 (AC4).

Run against a live Postgres: 200 of 200 random commits came back to the exact previous ranges.

---

## Scope

**Ladder**: R7 · reuses `commit_items` and the conflict check of `revert_commit` (`knowledge/graphindex/persist_postgres.py:1063`) · part of the 190 LOC of Module 5

- `_undo_to_json` and `_undo_from_json`; `_moved` and `_undo`.
- `apply_update` writes in order, closes removed items with `_close_current` and stores the undo of each item.
- `revert_commit` checks every item first and then restores; commits without undo keep the path that they have today.

**NOT in scope**: the SQLite revert, which keeps its pre-image; the conflict rule between commits (it stays as it is).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py` | MODIFY | `_moved`, `_undo`, `apply_update`, `revert_commit` |
| `packages/ai-parrot/tests/knowledge/graphindex/test_commit_protocol_postgres.py` | MODIFY | exact revert, refusal, commits without undo |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: verified against `dev` @ `4bf2afef54`. Use these imports, names and signatures verbatim. Anything not
> listed here must be checked with `grep` or `read` before use. Lines in files that an earlier task of this feature also
> edits may have moved: search the quoted text, not the number.

### Verified Imports
```python
import orjson                                                              # already imported
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py (lines of `dev`; TASK-6436 moves them)
async def apply_update(self, ctx, update: GraphUpdate) -> CommitReceipt: ...                   # :851
async def revert_commit(self, ctx, commit_id) -> dict[str, Any]: ...                           # :1063 — returns {"error": ...}
def _edge_key(src, dst, rel) -> str: ...                                                       # key of an edge in commit_items
# from TASK-6436
Undo = list[tuple[int, datetime | None, datetime | None, datetime | None, datetime | None]]
_VERSIONED: dict[str, tuple[str, tuple[str, ...], str]]
async def _close_current(self, conn, table, condition, *args) -> list[tuple[tuple[str, ...], Undo]]: ...
# locals of apply_update used below: commit_id, node_items, edge_items, removed_edge_set
# locals of revert_commit used below: items (rows of commit_items), restored, deleted
```

### Does NOT Exist
- ~~an `undo` for SQLite~~ — SQLite has no history, so its pre-image is already exact.
- ~~raising from `revert_commit`~~ — it returns a dict with `error`, as today.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/graphindex/test_commit_protocol_postgres.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py#PostgresPersistence.apply_update",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py#PostgresPersistence.revert_commit",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py#PostgresPersistence._restore_node"
  ]
}
```

---

## Implementation Notes

- **Check everything, then write.** A commit is reverted whole or not at all.
- **Empty every range first, then restore.** Restoring one row at a time would overlap for a moment and the exclusion
  constraint would refuse it.
- **The second query of `_moved`** covers a case that the random test found: the commit creates an item, and an older
  version loaded later ends where that item starts. Undoing would leave the item without a current version.
- `_undo_to_json` keeps for each row its first "before" and its last "after": one commit can touch the same row twice.
- `apply_update` writes one undo for each `(item_type, item_key)`. The first `commit_items` row of an item that is updated
  and removed in the same commit carries it; the other gets an empty list, never `NULL`.
- A revert also refuses when a plain load moved the item. Today it overwrites that load (spec §7).

---

## Implementation Blueprint

> **CRITICAL — Executor-ready starting point.** Write each block to its declared path nearly verbatim, then complete
> every `# FILL IN:` marker. Never change a signature, class name or file path the blueprint fixes.

### Steps (in order)
1. The two JSON helpers, `_moved` and `_undo`.
2. `apply_update` — *why*: from here on every new commit has its undo.
3. `revert_commit`, then the tests.

### `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py` (MODIFY) — helpers
```python
# BEFORE `def _node_content_hash(` (occurrences: 1) insert:
def _undo_to_json(undo: Undo) -> str:
    """Serialize the undo of one item, keeping for each row its first "before" and its last "after"."""
    merged: dict[int, list[Any]] = {}
    for row_id, lo, up, new_lo, new_up in undo:
        before = merged[row_id][:2] if row_id in merged else [lo, up]
        merged[row_id] = [*before, new_lo, new_up]
    return orjson.dumps([[row_id, *dates] for row_id, dates in merged.items()]).decode()


def _undo_from_json(text: str) -> Undo:
    """Read what :func:`_undo_to_json` wrote."""
    return [
        (row_id, *(datetime.fromisoformat(date) if date else None for date in dates))
        for row_id, *dates in orjson.loads(text)
    ]


# BEFORE `    async def _upsert_node(` (occurrences: 1) insert:
    async def _moved(self, conn: asyncpg.Connection, table: str, undo: Undo) -> bool:
        """Lock the rows of ``undo`` and tell whether a later write depends on them.

        True when a row no longer has the range that the commit left. Also when the commit created an item at a date
        that nothing covered and an older load now ends there: undoing would leave that load without a current version.
        """
        pk, columns, _ = _VERSIONED[table]
        ids = [entry[0] for entry in undo]
        rows = await conn.fetch(
            f"""
            SELECT {pk} AS row_id, lower(validity) AS lo, upper(validity) AS up
            FROM {self._schema}.{table} WHERE {pk} = ANY($1::bigint[]) ORDER BY {pk} FOR UPDATE
            """,
            ids,
        )
        now = {row["row_id"]: (row["lo"], row["up"]) for row in rows}
        if any(now.get(row_id) != (lo, up) for row_id, _, _, lo, up in undo):
            return True
        before = [(lo, up) for _, lo, up, _, _ in undo if lo is not None]
        uncovered = [
            row_id
            for row_id, lo, _, start, _ in undo
            if lo is None
            and start
            and not any(b_lo <= start and (b_up is None or start < b_up) for b_lo, b_up in before)
        ]
        return await conn.fetchval(
            f"""
            SELECT EXISTS (
                SELECT 1 FROM {self._schema}.{table} made
                JOIN {self._schema}.{table} other USING ({", ".join(columns)})
                WHERE made.{pk} = ANY($1::bigint[]) AND other.{pk} <> ALL($2::bigint[])
                  AND upper(other.validity) = lower(made.validity))
            """,
            uncovered,
            ids,
        )

    async def _undo(self, conn: asyncpg.Connection, table: Literal["node_versions", "edges"], undo: Undo) -> bool:
        """Restore the recorded ranges. Return ``False``, changing nothing, when any row has moved since."""
        if not undo:
            return True
        if await self._moved(conn, table, undo):
            return False
        pk = _VERSIONED[table][0]
        # Empty every range first: restoring them one by one would overlap for a moment.
        await conn.execute(
            f"UPDATE {self._schema}.{table} SET validity = 'empty'::tstzrange WHERE {pk} = ANY($1::bigint[])",
            [entry[0] for entry in undo],
        )
        for row_id, lo, up, _, _ in undo:
            if lo is not None:
                await conn.execute(
                    f"UPDATE {self._schema}.{table} SET validity = tstzrange($2, $3) WHERE {pk} = $1", row_id, lo, up
                )
        return True
```
**Why**: `FOR UPDATE` keeps other writers out between the check and the restore.

### `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py` (MODIFY) — apply_update
```diff
# REPLACE the block that starts at `                # --- apply writes -----------------------------------------` (occurrences: 1)
@@
                     )
 
-                # --- apply writes -----------------------------------------
-                for node in update.nodes:
-                    await self._upsert_node(conn, ctx, node)
-                for edge in update.edges:
-                    await self._upsert_edge(conn, edge)
-                for src, tgt, kind in sorted(removed_edge_set):
+                # --- apply writes, keeping what each one moved --------------
+                moved: dict[tuple[str, str], Undo] = {}
+
+                def record(table: str, item_key: str, undo: Undo) -> None:
+                    moved.setdefault((table, item_key), []).extend(undo)
+
+                for node in sorted(update.nodes, key=lambda n: n.node_id):
+                    record("node_versions", node.node_id, await self._upsert_node(conn, ctx, node))
+                for edge in sorted(update.edges, key=lambda e: (e.source_id, e.target_id, e.kind.value)):
+                    key = _edge_key(edge.source_id, edge.target_id, edge.kind.value)
+                    record("edges", key, await self._upsert_edge(conn, edge))
+                for triple in sorted(removed_edge_set):
+                    closed = await self._close_current(conn, "edges", "src = $1 AND dst = $2 AND rel = $3", *triple)
+                    for key, undo in closed:
+                        record("edges", _edge_key(*key), undo)
+                closed = await self._close_current(
+                    conn, "node_versions", "concept_id = ANY($1::text[])", list(update.removed_nodes)
+                )
+                for (node_id,), undo in closed:
+                    record("node_versions", node_id, undo)
+
+                # An item updated and removed in the same commit has two rows here: the first one carries the undo.
+                recorded = [(t, k, "node_versions") for k, t, _ in node_items]
+                recorded += [(t, _edge_key(*k), "edges") for k, t, _ in edge_items]
+                for item_type, item_key, table in dict.fromkeys(recorded):
                     await conn.execute(
                         f"""
-                        UPDATE {self._schema}.edges
-                        SET validity = tstzrange(lower(validity), now())
-                        WHERE src = $1 AND dst = $2 AND rel = $3 AND upper_inf(validity)
+                        UPDATE {self._schema}.commit_items SET undo = $4::jsonb
+                        WHERE commit_id = $1 AND item_type = $2 AND item_key = $3
                         """,
-                        src,
-                        tgt,
-                        kind,
-                    )
-                for node_id in update.removed_nodes:
-                    await conn.execute(
-                        f"""
-                        UPDATE {self._schema}.node_versions
-                        SET validity = tstzrange(lower(validity), now())
-                        WHERE concept_id = $1 AND upper_inf(validity)
-                        """,
-                        node_id,
+                        commit_id,
+                        item_type,
+                        item_key,
+                        _undo_to_json(moved.pop((table, item_key), [])),
                     )
 
```
**Why**: `dict.fromkeys` removes repeated items and keeps their order.

### `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py` (MODIFY) — revert_commit
```diff
# each hunk occurs once
@@
                 items = await conn.fetch(
                     f"""
-                    SELECT item_type, item_key, prior FROM {self._schema}.commit_items
+                    SELECT item_type, item_key, prior, undo FROM {self._schema}.commit_items
                     WHERE commit_id = $1
                     """,
@@
                     }
 
+                exact = [
+                    (
+                        item,
+                        "node_versions" if item["item_type"].startswith("node") else "edges",
+                        _undo_from_json(item["undo"]),
+                    )
+                    for item in items
+                    if item["undo"] is not None
+                ]
+                changed = [
+                    item["item_key"] for item, table, undo in exact if undo and await self._moved(conn, table, undo)
+                ]
+                if changed:
+                    return {
+                        "error": "revert_commit: these items changed after the commit",
+                        "conflicts": sorted(set(changed)),
+                    }
+
                 restored = deleted = 0
+                for item, table, undo in exact:
+                    await self._undo(conn, table, undo)
+                    restored += item["prior"] is not None
+                    deleted += item["prior"] is None
                 for item in items:
+                    if item["undo"] is not None:
+                        continue  # commits recorded before FEAT-1022 have no undo: today's pre-image path
                     prior = orjson.loads(item["prior"]) if item["prior"] else None
                     if item["item_type"] in ("node", "node_removed"):
```
**Why**: `if undo and …` skips items that the commit did not change; an empty undo is a recorded no-op, while `NULL`
marks a commit of an earlier version.

### FILL IN checklist
- [ ] Docstrings of `apply_update` and `revert_commit`: what is recorded, when the revert refuses
- [ ] test bodies below

---

## Acceptance Criteria

- [ ] 100 random commits (create, update, remove, dated and undated, several writes of one item) revert to the exact
      previous ranges, vectors included
- [ ] When any item moved, the answer is `{"error": ..., "conflicts": [keys]}` and no range changes
- [ ] An older version loaded after the commit blocks the revert of the commit that created the item
- [ ] A commit whose `undo` is `NULL` still reverts with today's result
- [ ] Every existing test of `test_commit_protocol_postgres.py` passes
- [ ] `ruff check` is clean on the files of this task, and no file outside the table above changes
- [ ] No public symbol, file or dependency beyond the ones this task declares

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_commit_protocol_postgres.py -q`
- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_source_dates_postgres.py -q`
- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_temporal_postgres.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/knowledge/graphindex/test_commit_protocol_postgres.py — reuse the fixtures publisher, persistence and ctx
async def test_revert_restores_exact_ranges(publisher, persistence, ctx): ...   # AC1: random.Random(3), compare all rows
async def test_revert_refuses_moved_ranges(publisher, persistence, ctx): ...    # persist_graph of the same node after
async def test_revert_refuses_late_load_below_a_created_item(publisher, persistence, ctx): ...
async def test_revert_commit_without_undo(publisher, persistence, ctx): ...     # UPDATE commit_items SET undo = NULL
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
9. **Close the task** with `parrot sdd task close TASK-6437 graphindex-attributes-temporal-crossing verified`; never move the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6437
- Feature: graphindex-attributes-temporal-crossing
- Implementation SHA: dab64d35480a7d9ead70130b1ce052c498370c7e
- Closed at (UTC): 2026-12-14T22:38:45+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 514.32s · Tokens: n/a |
