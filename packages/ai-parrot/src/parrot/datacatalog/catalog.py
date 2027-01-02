"""Resolve catalog rows into immutable per-caller capabilities."""

from __future__ import annotations

import asyncio
import logging
import os
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

import sqlglot
from navconfig import config
from pydantic import BaseModel
from sqlglot import exp

from parrot.auth.rls_registry import RlsPredicate
from parrot.tools.dataset_manager.sources.resolver import ReadOnlyViolation, physical_tables
from parrot.utils.sql_cte import FOLDING_DIALECTS, is_cte_reference
from parrot.tools.dataset_manager.sources.rls import inject_rls_sql

from .caller import CallerScope, ClearanceResolver, current_caller
from .models import (
    TRUSTED_INTERNAL,
    CatalogAccessDenied,
    CatalogEntry,
    CatalogGrant,
    Confidentiality,
    ResolvedEntry,
    physical_table_identity,
)
from .pg import _ASSOCIATION_METADATA_KEY, PgCatalogStore
from .store import CatalogStore

_DRIVER_ALIASES = {
    "bq": "bigquery",
    "elasticsearch": "elastic",
    "influxdb": "influx",
    "mariadb": "mysql",
    "mongodb": "mongo",
    "opensearch": "elastic",
    "postgres": "pg",
    "postgresql": "pg",
    "sqlserver": "mssql",
}


_default_clearance: ClearanceResolver | None = None


def set_default_clearance_resolver(resolver: ClearanceResolver | None) -> None:
    """Set the process-wide resolver used by catalogs built without one (the server's PBAC)."""
    global _default_clearance  # noqa: PLW0603 - one policy runtime per process
    _default_clearance = resolver


def _normalize_driver(driver: str) -> str:
    """Return the canonical, case-insensitive driver identifier."""
    normalized = driver.strip().lower()
    return _DRIVER_ALIASES.get(normalized, normalized)


def _grant_key(grant: CatalogGrant | None) -> tuple[object, ...]:
    """Build a stable cache key without relying on mutable Pydantic models."""
    if grant is None:
        return (None,)
    return (
        tuple(sorted(grant.categories)) if grant.categories is not None else None,
        tuple(sorted(grant.data_types)) if grant.data_types is not None else None,
        tuple(sorted(grant.products)) if grant.products is not None else None,
        tuple(sorted(grant.names)) if grant.names is not None else None,
        grant.tenant,
    )


#: FEAT-1034 — bound on shared neutral metadata keys per owner (LRU eviction).
_SHARED_CACHE_MAX_KEYS = 128


def _same_store(a: object, b: object) -> bool:
    """Return True when two stores are the same object, or the same type with equal value identity.

    Stores without an ``identity`` property (``InMemoryCatalogStore``, custom stores) keep
    object identity. The type check is exact so a subclass that filters or rewrites rows
    never borrows a plain store's snapshots.
    """
    if a is b:
        return True
    if type(a) is not type(b):
        return False
    identity = getattr(a, "identity", None)
    if identity is None:
        return False
    return identity == getattr(b, "identity", None)


class _NeutralCaches:
    """Caller-neutral row and slug-key caches shared between compatible catalogs.

    Keys partition by store identity, grant fingerprint, TTL and effective tenants.
    Values carry the owner's generation so an invalidation fences late loads.
    """

    def __init__(self) -> None:
        """Start empty at generation zero with no in-flight loads."""
        self.generation = 0
        self.rows: OrderedDict[tuple[object, ...], tuple[float, int, tuple[CatalogEntry, ...]]] = OrderedDict()
        self.slug_keys: tuple[float, int, frozenset, frozenset] | None = None
        self.inflight: dict[object, tuple[int, asyncio.Task[object]]] = {}


def _neutral_cache_key(parts: tuple[object, ...]) -> tuple[object, ...] | None:
    """Return a hashable neutral key, or ``None`` when any part is unrepresentable."""
    try:
        hash(parts)
    except TypeError:
        return None
    return parts


def _safe_template_query(sql: str, table: str) -> bool:
    """Accept only a simple single-table projection before post-query RLS wrapping.

    ``inject_rls_sql`` filters the result of a query. Applying it after a join,
    projection, nested query, or aggregate could expose cross-tenant information
    before the predicate runs, so those shapes are denied conservatively.
    """
    statement = sql.strip()
    if statement.endswith(";"):
        statement = statement[:-1].rstrip()
    tokens = statement.casefold().split()
    return tokens == ["select", "*", "from", table.casefold()]


_WRITE_NODES = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Merge,
    exp.Create,
    exp.Drop,
    exp.Alter,
    exp.Command,
    exp.Into,
    exp.TruncateTable,
    exp.Copy,
    exp.Grant,
    exp.Set,
    exp.Lock,
)

# Functions sqlglot does not model that cannot read relations, files or server state. Any other
# unmodelled function is denied: it may execute SQL (dblink, query_to_xml, user-defined functions).
_SAFE_FUNCTIONS = frozenset(
    {
        "age",
        "array_length",
        "btrim",
        "cardinality",
        "date_part",
        "format",
        "json_agg",
        "json_build_object",
        "jsonb_agg",
        "jsonb_array_length",
        "jsonb_build_object",
        "make_date",
        "row_to_json",
        "to_json",
        "to_jsonb",
        "to_number",
        "width_bucket",
    }
)

# T-SQL needs no statement separator, and sqlglot reads these trailing statements as table aliases.
_TSQL_STATEMENT_WORDS = frozenset(
    {
        "checkpoint",
        "commit",
        "dbcc",
        "exec",
        "execute",
        "kill",
        "reconfigure",
        "revert",
        "rollback",
        "shutdown",
        "waitfor",
    }
)


def _resolved_identifier(node: exp.Expression | None, dialect: str) -> str | None:
    """Return the lower-case name the database resolves, or ``None`` when case is significant."""
    if node is None:
        return ""
    name = node.name
    # The server folds only ASCII letters.
    case_preserved = bool(node.args.get("quoted")) or dialect not in FOLDING_DIALECTS or not name.isascii()
    if case_preserved and name != name.lower():
        return None
    return name.lower()


def _referenced_tables(sql: str, dialect: str) -> set[str]:
    """Return every physical table one read-only statement reaches, or raise ``CatalogAccessDenied``."""
    denied = CatalogAccessDenied("SQL denied by data catalog: query could not be authorized")
    try:
        physical_tables(sql, dialect)  # read-only root gate
        # sqlglot drops comments, but a server may execute them (MySQL ``/*! ... */``).
        if any(token.comments for token in sqlglot.tokenize(sql, dialect=dialect)):
            raise CatalogAccessDenied("SQL denied by data catalog: comments are not allowed")
        statements = [statement for statement in sqlglot.parse(sql, dialect=dialect) if statement is not None]
    except CatalogAccessDenied:
        raise
    except ReadOnlyViolation as exc:
        raise denied from exc
    except Exception as exc:  # noqa: BLE001 - parser errors vary by dialect
        raise denied from exc
    if len(statements) != 1:
        raise denied
    tree = statements[0]

    if next(tree.find_all(*_WRITE_NODES), None) is not None:
        raise CatalogAccessDenied("SQL denied by data catalog: only read-only statements are allowed")
    for function in tree.find_all(exp.Anonymous):
        if (
            not isinstance(function.this, str)
            or function.this.lower() not in _SAFE_FUNCTIONS
            or isinstance(function.parent, exp.Dot)
        ):
            raise CatalogAccessDenied("SQL denied by data catalog: query calls a function that is not allowed")

    # Only named relations, subqueries and row generators may feed a query: other table
    # functions read files or remote servers.
    if next(tree.find_all(exp.ReadCSV, exp.ReadParquet), None) is not None:
        raise CatalogAccessDenied("SQL denied by data catalog: query calls a function that is not allowed")
    for source in tree.find_all(exp.From, exp.Join, exp.Lateral):
        if not isinstance(source.this, (exp.Table, exp.Subquery, exp.Unnest, exp.Values, exp.Lateral)):
            raise denied
    # ``x IN some_table`` (ClickHouse, SQLite) reads a relation that is not a Table node.
    if any(node.args.get("field") is not None for node in tree.find_all(exp.In)):
        raise denied
    if dialect == "tsql":
        for alias in tree.find_all(exp.TableAlias, exp.Alias):
            name = alias.this if isinstance(alias, exp.TableAlias) else alias.args.get("alias")
            if isinstance(name, exp.Identifier) and not name.quoted and name.name.lower() in _TSQL_STATEMENT_WORDS:
                raise denied

    tables: set[str] = set()
    for table in tree.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier):
            if isinstance(table.this, (exp.GenerateSeries, exp.Unnest)):
                continue  # row generator; reads no relation
            raise denied
        parts = [_resolved_identifier(table.args.get(key), dialect) for key in ("catalog", "db", "this")]
        if any(part is None or "." in part for part in parts):
            raise CatalogAccessDenied("SQL denied by data catalog: query references an unauthorized table")
        if is_cte_reference(table, dialect):
            continue
        tables.add(".".join(part for part in parts if part))
    return tables


async def view_for_gate(binding: object, owner: str) -> CatalogView | None:
    """Resolve a toolkit's ``data_catalog`` binding for the current caller.

    Returns ``None`` when the binding is ``TRUSTED_INTERNAL``.

    Raises:
        CatalogAccessDenied: ``owner`` has no data catalog configured.
    """
    if binding is TRUSTED_INTERNAL:
        return None
    if binding is None:
        raise CatalogAccessDenied(f"{owner} denied: no data catalog configured")
    catalog = binding if isinstance(binding, DataCatalog) else DataCatalog.from_config(binding)
    return await catalog.resolve(current_caller())


class DataCatalog:
    """Cache source rows, never caller visibility or a resolved view."""

    def __init__(
        self,
        store: CatalogStore,
        *,
        grant: CatalogGrant | None = None,
        clearance: ClearanceResolver | None = None,
        ttl: float | None = None,
        authenticated_clearance: Confidentiality | None = None,
    ) -> None:
        """Initialize immutable configuration and caller-neutral row caches."""
        self.store = store
        self.grant = grant.model_copy(deep=True) if grant is not None else None
        self.clearance = clearance
        # Explicit arguments win; the environment only supplies the defaults.
        self.ttl = float(ttl if ttl is not None else config.get("DATA_CATALOG_TTL") or 30.0)
        if authenticated_clearance is not None:
            self.authenticated_clearance = Confidentiality(authenticated_clearance)
        else:
            configured = config.get("DATA_CATALOG_DEFAULT_CLEARANCE") or "internal"
            try:
                self.authenticated_clearance = Confidentiality[str(configured).strip().upper()]
            except KeyError as exc:
                raise ValueError("DATA_CATALOG_DEFAULT_CLEARANCE is not a valid confidentiality level") from exc
        self._neutral = _NeutralCaches()
        self._shared_neutral: _NeutralCaches | None = None
        self.logger = logging.getLogger(__name__)

    def is_compatible_with(self, owner: DataCatalog) -> bool:
        """Return True when ``owner`` has the same store, TTL and exact grant.

        The same store means the same object, or the same type and value identity (for
        ``PgCatalogStore``, the same DSN). This is the single compatibility gate for both
        neutral-metadata sharing and public snapshot handoff. The comparison is exact: a
        strict subset grant, a broader grant, a disjoint grant or a changed tenant pin is
        incompatible.
        """
        return (
            isinstance(owner, DataCatalog)
            and _same_store(owner.store, self.store)
            and _grant_key(owner.grant) == _grant_key(self.grant)
            and owner.ttl == self.ttl
        )

    def share_metadata_from(self, owner: DataCatalog) -> bool:
        """Borrow compatible neutral caches only. On mismatch keep isolated caches and resolve normally."""
        if owner is self or not self.is_compatible_with(owner):
            return False
        self._shared_neutral = owner._neutral
        return True

    def _caches(self) -> _NeutralCaches:
        """Return the borrowed neutral caches when compatible, else the isolated ones."""
        shared = self._shared_neutral
        if shared is not None and shared is not self._neutral:
            return shared
        return self._neutral

    @staticmethod
    def _bound_lru(cache: OrderedDict[tuple[object, ...], tuple[float, int, tuple[CatalogEntry, ...]]]) -> None:
        """Evict the least-recently-used neutral rows beyond the shared bound."""
        while len(cache) > _SHARED_CACHE_MAX_KEYS:
            cache.popitem(last=False)

    @classmethod
    def from_config(cls, value: DataCatalog | CatalogGrant | dict | None) -> DataCatalog | None:
        """Normalize a declarative grant; reject the sentinel here."""
        if value is None or isinstance(value, cls):
            return value
        grant = value.model_copy(deep=True) if isinstance(value, CatalogGrant) else CatalogGrant.model_validate(value)
        return cls(PgCatalogStore.shared(), grant=grant)

    async def _load_slug_keys(
        self,
    ) -> tuple[frozenset[tuple[str | None, str]], frozenset[tuple[str, str | None, str, str]]]:
        """Read slug identities and shared table/slug keys from the store."""
        rows = await self.store.list(tenants=None, grant=None, include_inactive=True, guards_only=True)
        keys = frozenset((row.source_tenant, row.payload.slug) for row in rows if row.payload.kind == "query_slug")
        shared = frozenset(
            (_normalize_driver(row.payload.driver), row.connection_env, row.payload.table.lower(), row.tenant_key)
            for row in rows
            if row.payload.kind == "table" and row.tenant is None and row.tenant_key is not None
        )
        shared |= frozenset(
            ("query_slug", row.source_tenant, row.payload.slug, row.tenant_key)
            for row in rows
            if row.payload.kind == "query_slug" and row.tenant is None and row.tenant_key is not None
        )
        return keys, shared

    async def _catalogued_slug_keys(
        self, now: float
    ) -> tuple[frozenset[tuple[str | None, str]], frozenset[tuple[str, str | None, str, str]]]:
        """Return cached slug identities and shared table/slug keys without retaining their rows."""
        caches = self._caches()
        cached = caches.slug_keys
        if cached is not None and cached[0] > now and cached[1] == caches.generation:
            return cached[2], cached[3]

        inflight = caches.inflight.get("slug_keys")
        if inflight is not None and inflight[0] == caches.generation:
            return await asyncio.shield(inflight[1])  # a cancelled waiter leaves other waiters running

        generation = caches.generation
        task = asyncio.ensure_future(self._load_slug_keys())
        caches.inflight["slug_keys"] = (generation, task)
        try:
            keys, shared = await asyncio.shield(task)
        finally:
            if caches.inflight.get("slug_keys", (None, None))[1] is task:
                caches.inflight.pop("slug_keys", None)
        if generation == caches.generation:
            caches.slug_keys = (now + self.ttl, generation, keys, shared)
        return keys, shared

    async def _load_rows(self, effective_tenants: frozenset[str]) -> tuple[CatalogEntry, ...]:
        """Read active, grant-filtered rows for one tenant-set key from the store."""
        rows = await self.store.list(tenants=effective_tenants, grant=self.grant, include_inactive=False)
        return tuple(row.model_copy(deep=True) for row in rows)

    async def _rows(
        self,
        effective_tenants: frozenset[str],
        now: float,
    ) -> tuple[CatalogEntry, ...]:
        """Load or reuse active, grant-filtered rows for one tenant-set key."""
        caches = self._caches()
        cache_key = _neutral_cache_key((effective_tenants, *_grant_key(self.grant)))
        if cache_key is None:
            return await self._load_rows(effective_tenants)  # unrepresentable keys bypass sharing
        cached = caches.rows.get(cache_key)
        if cached is not None and cached[0] > now and cached[1] == caches.generation:
            caches.rows.move_to_end(cache_key)
            return cached[2]

        inflight_key: object = ("rows", cache_key)
        inflight = caches.inflight.get(inflight_key)
        if inflight is not None and inflight[0] == caches.generation:
            return await asyncio.shield(inflight[1])

        generation = caches.generation
        task = asyncio.ensure_future(self._load_rows(effective_tenants))
        caches.inflight[inflight_key] = (generation, task)
        try:
            cached_rows = await asyncio.shield(task)
        finally:
            if caches.inflight.get(inflight_key, (None, None))[1] is task:
                caches.inflight.pop(inflight_key, None)
        if generation == caches.generation:
            caches.rows[cache_key] = (now + self.ttl, generation, cached_rows)
            caches.rows.move_to_end(cache_key)
            self._bound_lru(caches.rows)
        return cached_rows

    async def _caller_clearance(self, caller: CallerScope) -> Confidentiality:
        """Resolve clearance per call, failing closed for anonymous or resolver errors."""
        if caller.anonymous:
            return Confidentiality.PUBLIC
        resolver = self.clearance or _default_clearance
        if resolver is None:
            return self.authenticated_clearance
        try:
            return Confidentiality(await resolver.clearance(caller))
        except Exception as exc:  # noqa: BLE001 - a configured resolver must fail closed
            self.logger.warning("Catalog clearance defaulted to PUBLIC: resolver failed: %s", exc)
            return Confidentiality.PUBLIC

    async def resolve(self, caller: CallerScope) -> CatalogView:
        """Intersect grant, tenant, shadowing, active status and per-call clearance."""
        now = time.monotonic()
        catalogued_slugs, shared_tables = await self._catalogued_slug_keys(now)
        grant_tenant = self.grant.tenant if self.grant is not None else None
        active_tenant = grant_tenant if grant_tenant is not None else caller.active_tenant
        effective_tenants = caller.effective_tenants(grant_tenant)
        if active_tenant is not None and not effective_tenants:
            return CatalogView((), catalogued_slugs, shared_tables)

        rows = await self._rows(effective_tenants, now)
        return await self._select_view(caller, rows, catalogued_slugs, shared_tables, effective_tenants)

    async def resolve_for_agent(
        self,
        caller: CallerScope,
        agent_id: str,
        can_read: Callable[[CatalogEntry], Awaitable[bool]],
    ) -> CatalogView:
        """Resolve base plus currently permitted scoped sources for the active tenant.

        Associations are read fresh on every call and never enter the shared caches or guard
        inventory. They apply only to an authenticated caller with exactly one active member
        tenant compatible with the grant pin, on a store that supports them. Any storage or
        policy failure yields the base view, so earlier association data is never reused.

        Args:
            caller: The current reader.
            agent_id: Canonical destination agent.
            can_read: Request-bound source check; only ``True`` admits an entry. It owns source
                permission and program ownership of the stored query definition.

        Returns:
            The base view, extended with the permitted associated entries.
        """
        base = self._without_association_provenance(await self.resolve(caller))
        list_associations = getattr(self.store, "list_query_slugs", None)
        grant_tenant = self.grant.tenant if self.grant is not None else None
        tenants = caller.effective_tenants(grant_tenant)
        if (
            list_associations is None
            or not agent_id
            or caller.anonymous
            or len(tenants) != 1
            or (grant_tenant is not None and caller.active_tenant not in (None, grant_tenant))
        ):
            return base
        (tenant,) = tenants
        try:
            entries = await list_associations(tenant, agent_id)
            if not entries:
                return base
            # Confinement is read from the store: a cached template key can predate a change.
            _, shared_tables = await self._load_slug_keys()
            return await self._merge_associations(caller, tenant, base, entries, shared_tables, can_read)
        except Exception as exc:  # noqa: BLE001 - associations fail closed to the base view
            self.logger.warning("Catalog associations omitted: resolution failed (%s)", type(exc).__name__)
            return base

    @staticmethod
    def _without_association_provenance(view: CatalogView) -> CatalogView:
        """Drop the provenance key from base rows, so only a real association can carry it."""
        entries = tuple(
            (
                item.model_copy(
                    update={
                        "entry": item.entry.model_copy(
                            update={
                                "metadata": {
                                    key: value
                                    for key, value in item.entry.metadata.items()
                                    if key != _ASSOCIATION_METADATA_KEY
                                }
                            }
                        )
                    }
                )
                if _ASSOCIATION_METADATA_KEY in (item.entry.metadata or {})
                else item
            )
            for item in view.entries
        )
        return CatalogView(entries, view._catalogued_slugs, view._shared_tables)

    async def _merge_associations(
        self,
        caller: CallerScope,
        tenant: str,
        base: CatalogView,
        entries: list[CatalogEntry],
        shared_tables: frozenset[tuple[str, str | None, str, str]],
        can_read: Callable[[CatalogEntry], Awaitable[bool]],
    ) -> CatalogView:
        """Add the associated entries this caller may read now; base entries are left untouched."""
        # The association itself authorizes its name; every other grant predicate still applies.
        grant = self.grant.model_copy(update={"names": None}) if self.grant is not None else None
        clearance = await self._caller_clearance(caller)
        # Template keys only ever add filters, so the union with the cached ones cannot widen access.
        guards = CatalogView((), base._catalogued_slugs, base._shared_tables | shared_tables)
        entry_ids = {item.entry.entry_id for item in base.entries if item.entry.entry_id is not None}
        names = {item.exposed_name for item in base.entries}
        added: list[ResolvedEntry] = []

        for entry in entries:
            if (
                entry.payload.kind != "query_slug"
                or not entry.is_active
                or entry.tenant not in (None, tenant)
                or entry.source_tenant not in (None, tenant)  # another program's store
                or entry.confidentiality > clearance
                or (grant is not None and not grant.matches(entry))
                or entry.entry_id in entry_ids
                or entry.name in names
            ):
                continue
            try:
                allowed = await can_read(entry.model_copy(deep=True))
            except Exception as exc:  # noqa: BLE001 - an unavailable check grants nothing
                self.logger.warning("Catalog association omitted: source check failed (%s)", type(exc).__name__)
                continue
            if allowed is not True:
                continue
            # A tenant-filtered source needs the destination tenant, or datasources() would skip it.
            filtered = entry.tenant_key is not None or guards.shared_slug_keys(entry.payload.slug, entry.source_tenant)
            resolved_tenant = tenant if entry.tenant is not None or filtered else None
            added.append(
                ResolvedEntry(entry=entry.model_copy(deep=True), tenant=resolved_tenant, exposed_name=entry.name)
            )
            names.add(entry.name)

        if not added:
            return base
        merged = tuple(sorted((*base.entries, *added), key=lambda item: item.exposed_name))
        return CatalogView(merged, guards._catalogued_slugs, guards._shared_tables)

    async def _resolve_fresh(self, caller: CallerScope) -> CatalogView:
        """Resolve the same view from uncached store reads for semantic checks.

        A valid cached view can outlive a permission change, so this branch reads guard
        keys and rows straight from the store, bypassing the shared caches and their
        in-flight joins. Tenant pinning, shadowing and per-call clearance are identical
        to :meth:`resolve`; a failed store read raises and grants nothing. Ordinary
        resolution is untouched: a fresh read never evicts other callers' warm state.
        """
        catalogued_slugs, shared_tables = await self._load_slug_keys()  # store read: no shared cache
        grant_tenant = self.grant.tenant if self.grant is not None else None
        active_tenant = grant_tenant if grant_tenant is not None else caller.active_tenant
        effective_tenants = caller.effective_tenants(grant_tenant)
        if active_tenant is not None and not effective_tenants:
            return CatalogView((), catalogued_slugs, shared_tables)

        rows = await self._load_rows(effective_tenants)  # store read: no shared cache
        return await self._select_view(caller, rows, catalogued_slugs, shared_tables, effective_tenants)

    async def _select_view(
        self,
        caller: CallerScope,
        rows: tuple[CatalogEntry, ...],
        catalogued_slugs: frozenset[tuple[str | None, str]],
        shared_tables: frozenset[tuple[str, str | None, str, str]],
        effective_tenants: frozenset[str],
    ) -> CatalogView:
        """Build the caller's view from supplied rows and guard keys.

        This is the single tenant, grant, shadow and clearance selection shared by the
        ordinary cached path and the fresh semantic path.
        """
        candidates = tuple(
            row
            for row in rows
            if row.is_active
            and (self.grant is None or self.grant.matches(row))
            and (row.tenant is None or row.tenant in effective_tenants)
        )
        fixed = {(row.tenant, row.name): row for row in candidates if row.tenant is not None}
        globals_ = tuple(row for row in candidates if row.tenant is None)
        clearance = await self._caller_clearance(caller)
        resolved: list[ResolvedEntry] = []
        multiple_tenants = len(effective_tenants) > 1

        for tenant in sorted(effective_tenants):
            tenant_rows = sorted(
                (row for (row_tenant, _), row in fixed.items() if row_tenant == tenant),
                key=lambda row: row.name,
            )
            for row in tenant_rows:
                if row.confidentiality <= clearance:
                    exposed_name = f"{tenant}.{row.name}" if multiple_tenants else row.name
                    resolved.append(
                        ResolvedEntry(entry=row.model_copy(deep=True), tenant=tenant, exposed_name=exposed_name)
                    )

        for row in globals_:
            if row.tenant_key is not None:
                for tenant in sorted(effective_tenants):
                    if (tenant, row.name) in fixed:
                        continue
                    if row.confidentiality <= clearance:
                        exposed_name = f"{tenant}.{row.name}" if multiple_tenants else row.name
                        resolved.append(
                            ResolvedEntry(entry=row.model_copy(deep=True), tenant=tenant, exposed_name=exposed_name)
                        )
                continue

            fully_shadowed = bool(effective_tenants) and all(
                (tenant, row.name) in fixed for tenant in effective_tenants
            )
            if not fully_shadowed and row.confidentiality <= clearance:
                resolved.append(ResolvedEntry(entry=row.model_copy(deep=True), tenant=None, exposed_name=row.name))

        resolved.sort(key=lambda item: item.exposed_name)
        return CatalogView(tuple(resolved), catalogued_slugs, shared_tables)

    async def resolve_semantic_binding(
        self, caller: CallerScope, catalog_ref: str
    ) -> tuple[ResolvedEntry, CatalogView]:
        """Return one publication and only its mapped tables. Raise CatalogAccessDenied on incomplete or ambiguous scope.

        The full graph is authorized against a fresh, uncached view: the publication and
        every mapped physical table must be visible to this same caller, active, of kind
        table, on one canonical driver and one connection identity. The returned view is
        narrowed to the mapped table entries while the hidden shared-table and slug guard
        key sets are preserved, so tenant predicates from outside the visible subset still
        apply. Every denial raises :class:`CatalogAccessDenied` without exposing hidden
        names, and the narrowed view is never serialized to the agent.
        """
        denied = CatalogAccessDenied("Semantic binding denied by data catalog")
        if caller.anonymous or caller.permission_context is None:
            raise denied
        session = caller.permission_context.session
        if session is None or str(session.user_id) != str(caller.user_id):
            raise denied  # the permission context must belong to this caller
        grant_tenant = self.grant.tenant if self.grant is not None else None
        active_tenant = grant_tenant if grant_tenant is not None else caller.active_tenant
        effective_tenants = caller.effective_tenants(grant_tenant)
        if active_tenant is not None and active_tenant not in effective_tenants:
            raise denied  # conflicting tenant pin: the pinned tenant is not in the caller's membership
        if len(effective_tenants) > 1 and active_tenant is None:
            raise denied  # several tenants available and nothing narrows the scope to one

        view = await self._resolve_fresh(caller)  # a failed store read raises and grants nothing

        publications = [
            resolved
            for resolved in view.entries
            if resolved.entry.payload.kind == "semantic_model" and resolved.exposed_name == catalog_ref
        ]
        if len(publications) != 1:
            raise denied  # missing, hidden or ambiguous publication identity
        publication = publications[0]
        tables = publication.entry.payload.tables

        by_id: dict[str, list[ResolvedEntry]] = {}
        for resolved in view.entries:
            if resolved.entry.entry_id is not None:
                by_id.setdefault(resolved.entry.entry_id, []).append(resolved)

        mapped: list[ResolvedEntry] = []
        seen_ids: set[str] = set()
        sql_identities: set[str] = set()
        canonical_driver: str | None = None
        connection_env: str | None = None
        for physical_name, entry_id in tables.items():
            matches = by_id.get(entry_id, [])
            if len(matches) != 1 or entry_id in seen_ids:
                raise denied  # missing, hidden, repeated or reused dependency entry
            resolved = matches[0]
            seen_ids.add(entry_id)
            entry = resolved.entry
            payload = entry.payload
            if payload.kind != "table":
                raise denied  # non-table dependencies (curated slugs cannot satisfy a model)
            if not entry.is_active:
                raise denied
            if entry.tenant is not None and entry.tenant not in effective_tenants:
                raise denied
            if resolved.tenant is not None and resolved.tenant not in effective_tenants:
                raise denied
            if physical_table_identity(payload.table) != physical_table_identity(physical_name):
                raise denied  # the mapped entry covers a different physical table
            identity = physical_table_identity(payload.table)
            if identity in sql_identities:
                raise denied  # duplicate SQL identity after normalization
            sql_identities.add(identity)
            if not entry.connection_env:
                raise denied  # missing connection identity
            driver = _normalize_driver(payload.driver)
            if canonical_driver is None:
                canonical_driver = driver
                connection_env = entry.connection_env
            elif driver != canonical_driver or entry.connection_env != connection_env:
                raise denied  # mixed drivers or connections inside one publication
            if getattr(payload, "allowed_columns", None):
                raise denied  # column restrictions are not representable in a semantic binding
            if getattr(payload, "permanent_filter", None):
                raise denied  # permanent filters have no enforced equivalent in the semantic layer
            mapped.append(resolved)

        unqualified = {identity for identity in sql_identities if "." not in identity}
        if any("." in identity and identity.rsplit(".", 1)[1] in unqualified for identity in sql_identities):
            raise denied  # an unqualified table name would also match a qualified dependency

        narrowed = CatalogView(tuple(mapped), view._catalogued_slugs, view._shared_tables)
        return publication, narrowed

    @property
    def generation(self) -> int:
        """Invalidation generation of the neutral caches this catalog reads (the owner's when borrowed).

        :meth:`invalidate` increments it, so a holder of state derived from a resolved view can tell
        that the view must be resolved again.
        """
        return self._caches().generation

    def invalidate(self) -> None:
        """Drop row caches after a local mutation, fencing shared and dependent generations."""
        caches = self._caches()
        # Invalidate shared and dependent generations before cancelling reads to fence late writes.
        caches.generation += 1
        caches.rows.clear()
        caches.slug_keys = None
        # In-flight loads are not cancelled: waiters shield them, so a cancel would raise
        # CancelledError in unrelated requests. The generation check drops their results.
        caches.inflight.clear()


@dataclass(frozen=True)
class CatalogView:
    """Capabilities for one resolved call; hidden slug keys are never serialized."""

    entries: tuple[ResolvedEntry, ...]
    _catalogued_slugs: frozenset[tuple[str | None, str]] = field(default_factory=frozenset, repr=False)
    _shared_tables: frozenset[tuple[str, str | None, str, str]] = field(default_factory=frozenset, repr=False)

    def _shared_keys(self, driver: str, connection_env: str | None, table: str) -> set[str]:
        """Return the tenant columns of the global templates covering one physical table."""
        wanted = (_normalize_driver(driver), connection_env, physical_table_identity(table))
        return {
            key
            for name, env, shared, key in self._shared_tables
            if (name, env, physical_table_identity(shared)) == wanted
        }

    def shared_slug_keys(self, slug: str, source_tenant: str | None) -> set[str]:
        """Return the tenant columns of the global templates over one stored query slug."""
        wanted = ("query_slug", source_tenant, slug)
        return {key for *identity, key in self._shared_tables if tuple(identity) == wanted}

    def tenant_constraint(
        self, *, driver: str, connection_env: str | None, table: str, matches: list[ResolvedEntry]
    ) -> tuple[str, list[str]] | None:
        """Return the ``(column, tenants)`` filter one table requires, or ``None`` when it is not shared.

        A filter is never dropped because another entry over the same table declares none: that
        entry only adds its owner's tenant to the allowed values.
        """
        keys = {item.entry.tenant_key for item in matches if item.entry.tenant_key is not None}
        keys |= self._shared_keys(driver, connection_env, table)
        if not keys:
            return None
        if len(keys) != 1:
            raise CatalogAccessDenied("SQL denied by data catalog: tenant isolation is ambiguous for this table")
        tenant_key = keys.pop()
        if not tenant_key.replace("_", "").isalnum() or tenant_key[0].isdigit():
            raise CatalogAccessDenied("SQL denied by data catalog: tenant predicate is invalid")
        tenants = sorted({item.tenant for item in matches if item.tenant is not None})
        if not tenants:
            raise CatalogAccessDenied("SQL denied by data catalog: tenant predicate has no values")
        return tenant_key, tenants

    def slug(self, slug: str, *, source_tenant: str | None) -> list[ResolvedEntry]:
        """Return only visible query_slug descriptors in the requested source store."""
        return [
            resolved
            for resolved in self.entries
            if resolved.entry.payload.kind == "query_slug"
            and resolved.entry.payload.slug == slug
            and resolved.entry.source_tenant == source_tenant
        ]

    def is_catalogued_slug(self, slug: str, *, source_tenant: str | None) -> bool:
        """Check private global slug membership for migration refusal only."""
        return (source_tenant, slug) in self._catalogued_slugs

    def tables(self, *, driver: str, connection_env: str | None) -> dict[str, list[ResolvedEntry]]:
        """Group visible table descriptors by normalized schema.table and connection."""
        canonical_driver = _normalize_driver(driver)
        grouped: dict[str, list[ResolvedEntry]] = {}
        for resolved in self.entries:
            entry = resolved.entry
            payload = entry.payload
            if (
                payload.kind != "table"
                or _normalize_driver(payload.driver) != canonical_driver
                or entry.connection_env != connection_env
            ):
                continue
            grouped.setdefault(payload.table.lower(), []).append(resolved)
        return grouped

    def authorize_sql(
        self,
        sql: str,
        *,
        driver: str,
        dialect: str,
        connection_env: str | None,
    ) -> str:
        """Authorize all physical tables and force safe tenant predicates before execution."""
        statement = sql.strip()
        if statement.endswith(";"):
            statement = statement[:-1].rstrip()
        if ";" in statement:
            raise CatalogAccessDenied("SQL denied by data catalog: multiple statements are not allowed")
        extracted = _referenced_tables(statement, dialect)
        if not extracted:
            raise CatalogAccessDenied("SQL denied by data catalog: query has no catalogued physical table")

        # Names match exactly: the database resolves an unqualified name through its search path,
        # so the caller qualifies it before asking.
        available = self.tables(driver=driver, connection_env=connection_env)
        matched: dict[str, list[ResolvedEntry]] = {}
        for table in extracted:
            if table.count(".") > 1:
                raise CatalogAccessDenied("SQL denied by data catalog: database-qualified tables are not allowed")
            matches = available.get(table)
            if not matches:
                raise CatalogAccessDenied("SQL denied by data catalog: query references an unauthorized table")
            matched[table] = matches

        predicates: list[RlsPredicate] = []
        for table, matches in matched.items():
            constraint = self.tenant_constraint(
                driver=driver, connection_env=connection_env, table=table, matches=matches
            )
            if constraint is None:
                continue
            if not _safe_template_query(sql, table):
                raise CatalogAccessDenied("SQL denied by data catalog: tenant isolation is unsafe for this query shape")
            tenant_key, tenants = constraint
            predicates.append(
                RlsPredicate(table=table, sql_predicate=f"{tenant_key} IN (:p0)", bound_params={"p0": tenants})
            )

        if not predicates:
            return sql
        authorized_sql, _ = inject_rls_sql(statement, dialect, predicates)
        return authorized_sql

    def datasources(self) -> list[BaseModel]:
        """Return catalog entries suitable for replay by the dataset manager.

        Publications (semantic_model entries) are excluded. For each remaining entry,
        the payload is copied with the exposed name, optional DSN from the connection
        environment, and tenant-based permanent filters applied.
        """
        datasources: list[BaseModel] = []
        for resolved in sorted(self.entries, key=lambda item: item.exposed_name):
            entry = resolved.entry
            # Skip semantic_model entries to exclude publications from generic datasource replay
            if entry.payload.kind == "semantic_model":
                continue
            payload = entry.payload.model_copy(deep=True)
            updates: dict[str, object] = {"name": resolved.exposed_name}

            if entry.connection_env is not None:
                dsn = os.environ.get(entry.connection_env)
                if dsn is None:
                    logging.getLogger(__name__).warning(
                        "Catalog datasource skipped because environment variable %s is unset",
                        entry.connection_env,
                    )
                    continue
                if "dsn" in type(payload).model_fields:
                    updates["dsn"] = dsn

            tenant_keys = {entry.tenant_key} - {None}
            if entry.payload.kind == "table":
                tenant_keys |= self._shared_keys(entry.payload.driver, entry.connection_env, entry.payload.table)
            elif entry.payload.kind == "query_slug":
                tenant_keys |= self.shared_slug_keys(entry.payload.slug, entry.source_tenant)
            if tenant_keys and resolved.tenant is None:
                # No tenant to filter by: registering it would expose every tenant's rows.
                logging.getLogger(__name__).warning(
                    "Catalog datasource %s skipped: its data is tenant-filtered elsewhere", resolved.exposed_name
                )
                continue
            if tenant_keys and "permanent_filter" in type(payload).model_fields:
                permanent_filter = dict(getattr(payload, "permanent_filter", None) or {})
                permanent_filter.update(dict.fromkeys(tenant_keys, resolved.tenant))
                updates["permanent_filter"] = permanent_filter

            metadata = dict(payload.metadata or {})
            metadata["catalog_entry_id"] = entry.entry_id
            metadata["catalog_tenant"] = resolved.tenant
            metadata["catalog_source_tenant"] = entry.source_tenant
            metadata["catalog_filtered"] = bool(tenant_keys)
            # Only the entry's own metadata is trusted for provenance, never the payload's.
            metadata.pop(_ASSOCIATION_METADATA_KEY, None)
            if _ASSOCIATION_METADATA_KEY in (entry.metadata or {}):
                metadata[_ASSOCIATION_METADATA_KEY] = dict(entry.metadata[_ASSOCIATION_METADATA_KEY])
            updates["metadata"] = metadata
            datasources.append(payload.model_copy(deep=True, update=updates))

        return datasources
