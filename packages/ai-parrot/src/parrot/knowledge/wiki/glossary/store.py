"""SQLite store for one glossary plane (FEAT-917)."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator, Sequence

import aiosqlite

from parrot.knowledge.wiki.glossary.models import REL_DEFINES, REL_RELATED, TERM_CATEGORY
from parrot.knowledge.wiki.store import SQLiteWikiStore, WikiPageRecord

_GAPS_DDL = (
    "CREATE TABLE IF NOT EXISTS glossary_gaps ("
    " token TEXT PRIMARY KEY, count INTEGER NOT NULL, first_seen TEXT NOT NULL,"
    " last_seen TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open')"
)
# The columns ``get_page`` returns, body included, so a bulk read yields the same page dicts.
_TERM_COLUMNS = (
    "concept_id, node_id, title, category, summary, source_id, token_count,"
    " created_at, updated_at, origin, asserted_by, content_hash, body"
)
_ID_CHUNK = 500

#: One stored term: its page row and its string attributes.
TermRow = tuple[dict[str, Any], dict[str, str]]


class GlossaryStore(SQLiteWikiStore):
    """SQLiteWikiStore specialisation for glossary.db: adds the glossary_gaps table."""

    @classmethod
    def unbuilt(cls, db_path: Path) -> "GlossaryStore":
        """Return a read-only handle for a plane that does not exist yet, creating nothing.

        The base constructor refuses a missing read-only database, so it runs against an existing
        file (no side effects in read-only mode) and the path is repointed afterwards.
        """
        store = cls(Path(__file__), wiki_name="glossary", read_only=True)
        store._db_path = db_path
        return store

    @asynccontextmanager
    async def glossary_transaction(self, operation: str) -> AsyncIterator[aiosqlite.Connection]:
        """Yield a connection inside ``_write(operation)`` and create glossary_gaps."""
        async with self._write(operation) as conn:
            await conn.execute(_GAPS_DDL)
            yield conn

    async def write_term(self, page: WikiPageRecord, edges: list[tuple]) -> None:
        """Upsert a page and replace its outgoing glossary edges atomically."""
        async with self.glossary_transaction("glossary_write_term") as conn:
            await self.write_term_conn(conn, page, edges)

    async def write_term_conn(self, conn: aiosqlite.Connection, page: WikiPageRecord, edges: list[tuple]) -> None:
        """Upsert a page and replace its outgoing glossary edges on an open write transaction."""
        await self._upsert_pages_conn(conn, [page])
        await conn.execute(
            "DELETE FROM edges WHERE src = ? AND rel IN (?, ?)",
            (page.concept_id, REL_RELATED, REL_DEFINES),
        )
        if edges:
            await self._insert_edges_conn(conn, edges)

    async def read_terms(self, concept_ids: Sequence[str] | None = None) -> list[TermRow]:
        """Read term pages and their attributes over a single connection.

        Args:
            concept_ids: Only these ids, or every term when ``None``.

        Returns:
            ``(page, attrs)`` pairs, most recently updated first.
        """
        async with self._read() as conn:
            return await self.read_terms_conn(conn, concept_ids)

    async def read_terms_conn(
        self,
        conn: aiosqlite.Connection,
        concept_ids: Sequence[str] | None = None,
    ) -> list[TermRow]:
        """Read term pages and their attributes on an open connection (read or write).

        Args:
            conn: Connection from ``_read()`` or ``glossary_transaction()``.
            concept_ids: Only these ids, or every term when ``None``.

        Returns:
            ``(page, attrs)`` pairs, most recently updated first.
        """
        pages: list[dict[str, Any]] = []
        base = f"SELECT {_TERM_COLUMNS} FROM pages WHERE category = ?"  # noqa: S608 — constant column list
        if concept_ids is None:
            async with conn.execute(base + " ORDER BY updated_at DESC", (TERM_CATEGORY,)) as cursor:
                pages = [dict(row) for row in await cursor.fetchall()]
        else:
            wanted = list(dict.fromkeys(concept_ids))
            for start in range(0, len(wanted), _ID_CHUNK):
                chunk = wanted[start : start + _ID_CHUNK]
                marks = ",".join("?" for _ in chunk)
                async with conn.execute(
                    f"{base} AND concept_id IN ({marks}) ORDER BY updated_at DESC",  # noqa: S608 — placeholders only
                    (TERM_CATEGORY, *chunk),
                ) as cursor:
                    pages.extend(dict(row) for row in await cursor.fetchall())
        attrs = await self._read_attrs_conn(conn, [page["concept_id"] for page in pages])
        return [(page, attrs[page["concept_id"]]) for page in pages]
