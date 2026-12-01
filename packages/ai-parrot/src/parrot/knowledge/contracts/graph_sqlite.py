"""Async SQLite projection for the contracts ontology.

Stores the loader's documents and typed edges without a database server.
Only the ten named contracts patterns are supported: AQL is never executed
or translated. Lexical search uses SQLite FTS5 (English Porter stemming),
so scores need not match ArangoSearch. The catalog remains authoritative.
"""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import aiosqlite

from parrot.knowledge.ontology.exceptions import TraversalPatternUnavailable
from parrot.knowledge.ontology.graph_store import UpsertResult
from parrot.knowledge.ontology.schema import TenantContext, TraversalPattern

_SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS documents (
    tenant TEXT NOT NULL, collection TEXT NOT NULL, key TEXT NOT NULL,
    body TEXT NOT NULL, UNIQUE(tenant, collection, key)
);
CREATE TABLE IF NOT EXISTS edges (
    tenant TEXT NOT NULL, collection TEXT NOT NULL,
    source TEXT NOT NULL, target TEXT NOT NULL, kind TEXT NOT NULL,
    body TEXT NOT NULL, PRIMARY KEY(tenant, collection, source, target, kind)
);
CREATE VIRTUAL TABLE IF NOT EXISTS documents_fts USING fts5(text, tokenize='porter unicode61');
CREATE TRIGGER IF NOT EXISTS documents_insert AFTER INSERT ON documents BEGIN
    INSERT INTO documents_fts(rowid, text) VALUES (new.rowid,
        coalesce(json_extract(new.body, '$.title'), '') || ' ' ||
        coalesce(json_extract(new.body, '$.summary'), '') || ' ' ||
        coalesce(json_extract(new.body, '$.text'), '') || ' ' ||
        coalesce(json_extract(new.body, '$.counterparty_names'), ''));
END;
CREATE TRIGGER IF NOT EXISTS documents_update AFTER UPDATE ON documents BEGIN
    DELETE FROM documents_fts WHERE rowid=old.rowid;
    INSERT INTO documents_fts(rowid, text) VALUES (new.rowid,
        coalesce(json_extract(new.body, '$.title'), '') || ' ' ||
        coalesce(json_extract(new.body, '$.summary'), '') || ' ' ||
        coalesce(json_extract(new.body, '$.text'), '') || ' ' ||
        coalesce(json_extract(new.body, '$.counterparty_names'), ''));
END;
"""

# Every query is static and bound to the tenant. JSON preserves the public
# document shapes expected by the loader and the retrieval revision gate.
_CTE = """WITH RECURSIVE d AS (
    SELECT collection, key, body, collection || '/' || key AS id
    FROM documents WHERE tenant=:tenant
      AND json_extract(body, '$._active') IS NOT 0
      AND json_extract(body, '$.active') IS NOT 0
), e AS (SELECT rowid AS edge_id, * FROM edges WHERE tenant=:tenant)
"""
_PATTERNS = {
    "contracts_requiring_standard": """
        SELECT json_object('contract', json(c.body), 'obligation', json(ob.body))
        FROM d std JOIN e r ON r.target=std.id AND r.collection='requires'
        JOIN d ob ON ob.id=r.source
        JOIN e i ON i.source=ob.id AND i.collection='imposed_by'
        JOIN d c ON c.id=i.target
        WHERE std.collection='compliance_standard' AND std.key=:standard_id
          AND json_extract(c.body, '$.status') IN (SELECT value FROM json_each(:statuses))
        ORDER BY json_extract(c.body, '$.title')
    """,
    "expiring_within": """
        SELECT body FROM d WHERE collection='contract'
          AND json_extract(body, '$.status')='active'
          AND json_extract(body, '$.expiration_date') BETWEEN :today AND :until
        ORDER BY json_extract(body, '$.expiration_date')
    """,
    "notice_deadlines_within": """
        SELECT json_set(body, '$.key_date', CASE
            WHEN json_extract(body, '$.auto_renew') AND json_extract(body, '$.notice_deadline') IS NOT NULL
            THEN json_extract(body, '$.notice_deadline') ELSE json_extract(body, '$.expiration_date') END) AS result
        FROM d WHERE collection='contract' AND json_extract(body, '$.status')='active'
          AND json_extract(result, '$.key_date') BETWEEN :today AND :until
        ORDER BY json_extract(result, '$.key_date')
    """,
    "contracts_with_party": """
        SELECT json_object('contract', json(c.body), 'role', json_extract(e.body, '$.role'))
        FROM d p JOIN e ON e.target=p.id AND e.collection='party_to' JOIN d c ON c.id=e.source
        WHERE p.collection='party' AND p.key=:party_id
        ORDER BY json_extract(c.body, '$.effective_date') DESC
    """,
    "contract_family": """
        , walk(id, depth, rel, visited) AS (
            SELECT id, 0, '', ',' FROM d WHERE collection='contract' AND key=:contract_id
            UNION
            SELECT CASE WHEN e.source=w.id THEN e.target ELSE e.source END, w.depth+1, e.collection,
                   w.visited || e.edge_id || ','
            FROM walk w JOIN e ON (e.source=w.id OR e.target=w.id)
            WHERE e.collection IN ('governed_by', 'amends') AND w.depth<3
              AND instr(w.visited, ',' || e.edge_id || ',')=0
        ), ranked AS (
            SELECT d.body, w.rel, w.depth, row_number() OVER (PARTITION BY w.id ORDER BY w.depth, w.rel) AS rank
            FROM walk w JOIN d ON d.id=w.id WHERE w.depth>0
        )
        SELECT json_object('root', json(body), 'family', json((
            SELECT json_group_array(json_object('contract', json(body), 'rel', rel, 'depth', depth))
            FROM ranked WHERE rank=1
        ))) FROM d WHERE collection='contract' AND key=:contract_id
    """,
    "signatories_of": """
        SELECT json_object('person', json(p.body), 'signed_on', json_extract(e.body, '$.signed_on'),
                           'on_behalf_of', json_extract(e.body, '$.on_behalf_of'))
        FROM d c JOIN e ON e.source=c.id AND e.collection='signed_by' JOIN d p ON p.id=e.target
        WHERE c.collection='contract' AND c.key=:contract_id
    """,
    "obligations_of_contract": """
        SELECT ob.body FROM d c JOIN e ON e.target=c.id AND e.collection='imposed_by'
        JOIN d ob ON ob.id=e.source WHERE c.collection='contract' AND c.key=:contract_id
          AND (:kind IS NULL OR json_extract(ob.body, '$.kind')=:kind)
        ORDER BY json_extract(ob.body, '$.kind'), json_extract(ob.body, '$.page')
    """,
    "contract_in_force": """
        SELECT v.value FROM d c, json_each(c.body, '$.versions') v
        WHERE c.collection='contract' AND c.key=:contract_id
          AND json_extract(v.value, '$.valid_from')<=:as_of
          AND (json_extract(v.value, '$.valid_to') IS NULL OR json_extract(v.value, '$.valid_to')>:as_of)
    """,
    "my_contracts": """
        , reports(id, depth) AS (
            SELECT :user_id, 0 UNION
            SELECT e.source, r.depth+1 FROM reports r JOIN e ON e.target=r.id
            WHERE e.collection='reports_to' AND r.depth<10
        )
        SELECT json_object('contract', json(c.body), 'owner', json(o.body))
        FROM d c JOIN e ON e.source=c.id AND e.collection='owned_by' JOIN d o ON o.id=e.target
        WHERE c.collection='contract' AND o.id IN (SELECT id FROM reports)
        ORDER BY json_extract(c.body, '$.expiration_date')
    """,
    "search_contracts": """
        SELECT json_object('doc', json(doc.body), 'score', -bm25(documents_fts), 'collection', doc.collection)
        FROM documents_fts JOIN documents doc ON doc.rowid=documents_fts.rowid
        WHERE documents_fts MATCH :query AND doc.tenant=:tenant
          AND doc.collection IN ('contract', 'party', 'obligation')
          AND json_extract(doc.body, '$._active') IS NOT 0 AND json_extract(doc.body, '$.active') IS NOT 0
        ORDER BY bm25(documents_fts), doc.collection, doc.key LIMIT :top_k
    """,
}


class SQLiteContractGraphStore:
    """Contracts document/edge projection in a tenant-isolated SQLite file.

    Args:
        path: Persistent database file; parent directories are created on open.

    Connections are scoped to each operation, so no background connection
    survives shutdown. This is intentionally not a general AQL backend.
    """

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path).expanduser()
        self._initialized = False

    @asynccontextmanager
    async def _connect(self) -> AsyncIterator[aiosqlite.Connection]:
        """Open a bounded connection and initialize the schema on first use."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        async with aiosqlite.connect(self.path, timeout=30) as db:
            if not self._initialized:
                await db.executescript(_SCHEMA)
                self._initialized = True
            yield db
            await db.commit()

    async def initialize_tenant(self, ctx: TenantContext) -> None:
        """Ensure the shared schema exists; every operation binds the tenant."""
        async with self._connect():
            pass

    async def upsert_nodes(
        self, ctx: TenantContext, collection: str, nodes: list[dict[str, Any]], key_field: str
    ) -> UpsertResult:
        """Atomically merge and reactivate a batch, retaining stable document IDs."""
        result = UpsertResult()
        async with self._connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            for node in nodes:
                key = str(node[key_field])
                async with db.execute(
                    "SELECT body FROM documents WHERE tenant=? AND collection=? AND key=?",
                    (ctx.tenant_id, collection, key),
                ) as cursor:
                    row = await cursor.fetchone()
                old = json.loads(row[0]) if row else {}
                document = {**old, **node, "_key": key, "_id": f"{collection}/{key}", "_active": True}
                if not row:
                    result.inserted += 1
                elif document == old:
                    result.unchanged += 1
                else:
                    result.updated += 1
                await db.execute(
                    "INSERT INTO documents(tenant, collection, key, body) VALUES(?, ?, ?, ?) "
                    "ON CONFLICT(tenant, collection, key) DO UPDATE SET body=excluded.body",
                    (ctx.tenant_id, collection, key, json.dumps(document)),
                )
        return result

    async def get_all_nodes(self, ctx: TenantContext, collection: str) -> list[dict[str, Any]]:
        """Read non-deleted nodes, including catalog-inactive documents for reconciliation."""
        async with self._connect() as db:
            async with db.execute(
                "SELECT body FROM documents WHERE tenant=? AND collection=? "
                "AND json_extract(body, '$._active') IS NOT 0 ORDER BY key",
                (ctx.tenant_id, collection),
            ) as cursor:
                return [json.loads(row[0]) for row in await cursor.fetchall()]

    async def soft_delete_nodes(self, ctx: TenantContext, collection: str, keys: list[str]) -> None:
        """Preserve documents while excluding them from retrieval and publication reads."""
        async with self._connect() as db:
            await db.executemany(
                "UPDATE documents SET body=json_set(body, '$._active', json('false')) "
                "WHERE tenant=? AND collection=? AND key=?",
                [(ctx.tenant_id, collection, key) for key in keys],
            )

    async def create_edges(self, ctx: TenantContext, collection: str, edges: list[dict[str, Any]]) -> int:
        """Insert typed edges idempotently; property changes are reconciled by the loader."""
        created = 0
        async with self._connect() as db:
            for edge in edges:
                source, target = edge["_from"], edge["_to"]
                kind = edge.get("kind") or collection
                body = {**edge, "source_id": source, "target_id": target, "kind": kind}
                async with db.execute(
                    "INSERT OR IGNORE INTO edges VALUES(?, ?, ?, ?, ?, ?)",
                    (ctx.tenant_id, collection, source, target, kind, json.dumps(body)),
                ) as cursor:
                    created += cursor.rowcount
        return created

    async def get_all_edges(self, ctx: TenantContext, collection: str) -> list[dict[str, Any]]:
        """Read the tenant's edges for reconciliation and publication verification."""
        async with self._connect() as db:
            async with db.execute(
                "SELECT body FROM edges WHERE tenant=? AND collection=? ORDER BY source, target, kind",
                (ctx.tenant_id, collection),
            ) as cursor:
                return [json.loads(row[0]) for row in await cursor.fetchall()]

    async def edges_incident(self, ctx: TenantContext, collection: str, node_id: str) -> list[dict[str, Any]]:
        """Read incoming and outgoing edges when retracting a contract."""
        async with self._connect() as db:
            async with db.execute(
                "SELECT body FROM edges WHERE tenant=? AND collection=? AND (source=? OR target=?) "
                "ORDER BY source, target, kind",
                (ctx.tenant_id, collection, node_id, node_id),
            ) as cursor:
                return [json.loads(row[0]) for row in await cursor.fetchall()]

    async def remove_edge_by_triple(
        self, ctx: TenantContext, collection: str, source_id: str, target_id: str, kind: str
    ) -> bool:
        """Remove only the specified tenant's typed edge."""
        async with self._connect() as db:
            async with db.execute(
                "DELETE FROM edges WHERE tenant=? AND collection=? AND source=? AND target=? AND kind=?",
                (ctx.tenant_id, collection, source_id, target_id, kind),
            ) as cursor:
                return bool(cursor.rowcount)

    async def execute_pattern(
        self,
        ctx: TenantContext,
        pattern: TraversalPattern,
        params: Mapping[str, Any],
        collection_binds: Mapping[str, str] | None = None,
    ) -> list[dict[str, Any]]:
        """Execute a declared contracts pattern with static SQL and bound values.

        Authorization and catalog revision validation remain the caller's
        responsibility, as for the Arango store. Custom collection remapping
        and undeclared patterns are rejected rather than silently ignored.
        """
        name = next((name for name, declared in ctx.ontology.traversal_patterns.items() if declared == pattern), None)
        if name not in _PATTERNS:
            raise TraversalPatternUnavailable("SQLite contracts projection requires a known contracts pattern")
        if any(key.lstrip("@") != value for key, value in (collection_binds or {}).items()):
            raise ValueError("SQLite contracts projection uses the canonical contracts collections")
        binds = {**params, "tenant": ctx.tenant_id}
        if name == "contracts_requiring_standard":
            binds["statuses"] = json.dumps(params["statuses"])
        if name == "search_contracts":
            terms = re.findall(r"\w+", str(params["query"]), flags=re.UNICODE)
            if not terms:
                return []
            binds["query"] = " OR ".join(f'"{term}"' for term in terms)
            binds["top_k"] = max(1, min(int(params.get("top_k", 10)), 100))
        async with self._connect() as db:
            async with db.execute(_CTE + _PATTERNS[name], binds) as cursor:
                return [json.loads(row[0]) for row in await cursor.fetchall()]
