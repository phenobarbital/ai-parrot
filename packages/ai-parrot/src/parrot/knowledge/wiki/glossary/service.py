"""GlossaryService — the only writer of a glossary plane (FEAT-917)."""

from __future__ import annotations

import logging
import re
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Sequence

from parrot.knowledge.wiki.glossary.bank import load_bank, write_bank
from parrot.knowledge.wiki.glossary.gaps import GAP_RETENTION_DAYS
from parrot.knowledge.wiki.glossary.locations import DB_NAME
from parrot.knowledge.wiki.glossary.matcher import normalize_text
from parrot.knowledge.wiki.glossary.models import (
    ATTR_SOURCE_FILE,
    REL_DEFINES,
    REL_RELATED,
    TERM_CATEGORY,
    AliasBank,
    BankEntry,
    GapCandidate,
    GlossaryLayer,
    GlossaryTerm,
    TermStatus,
    page_to_term,
    term_id_for,
    term_to_page,
)
from parrot.knowledge.wiki.project import find_shared_root, load_effective_config, sqlite_policy_from_config
from parrot.knowledge.wiki.glossary.store import GlossaryStore
from parrot.knowledge.wiki.store import WikiStoreBusy

VERSION_META_KEY = "glossary_version"
_LIST_LIMIT = 100_000


def _spelling_key(name: str) -> str:
    """Compare names ignoring case, spacing and hyphenation, but not accents or other punctuation.

    Term ids fold accents, so ``Año`` and ``Ano`` (or ``が`` and ``か``) share an id; keeping the marks here
    makes such a pair a reported collision instead of one silently overwriting the other.
    """
    composed = unicodedata.normalize("NFKC", unicodedata.normalize("NFKC", name).casefold())
    return re.sub(r"[\s_-]+", " ", composed).strip()


class GlossaryService:
    """Add, read, list, deprecate and remove terms of one plane."""

    def __init__(
        self,
        store: GlossaryStore,
        plane_dir: Path,
        *,
        layer: GlossaryLayer = "repo",
        source_dir: Path | None = None,
    ) -> None:
        """Initialize a glossary service with an already configured store."""
        self._store = store
        self.plane_dir = plane_dir
        self.layer = layer
        self.source_dir = source_dir
        self.logger = logging.getLogger(__name__)

    @classmethod
    def from_root(cls, root: Path | None = None) -> "GlossaryService":
        """Open the repository glossary plane at the effective shared project root."""
        shared_root = find_shared_root(root) or (root or Path.cwd()).resolve()
        config = load_effective_config(shared_root).config
        plane_dir = config.glossary_path(shared_root)
        plane_dir.mkdir(parents=True, exist_ok=True)
        store = GlossaryStore(
            plane_dir / DB_NAME,
            wiki_name="glossary",
            sqlite_policy=sqlite_policy_from_config(config),
        )
        return cls(store, plane_dir, source_dir=shared_root / config.glossary_source)

    @classmethod
    def from_dir(
        cls,
        plane_dir: Path,
        *,
        layer: GlossaryLayer = "repo",
        read_only: bool = True,
    ) -> "GlossaryService":
        """Open a plane at an explicit directory, creating it only when writable."""
        db_path = plane_dir / DB_NAME
        if not read_only:
            plane_dir.mkdir(parents=True, exist_ok=True)
        if read_only and not db_path.is_file():
            store = GlossaryStore.unbuilt(db_path)
        else:
            store = GlossaryStore(db_path, wiki_name="glossary", read_only=read_only)
        return cls(store, plane_dir, layer=layer)

    @property
    def store(self) -> GlossaryStore:
        """Return the backing glossary store."""
        return self._store

    async def version(self) -> str:
        """Return the current version stamp, or an empty string for a new plane."""
        return await self._store.get_meta(VERSION_META_KEY) or ""

    async def add_term(
        self,
        term: GlossaryTerm,
        *,
        asserted_by: str | None = None,
        source_file: str | None = None,
        allow_rename: bool = False,
    ) -> str:
        """Upsert a term page, attrs and edges, then rebuild the compiled bank."""
        term_id = term_id_for(term.name, term.sense)
        current = await self._term_by_id(term_id)
        if current is not None:
            recorded = (await self._store.get_attrs(term_id)).get(ATTR_SOURCE_FILE)
            # The CLI and the add operation derive the file name from the id, so a colliding name arrives
            # with the recorded file too: only the sync, which read that file, knows it was renamed.
            same_file = allow_rename and source_file is not None and source_file == recorded
            if _spelling_key(current.name) != _spelling_key(term.name) and not same_file:
                raise ValueError(f"{term.name!r} and {current.name!r} share the id {term_id}; give one a `sense`")
            source_file = source_file or recorded
        for existing in await self.list_terms():
            existing_id = term_id_for(existing.name, existing.sense)
            if existing_id == term_id or normalize_text(existing.name) != normalize_text(term.name):
                continue
            if existing.sense is None or term.sense is None:
                raise ValueError(f"name collision with {existing_id}; give both senses a `sense`")

        extra_attrs = {ATTR_SOURCE_FILE: source_file} if source_file else None
        page = term_to_page(term, asserted_by=asserted_by, extra_attrs=extra_attrs)
        edges = [(term_id, related_id, REL_RELATED, "asserted") for related_id in term.related] + [
            (term_id, target, REL_DEFINES, "asserted") for target in term.defines
        ]
        await self._store.write_term(page, edges)
        await self._bump()
        return term_id

    async def _term_by_id(self, term_id: str) -> GlossaryTerm | None:
        """Return the term stored under exactly ``term_id``."""
        page = await self._store.get_page(term_id)
        if page is None or page.get("category") != TERM_CATEGORY:
            return None
        return page_to_term(page, await self._store.get_attrs(term_id))

    async def merge_with_existing(self, term: GlossaryTerm, supplied: set[str]) -> GlossaryTerm:
        """Apply only the ``supplied`` fields of ``term`` onto the stored term with the same id.

        Args:
            term: The term as built from the caller's arguments.
            supplied: Names of the fields the caller actually provided.

        Returns:
            ``term`` when its id is new, else the stored term with the supplied fields replaced.
        """
        current = await self._term_by_id(term_id_for(term.name, term.sense))
        if current is None:
            return term
        changes = {key: value for key, value in term.model_dump().items() if key in supplied}
        return GlossaryTerm.model_validate({**current.model_dump(), **changes})

    async def get_term(self, ref: str) -> GlossaryTerm | None:
        """Resolve a term id, canonical name, or alias through the compiled bank."""
        page = await self._store.get_page(ref)
        if page is not None and page.get("category") == TERM_CATEGORY:
            return page_to_term(page, await self._store.get_attrs(page["concept_id"]))

        bank = load_bank(self.plane_dir)
        if bank is None:
            return None
        normalized_ref = normalize_text(ref)
        entries = [entry for entry in bank.get("entries", []) if isinstance(entry, dict)]
        by_name = [entry for entry in entries if normalize_text(str(entry.get("name", ""))) == normalized_ref]
        by_alias = []
        for entry in entries:
            candidate = ref.strip() if entry.get("case_sensitive", False) else normalized_ref
            aliases = entry.get("aliases", [])
            if isinstance(aliases, list) and candidate in aliases:
                by_alias.append(entry)
        for entry in [*by_name, *by_alias]:
            term_id = entry.get("term_id")
            if not isinstance(term_id, str):
                continue
            page = await self._store.get_page(term_id)
            if page is not None and page.get("category") == TERM_CATEGORY:
                return page_to_term(page, await self._store.get_attrs(term_id))
        return None

    async def list_terms(self, *, status: TermStatus | None = None) -> list[GlossaryTerm]:
        """List glossary terms, optionally filtered by status."""
        pages = await self._store.list_pages(category=TERM_CATEGORY, limit=_LIST_LIMIT)
        terms: list[GlossaryTerm] = []
        for page in pages:
            full_page = await self._store.get_page(page["concept_id"]) or page
            term = page_to_term(full_page, await self._store.get_attrs(page["concept_id"]))
            if status is None or term.status == status:
                terms.append(term)
        return terms

    async def list_term_sources(self) -> dict[str, str]:
        """Return source-file attributes keyed by term id."""
        pages = await self._store.list_pages(category=TERM_CATEGORY, limit=_LIST_LIMIT)
        sources: dict[str, str] = {}
        for page in pages:
            source_file = (await self._store.get_attrs(page["concept_id"])).get(ATTR_SOURCE_FILE)
            if source_file:
                sources[page["concept_id"]] = source_file
        return sources

    async def remove_term(self, term_id: str) -> bool:
        """Remove a term page and all of its edges, rebuilding the bank if removed."""
        deleted = await self._store.delete_page(term_id)
        if deleted:
            await self._bump()
        return deleted

    async def deprecate_term(self, term_id: str, *, replaced_by: str | None = None) -> bool:
        """Mark a term deprecated while preserving its source-file attribute."""
        term = await self.get_term(term_id)
        if term is None:
            return False
        resolved_id = term_id_for(term.name, term.sense)
        source_file = (await self._store.get_attrs(resolved_id)).get(ATTR_SOURCE_FILE)
        deprecated = term.model_copy(update={"status": "deprecated", "replaced_by": replaced_by})
        await self.add_term(deprecated, source_file=source_file)
        return True

    async def compile_bank(self) -> AliasBank:
        """Build a deterministic alias bank from active and deprecated terms."""
        entries: list[BankEntry] = []
        for term in await self.list_terms():
            aliases: list[str] = []
            seen: set[str] = set()
            values = [term.name, *term.aliases]
            for value in values:
                alias = value.strip() if term.case_sensitive else normalize_text(value)
                if alias and alias not in seen:
                    seen.add(alias)
                    aliases.append(alias)
            entries.append(
                BankEntry(
                    term_id=term_id_for(term.name, term.sense),
                    name=term.name,
                    definition=term.definition,
                    aliases=aliases,
                    case_sensitive=term.case_sensitive,
                    status=term.status,
                    replaced_by=term.replaced_by,
                    related=list(term.related),
                    layer=self.layer,
                )
            )
        entries.sort(key=lambda entry: entry.term_id)
        return AliasBank(version=await self.version(), entries=entries)

    async def rebuild_bank(self) -> Path:
        """Recompile and atomically rewrite bank.json, returning its path."""
        bank = await self.compile_bank()
        return write_bank(self.plane_dir, bank.model_dump(mode="json"))

    async def _bump(self) -> None:
        await self._store.set_meta(VERSION_META_KEY, str(time.time_ns()))
        await self.rebuild_bank()

    async def record_gaps(self, tokens: Sequence[str]) -> int:
        """Upsert counters for ``tokens`` and return rows written.

        A busy writer lock is swallowed because glossary gap recording is best-effort.
        """
        if not tokens:
            return 0
        now = datetime.now(timezone.utc).isoformat()
        written = 0
        try:
            async with self._store.glossary_transaction("glossary_record_gaps") as conn:
                for token in tokens:
                    async with conn.execute(
                        """
                        INSERT INTO glossary_gaps (token, count, first_seen, last_seen, status)
                        SELECT ?, 1, ?, ?, 'open'
                        WHERE NOT EXISTS (
                            SELECT 1 FROM glossary_gaps WHERE token = ? AND status = 'dismissed'
                        )
                        ON CONFLICT(token) DO UPDATE SET
                            count = count + 1,
                            last_seen = excluded.last_seen
                        WHERE status != 'dismissed'
                        """,
                        (token, now, now, token),
                    ) as cursor:
                        written += cursor.rowcount
        except WikiStoreBusy:
            self.logger.debug("glossary gap recording skipped: writer busy")
            return 0
        return written

    async def list_gaps(self, *, status: str = "open", limit: int = 50) -> list[GapCandidate]:
        """Return gap rows ordered by count and recency, or [] before table creation."""
        if limit <= 0:
            return []
        async with self._store._read() as conn:
            async with conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'glossary_gaps'"
            ) as cursor:
                if await cursor.fetchone() is None:
                    return []
            async with conn.execute(
                """
                SELECT token, count, first_seen, last_seen, status
                FROM glossary_gaps
                WHERE status = ?
                ORDER BY count DESC, last_seen DESC
                LIMIT ?
                """,
                (status, limit),
            ) as cursor:
                rows = await cursor.fetchall()
        return [GapCandidate.model_validate(dict(row)) for row in rows]

    async def dismiss_gap(self, token: str) -> bool:
        """Mark a gap token as dismissed, returning whether it existed."""
        async with self._store.glossary_transaction("glossary_dismiss_gap") as conn:
            async with conn.execute(
                "UPDATE glossary_gaps SET status = 'dismissed' WHERE token = ?", (token,)
            ) as cursor:
                return cursor.rowcount > 0

    async def promote_gap(self, token: str, term: GlossaryTerm) -> str:
        """Add ``token`` as a term alias, write the term, then remove its gap row."""
        current = await self._term_by_id(term_id_for(term.name, term.sense))
        known = current.aliases if current is not None else []
        aliases = list(dict.fromkeys([*known, *term.aliases, token]))
        # Promoting onto an existing term keeps its body, relations and status.
        merged = await self.merge_with_existing(term, {"name", "definition"})
        promoted = GlossaryTerm.model_validate({**merged.model_dump(), "aliases": aliases})
        term_id = await self.add_term(promoted)
        async with self._store.glossary_transaction("glossary_promote_gap") as conn:
            await conn.execute("DELETE FROM glossary_gaps WHERE token = ?", (token,))
        return term_id

    async def purge_gaps(self, *, now: datetime | None = None) -> int:
        """Delete open gaps older than the configured retention window."""
        current_time = now or datetime.now(timezone.utc)
        if current_time.tzinfo is None:
            current_time = current_time.replace(tzinfo=timezone.utc)
        cutoff = (current_time.astimezone(timezone.utc) - timedelta(days=GAP_RETENTION_DAYS)).isoformat()
        async with self._store.glossary_transaction("glossary_purge_gaps") as conn:
            async with conn.execute(
                "DELETE FROM glossary_gaps WHERE status = 'open' AND last_seen < ?", (cutoff,)
            ) as cursor:
                return cursor.rowcount
