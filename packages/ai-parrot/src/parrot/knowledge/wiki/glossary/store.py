"""SQLite store for one glossary plane (FEAT-917)."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

import aiosqlite

from parrot.knowledge.wiki.glossary.models import REL_DEFINES, REL_RELATED
from parrot.knowledge.wiki.store import SQLiteWikiStore, WikiPageRecord

_GAPS_DDL = (
    "CREATE TABLE IF NOT EXISTS glossary_gaps ("
    " token TEXT PRIMARY KEY, count INTEGER NOT NULL, first_seen TEXT NOT NULL,"
    " last_seen TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open')"
)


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
            await self._upsert_pages_conn(conn, [page])
            await conn.execute(
                "DELETE FROM edges WHERE src = ? AND rel IN (?, ?)",
                (page.concept_id, REL_RELATED, REL_DEFINES),
            )
            if edges:
                await self._insert_edges_conn(conn, edges)
