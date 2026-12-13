"""GlossaryService — the only writer of a glossary plane (FEAT-917)."""

from __future__ import annotations

import asyncio
import logging
import re
import time
import unicodedata
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import AsyncIterator, Sequence

import aiosqlite

from parrot.knowledge.wiki.glossary.bank import load_bank, write_bank
from parrot.knowledge.wiki.glossary.gaps import GAP_RETENTION_DAYS
from parrot.knowledge.wiki.glossary.locations import DB_NAME
from parrot.knowledge.wiki.glossary.matcher import normalize_text
from parrot.knowledge.wiki.glossary.models import (
    ATTR_SENSE,
    ATTR_SOURCE_FILE,
    REL_DEFINES,
    REL_RELATED,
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
from parrot.knowledge.wiki.project import (
    find_shared_root,
    is_linked_worktree,
    load_effective_config,
    sqlite_policy_from_config,
)
from parrot.knowledge.wiki.glossary.store import GlossaryStore
from parrot.knowledge.wiki.store import WikiStoreBusy

try:
    import fcntl
except ImportError:  # pragma: no cover — non-POSIX hosts get no cross-process plane lock
    fcntl = None  # type: ignore[assignment]

VERSION_META_KEY = "glossary_version"
#: When record_gaps last purged stale open gaps (ISO-8601, UTC).
GAP_PURGE_META_KEY = "glossary_gaps_purged_at"
#: record_gaps purges stale open gaps at most this often.
GAP_PURGE_INTERVAL = timedelta(days=1)
#: Serializes the writers of one plane across processes: term write, bank compile and bank replace.
LOCK_NAME = ".glossary.lock"
LOCK_TIMEOUT_S = 120.0
WORKTREE_WRITE_REFUSAL = "glossary writes must run from the main checkout, not a linked worktree"


class GlossaryWriteRefused(ValueError):
    """A repository-plane write was attempted from a linked git worktree."""


@dataclass
class _PlaneHold:
    """Lock state of one plane inside one task context."""

    batching: bool = False
    stale: bool = False


#: Planes whose lock the current task context holds, keyed by resolved plane directory.
_HOLDS: ContextVar[dict[str, _PlaneHold] | None] = ContextVar("glossary_plane_holds", default=None)


def _spelling_key(name: str) -> str:
    """Compare names ignoring case, spacing and hyphenation, but not accents or other punctuation.

    Term ids fold accents, so ``Año`` and ``Ano`` (or ``が`` and ``か``) share an id; keeping the marks here
    makes such a pair a reported collision instead of one silently overwriting the other.
    """
    composed = unicodedata.normalize("NFKC", unicodedata.normalize("NFKC", name).casefold())
    return re.sub(r"[\s_-]+", " ", composed).strip()


def _utc(now: datetime | None) -> datetime:
    """Return ``now`` (default: the current time) as an aware UTC datetime."""
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return current.astimezone(timezone.utc)


def in_linked_worktree(start: Path) -> bool:
    """Whether the nearest git checkout at or above ``start`` is a linked worktree.

    Args:
        start: A directory inside the checkout (resolved by the caller).

    Returns:
        ``True`` for a linked worktree, ``False`` for a main checkout or outside any repository.
    """
    for candidate in (start, *start.parents):
        git_path = candidate / ".git"
        if git_path.exists():
            return is_linked_worktree(git_path)
    return False


@asynccontextmanager
async def _plane_lock(lock_path: Path, *, timeout_s: float) -> AsyncIterator[None]:
    """Hold an exclusive ``flock`` on ``lock_path``, polling so the event loop never blocks.

    Raises:
        TimeoutError: Another writer kept the lock for ``timeout_s`` seconds.
    """
    if fcntl is None:  # pragma: no cover — non-POSIX hosts
        yield
        return
    handle = lock_path.open("ab")
    try:
        deadline = time.monotonic() + timeout_s
        delay = 0.005
        while True:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"glossary plane is busy: another writer holds {lock_path}") from None
                await asyncio.sleep(delay)
                delay = min(delay * 2, 0.1)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    finally:
        handle.close()


class GlossaryService:
    """Add, read, list, deprecate and remove terms of one plane.

    Every mutation holds the plane lock from its checks through the bank rewrite. Wrap a series of
    mutations in :meth:`batch` to hold the lock once and compile the bank once at the end.
    """

    def __init__(
        self,
        store: GlossaryStore,
        plane_dir: Path,
        *,
        layer: GlossaryLayer = "repo",
        source_dir: Path | None = None,
        write_refusal: str | None = None,
    ) -> None:
        """Initialize a glossary service with an already configured store.

        Args:
            store: The plane's SQLite store.
            plane_dir: Directory holding ``glossary.db`` and ``bank.json``.
            layer: Layer name recorded in the compiled bank.
            source_dir: Tracked term-file directory of the repository plane.
            write_refusal: When set, term writes raise :class:`GlossaryWriteRefused` with this message.
        """
        self._store = store
        self.plane_dir = plane_dir
        self.layer = layer
        self.source_dir = source_dir
        self.write_refusal = write_refusal
        self._lock_key = str(plane_dir.resolve())
        self.logger = logging.getLogger(__name__)

    @classmethod
    def from_root(cls, root: Path | None = None) -> "GlossaryService":
        """Open the repository glossary plane at the effective shared project root.

        From a linked worktree the plane is the main checkout's, so term writes are refused there:
        the term files of the main checkout and of the worktree would otherwise disagree.
        """
        start = (root or Path.cwd()).resolve()
        shared_root = find_shared_root(start) or start
        config = load_effective_config(shared_root).config
        plane_dir = config.glossary_path(shared_root)
        plane_dir.mkdir(parents=True, exist_ok=True)
        store = GlossaryStore(
            plane_dir / DB_NAME,
            wiki_name="glossary",
            sqlite_policy=sqlite_policy_from_config(config),
        )
        refusal = WORKTREE_WRITE_REFUSAL if in_linked_worktree(start) else None
        return cls(store, plane_dir, source_dir=shared_root / config.glossary_source, write_refusal=refusal)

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

    def _ensure_writable_here(self) -> None:
        """Refuse a term write when this plane was opened from a linked worktree."""
        if self.write_refusal is not None:
            raise GlossaryWriteRefused(self.write_refusal)

    @asynccontextmanager
    async def _locked(self) -> AsyncIterator[_PlaneHold]:
        """Hold the plane lock; re-entrant within one task context."""
        holds = _HOLDS.get() or {}
        held = holds.get(self._lock_key)
        if held is not None:
            yield held
            return
        hold = _PlaneHold()
        async with _plane_lock(self.plane_dir / LOCK_NAME, timeout_s=LOCK_TIMEOUT_S):
            token = _HOLDS.set({**holds, self._lock_key: hold})
            try:
                yield hold
            finally:
                _HOLDS.reset(token)

    @asynccontextmanager
    async def batch(self) -> AsyncIterator[None]:
        """Group several changes: hold the plane lock throughout and rebuild the bank once at the end.

        The bank is rebuilt on exit when anything changed, also when the block raised, so it always
        matches the terms that were written.
        """
        async with self._locked() as hold:
            if hold.batching:
                yield
                return
            hold.batching = True
            try:
                yield
            finally:
                hold.batching = False
                if hold.stale:
                    hold.stale = False
                    await self._publish()

    async def add_term(
        self,
        term: GlossaryTerm,
        *,
        asserted_by: str | None = None,
        source_file: str | None = None,
        allow_rename: bool = False,
    ) -> str:
        """Upsert a term page, attrs and edges, then rebuild the compiled bank.

        The collision checks read the plane in the same write transaction as the upsert, and the
        plane lock also covers the bank rewrite, so concurrent writers cannot publish a bank that
        misses a term.
        """
        self._ensure_writable_here()
        term_id = term_id_for(term.name, term.sense)
        name_key = normalize_text(term.name)
        async with self._locked():
            async with self._store.glossary_transaction("glossary_write_term") as conn:
                stored = await self._store.read_terms_conn(conn)
                for stored_page, stored_attrs in stored:
                    if stored_page["concept_id"] != term_id:
                        continue
                    current = page_to_term(stored_page, stored_attrs)
                    recorded = stored_attrs.get(ATTR_SOURCE_FILE)
                    # The CLI and the add operation derive the file name from the id, so a colliding name arrives
                    # with the recorded file too: only the sync, which read that file, knows it was renamed.
                    same_file = allow_rename and source_file is not None and source_file == recorded
                    if _spelling_key(current.name) != _spelling_key(term.name) and not same_file:
                        raise ValueError(
                            f"{term.name!r} and {current.name!r} share the id {term_id}; give one a `sense`"
                        )
                    source_file = source_file or recorded
                for stored_page, stored_attrs in stored:
                    existing_id = stored_page["concept_id"]
                    if existing_id == term_id or normalize_text(str(stored_page.get("title", ""))) != name_key:
                        continue
                    if stored_attrs.get(ATTR_SENSE) is None or term.sense is None:
                        raise ValueError(f"name collision with {existing_id}; give both senses a `sense`")

                extra_attrs = {ATTR_SOURCE_FILE: source_file} if source_file else None
                page = term_to_page(term, asserted_by=asserted_by, extra_attrs=extra_attrs)
                edges = [(term_id, related_id, REL_RELATED, "asserted") for related_id in term.related] + [
                    (term_id, target, REL_DEFINES, "asserted") for target in term.defines
                ]
                await self._store.write_term_conn(conn, page, edges)
            await self._bump()
        return term_id

    async def _term_by_id(self, term_id: str) -> GlossaryTerm | None:
        """Return the term stored under exactly ``term_id``."""
        rows = await self._store.read_terms([term_id])
        return page_to_term(*rows[0]) if rows else None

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
        rows = await self._store.read_terms([ref])
        if rows:
            return page_to_term(*rows[0])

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
        candidates = [entry["term_id"] for entry in [*by_name, *by_alias] if isinstance(entry.get("term_id"), str)]
        if not candidates:
            return None
        found = {page["concept_id"]: (page, attrs) for page, attrs in await self._store.read_terms(candidates)}
        for term_id in candidates:
            if term_id in found:
                return page_to_term(*found[term_id])
        return None

    async def list_terms(self, *, status: TermStatus | None = None) -> list[GlossaryTerm]:
        """List glossary terms, optionally filtered by status (one read of the plane)."""
        terms: list[GlossaryTerm] = []
        for page, attrs in await self._store.read_terms():
            term = page_to_term(page, attrs)
            if status is None or term.status == status:
                terms.append(term)
        return terms

    async def list_term_sources(self) -> dict[str, str]:
        """Return source-file attributes keyed by term id."""
        return {
            page["concept_id"]: attrs[ATTR_SOURCE_FILE]
            for page, attrs in await self._store.read_terms()
            if attrs.get(ATTR_SOURCE_FILE)
        }

    async def remove_term(self, term_id: str) -> bool:
        """Remove a term page and all of its edges, rebuilding the bank if removed."""
        self._ensure_writable_here()
        async with self._locked():
            deleted = await self._store.delete_page(term_id)
            if deleted:
                await self._bump()
        return deleted

    async def deprecate_term(self, term_id: str, *, replaced_by: str | None = None) -> bool:
        """Mark a term deprecated while preserving its source-file attribute."""
        async with self._locked():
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
        """Recompile and atomically rewrite bank.json under the plane lock, returning its path."""
        async with self._locked():
            bank = await self.compile_bank()
            return write_bank(self.plane_dir, bank.model_dump(mode="json"))

    async def _bump(self) -> None:
        """Publish a new version and bank, or mark the running batch stale so it publishes once."""
        hold = (_HOLDS.get() or {}).get(self._lock_key)
        if hold is not None and hold.batching:
            hold.stale = True
            return
        await self._publish()

    async def _publish(self) -> None:
        """Stamp a new version and rewrite bank.json."""
        await self._store.set_meta(VERSION_META_KEY, str(time.time_ns()))
        await self.rebuild_bank()

    async def record_gaps(self, tokens: Sequence[str], *, now: datetime | None = None) -> int:
        """Upsert counters for ``tokens`` and return rows written.

        At most once per :data:`GAP_PURGE_INTERVAL` the same transaction also purges open gaps not
        seen for :data:`GAP_RETENTION_DAYS`. A busy writer lock is swallowed because glossary gap
        recording is best-effort.

        Args:
            tokens: Candidate tokens to count.
            now: Recording time (default: the current time).
        """
        if not tokens:
            return 0
        current_time = _utc(now)
        stamp = current_time.isoformat()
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
                        (token, stamp, stamp, token),
                    ) as cursor:
                        written += cursor.rowcount
                await self._purge_if_due(conn, current_time)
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
        async with self._locked():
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
        current_time = _utc(now)
        async with self._store.glossary_transaction("glossary_purge_gaps") as conn:
            return await self._purge_gaps_conn(conn, current_time)

    async def _purge_if_due(self, conn: aiosqlite.Connection, now: datetime) -> int:
        """Purge stale open gaps on ``conn`` unless the last purge is under GAP_PURGE_INTERVAL old."""
        async with conn.execute("SELECT value FROM meta WHERE key = ?", (GAP_PURGE_META_KEY,)) as cursor:
            row = await cursor.fetchone()
        if row is not None:
            try:
                elapsed = now - _utc(datetime.fromisoformat(str(row[0])))
            except ValueError:
                elapsed = None
            # A stamp in the future (clock moved back) does not postpone purging.
            if elapsed is not None and timedelta(0) <= elapsed < GAP_PURGE_INTERVAL:
                return 0
        return await self._purge_gaps_conn(conn, now)

    async def _purge_gaps_conn(self, conn: aiosqlite.Connection, now: datetime) -> int:
        """Delete open gaps last seen before the retention cutoff and stamp the purge time."""
        cutoff = (now - timedelta(days=GAP_RETENTION_DAYS)).isoformat()
        async with conn.execute(
            "DELETE FROM glossary_gaps WHERE status = 'open' AND last_seen < ?", (cutoff,)
        ) as cursor:
            removed = cursor.rowcount
        await conn.execute(
            "INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (GAP_PURGE_META_KEY, now.isoformat()),
        )
        return removed
