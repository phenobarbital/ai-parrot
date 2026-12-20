"""Multi-wiki federation for the LLM Wiki (FEAT-450).

A repository's wiki is one *plane*. Real work spans several: the sibling
libraries a project depends on, an Obsidian vault of notes, a corpus of
legislation held in ArangoDB. This module composes them.

Namespaces are **declared** in ``project.py`` (``.parrot/wiki.json`` and
the per-user ``PARROT_HOME/wikis.json``); here they are **resolved** into
opened stores (:func:`resolve_namespaces`) and composed behind one
:class:`BaseWikiStore` (:class:`FederatedWikiStore`) that the CLI, the
``AbstractTool`` wrappers and the MCP server can hold in place of a
plain store.

Three rules shape the design:

* **Foreign planes are read-only.** A read of another project's wiki
  never migrates, mutates, or even creates a sidecar next to it — SQLite
  namespaces are opened with ``read_only=True``.
* **Local ids stay unprefixed.** Only foreign pages are qualified
  ``<ns>::<id>``; the underlying stores never see the prefix. One narrow
  exception (FEAT-532 §8): a **locally-owned edge's destination** may be
  a foreign-qualified id, stored verbatim — a local page is allowed to
  *reference* a foreign one (e.g. Luau code referencing the Roblox API
  plane). The edge's *source* must still be local, and every other write
  path (pages, deletes, embeddings) is unaffected.
* **A broken namespace is a note, not a failure.** An unbuilt plane or
  an unreachable server is recorded as a :class:`NamespaceSkip` and the
  remaining namespaces still answer.
"""

from __future__ import annotations

import asyncio
import logging
import re
import sqlite3
from collections.abc import Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass
from itertools import zip_longest
from pathlib import Path
from typing import Any, Literal

from parrot.knowledge.wiki import store as wiki_store
from parrot.knowledge.wiki.context import qualify_id, split_namespaced_id
from parrot.knowledge.wiki.project import (
    WikiNamespaceConfig,
    WikiProjectConfig,
    load_effective_config,
    load_global_registry,
    merge_namespaces,
    resolve_arango_params,
    resolve_entry_base,
)
from parrot.knowledge.wiki.store import (
    AttrsUnsupportedError,
    BaseWikiStore,
    SQLitePragmaPolicy,
    SQLiteWikiStore,
    WikiPageRecord,
    create_wiki_store,
)
from pydantic import BaseModel

logger = logging.getLogger(__name__)

#: Default seconds allowed for an ArangoDB namespace to connect before it
#: is skipped as unreachable.
DEFAULT_ARANGO_TIMEOUT = 5.0

#: Routing selectors that are not namespace names.
SELECTOR_ALL = "all"
SELECTOR_LOCAL = "local"

#: Leading ``<kind>`` of an unqualified id (``issue`` in ``issue:xyz``). Any kind matches: which kinds are
#: overlay-owned is decided by each namespace's ``overlay_prefixes`` (FEAT-566 M13), never by a list here.
#: A ``<ns>::`` prefix does not match.
_BARE_ID_KIND_RE = re.compile(r"^([A-Za-z][A-Za-z0-9_-]*):(?!:)")


class NamespaceSkip(BaseModel):
    """A namespace that could not be served, and why.

    Attributes:
        name: Namespace name.
        reason: ``unbuilt`` (no plane yet), ``unreachable`` (open or
            query failed), or ``invalid`` (the entry itself is broken).
        detail: Human-readable cause.
        hint: Optional command that would fix it.
    """

    name: str
    reason: Literal["unbuilt", "unreachable", "invalid"]
    detail: str = ""
    hint: str = ""


@dataclass
class NamespaceHandle:
    """An opened namespace, ready to be read.

    Attributes:
        name: Namespace name (the ``<ns>`` of ``<ns>::<id>``).
        store: The opened backing store.
        config: Declaration this handle was resolved from.
        origin: Which registry declared it (``repo`` or ``global``).
        storage_dir: On-disk plane directory, when the backend has one.
        read_only: Whether the store was opened read-only.
    """

    name: str
    store: BaseWikiStore
    config: WikiNamespaceConfig
    origin: Literal["repo", "global"] = "repo"
    storage_dir: Path | None = None
    read_only: bool = True

    @property
    def kind(self) -> str:
        """Entry kind of the declaration (``path``/``store``/…)."""
        return self.config.kind

    @property
    def backend(self) -> str:
        """Backend serving this namespace."""
        return self.config.backend

    @property
    def weight(self) -> float:
        """Score multiplier applied when merging this namespace."""
        return self.config.weight


# ---------------------------------------------------------------------------
# Resolution
# ---------------------------------------------------------------------------


class StalePlaneError(RuntimeError):
    """A foreign plane predates the current schema and needs a rebuild.

    Read-only mode deliberately never migrates a foreign plane, so a
    plane missing post-schema columns would otherwise fail every query
    with a raw ``no such column`` error. Detecting it at open time turns
    that into an actionable skip.
    """


class UnpublishedGenerationError(FileNotFoundError):
    """A generation-published store has no valid published generation.

    The experience plane publishes ``generations/<generation>/wiki.db``
    selected by its ``index.json`` marker. When the marker is absent,
    malformed, or names a missing generation, the namespace cannot be
    opened until ``parrot sdd experience rebuild`` publishes one.
    """


async def _assert_plane_readable(store: BaseWikiStore) -> None:
    """Reject a foreign SQLite plane whose schema predates this code.

    Read-only mode deliberately never migrates a foreign plane, so a
    plane missing post-schema columns would fail every query with a raw
    ``no such column`` error surfaced as an opaque "unreachable" skip.
    Detect it once, at open time, and say what to do about it.

    The probe runs through the store's OWN connection ladder rather than
    a second raw connection, so it inherits the no-sidecar guarantee and
    cannot leak a handle onto the foreign plane.

    Args:
        store: A freshly opened namespace store.

    Raises:
        StalePlaneError: A migration column is missing, or the plane
            cannot be inspected.
    """
    from parrot.knowledge.wiki.store import _MIGRATION_COLUMNS, SQLiteWikiStore

    if not isinstance(store, SQLiteWikiStore) or not store.read_only:
        return
    try:
        # Private, but this is the only way to reuse the immutable /
        # mode=ro ladder the read-only guarantee depends on.
        async with store._read() as conn:
            for table, columns in _MIGRATION_COLUMNS.items():
                async with conn.execute(f"PRAGMA table_info({table})") as cur:
                    present = {row["name"] for row in await cur.fetchall()}
                if not present:
                    continue
                missing = sorted({name for name, _ in columns} - present)
                if missing:
                    raise StalePlaneError(
                        f"plane at {store.db_path} predates the current "
                        f"schema (missing {table}."
                        f"{', '.join(missing)})"
                    )
    except sqlite3.Error as exc:
        raise StalePlaneError(f"plane at {store.db_path} could not be inspected: {exc}") from exc


def _generation_plane(storage_dir: Path) -> tuple[Path | None, bool]:
    """Resolve a generation-published plane and detect generation-managed stores.

    Lazily imports ``published_generation_dir`` to keep federation import-light.

    Args:
        storage_dir: The store directory to inspect.

    Returns:
        ``(published, managed)`` where ``published`` is the selected
        generation directory (or ``None``), and ``managed`` is ``True``
        when the directory is a generation-published plane (has marker,
        generations directory, or events.jsonl).
    """
    from parrot.knowledge.wiki.experience.index import published_generation_dir

    published = published_generation_dir(storage_dir)
    managed = (
        published is not None or (storage_dir / "generations").is_dir() or (storage_dir / "events.jsonl").is_file()
    )
    return published, managed


class _PublishedGenerationStore(SQLiteWikiStore):
    """Read-only store that follows the published generation of a plane.

    A rebuild publishes a new generation and prunes older ones, so a path
    fixed at open time would serve stale data and then stop opening. The base
    store connects per operation through ``_db_path``; resolving that through
    the marker keeps a long-lived handle current.

    Args:
        plane_dir: Directory holding the ``index.json`` marker.
        generation_dir: Generation published when the store is opened.
        wiki_name: Wiki name of the namespace.
    """

    def __init__(self, plane_dir: Path, generation_dir: Path, *, wiki_name: str) -> None:
        self._plane_dir = plane_dir
        super().__init__(
            generation_dir / "wiki.db",
            wiki_name=wiki_name,
            read_only=True,
            sqlite_policy=SQLitePragmaPolicy(),
        )

    @property
    def _db_path(self) -> Path:
        """Database of the current generation, or the last one that resolved."""
        published, _ = _generation_plane(self._plane_dir)
        if published is not None:
            self._last_db_path = published / "wiki.db"
        return self._last_db_path

    @_db_path.setter
    def _db_path(self, value: Path) -> None:
        self._last_db_path = value


def _entry_target(cfg: WikiNamespaceConfig) -> str | None:
    """The on-disk target of a namespace entry, ``None`` for a server-hosted one."""
    return None if cfg.kind == "database" else cfg.target


def _resolve_dir(value: str, base_dir: Path) -> Path:
    """Expand ``value`` and resolve it against ``base_dir`` when relative."""
    candidate = Path(value).expanduser()
    if not candidate.is_absolute():
        candidate = base_dir / candidate
    return candidate


def _arango_config_for(cfg: WikiNamespaceConfig) -> WikiProjectConfig:
    """Build the throwaway project config an ArangoDB entry resolves through."""
    return WikiProjectConfig(
        wiki_name=cfg.database or "codebase",
        backend="arangodb",
        arango_database=cfg.database,
        arango_credentials_env=cfg.credentials_env,
    )


async def _open_project_plane(
    name: str,
    cfg: WikiNamespaceConfig,
    project_root: Path,
    *,
    read_only: bool,
    arango_timeout: float,
) -> tuple[BaseWikiStore, Path | None]:
    """Open the plane of another wiki project (``path`` / ``vault`` kinds).

    The project's own ``.parrot/wiki.json`` decides where its plane lives
    and which backend serves it — a vault is resolved exactly like a
    project root (spec Delta 2), defaulting to ``<vault>/.parrot/wiki``.

    Args:
        name: Namespace name (used for the wiki name / error text).
        cfg: Namespace declaration.
        project_root: Resolved project (or vault) root.
        read_only: Open the plane read-only.
        arango_timeout: Seconds allowed for an ArangoDB connect.

    Returns:
        ``(store, storage_dir)``; ``storage_dir`` is ``None`` for
        server-hosted backends.

    Raises:
        FileNotFoundError: When the root or its sqlite plane is missing.
    """
    if not project_root.is_dir():
        raise FileNotFoundError(f"namespace {name!r} root does not exist: {project_root}")
    # The FOREIGN root's own environment/overlay applies here, not the
    # local project's — env still resolves from the process environment
    # only (FEAT-461).
    foreign = load_effective_config(project_root).config
    if foreign.backend == "arangodb":
        store = await _open_arango(
            arango_params=resolve_arango_params(foreign),
            database=foreign.arango_database or "",
            wiki_name=foreign.wiki_name,
            text_analyzer=foreign.arango_text_analyzer,
            timeout=arango_timeout,
            read_only=read_only,
        )
        return store, None
    storage_dir = foreign.storage_path(project_root)
    store = _open_local_plane(
        storage_dir,
        wiki_name=foreign.wiki_name,
        backend=foreign.backend,
        read_only=read_only,
    )
    await _assert_plane_readable(store)
    return store, storage_dir


def _open_local_plane(
    storage_dir: Path,
    *,
    wiki_name: str,
    backend: str,
    read_only: bool,
) -> BaseWikiStore:
    """Open an on-disk plane, honouring read-only mode.

    ``create_wiki_store`` (and ``SQLiteWikiStore``'s writable path)
    create directories; a read-only open must not, so the sqlite store is
    constructed directly.

    Args:
        storage_dir: Plane directory.
        wiki_name: Wiki name recorded in / read from the plane.
        backend: ``sqlite`` or ``memory``.
        read_only: Open read-only.

    Returns:
        The opened store.

    Raises:
        FileNotFoundError: When ``read_only`` and the plane is unbuilt.
    """
    if backend == "sqlite" and read_only:
        # A foreign, read-only plane gets the bounded busy wait but never
        # write or performance pragmas — `_read` on a read-only store
        # never reaches `_apply_pragmas(writable=True)` anyway, so this
        # is belt-and-braces. Federation resolves FOREIGN namespaces, so
        # the local project config does not apply here; the policy's own
        # defaults (15s, performance_pragmas=False) are what spec §2 asks
        # for.
        return SQLiteWikiStore(
            storage_dir / "wiki.db",
            wiki_name=wiki_name,
            read_only=True,
            sqlite_policy=SQLitePragmaPolicy(),
        )
    if backend == "memory" and read_only and not (storage_dir / "pages").exists():
        raise FileNotFoundError(f"read-only wiki store has no plane at {storage_dir / 'pages'}")
    return create_wiki_store(storage_dir, wiki_name=wiki_name, backend=backend)


async def _open_arango(
    *,
    arango_params: dict[str, Any],
    database: str,
    wiki_name: str,
    text_analyzer: str,
    timeout: float,
    read_only: bool,
) -> BaseWikiStore:
    """Probe an ArangoDB plane under a timeout, then hand it back closed.

    Two things this must NOT do (FEAT-450 review):

    * **Provision.** ``initialize()`` creates the database, its five
      collections and the search view. For a foreign namespace that
      turns a typo'd ``database:`` into a brand-new empty database on
      someone else's server, and makes "unbuilt" unreportable. With
      ``read_only=True`` the store verifies instead of creating.
    * **Keep the probe connection.** Namespace resolution runs on a
      throwaway loop (``asyncio.run`` in the CLI, a worker thread in the
      MCP server); an aiohttp session opened there is dead by the time
      a read arrives on the serving loop. The connection is closed after
      the probe, and ``_ensure_init`` re-opens it lazily on whatever
      loop actually uses the store.

    Args:
        arango_params: Connection params from :func:`resolve_arango_params`.
        database: Database name holding the plane.
        wiki_name: Wiki name (used when ``database`` is empty).
        text_analyzer: ArangoSearch analyzer for FTS.
        timeout: Seconds allowed for the probe.
        read_only: Verify the plane instead of provisioning it.

    Returns:
        The (disconnected) store, proven reachable.

    Raises:
        TimeoutError: The server did not answer in time.
        FileNotFoundError: ``read_only`` and the plane does not exist.
    """
    from parrot.knowledge.wiki.arango_store import ArangoDBWikiStore

    store = ArangoDBWikiStore(
        arango_params=arango_params,
        database=database,
        wiki_name=wiki_name,
        text_analyzer=text_analyzer,
        read_only=read_only,
    )
    await asyncio.wait_for(store.initialize(), timeout=timeout)
    await store.close()
    return store


async def open_namespace_store(
    name: str,
    cfg: WikiNamespaceConfig,
    *,
    base_dir: Path,
    read_only: bool = True,
    arango_timeout: float = DEFAULT_ARANGO_TIMEOUT,
) -> tuple[BaseWikiStore, Path | None]:
    """Open the single store behind one namespace declaration.

    This is both the read path (``read_only=True``, used by
    :func:`resolve_namespaces`) and the ``--ns <name>`` write path
    (``read_only=False``, spec U2) — the latter bypasses the federation
    entirely and hands the caller that one plane, writable.

    Args:
        name: Namespace name.
        cfg: Namespace declaration.
        base_dir: Directory relative paths resolve against (see
            :func:`parrot.knowledge.wiki.project.resolve_entry_base`).
        read_only: Open the plane read-only.
        arango_timeout: Seconds allowed for an ArangoDB connect.

    Returns:
        ``(store, storage_dir)``; ``storage_dir`` is ``None`` for
        server-hosted backends.

    Raises:
        FileNotFoundError: The plane (or its root) does not exist.
        TimeoutError: An ArangoDB namespace did not answer in time.
    """
    kind = cfg.kind
    if kind in ("path", "vault"):
        return await _open_project_plane(
            name,
            cfg,
            _resolve_dir(cfg.target, base_dir),
            read_only=read_only,
            arango_timeout=arango_timeout,
        )
    if kind == "store":
        if cfg.backend == "arangodb":
            raise ValueError(
                f"namespace {name!r}: backend 'arangodb' needs a `database` " "entry, not a `store` directory"
            )
        storage_dir = _resolve_dir(cfg.store or "", base_dir)
        if cfg.backend == "sqlite":
            published, managed = _generation_plane(storage_dir)
            if managed and not read_only:
                raise ValueError(
                    f"namespace {name!r}: {storage_dir} is a generation-published plane "
                    "rebuilt from its event log; it cannot be written through a namespace"
                )
            if published is not None:
                store = _PublishedGenerationStore(storage_dir, published, wiki_name=name)
                await _assert_plane_readable(store)
                return store, published
            if managed:
                raise UnpublishedGenerationError(
                    f"generation-published plane at {storage_dir} has no published generation"
                )
        store = _open_local_plane(
            storage_dir,
            wiki_name=name,
            backend=cfg.backend,
            read_only=read_only,
        )
        await _assert_plane_readable(store)
        return store, storage_dir
    # kind == "database"
    if cfg.backend != "arangodb":
        spec = wiki_store.wiki_backend_spec(cfg.backend)  # ValueError names the backend list
        factory = wiki_store.resolve_wiki_backend(cfg.backend)
        resolver = wiki_store._lazy(spec.resolve_options) if spec.resolve_options else None
        if resolver is not None:
            options = dict(resolver(cfg))
        else:
            # Legacy two-argument `register_wiki_backend`: ArangoDB-style options.
            options = {
                "database": cfg.database or "",
                "arango_params": resolve_arango_params(_arango_config_for(cfg)),
            }
        store = factory(storage_dir=None, wiki_name=name, read_only=read_only, **options)
        await _assert_plane_readable(store)
        return store, None
    store = await _open_arango(
        arango_params=resolve_arango_params(_arango_config_for(cfg)),
        database=cfg.database or "",
        wiki_name=name,
        text_analyzer="text_en",
        timeout=arango_timeout,
        read_only=read_only,
    )
    return store, None


def _skip_for(name: str, cfg: WikiNamespaceConfig, exc: BaseException) -> NamespaceSkip:
    """Classify a failed namespace open into a :class:`NamespaceSkip`."""
    if isinstance(exc, UnpublishedGenerationError):
        return NamespaceSkip(
            name=name,
            reason="unbuilt",
            detail=str(exc),
            hint="parrot sdd experience rebuild",
        )
    if isinstance(exc, FileNotFoundError):
        hint = ""
        if cfg.kind in ("path", "vault"):
            hint = f"wikitoolkit build --path {cfg.target}"
        return NamespaceSkip(name=name, reason="unbuilt", detail=str(exc), hint=hint)
    if isinstance(exc, (StalePlaneError, ValueError, TypeError)):
        hint = ""
        if isinstance(exc, StalePlaneError) and cfg.kind in ("path", "vault"):
            hint = f"wikitoolkit build --path {cfg.target} --force"
        return NamespaceSkip(name=name, reason="invalid", detail=str(exc), hint=hint)
    return NamespaceSkip(name=name, reason="unreachable", detail=str(exc))


async def resolve_namespaces(
    root: Path,
    config: WikiProjectConfig,
    *,
    only: set[str] | None = None,
    registry_path: Path | None = None,
    read_only: bool = True,
    arango_timeout: float = DEFAULT_ARANGO_TIMEOUT,
) -> tuple[list[NamespaceHandle], list[NamespaceSkip]]:
    """Merge both registries and open every declared namespace.

    Repo declarations win over global ones on a name clash. A namespace
    that cannot be opened never propagates its error: it comes back as a
    :class:`NamespaceSkip` so a broadcast still answers from the rest
    (spec G9).

    Args:
        root: Repository root (base for relative repo-entry paths).
        config: The repo's project config.
        only: When given, resolve just these namespace names.
        registry_path: Override for the global registry file.
        read_only: Open the namespaces read-only.
        arango_timeout: Seconds allowed for an ArangoDB connect.

    Returns:
        ``(handles, skipped)`` — the opened namespaces and the notes for
        the ones that were not.
    """
    merged = merge_namespaces(config.namespaces, load_global_registry(registry_path).namespaces)
    if only is not None:
        merged = {name: entry for name, entry in merged.items() if name in only}

    handles: list[NamespaceHandle] = []
    skipped: list[NamespaceSkip] = []
    for name in sorted(merged):
        cfg, origin = merged[name]
        base_dir = resolve_entry_base(origin, root, _entry_target(cfg))
        try:
            store, storage_dir = await open_namespace_store(
                name,
                cfg,
                base_dir=base_dir,
                read_only=read_only,
                arango_timeout=arango_timeout,
            )
        except TimeoutError as exc:
            logger.warning("Namespace %s timed out while opening: %s", name, exc)
            skipped.append(
                NamespaceSkip(
                    name=name,
                    reason="unreachable",
                    detail=f"timed out after {arango_timeout}s",
                )
            )
        except Exception as exc:  # noqa: BLE001 — a bad namespace is a note
            logger.warning("Namespace %s could not be opened: %s", name, exc)
            skipped.append(_skip_for(name, cfg, exc))
        else:
            handles.append(
                NamespaceHandle(
                    name=name,
                    store=store,
                    config=cfg,
                    origin=origin,  # type: ignore[arg-type]
                    storage_dir=storage_dir,
                    # Report what the store actually enforces, not what
                    # was asked for — a backend without a read-only mode
                    # must not be advertised as protected.
                    read_only=bool(getattr(store, "read_only", False)),
                )
            )
    return handles, skipped


# ---------------------------------------------------------------------------
# Score merging
# ---------------------------------------------------------------------------


def normalize_scores(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Min-max the ``score`` of one namespace's rows into ``[0, 1]``.

    ``search_fts`` returns raw ``-bm25``, which is corpus-relative: a
    five-page plane and a five-hundred-page plane produce scores on
    different scales, and merging them raw lets the smaller corpus
    dominate. Normalising per namespace before the merge is what makes
    the comparison meaningful (same semantics as
    ``WikiCombinedSearch._apply_weight``: an all-equal group maps to
    1.0).

    Args:
        rows: Result rows of one namespace, mutated in place.

    Returns:
        The same rows.
    """
    scores = [float(row.get("score") or 0.0) for row in rows]
    if not scores:
        return rows
    low, high = min(scores), max(scores)
    span = high - low
    for row, score in zip(rows, scores, strict=False):
        row["score"] = 1.0 if span == 0 else (score - low) / span
    return rows


def _weighted(rows: list[dict[str, Any]], weight: float) -> list[dict[str, Any]]:
    """Apply a namespace weight to already-normalised scores."""
    for row in rows:
        row["score"] = min(max(float(row.get("score") or 0.0) * weight, 0.0), 1.0)
    return rows


def _qualify_row(row: dict[str, Any], namespace: str | None) -> dict[str, Any]:
    """Return a copy of ``row`` with its ids qualified and ns recorded."""
    out = dict(row)
    if namespace:
        for key in ("concept_id", "node_id", "page_id"):
            value = out.get(key)
            if value:
                out[key] = qualify_id(namespace, str(value))
    out["namespace"] = namespace
    return out


def _row_id(row: dict[str, Any]) -> str:
    """Identity used to dedup merged rows."""
    return str(row.get("concept_id") or row.get("node_id") or row.get("page_id") or "")


def _dedup_by_concept_id(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop later duplicates by :func:`_row_id`, preserving first-seen order.

    Used by :meth:`FederatedWikiStore.neighbors` when combining outgoing
    (hydrated) rows with incoming local-reference rows — there is no
    ranking to merge on here (unlike :meth:`FederatedWikiStore._merge`),
    just plain identity dedup.
    """
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for row in rows:
        key = _row_id(row)
        if key in seen:
            continue
        seen.add(key)
        out.append(row)
    return out


# ---------------------------------------------------------------------------
# The federated store
# ---------------------------------------------------------------------------


#: Degradation notes for the read currently in flight. A ``ContextVar``
#: rather than instance state: one federated store is shared by every MCP
#: tool call, and asyncio gives each Task its own context copy, so
#: concurrent reads cannot clobber each other's notes (FEAT-450 review).
_CALL_SKIPS: ContextVar[list[NamespaceSkip]] = ContextVar("wiki_call_skips")


class FederatedWikiStore(BaseWikiStore):
    """One :class:`BaseWikiStore` over the local plane plus N namespaces.

    Reads fan out concurrently, are normalised per namespace, weighted,
    qualified (foreign only) and merged. Writes go to the local plane —
    writing into a namespace is an explicit, single-target operation
    (``--ns <name>``) that opens that store directly and never travels
    through the federation.

    Attributes:
        local_name: Display name of the local plane.
        namespaces: Opened namespaces by name.
        skipped: Namespaces that could not be opened at resolve time.
        last_skipped: Namespaces that failed during the most recent read.
    """

    def __init__(
        self,
        local: BaseWikiStore,
        local_name: str = "local",
        handles: list[NamespaceHandle] | None = None,
        skipped: list[NamespaceSkip] | None = None,
        *,
        qualify_local: bool = False,
        origin_local: BaseWikiStore | None = None,
    ) -> None:
        """Compose a federated store.

        Args:
            local: The local (writable) plane.
            local_name: Name shown for the local plane.
            handles: Opened foreign namespaces.
            skipped: Resolve-time skips to surface in ``stats``.
            qualify_local: Qualify the local plane's ids with
                ``local_name`` too. Used by :meth:`scoped` when a single
                foreign namespace is selected, so its rows keep the
                ``ns::`` prefix the caller expects.
            origin_local: The *true* project local plane, when it is
                different from ``local`` (FEAT-532 TASK-2904). Set by
                :meth:`scoped` when narrowing to a single foreign
                namespace replaces ``self._local`` with that namespace's
                own store — read-only incoming-reference lookups
                (:meth:`neighbors` on a qualified foreign seed) still
                need the real local plane's edges to find local callers,
                without changing what a write on this scoped instance
                targets. ``None`` means ``local`` already is the true
                local plane (the normal, non-scoped case).
        """
        self._local = local
        self.local_name = local_name
        self.namespaces: dict[str, NamespaceHandle] = {handle.name: handle for handle in (handles or [])}
        self.skipped: list[NamespaceSkip] = list(skipped or [])
        self._qualify_local = qualify_local
        self._origin_local = origin_local
        self.logger = logging.getLogger(__name__)

        # FEAT-566 M13: validate overlay prefix ownership — no two overlays
        # may claim the same prefix.
        self._prefix_to_namespace: dict[str, str] = {}
        for handle in handles or []:
            for prefix in handle.config.overlay_prefixes:
                if prefix in self._prefix_to_namespace:
                    existing = self._prefix_to_namespace[prefix]
                    raise ValueError(
                        f"Overlay prefix {prefix!r} claimed by both {existing!r} and {handle.name!r}; "
                        "each overlay-owned kind must be unique"
                    )
                self._prefix_to_namespace[prefix] = handle.name

    @property
    def last_skipped(self) -> list[NamespaceSkip]:
        """Namespaces that failed during THIS task's most recent read.

        Task-local (see :data:`_CALL_SKIPS`), so two concurrent reads on
        a shared store each see only their own notes.
        """
        return list(_CALL_SKIPS.get([]))

    # -- introspection --------------------------------------------------

    @property
    def local(self) -> BaseWikiStore:
        """The local (writable) plane."""
        return self._local

    @property
    def _local_prefix(self) -> str | None:
        """Namespace applied to local rows (``None`` unless qualifying)."""
        return self.local_name if self._qualify_local else None

    def scoped(self, selector: str | None) -> BaseWikiStore:
        """Narrow the federation to one routing selector.

        Args:
            selector: ``None`` or ``"all"`` for the whole federation,
                ``"local"`` for the local plane only, or a namespace
                name. A comma-separated list selects that subset.

        Returns:
            A store honouring the selector — ``self`` for a broadcast.

        Raises:
            KeyError: When a named namespace is not resolved.
        """
        if selector is None or selector == SELECTOR_ALL:
            return self
        names = [part.strip() for part in selector.split(",") if part.strip()]
        if names == [SELECTOR_LOCAL]:
            return self._local
        if len(names) == 1:
            name = names[0]
            handle = self.namespaces.get(name)
            if handle is None:
                raise KeyError(name)
            return FederatedWikiStore(
                local=handle.store,
                local_name=name,
                handles=[],
                skipped=[],
                qualify_local=True,
                # TASK-2904: retain the TRUE local plane for read-only
                # incoming-reference lookups even though `local` above
                # is now the foreign namespace's own store — the
                # writable target this scoped instance exposes is
                # unchanged (still `handle.store`).
                origin_local=self._origin_local or self._local,
            )
        # A subset: keep the local plane only when explicitly named.
        include_local = SELECTOR_LOCAL in names
        handles: list[NamespaceHandle] = []
        for name in names:
            if name == SELECTOR_LOCAL:
                continue
            handle = self.namespaces.get(name)
            if handle is None:
                raise KeyError(name)
            handles.append(handle)
        if include_local:
            return FederatedWikiStore(
                local=self._local,
                local_name=self.local_name,
                handles=handles,
                skipped=[],
            )
        return FederatedWikiStore(
            local=_EmptyStore(),
            local_name=self.local_name,
            handles=handles,
            skipped=[],
        )

    # -- fan-out helpers -------------------------------------------------

    async def _fan_out(
        self,
        call: str,
        *args: Any,
        **kwargs: Any,
    ) -> list[tuple[str | None, float, list[dict[str, Any]]]]:
        """Run one read across the local plane and every namespace.

        Args:
            call: Method name to invoke on each store.
            *args: Positional arguments for that method.
            **kwargs: Keyword arguments for that method.

        Returns:
            ``(namespace, weight, rows)`` triples; a namespace that
            raised is omitted and recorded in :attr:`last_skipped`.
        """
        skips: list[NamespaceSkip] = []
        _CALL_SKIPS.set(skips)
        handles = list(self.namespaces.values())
        tasks = [getattr(self._local, call)(*args, **kwargs)]
        tasks += [getattr(handle.store, call)(*args, **kwargs) for handle in handles]
        outcomes = await asyncio.gather(*tasks, return_exceptions=True)

        groups: list[tuple[str | None, float, list[dict[str, Any]]]] = []
        local_rows = outcomes[0]
        if isinstance(local_rows, BaseException):
            self.logger.warning("Local plane failed on %s: %s", call, local_rows)
            skips.append(
                NamespaceSkip(
                    name=self.local_name,
                    reason="unreachable",
                    detail=str(local_rows),
                )
            )
        else:
            groups.append((self._local_prefix, 1.0, list(local_rows)))

        for handle, outcome in zip(handles, outcomes[1:], strict=False):
            if isinstance(outcome, BaseException):
                self.logger.warning("Namespace %s failed on %s: %s", handle.name, call, outcome)
                skips.append(
                    NamespaceSkip(
                        name=handle.name,
                        reason="unreachable",
                        detail=str(outcome),
                    )
                )
                continue
            groups.append((handle.name, handle.weight, list(outcome)))
        return groups

    def _merge(
        self,
        groups: list[tuple[str | None, float, list[dict[str, Any]]]],
        limit: int,
        *,
        rank: bool = True,
    ) -> list[dict[str, Any]]:
        """Normalise, weight, qualify, dedup and rank fan-out results.

        Args:
            groups: ``(namespace, weight, rows)`` triples.
            limit: Maximum rows returned.
            rank: Whether the rows carry comparable scores to sort on.

        Returns:
            The merged rows, highest score first.
        """
        prepared_groups: list[list[dict[str, Any]]] = []
        merged: dict[str, dict[str, Any]] = {}
        for namespace, weight, rows in groups:
            prepared = [_qualify_row(row, namespace) for row in rows]
            if rank:
                _weighted(normalize_scores(prepared), weight)
            kept: list[dict[str, Any]] = []
            for row in prepared:
                key = _row_id(row)
                current = merged.get(key)
                if current is None:
                    merged[key] = row
                    kept.append(row)
                elif rank and float(row.get("score") or 0.0) > float(current.get("score") or 0.0):
                    merged[key] = row
            prepared_groups.append(kept)

        if rank:
            # Scores are normalised and comparable — rank across every
            # namespace and let the best rows win the budget.
            ranked = sorted(
                merged.values(),
                key=lambda row: float(row.get("score") or 0.0),
                reverse=True,
            )
            return ranked[:limit]

        # Unranked (``list_pages``): there is nothing to rank on, so
        # concatenating would spend the whole limit on the local plane and
        # hide every namespace behind a busy repo. Take one row from each
        # group in turn instead, so all of them are represented.
        out: list[dict[str, Any]] = []
        for row_set in zip_longest(*prepared_groups):
            for row in row_set:
                if row is None or merged.get(_row_id(row)) is not row:
                    continue
                out.append(row)
                if len(out) >= limit:
                    return out
        return out

    def _route(self, page_id: str) -> tuple[NamespaceHandle | None, str, bool]:
        """Resolve a possibly qualified id to its store (FEAT-566 M13 overlay routing).

        FEAT-566 Module 13: Unqualified ids whose kind is in an overlay's
        ``overlay_prefixes`` route to that overlay. This allows bare ids like
        ``issue:3f8a1c9e`` to resolve without the ``ledger::`` prefix.

        Args:
            page_id: Page id, qualified or not.

        Returns:
            ``(handle, local_id, known)``. ``handle`` is ``None`` for the
            local plane; ``known`` is ``False`` when the id names a
            namespace this store does not serve.
        """
        namespace, local_id = split_namespaced_id(page_id)
        if namespace is None:
            # Unqualified id: check if its kind is in any overlay's prefixes
            overlay_ns = self._route_bare_overlay_id(page_id)
            if overlay_ns is not None:
                handle = self.namespaces.get(overlay_ns)
                if handle is not None:
                    return handle, page_id, True
            return None, page_id, True

        if self._qualify_local and namespace == self.local_name:
            return None, local_id, True
        handle = self.namespaces.get(namespace)
        if handle is None:
            return None, local_id, False
        return handle, local_id, True

    def _route_bare_overlay_id(self, page_id: str) -> str | None:
        """Check if a bare id's kind prefix belongs to an overlay namespace.

        Args:
            page_id: Unqualified page id.

        Returns:
            Namespace name if the id's kind is in an overlay's prefixes, else None.
        """
        # Extract the kind prefix (e.g., "issue" from "issue:3f8a1c9e")
        match = _BARE_ID_KIND_RE.match(page_id)
        if not match:
            return None
        kind = match.group(1)
        return self._prefix_to_namespace.get(kind)

    # -- reads -----------------------------------------------------------

    async def search_fts(
        self,
        query: str,
        category: str | None = None,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """Lexical search across the local plane and every namespace."""
        groups = await self._fan_out("search_fts", query, category=category, limit=limit)
        return self._merge(groups, limit)

    async def search_vector(self, embedding: list[float], limit: int = 10) -> list[dict[str, Any]]:
        """Vector search across the local plane and every namespace."""
        groups = await self._fan_out("search_vector", embedding, limit=limit)
        return self._merge(groups, limit)

    async def list_pages(
        self,
        category: str | None = None,
        limit: int = 100,
        origin: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """List page stubs across the local plane and every namespace."""
        groups = await self._fan_out("list_pages", category=category, limit=limit, origin=origin)
        return self._merge(groups, limit, rank=False)

    async def get_page(self, concept_id: str, include_body: bool = True) -> dict[str, Any] | None:
        """Fetch one page, routing a qualified id to its namespace."""
        handle, local_id, known = self._route(concept_id)
        if not known:
            return None
        store = handle.store if handle else self._local
        namespace = handle.name if handle else self._local_prefix
        try:
            row = await store.get_page(local_id, include_body=include_body)
        except Exception as exc:  # noqa: BLE001 — a broken namespace is a note
            self.logger.warning("Namespace %s failed on get_page: %s", namespace or "local", exc)
            return None
        if row is None:
            return None
        return _qualify_row(row, namespace)

    # -- FEAT-627: entity attrs -------------------------------------------

    @property
    def supports_attrs(self) -> bool:  # type: ignore[override]
        """Whether any composed plane persists attrs.

        This is only a coarse hint: :meth:`list_by_attrs` still inspects
        every handle individually, so one unsupported backend cannot hide
        behind a supporting one.
        """
        stores = [self._local, *(handle.store for handle in self.namespaces.values())]
        return any(getattr(store, "supports_attrs", False) is True for store in stores)

    async def get_attrs(self, concept_id: str) -> dict[str, str]:
        """Return the attrs of one page, routing a qualified id to its plane.

        Args:
            concept_id: Page id, qualified (``ns::id``) or local.

        Returns:
            The attrs mapping; empty for an unknown namespace, an
            unsupported plane or a plane that failed.
        """
        handle, local_id, known = self._route(concept_id)
        if not known:
            return {}
        store = handle.store if handle else self._local
        try:
            return dict(await store.get_attrs(local_id))
        except Exception as exc:  # noqa: BLE001 - a broken namespace is a note
            self.logger.warning("Namespace %s failed on get_attrs: %s", handle.name if handle else "local", exc)
            return {}

    async def list_by_attrs(
        self,
        filters: Mapping[str, str | Sequence[str]],
        *,
        date_key: str | None = None,
        since: str | None = None,
        until: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        """List attr-matching page stubs across every plane that supports attrs.

        Planes without attrs support, or that fail, are skipped and
        recorded in :attr:`last_skipped`. Foreign rows are qualified
        (``ns::id``); local rows follow the existing local convention.

        Args:
            filters: ``{key: value | [values]}`` (ANDed across keys).
            date_key: Attr key the date bounds apply to.
            since: Inclusive lower ISO-date bound.
            until: Inclusive upper ISO-date bound.
            limit: Maximum merged rows (newest ``updated_at`` first).

        Returns:
            The merged stubs.

        Raises:
            ValueError: A date bound was given without ``date_key``.
        """
        if (since is not None or until is not None) and not date_key:
            raise ValueError("since/until require date_key")
        skips: list[NamespaceSkip] = []
        _CALL_SKIPS.set(skips)
        targets: list[tuple[str | None, str, BaseWikiStore]] = []
        if not isinstance(self._local, _EmptyStore):
            targets.append((self._local_prefix, self.local_name, self._local))
        targets += [(handle.name, handle.name, handle.store) for handle in self.namespaces.values()]

        active: list[tuple[str | None, str, BaseWikiStore]] = []
        for prefix, name, store in targets:
            if getattr(store, "supports_attrs", False) is True:
                active.append((prefix, name, store))
            else:
                skips.append(NamespaceSkip(name=name, reason="invalid", detail="page attrs not supported"))
        outcomes = await asyncio.gather(
            *(
                store.list_by_attrs(filters, date_key=date_key, since=since, until=until, limit=limit)
                for _, _, store in active
            ),
            return_exceptions=True,
        )
        merged: dict[str, dict[str, Any]] = {}
        for (prefix, name, _store), outcome in zip(active, outcomes, strict=False):
            if isinstance(outcome, BaseException):
                self.logger.warning("Namespace %s failed on list_by_attrs: %s", name, outcome)
                skips.append(NamespaceSkip(name=name, reason="unreachable", detail=str(outcome)))
                continue
            for row in outcome:
                qualified = _qualify_row(row, prefix)
                merged.setdefault(_row_id(qualified), qualified)
        rows = sorted(merged.values(), key=lambda r: _row_id(r))
        rows.sort(key=lambda r: str(r.get("updated_at") or ""), reverse=True)
        return rows[: int(limit)]

    async def upsert_attrs(self, concept_id: str, attrs: Mapping[str, str], *, replace: bool = True) -> int:
        """Write attrs to an existing page of the true local plane only.

        Args:
            concept_id: Local page id.
            attrs: Attribute mapping.
            replace: Replace (``True``) or merge into existing attrs.

        Returns:
            Rows written.

        Raises:
            ValueError: ``concept_id`` names a foreign namespace.
            AttrsUnsupportedError: This store is a namespace-scoped facade
                (never a valid writer) or the local plane lacks attrs.
        """
        if self._qualify_local:
            raise AttrsUnsupportedError("attrs writes are not allowed through a namespace-scoped store")
        return await self._local.upsert_attrs(self._assert_local(concept_id), attrs, replace=replace)

    async def neighbors(
        self,
        concept_id: str,
        rel: str | None = None,
        direction: str = "both",
    ) -> list[dict[str, Any]]:
        """Return edge neighbours, qualified with the seed's namespace.

        Three layers of processing (FEAT-532 §8, FEAT-566 M13):

        1. **Outgoing hydration**: any neighbor whose own id is already
           a foreign-qualified reference (a locally-owned edge's
           destination stored verbatim — TASK-2903) is hydrated with its
           real title/summary/category from that namespace's own
           read-only store, via :meth:`_hydrate_foreign_neighbors`. The
           qualified id itself is never re-derived — :func:`qualify_id`
           is idempotent against re-homing an already-qualified id, so
           no double prefix can occur.
        2. **Overlay outgoing-to-code**: when the seed is in an overlay
           namespace and a neighbor's kind is NOT in that overlay's
           prefixes, return the neighbor unqualified and hydrated from
           the local plane (FEAT-566 M13).
        3. **Incoming references + overlay edges**: when the seed itself
           is a qualified foreign id or overlay id, local pages that
           reference it are folded in (:meth:`_local_incoming_references`)
           AND each overlay namespace's incoming edges are folded in
           (:meth:`_overlay_incoming_edges`).
        """
        handle, local_id, known = self._route(concept_id)
        if not known:
            return []
        store = handle.store if handle else self._local
        namespace = handle.name if handle else self._local_prefix
        try:
            rows = await store.neighbors(local_id, rel=rel, direction=direction)
        except Exception as exc:  # noqa: BLE001 — a broken namespace is a note
            self.logger.warning("Namespace %s failed on neighbors: %s", namespace or "local", exc)
            return []

        # FEAT-566 M13: for seeds in an overlay, re-route outgoing neighbors
        # whose kind is NOT in the overlay's prefixes to the local plane
        # (unqualified, not re-homed as "overlay::sym:...").
        if handle is not None and handle.config.overlay_prefixes:
            rows = await self._overlay_requalify_neighbors(rows, handle)
            # Rows are already requalified with proper namespace by _overlay_requalify_neighbors
            qualified = rows
        else:
            qualified = [_qualify_row(row, namespace) for row in rows]

        qualified = await self._hydrate_foreign_neighbors(qualified)

        # `namespace` (not just `handle is not None`) is the right test:
        # a store scoped to a single foreign namespace via `scoped(name)`
        # answers an *unqualified* seed as "this namespace's own id"
        # (`handle is None` there, since it is this instance's own
        # "local" plane) — `namespace` still correctly reads as that
        # namespace's name via `self._local_prefix` in that case.
        if namespace is not None and direction in ("in", "both"):
            qualified_seed = qualify_id(namespace, local_id)
            incoming = await self._local_incoming_references(qualified_seed, rel=rel)
            if handle is not None and handle.config.overlay_prefixes:
                # A local edge names an overlay page by its bare id (``sym:… -> table:…``), so the local
                # plane is also asked for references to the unqualified seed.
                incoming += await self._local_incoming_references(local_id, rel=rel)
            qualified = _dedup_by_concept_id(qualified + incoming)

        # FEAT-566 M13: for local seeds, also fold in each overlay's
        # incoming edges (edges WHERE the overlay's node points AT the
        # local seed). This happens for unqualified local ids where
        # namespace is None but we still want to see what overlay nodes
        # reference the local seed. Gated on an overlay actually being
        # configured (and on it finding something) so plain, non-overlay
        # federation — the common case — never pays for or is affected by
        # this: `_dedup_by_concept_id` dedupes purely by concept_id,
        # ignoring `rel`, so applying it unconditionally would silently
        # drop a legitimate row whenever a local seed already had two
        # edges to the same neighbor concept_id under different `rel`
        # values, even with zero overlays mounted.
        if (
            not handle
            and direction in ("in", "both")
            and any(h.config.overlay_prefixes for h in self.namespaces.values())
        ):
            overlay_in = await self._overlay_incoming_edges(concept_id, rel=rel)
            if overlay_in:
                qualified = _dedup_by_concept_id(qualified + overlay_in)

        return qualified

    async def _hydrate_foreign_neighbors(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Replace a foreign-qualified neighbor stub's title/summary/
        category with the real page, fetched read-only from its own
        namespace's store. The qualified id is retained exactly as-is.

        A row whose namespace is unresolvable, unreachable, or whose
        target does not exist in that namespace is left as the
        unhydrated raw stub — never a fabricated title (spec: "Missing
        namespace/target must degrade with diagnostic context and no
        fabricated title").
        """
        hydrated: list[dict[str, Any]] = []
        for row in rows:
            concept_id = row.get("concept_id")
            if not concept_id:
                hydrated.append(row)
                continue
            ns, local_id = split_namespaced_id(str(concept_id))
            if ns is None or ns == self.local_name:
                hydrated.append(row)  # local neighbor: nothing to hydrate
                continue
            handle = self.namespaces.get(ns)
            if handle is None:
                self.logger.debug("Neighbor %s names unresolved namespace %s; leaving raw stub", concept_id, ns)
                hydrated.append(row)
                continue
            try:
                page = await handle.store.get_page(local_id, include_body=False)
            except Exception as exc:  # noqa: BLE001 — a broken namespace is a note, not fatal
                self.logger.warning("Namespace %s failed hydrating neighbor %s: %s", ns, concept_id, exc)
                hydrated.append(row)
                continue
            if page is None:
                hydrated.append(row)  # target genuinely absent — no fabricated title
                continue
            merged = dict(row)
            for key in ("title", "summary", "category"):
                if page.get(key):
                    merged[key] = page[key]
            merged["concept_id"] = concept_id  # retained verbatim
            merged["namespace"] = ns
            hydrated.append(merged)
        return hydrated

    async def _local_incoming_references(self, qualified_seed: str, *, rel: str | None) -> list[dict[str, Any]]:
        """Local pages that reference a qualified foreign seed.

        Queries the TRUE local plane's own ``neighbors(qualified_seed,
        direction="in")`` — a locally-owned edge stores its foreign
        destination verbatim (TASK-2903), so this is exactly how one
        already finds it; no new persisted inverse index, and never a
        write into the foreign plane. Restricted to this federation's
        own composed local plane — never a machine-wide project scan.

        Args:
            qualified_seed: The full ``ns::id`` seed a caller queried
                ``neighbors()`` for.
            rel: Optional relation filter, forwarded unchanged.

        Returns:
            The local plane's rows, qualified as local (unprefixed) —
            their source is always local (foreign sources are forbidden
            by :meth:`_assert_local`).
        """
        origin_local = self._origin_local or self._local
        try:
            rows = await origin_local.neighbors(qualified_seed, rel=rel, direction="in")
        except Exception as exc:  # noqa: BLE001 — a broken local plane is a note, not fatal
            self.logger.warning("Local plane failed incoming-reference lookup for %s: %s", qualified_seed, exc)
            return []
        return [_qualify_row(row, None) for row in rows]

    async def _overlay_requalify_neighbors(
        self,
        rows: list[dict[str, Any]],
        overlay_handle: NamespaceHandle,
    ) -> list[dict[str, Any]]:
        """FEAT-566 M13: For overlay seeds, convert outgoing neighbors to local references.

        When a seed is in an overlay namespace (e.g., ``issue:3f8a1c9e``), its
        outgoing edges to the code plane should be returned unqualified (as
        local ids, e.g., ``sym:pkg.py#Func``). Overlay-owned kinds (those in
        ``overlay_prefixes``) stay qualified to their source overlay.

        Args:
            rows: Neighbors returned by the overlay store.
            overlay_handle: The NamespaceHandle of the overlay namespace.

        Returns:
            Rows with concept_ids rewritten: code-plane kinds are unqualified,
            overlay kinds stay qualified.
        """
        requalified: list[dict[str, Any]] = []
        for row in rows:
            out = dict(row)
            concept_id = row.get("concept_id")
            if not concept_id:
                requalified.append(out)
                continue

            # Extract the kind prefix (e.g., "sym" from "sym:path")
            kind_match = _BARE_ID_KIND_RE.match(str(concept_id))
            if not kind_match:
                requalified.append(out)
                continue

            kind = kind_match.group(1)
            # If the neighbor's kind is NOT in this overlay's prefixes,
            # it refers to the local code plane — return unqualified.
            if kind not in overlay_handle.config.overlay_prefixes:
                out["concept_id"] = concept_id  # Already unqualified
                out["namespace"] = None
            # Else: overlay-owned kind; qualify it to the overlay namespace
            else:
                out["concept_id"] = qualify_id(overlay_handle.name, concept_id)
                out["namespace"] = overlay_handle.name
            requalified.append(out)
        return requalified

    async def _overlay_incoming_edges(self, local_id: str, *, rel: str | None) -> list[dict[str, Any]]:
        """FEAT-566 M13: Incoming edges from all overlay namespaces to a local seed.

        When querying a local seed with direction="in" or "both", this method
        fetches incoming edges from every overlay namespace's store, where
        the overlay's node points AT the local seed.

        Args:
            local_id: Unqualified local plane id (e.g., ``sym:pkg.py#Func``).
            rel: Optional relation filter.

        Returns:
            List of qualified neighbor rows (e.g., ``ledger::issue:xyz``),
            merged and deduplicated.
        """
        overlay_edges: list[dict[str, Any]] = []
        for handle in self.namespaces.values():
            if not handle.config.overlay_prefixes:
                # Not an overlay namespace — skip.
                continue
            try:
                rows = await handle.store.neighbors(local_id, rel=rel, direction="in")
            except Exception as exc:  # noqa: BLE001 — a broken overlay is a note, not fatal
                self.logger.debug(
                    "Overlay namespace %s failed incoming-edge lookup for %s: %s", handle.name, local_id, exc
                )
                continue
            # Qualify edges with the overlay namespace name
            qualified = [_qualify_row(row, handle.name) for row in rows]
            overlay_edges.extend(qualified)
        return overlay_edges

    async def stats(self) -> dict[str, Any]:
        """Local counters plus a per-namespace block and the skip notes.

        The local top-level keys (``pages``, ``edges``, …) are preserved
        untouched so every existing ``status`` / ``WikiStatusTool``
        consumer keeps working.

        Returns:
            The local stats dict extended with ``local``, ``namespaces``
            and ``skipped``.
        """
        out: dict[str, Any] = {}
        try:
            out = dict(await self._local.stats())
        except Exception as exc:  # noqa: BLE001
            self.logger.warning("Local plane failed on stats: %s", exc)
            out = {"error": str(exc)}
        out["local"] = self.local_name

        handles = list(self.namespaces.values())
        outcomes = await asyncio.gather(*(handle.store.stats() for handle in handles), return_exceptions=True)
        blocks: dict[str, Any] = {}
        skipped = [skip.model_dump() for skip in self.skipped]
        for handle, outcome in zip(handles, outcomes, strict=False):
            common = {
                "kind": handle.kind,
                "backend": handle.backend,
                "origin": handle.origin,
                "read_only": handle.read_only,
                "weight": handle.weight,
                "description": handle.config.description,
                "storage_dir": str(handle.storage_dir) if handle.storage_dir else None,
            }
            if isinstance(outcome, BaseException):
                self.logger.warning("Namespace %s failed on stats: %s", handle.name, outcome)
                blocks[handle.name] = {**common, "status": "unreachable"}
                skipped.append(
                    NamespaceSkip(
                        name=handle.name,
                        reason="unreachable",
                        detail=str(outcome),
                    ).model_dump()
                )
                continue
            blocks[handle.name] = {**dict(outcome), **common, "status": "ok"}
        out["namespaces"] = blocks
        out["skipped"] = skipped
        return out

    # -- writes (local plane only) ---------------------------------------

    def _assert_local(self, page_id: str) -> str:
        """Reject a qualified id on a write path.

        Args:
            page_id: Page id supplied to a write method.

        Returns:
            The id, unchanged, when it addresses the local plane.

        Raises:
            ValueError: When the id names a foreign namespace.
        """
        namespace, local_id = split_namespaced_id(page_id)
        if namespace is None:
            return page_id
        if self._qualify_local and namespace == self.local_name:
            return local_id
        raise ValueError(f"write to namespace {namespace!r} requires --ns {namespace}")

    def _strip_page(self, page: WikiPageRecord) -> WikiPageRecord:
        """Validate a page's ids and return it with the prefix removed.

        The backing plane must never see a ``ns::`` prefix, so a record
        addressed at this store's own namespace is rewritten to the bare
        ids before it is handed down.

        Args:
            page: The record to write.

        Returns:
            ``page`` unchanged when it carries no prefix, else a copy
            with ``concept_id`` / ``node_id`` stripped.

        Raises:
            ValueError: The record names a different namespace.
        """
        concept_id = self._assert_local(page.concept_id)
        node_id = self._assert_local(page.node_id) if page.node_id else page.node_id
        if concept_id == page.concept_id and node_id == page.node_id:
            return page
        return page.model_copy(update={"concept_id": concept_id, "node_id": node_id})

    def _assert_local_or_foreign_destination(self, page_id: str) -> str:
        """Validate an edge **destination**: local, or a syntactically
        qualified foreign reference (FEAT-532 §8 real federation support).

        This is the one narrow exception to "writes touch the local
        plane only" — and it is scoped to edge destinations exclusively.
        Sources, pages, deletes and embedding writes all still go
        through the strict :meth:`_assert_local`, which continues to
        reject any qualified id outright. A foreign namespace need not
        be resolvable/online for this to succeed (spec: "Do not require
        the foreign plane to be online to retain an already-known
        reference") — this is a pure string check, no namespace lookup.

        Args:
            page_id: The edge's destination id, qualified or not.

        Returns:
            The id stripped of *this* namespace's own prefix when it
            addresses the local plane (unchanged behavior), or an
            unchanged foreign-qualified id — stored verbatim in the
            local plane rather than rejected.
        """
        namespace, local_id = split_namespaced_id(page_id)
        if namespace is None:
            return page_id
        if self._qualify_local and namespace == self.local_name:
            return local_id
        return page_id  # foreign destination: store the qualified id verbatim

    def _strip_edge(self, edge: tuple) -> tuple:
        """Validate an edge's endpoints and strip this namespace's prefix.

        The source (``edge[0]``) must always address the local plane —
        unchanged, strict :meth:`_assert_local`. The destination
        (``edge[1]``) may additionally be a syntactically qualified
        foreign reference, which is preserved verbatim rather than
        rejected (see :meth:`_assert_local_or_foreign_destination`).
        Foreign *source* ids, and every non-edge write path (pages,
        deletes, embeddings), remain fully forbidden — this exception is
        deliberately narrow to references, not a general relaxation.
        """
        stripped = (
            self._assert_local(str(edge[0])),
            self._assert_local_or_foreign_destination(str(edge[1])),
            *edge[2:],
        )
        return stripped

    async def upsert_pages(self, pages: list[WikiPageRecord]) -> int:
        """Write pages into the local plane."""
        return await self._local.upsert_pages([self._strip_page(page) for page in pages])

    async def add_edges(self, edges: list[tuple]) -> int:
        """Write edges into the local plane.

        The source of every edge must be local; the destination may
        additionally be a syntactically qualified foreign reference
        (FEAT-532 §8) — see :meth:`_strip_edge`. The whole batch is
        validated (the list comprehension below) before
        ``self._local.add_edges`` is ever called, so one forbidden edge
        in a batch leaves nothing written, not a partial insert.
        """
        return await self._local.add_edges([self._strip_edge(edge) for edge in edges])

    async def replace_source_slice(
        self,
        source_id: str,
        pages: list[WikiPageRecord],
        edges: list[tuple[str, str, str]] | None = None,
    ) -> dict[str, Any]:
        """Replace one source's slice of the local plane.

        Same edge-destination exception as :meth:`add_edges` — the
        source-owned slice's outgoing ``references``/``extends`` edges
        may target a foreign-qualified id. Validated in full (both
        pages and edges) before the local plane's own atomic replace
        runs.
        """
        return await self._local.replace_source_slice(
            source_id,
            [self._strip_page(page) for page in pages],
            [self._strip_edge(edge) for edge in edges] if edges else edges,
        )

    async def delete_page(self, concept_id: str) -> bool:
        """Delete a page from the local plane."""
        return await self._local.delete_page(self._assert_local(concept_id))

    async def upsert_embedding(self, concept_id: str, vector: list[float], model: str = "") -> None:
        """Store an embedding on the local plane."""
        await self._local.upsert_embedding(self._assert_local(concept_id), vector, model)

    # -- FEAT-498: structural symbol plane — writes and `symbols_for` are
    # local-only; `find_symbols`/`search_symbols_fts` fan out (FEAT-609 M5) ---

    async def upsert_symbols(self, symbols: list[Any], source_id: str | None = None) -> int:
        """Write symbol rows into the local plane (no cross-namespace writes)."""
        return await self._local.upsert_symbols(symbols, source_id)

    async def symbols_for(self, rel_path: str) -> list[Any]:
        """Read symbols from the local plane only — foreign namespaces'
        files are not on this disk, so there is nothing to fan out to."""
        return await self._local.symbols_for(rel_path)

    async def find_symbols(
        self,
        name: str | None = None,
        qualname_prefix: str | None = None,
        kind: str | None = None,
        language: str | None = None,
        path_prefix: str | None = None,
        limit: int = 50,
    ) -> list[Any]:
        """Local plane + every namespace; foreign rows carry ``namespace`` (FEAT-609 M5)."""
        groups = await self._fan_out(
            "find_symbols",
            name=name,
            qualname_prefix=qualname_prefix,
            kind=kind,
            language=language,
            path_prefix=path_prefix,
            limit=limit,
        )
        return self._merge_symbol_groups(groups, limit)

    async def search_symbols_fts(self, query: str, limit: int = 20) -> list[Any]:
        """BM25 per plane, merged local-first then by namespace weight (FEAT-609 M5)."""
        groups = await self._fan_out("search_symbols_fts", query, limit)
        return self._merge_symbol_groups(groups, limit)

    def _merge_symbol_groups(self, groups: list[tuple[str | None, float, list[Any]]], limit: int) -> list[Any]:
        """Tag foreign records with their namespace; local group first, then by weight.

        Each group keeps its own (rank) order. Records are copied, never mutated, so a
        foreign store's objects stay untouched.
        """
        local_first = [g for g in groups if g[0] == self._local_prefix]
        others = sorted((g for g in groups if g[0] != self._local_prefix), key=lambda g: -g[1])
        merged: list[Any] = []
        for namespace, _weight, records in [*local_first, *others]:
            for record in records:
                merged.append(record.model_copy(update={"namespace": namespace}) if namespace else record)
        return merged[:limit]

    async def get_meta(self, key: str) -> str | None:
        """Local plane only — a namespace's metadata is not ours to read."""
        return await self._local.get_meta(key)

    async def set_meta(self, key: str, value: str) -> None:
        """Local plane only — never writes into a foreign namespace."""
        await self._local.set_meta(key, value)

    async def page_hashes(self, concept_ids: list[str]) -> dict[str, str | None]:
        """Look up content hashes on the local plane only."""
        return await self._local.page_hashes([self._assert_local(cid) for cid in concept_ids])

    async def rebuild_from_tree(
        self,
        tree: dict[str, Any],
        content_loader: Any = None,
        source_id: str | None = None,
    ) -> dict[str, Any]:
        """Rebuild the local plane from a PageIndex tree."""
        return await self._local.rebuild_from_tree(tree, content_loader, source_id)

    # -- export / lint (local plane only) ---------------------------------

    async def dump_pages(self) -> list[dict[str, Any]]:
        """Dump the local plane's pages (export is a local operation)."""
        return await self._local.dump_pages()

    async def dump_edges(self) -> list[dict[str, Any]]:
        """Dump the local plane's edges."""
        return await self._local.dump_edges()

    async def orphan_sources(self) -> list[str]:
        """Lint the local plane only."""
        return await self._local.orphan_sources()

    async def broken_edges(self) -> list[dict[str, Any]]:
        """Classify the local plane's broken-edge candidates at the
        federated boundary (FEAT-532 TASK-2905).

        ``self._local.broken_edges()`` (standalone ``BaseWikiStore``
        behavior, unchanged) reports every edge whose ``dst`` is neither
        a local page nor a local source — that necessarily includes
        every foreign-qualified destination TASK-2903 now allows storing
        verbatim, since a foreign id is never a local page. This method
        resolves each such candidate against the actual federation
        state instead of leaving it a false positive OR silently
        dropping it:

        - **Resolved** (the foreign page exists in an available
          namespace) — healthy, excluded from the report entirely.
        - **Missing in an available namespace** (e.g. a typo'd class
          name) — still reported, ``status="broken"``. A namespace being
          *available* is exactly what makes this a real finding, not a
          guess.
        - **Namespace unavailable/unbuilt** — reported separately as
          ``status="unverifiable"``, never silently treated as healthy
          and never conflated with a genuine local broken edge.
        - A malformed or purely local ``dst`` (no valid ``::`` prefix,
          or naming this store's own local plane) is never
          blanket-ignored just because it happens to contain ``::`` —
          it is reported as an ordinary local ``status="broken"`` edge,
          same as before this task.

        No API/CDN/GitHub network probe of any kind — resolution is a
        read-only ``get_page`` against an already-opened namespace
        store, or a plain dict lookup when the namespace was never
        resolved at all.

        Returns:
            The local plane's broken-edge candidates, each augmented
            with a ``status`` field (``"broken"`` or ``"unverifiable"``)
            and, for namespace-related findings, a ``reason``. Resolved
            foreign edges are omitted.
        """
        candidates = await self._local.broken_edges()
        classified: list[dict[str, Any]] = []
        for edge in candidates:
            dst = str(edge.get("dst", ""))
            namespace, local_id = split_namespaced_id(dst)
            if namespace is None or namespace == self.local_name:
                # Ordinary local broken edge — never suppressed just
                # because the (malformed-looking) id contains "::".
                classified.append({**edge, "status": "broken"})
                continue

            handle = self.namespaces.get(namespace)
            if handle is None:
                classified.append(
                    {
                        **edge,
                        "status": "unverifiable",
                        "reason": f"namespace {namespace!r} is not an available/built namespace",
                    }
                )
                continue

            try:
                page = await handle.store.get_page(local_id, include_body=False)
            except Exception as exc:  # noqa: BLE001 — a broken namespace is a note, not fatal
                self.logger.warning("Namespace %s failed resolving broken-edge candidate %s: %s", namespace, dst, exc)
                classified.append(
                    {
                        **edge,
                        "status": "unverifiable",
                        "reason": f"namespace {namespace!r} unreachable: {exc}",
                    }
                )
                continue

            if page is None:
                classified.append(
                    {
                        **edge,
                        "status": "broken",
                        "reason": f"missing in available namespace {namespace!r}",
                    }
                )
                continue
            # Resolved: a real, existing page in an available namespace
            # — healthy, excluded from the report.
        return classified

    async def missing_bodies(self) -> list[str]:
        """Lint the local plane only."""
        return await self._local.missing_bodies()


class _EmptyStore(BaseWikiStore):
    """A plane with nothing in it.

    Stands in for the local plane when :meth:`FederatedWikiStore.scoped`
    selects a subset of namespaces without ``local``.
    """

    async def get_meta(self, key: str) -> str | None:
        return None

    async def set_meta(self, key: str, value: str) -> None:
        raise PermissionError("no local plane in this scope")

    async def upsert_pages(self, pages: list[WikiPageRecord]) -> int:
        raise PermissionError("no local plane in this scope")

    async def add_edges(self, edges: list[tuple]) -> int:
        raise PermissionError("no local plane in this scope")

    async def replace_source_slice(
        self,
        source_id: str,
        pages: list[WikiPageRecord],
        edges: list[tuple[str, str, str]] | None = None,
    ) -> dict[str, Any]:
        raise PermissionError("no local plane in this scope")

    async def delete_page(self, concept_id: str) -> bool:
        raise PermissionError("no local plane in this scope")

    async def upsert_embedding(self, concept_id: str, vector: list[float], model: str = "") -> None:
        raise PermissionError("no local plane in this scope")

    async def get_page(self, concept_id: str, include_body: bool = True) -> dict[str, Any] | None:
        return None

    async def list_pages(
        self,
        category: str | None = None,
        limit: int = 100,
        origin: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        return []

    async def search_fts(self, query: str, category: str | None = None, limit: int = 10) -> list[dict[str, Any]]:
        return []

    async def search_vector(self, embedding: list[float], limit: int = 10) -> list[dict[str, Any]]:
        return []

    async def neighbors(
        self,
        concept_id: str,
        rel: str | None = None,
        direction: str = "both",
    ) -> list[dict[str, Any]]:
        return []

    async def dump_pages(self) -> list[dict[str, Any]]:
        return []

    async def dump_edges(self) -> list[dict[str, Any]]:
        return []

    async def stats(self) -> dict[str, Any]:
        return {
            "pages": 0,
            "edges": 0,
            "sources": 0,
            "embeddings": 0,
            "total_tokens": 0,
            "categories": {},
        }

    async def orphan_sources(self) -> list[str]:
        return []

    async def broken_edges(self) -> list[dict[str, Any]]:
        return []

    async def missing_bodies(self) -> list[str]:
        return []
