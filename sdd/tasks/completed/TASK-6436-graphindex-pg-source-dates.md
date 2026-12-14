# TASK-6436: Postgres places each version at its source date

**Feature**: FEAT-1022 — GraphIndex: source-dated versions, queryable attributes, working vectors and entity crossing
**Spec**: `sdd/specs/graphindex-attributes-temporal-crossing.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6435
**Assigned-to**: unassigned

---

## Context

Today a version always starts at `now()`, so an email of January loaded after one of May replaces it (spec §1, probe F).
This task starts each version at the date of its source and puts a late load in its place in the history. The same write
paths gain the body and the edge attributes. Implements spec §3 Module 5 except the revert (TASK-6437): goals G2, G3 and G4.

Every block below was run against a live Postgres: 60 random histories, identical loads, document slices and parallel loads.

---

## Scope

**Ladder**: R7 · reuses the validity ranges and the exclusion constraint (`knowledge/graphindex/pg_schema.py:198`) and `_PG_EXTRA_KEY` (`knowledge/graphindex/persist_postgres.py:159`); nothing inserts in the past today · part of the 190 LOC of Module 5

- `_slot`, `_truncate`, `_close_current` and `_copy_vectors`; `_upsert_node` and `_upsert_edge` return what they moved.
- Content hash with the body and without `embedding_ref`.
- `body`, `source_date` and edge `domain_tags` in every write and read path.
- `persist_graph` and `replace_document_slice` write in order; a slice only closes what the new one does not bring.
- `history` skips empty ranges.

**NOT in scope**: `apply_update` and `revert_commit` (TASK-6437): until then `apply_update` ignores the value that the two methods return;
the crossing (TASK-6438); the wiki store.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py` | MODIFY | placement, body, edge attributes, document slices, reads |
| `packages/ai-parrot/tests/knowledge/graphindex/test_source_dates_postgres.py` | CREATE | histories, clamping, vectors, parallel loads |
| `packages/ai-parrot/tests/knowledge/graphindex/test_postgres_conformance.py` | MODIFY | add `DATED_CASES` |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: verified against `dev` @ `4bf2afef54`. Use these imports, names and signatures verbatim. Anything not
> listed here must be checked with `grep` or `read` before use. Lines in files that an earlier task of this feature also
> edits may have moved: search the quoted text, not the number.

### Verified Imports
```python
import math                                                                # already imported (:78)
from typing import Any, Literal, Optional                                  # add Literal
from parrot.knowledge.graphindex.crossing import fts_document              # from TASK-6430
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py
_PG_EXTRA_KEY = "_pg_extra"                                                                    # :159
def _assertion_json(item) -> Optional[str]: ...
def _node_content_hash(node: UniversalNode) -> str: ...                                        # :174
async def _upsert_node(self, conn, ctx, node) -> None: ...                                     # :309
async def _upsert_edge(self, conn, edge, *, source_id=None) -> None: ...                       # :388
def _row_to_node(row) / _row_to_edge(row)                                                      # :456, :486
async def persist_graph(...)                                                                   # :517
async def replace_document_slice(...)                                                          # :553
async def load_graph(...)                                                                      # :697
async def as_of(...) / history(...)                                                            # :1192, :1245
def resolve_regconfig(namespace) -> str                                                        # imported from pg_schema
# tables: node_versions(version_id, concept_id, ..., validity tstzrange), edges(edge_id, src, dst, rel, ..., validity),
# both with EXCLUDE USING gist (<key> WITH =, validity WITH &&); embeddings(concept_id, version_id, model, embedding)
```

### Does NOT Exist
- ~~a `source_date` column in Postgres~~ — it travels in `domain_tags["_pg_extra"]` and the range is what decides.
- ~~an advisory lock per edge~~ — rejected: a large load exhausts the lock table. Writing in order is enough.
- ~~`edges.namespace`~~, ~~`node_versions.parent_id`~~ — the parent also travels in `_pg_extra`.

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
      "path": "packages/ai-parrot/tests/knowledge/graphindex/test_source_dates_postgres.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/graphindex/test_postgres_conformance.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py#PostgresPersistence._upsert_node",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py#PostgresPersistence._upsert_edge",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py#PostgresPersistence.persist_graph",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py#PostgresPersistence.replace_document_slice",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py#PostgresPersistence.load_graph",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py#PostgresPersistence.history",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py#PostgresPersistence.as_of",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py#_node_content_hash"
  ]
}
```

---

## Implementation Notes

- **Truncate before the insert.** The exclusion constraint is checked for each statement, so two ranges may never overlap,
  not even inside the transaction.
- **The effective date is `least(source_date, now())`**, computed by Postgres. A wrong clock of a sender cannot create a
  version in the future. `when > at` in `_same_slot` is that case: without it, every reload of such a node writes a version.
- **Same content is not enough to skip.** It must also take the same place: same end and, when dated, same start.
- **Hash**: the empty string keeps the position of `embedding_ref`, so nodes without one keep the hash they have and are not
  rewritten after the upgrade. `body` is added only when present, for the same reason.
- **Edges are compared by value.** `jsonb` changes the order of the keys, and the confidence column is a 4-byte float.
- **Only the current version decides `nodes.category`**: a late load of an older kind must not change it.
- **Order**: eight parallel loads that share people went from 82 deadlocks in 120 to none
  (`sdd/state/FEAT-1022/spec-probes/concurrency_probe-output.txt`).
- `replace_document_slice` closes what left the document after writing the nodes: closing first wrote a new version of
  every node on each identical slice.
- If a red test asserts the old behaviour (a new version for each identical slice), report it; do not weaken the code.

---

## Implementation Blueprint

> **CRITICAL — Executor-ready starting point.** Write each block to its declared path nearly verbatim, then complete
> every `# FILL IN:` marker. Never change a signature, class name or file path the blueprint fixes.

### Steps (in order)
1. Module level helpers and the hash.
2. The three range helpers — *why*: both `_upsert_*` use them.
3. `_upsert_node` and `_copy_vectors`, then `_upsert_edge` and `_same_edge`.
4. `persist_graph`, `replace_document_slice` and the reads.
5. Add `*DATED_CASES` to `CASES` in `test_postgres_conformance.py`, then write the new tests.

### `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py` (MODIFY) — module level
```python
# occurrences: 1 (verified: grep -c '^def _node_content_hash' → :174). BEFORE that line insert:
#: One entry per touched row: (row id, lower before, upper before, lower after, upper after). "Before" is
#: ``(None, None)`` for a row that the write created.
Undo = list[tuple[int, Optional[datetime], Optional[datetime], Optional[datetime], Optional[datetime]]]

#: table -> (primary key, columns that identify the item, columns compared to detect a no-op)
_VERSIONED: dict[str, tuple[str, tuple[str, ...], str]] = {
    "node_versions": ("version_id", ("concept_id",), "content_hash"),
    "edges": ("edge_id", ("src", "dst", "rel"), "provenance, confidence, assertion, evidence_ref, domain_tags"),
}


def _tags_json(tags: dict[str, Any], item: UniversalNode | UniversalEdge, **extra: Optional[str]) -> Optional[str]:
    """Serialize ``tags`` with the source date and the private fields under ``_PG_EXTRA_KEY``."""
    private = {key: value for key, value in extra.items() if value is not None}
    if item.source_date is not None:
        private["source_date"] = item.source_date.isoformat()
    tags = {**tags, _PG_EXTRA_KEY: private} if private else tags
    return orjson.dumps(tags).decode() if tags else None


def _same_slot(
    covering: Optional[asyncpg.Record], end: Optional[datetime], when: Optional[datetime], at: datetime
) -> bool:
    """Tell whether the new version would take exactly the place of ``covering``."""
    if covering is None or covering["up"] != end:
        return False
    return when is None or when > at or covering["lo"] == at


# and in _node_content_hash REPLACE from `    raw = "|".join(` to the end of the function with:
    parts = [
        node.title,
        node.summary or "",
        node.content_ref or "",
        node.provenance.value,
        str(node.parent_id or ""),
        "",  # place of embedding_ref: rows without one keep their hash
        orjson.dumps(node.domain_tags, option=orjson.OPT_SORT_KEYS).decode(),
        _assertion_json(node) or "",
    ]
    if node.body:
        parts.append(node.body)
    return hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()
```
**Why**: `_VERSIONED` lets one routine serve nodes and edges, so both follow the same rule for dates.

### `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py` (MODIFY) — ranges
```python
# occurrences: 1 (verified: grep -c '    async def _upsert_node(' → :309). BEFORE that method insert:
    async def _slot(
        self,
        conn: asyncpg.Connection,
        table: Literal["node_versions", "edges"],
        key: tuple[str, ...],
        when: Optional[datetime],
    ) -> tuple[datetime, Optional[datetime], Optional[asyncpg.Record]]:
        """Return the effective date, the end of the new range and the row that covers the date (or ``None``)."""
        pk, columns, compared = _VERSIONED[table]
        where = " AND ".join(f"{column} = ${i}" for i, column in enumerate(columns, 1))
        at_ph = f"${len(columns) + 1}"
        at = await conn.fetchval("SELECT least(coalesce($1::timestamptz, now()), now())", when)
        covering = await conn.fetchrow(
            f"""
            SELECT {pk} AS row_id, lower(validity) AS lo, upper(validity) AS up, {compared}
            FROM {self._schema}.{table} WHERE {where} AND validity @> {at_ph}::timestamptz
            """,
            *key,
            at,
        )
        end = await conn.fetchval(
            f"SELECT min(lower(validity)) FROM {self._schema}.{table} WHERE {where} AND lower(validity) > {at_ph}",
            *key,
            at,
        )
        return at, end, covering

    async def _truncate(
        self, conn: asyncpg.Connection, table: str, row: asyncpg.Record, at: datetime, undo: Undo
    ) -> None:
        """End ``row`` at ``at`` and record the change in ``undo``."""
        pk = _VERSIONED[table][0]
        after = await conn.fetchrow(
            f"""
            UPDATE {self._schema}.{table}
            SET validity = tstzrange(lower(validity), greatest(lower(validity), $2))
            WHERE {pk} = $1
            RETURNING lower(validity) AS lo, upper(validity) AS up
            """,
            row["row_id"],
            at,
        )
        undo.append((row["row_id"], row["lo"], row["up"], after["lo"], after["up"]))

    async def _close_current(
        self, conn: asyncpg.Connection, table: str, condition: str, *args: Any
    ) -> list[tuple[tuple[str, ...], Undo]]:
        """End now the current rows that match ``condition``; return the key and the undo of each one."""
        pk, columns, _ = _VERSIONED[table]
        names = ", ".join(columns)
        rows = await conn.fetch(
            f"""
            SELECT {pk} AS row_id, lower(validity) AS lo, upper(validity) AS up, {names}
            FROM {self._schema}.{table} WHERE upper_inf(validity) AND ({condition}) ORDER BY {names}
            """,
            *args,
        )
        now = await conn.fetchval("SELECT now()")
        closed: list[tuple[tuple[str, ...], Undo]] = []
        for row in rows:
            undo: Undo = []
            await self._truncate(conn, table, row, now, undo)
            closed.append((tuple(row[column] for column in columns), undo))
        return closed
```
**Why**: the table and column names come from `_VERSIONED`, never from the caller; every value is a parameter.

### `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py` (MODIFY) — nodes
```python
# occurrences: 1 — REPLACE the whole method `_upsert_node` (:309) with:
    async def _upsert_node(self, conn: asyncpg.Connection, ctx: TenantContext, node: UniversalNode) -> Undo:
        """Write one node version at its source date; return the ranges it moved (empty when nothing changed).

        Args:
            conn: Open connection (within the caller's transaction).
            ctx: Tenant context.
            node: The node to persist.
        """
        namespace = self._node_namespace(ctx, node)
        regconfig = resolve_regconfig(namespace)
        # The no-op update locks the identity row: two writers of one node wait here instead of racing on its ranges.
        await conn.execute(
            f"""
            INSERT INTO {self._schema}.nodes (concept_id, namespace, category, lang)
            VALUES ($1, $2, $3, $4)
            ON CONFLICT (concept_id) DO UPDATE SET concept_id = EXCLUDED.concept_id
            """,
            node.node_id,
            namespace,
            node.kind.value,
            regconfig,
        )
        at, end, covering = await self._slot(conn, "node_versions", (node.node_id,), node.source_date)
        if end is None:  # only the current version decides the identity fields
            await conn.execute(
                f"UPDATE {self._schema}.nodes SET namespace = $2, category = $3, lang = $4 WHERE concept_id = $1",
                node.node_id,
                namespace,
                node.kind.value,
                regconfig,
            )
        content_hash = _node_content_hash(node)
        if _same_slot(covering, end, node.source_date, at) and covering["content_hash"] == content_hash:
            return []
        undo: Undo = []
        if covering is not None:  # before the insert: the exclusion constraint is checked per statement
            await self._truncate(conn, "node_versions", covering, at, undo)
        version_id = await conn.fetchval(
            f"""
            INSERT INTO {self._schema}.node_versions
                (concept_id, title, summary, body, body_ref, source_id, content_hash, fts, provenance, assertion,
                 domain_tags, validity)
            VALUES ($1, $2, $3, $4, $5, $6, $7, to_tsvector($8::regconfig, $9), $10, $11::jsonb, $12::jsonb,
                    tstzrange($13, $14))
            RETURNING version_id
            """,
            node.node_id,
            node.title,
            node.summary or "",
            node.body,
            node.content_ref,
            node.source_uri,
            content_hash,
            regconfig,
            fts_document(node.title, node.summary, node.body),
            node.provenance.value,
            _assertion_json(node),
            _tags_json(node.domain_tags, node, parent_id=node.parent_id, embedding_ref=node.embedding_ref),
            at,
            end,
        )
        undo.append((version_id, None, None, at, end))
        if covering is not None:
            await self._copy_vectors(conn, covering["row_id"], version_id)
        return undo
```
**Why**: the insert of the identity row locks it, so two writers of one node wait for each other before they look at the
ranges.

### `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py` (MODIFY) — vectors of the same text, and edges
```python
# AFTER `_upsert_node` insert:
    async def _copy_vectors(self, conn: asyncpg.Connection, old_id: int, new_id: int) -> None:
        """Copy the vectors of ``old_id`` to ``new_id`` when both versions have the same title, summary and body."""
        await conn.execute(
            f"""
            INSERT INTO {self._schema}.embeddings (concept_id, version_id, model, embedding)
            SELECT new.concept_id, new.version_id, emb.model, emb.embedding
            FROM {self._schema}.node_versions new
            JOIN {self._schema}.node_versions old ON old.version_id = $1
            JOIN {self._schema}.embeddings emb ON emb.version_id = old.version_id
            WHERE new.version_id = $2
              AND (old.title, old.summary, old.body) IS NOT DISTINCT FROM (new.title, new.summary, new.body)
            """,
            old_id,
            new_id,
        )

# occurrences: 1 — REPLACE the whole method `_upsert_edge` (:388) with:
    async def _upsert_edge(
        self, conn: asyncpg.Connection, edge: UniversalEdge, *, source_id: Optional[str] = None
    ) -> Undo:
        """Write one edge version at its source date; return the ranges it moved (empty when nothing changed).

        Args:
            conn: Open connection (within the caller's transaction).
            edge: The edge to persist.
            source_id: Document that owns the edge (set by ``replace_document_slice``).
        """
        key = (edge.source_id, edge.target_id, edge.kind.value)
        tags = dict(edge.domain_tags)
        evidence = tags.pop("evidence_ref", None)
        at, end, covering = await self._slot(conn, "edges", key, edge.source_date)
        if _same_slot(covering, end, edge.source_date, at) and self._same_edge(covering, edge, tags, evidence):
            return []
        undo: Undo = []
        if covering is not None:
            await self._truncate(conn, "edges", covering, at, undo)
        edge_id = await conn.fetchval(
            f"""
            INSERT INTO {self._schema}.edges
                (src, dst, rel, provenance, confidence, assertion, evidence_ref, source_id, domain_tags, validity)
            VALUES ($1, $2, $3, $4, $5, $6::jsonb, $7::jsonb, $8, $9::jsonb, tstzrange($10, $11))
            RETURNING edge_id
            """,
            *key,
            edge.provenance.value,
            edge.confidence,
            _assertion_json(edge),
            orjson.dumps(evidence).decode() if evidence is not None else None,
            source_id,
            _tags_json(tags, edge),
            at,
            end,
        )
        undo.append((edge_id, None, None, at, end))
        return undo

    @staticmethod
    def _same_edge(row: asyncpg.Record, edge: UniversalEdge, tags: dict[str, Any], evidence: Any) -> bool:
        """Compare a stored edge with a new one by value: ``jsonb`` does not keep key order or spacing."""

        def load(text: Optional[str]) -> Any:
            return orjson.loads(text) if text else None

        stored = load(row["domain_tags"]) or {}
        stored.pop(_PG_EXTRA_KEY, None)
        both = (row["confidence"], edge.confidence)
        # The column is a 4-byte float: 0.83 comes back as 0.8299999833106995.
        same_confidence = both == (None, None) or (None not in both and math.isclose(*both, rel_tol=1e-6))
        return (
            same_confidence
            and row["provenance"] == edge.provenance.value
            and load(row["assertion"]) == load(_assertion_json(edge))
            and load(row["evidence_ref"]) == evidence
            and stored == orjson.loads(orjson.dumps(tags))
        )
```
**Why**: tagging an email creates a version with the same text; its vector is still right and computing it again costs money.

### `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py` (MODIFY) — document slice
```diff
# replace_document_slice (:553) — each hunk occurs once
@@
                 )
                 old_ids = [r["concept_id"] for r in old_rows]
-                await conn.execute(
-                    f"""
-                    UPDATE {self._schema}.node_versions
-                    SET validity = tstzrange(lower(validity), now())
-                    WHERE source_id = $1 AND upper_inf(validity)
-                      AND source_id NOT LIKE 'odoo-model://%'
+
+                await self._upsert_files(conn, nodes)
+                for node in sorted(nodes, key=lambda n: n.node_id):
+                    await self._upsert_node(conn, ctx, node)
+
+                removed_ids = sorted(set(old_ids) - {n.node_id for n in nodes})
+                await self._close_current(conn, "node_versions", "concept_id = ANY($1::text[])", removed_ids)
+                keys = [(e.source_id, e.target_id, e.kind.value) for e in edges]
+                await self._close_current(
+                    conn,
+                    "edges",
+                    """
+                    src = ANY($1::text[]) OR dst = ANY($1::text[]) OR (source_id = $2 AND NOT EXISTS (
+                        SELECT 1 FROM unnest($3::text[], $4::text[], $5::text[]) AS kept(s, d, r)
+                        WHERE (kept.s, kept.d, kept.r) = (src, dst, rel)))
                     """,
+                    removed_ids,
                     document_uri,
-                )
-                await conn.execute(
-                    f"""
-                    UPDATE {self._schema}.edges
-                    SET validity = tstzrange(lower(validity), now())
-                    WHERE source_id = $1 AND upper_inf(validity)
-                    """,
-                    document_uri,
+                    [key[0] for key in keys],
+                    [key[1] for key in keys],
+                    [key[2] for key in keys],
                 )
 
-                await self._upsert_files(conn, nodes)
-                for node in nodes:
-                    await self._upsert_node(conn, ctx, node)
-
-                new_ids = {n.node_id for n in nodes}
-                removed_ids = [cid for cid in old_ids if cid not in new_ids]
-                if removed_ids:
-                    await conn.execute(
-                        f"""
-                        UPDATE {self._schema}.edges
-                        SET validity = tstzrange(lower(validity), now())
-                        WHERE (src = ANY($1::text[]) OR dst = ANY($1::text[])) AND upper_inf(validity)
-                        """,
-                        removed_ids,
-                    )
-
                 node_uri_by_id = {n.node_id: n.source_uri for n in nodes}
-                for edge in edges:
-                    src_uri = node_uri_by_id.get(edge.source_id)
-                    await self._upsert_edge(conn, edge, source_id=src_uri)
+                for edge in sorted(edges, key=lambda e: (e.source_id, e.target_id, e.kind.value)):
+                    await self._upsert_edge(conn, edge, source_id=node_uri_by_id.get(edge.source_id))
 
         logger.info(
```
**Why**: the condition keeps the relations that other documents have with the nodes that stay.

### `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py` (MODIFY) — persist and reads
```diff
# persist_graph (:517)
@@
             async with conn.transaction():
                 await self._upsert_files(conn, nodes)
-                for node in nodes:
+                for node in sorted(nodes, key=lambda n: n.node_id):
                     await self._upsert_node(conn, ctx, node)
-                for edge in edges:
+                for edge in sorted(edges, key=lambda e: (e.source_id, e.target_id, e.kind.value)):
                     await self._upsert_edge(conn, edge)
 

# _row_to_node (:456) and _row_to_edge (:486)
@@
                 content_ref=row["body_ref"],
                 summary=row["summary"],
+                body=row["body"],
+                source_date=extra.get("source_date"),
                 embedding_ref=extra.get("embedding_ref"),
                 domain_tags=raw_tags,
@@
             if row["assertion"]:
                 assertion = AssertionMeta(**orjson.loads(row["assertion"]))
-            domain_tags: dict[str, Any] = {}
+            domain_tags: dict[str, Any] = orjson.loads(row["domain_tags"]) if row["domain_tags"] else {}
+            extra = domain_tags.pop(_PG_EXTRA_KEY, {})
             if row["evidence_ref"]:
                 domain_tags["evidence_ref"] = orjson.loads(row["evidence_ref"])
@@
                 assertion=assertion,
                 domain_tags=domain_tags,
+                source_date=extra.get("source_date"),
             )
         except Exception as exc:  # noqa: BLE001

# load_graph (:697). The two SELECT changes are the same in as_of (:1192)
@@
         async with pool.acquire() as conn:
             node_rows = await conn.fetch(f"""
-                SELECT n.concept_id, n.category, nv.title, nv.summary, nv.body_ref,
+                SELECT n.concept_id, n.category, nv.title, nv.summary, nv.body, nv.body_ref,
                        nv.source_id, nv.provenance, nv.assertion, nv.domain_tags
                 FROM {self._schema}.nodes n
@@
 
             edge_rows = await conn.fetch(f"""
-                SELECT src, dst, rel, provenance, confidence, assertion, evidence_ref
+                SELECT src, dst, rel, provenance, confidence, assertion, evidence_ref, domain_tags
                 FROM {self._schema}.edges
                 WHERE upper_inf(validity)

# history (:1245)
@@
                        body, body_ref, provenance, derived
                 FROM {self._schema}.node_versions
-                WHERE concept_id = $1
+                WHERE concept_id = $1 AND NOT isempty(validity)
                 ORDER BY lower(validity), version_id
                 """,
```
**Why**: `load_graph` returns bodies so that a later write of a loaded node does not lose them (spec §7 Known Shortcuts);
leave `# shortcut: bodies are loaded with the graph; load them on demand when a tenant no longer fits in memory` there.

### FILL IN checklist
- [ ] Docstrings of every new method (`Args`, `Returns`)
- [ ] Both SELECT statements of `as_of`, like in `load_graph`
- [ ] `import math`, `Literal`, `fts_document`
- [ ] test bodies below

---

## Acceptance Criteria

- [ ] `DATED_CASES` pass on Postgres
- [ ] 60 random load orders: the newest date is current and the history is right at every loaded date
- [ ] A future date becomes current, starts no later than now, and loading it again writes nothing
- [ ] Three identical loads of nodes, edges with assertion and confidence, and document slices leave one version of each
- [ ] A tag change keeps the source date and the vector; a late load never takes the vector of the current version
- [ ] Eight parallel loads that share people finish without a deadlock
- [ ] Nodes without `body` or `embedding_ref` keep the content hash that they have on `dev`
- [ ] The existing Postgres tests pass
- [ ] `ruff check` is clean on the files of this task, and no file outside the table above changes
- [ ] No public symbol, file or dependency beyond the ones this task declares

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_source_dates_postgres.py -q`
- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_postgres_conformance.py -q`
- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_persist_postgres.py -q`
- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_temporal_postgres.py -q`
- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_commit_protocol_postgres.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/knowledge/graphindex/test_source_dates_postgres.py — fixture like the one of test_postgres_conformance.py; skip without GRAPHINDEX_PG_DSN
async def test_random_histories(persistence, ctx): ...          # random.Random(7); compare history() with a Python model
async def test_future_date_is_clamped(persistence, ctx): ...
async def test_identical_loads_write_nothing(persistence, ctx): ...    # count rows; confidence 0.83, AssertionMeta
async def test_identical_slice_writes_nothing(persistence, ctx): ...
async def test_late_load_keeps_current_vector(persistence, ctx): ...
async def test_tag_change_keeps_date_and_vector(persistence, ctx): ... # load_graph, add a tag, persist_graph
async def test_parallel_loads_sharing_people(persistence, ctx): ...    # asyncio.gather of 8 loads, 20 people each
def test_hash_of_old_rows_is_stable(): ...                      # sha1 of the old formula for a node without body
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
9. **Close the task** with `parrot sdd task close TASK-6436 graphindex-attributes-temporal-crossing verified`; never move the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6436
- Feature: graphindex-attributes-temporal-crossing
- Implementation SHA: 07266c57b928f81ea8ae98b8473b78a23d540ed8
- Closed at (UTC): 2026-12-14T22:27:36+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 570.22s · Tokens: n/a |
