"""Layered federation over ontology graph planes (FEAT-1008, spec Module 2)."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Awaitable, Callable, Collection, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Literal

from pydantic import BaseModel

from parrot.knowledge.ontology.contracts import (
    DynamicQuery,
    ExternalEndpointEdgeStore,
    GraphDocumentStore,
    OntologyTraversalStore,
    UpsertResult,
    create_ontology_graph_store,
)
from parrot.knowledge.ontology.exceptions import (
    QueryDialectMismatch,
    QueryValidationError,
    TraversalPatternUnavailable,
)
from parrot.knowledge.ontology.schema import PlaneDef, TenantContext, TraversalPattern

# Deterministic query errors are not outages: they propagate unchanged, as from a
# single store. Only connectivity/missing-plane failures follow the availability rule.
_DETERMINISTIC_QUERY_ERRORS = (TraversalPatternUnavailable, QueryValidationError, QueryDialectMismatch)

# Bookkeeping that belongs to the writable plane itself (GraphSeedLoader's marker). It is
# never an ontology entity collection, so a plane cannot list it under `collections`.
_SEED_STATE_COLLECTION = "bootstrap_state"


class PlaneUnavailableError(RuntimeError):
    """A required plane, or an owner of a strict collection, could not be read."""


class PlaneReadOnlyError(RuntimeError):
    """A write reached a federation with no writable plane, or a collection outside it."""


class PlaneSkip(BaseModel):
    """An optional plane omitted from the last read, and why (spec §2 Data Models)."""

    name: str
    owner: str
    reason: Literal["unbuilt", "unreachable", "invalid"]
    detail: str = ""
    hint: str = ""


_PLANE_SKIPS: ContextVar[list[PlaneSkip] | None] = ContextVar("ontology_plane_skips", default=None)
_READ_DEPTH: ContextVar[int] = ContextVar("ontology_plane_read_depth", default=0)


class FederatedGraphStore(GraphDocumentStore, OntologyTraversalStore):
    """Layered view over graph planes. Rules: spec §2 Overview table."""

    def __init__(
        self,
        planes: Mapping[str, PlaneDef],
        *,
        strict_collections: Collection[str] = (),
        database_template: str | None = None,
        stores: Mapping[str, GraphDocumentStore] | None = None,
    ) -> None:
        """Use the `kind == 'graph'` entries of `planes`; other kinds are ignored.

        Each store comes from `stores[name]` when given (tests), else
        create_ontology_graph_store(def.backend, **options) (verified: contracts.py:187),
        where options = def.options plus one entry per def.options_env item, read with
        resolve_setting (verified: wiki/project.py:883; imported inside the function).
        A missing environment value raises ValueError naming the variable.
        No connection is opened here. Raises ValueError with no graph plane, when a plane's
        store is not an instance of both contracts (duck-typed stores are out of scope),
        or when the planes do not all share one `dialect`.
        """
        self.logger = logging.getLogger(__name__)
        self._planes = {name: plane for name, plane in planes.items() if plane.kind == "graph"}
        self._strict = frozenset(strict_collections)
        self._database_template = database_template
        if not self._planes:
            raise ValueError("FederatedGraphStore requires at least one graph plane")

        self._stores: dict[str, GraphDocumentStore] = {}
        supplied = stores or {}
        for name, plane in self._planes.items():
            if name in supplied:
                store = supplied[name]
            else:
                options = dict(plane.options)
                if plane.options_env:
                    from parrot.knowledge.wiki.project import resolve_setting

                    for option, variable in plane.options_env.items():
                        value = resolve_setting(variable)
                        if value is None:
                            raise ValueError(f"Missing environment value {variable!r} for graph plane {name!r}")
                        options[option] = value
                store = create_ontology_graph_store(plane.backend, **options)
            if not isinstance(store, GraphDocumentStore) or not isinstance(store, OntologyTraversalStore):
                raise ValueError(f"Graph plane {name!r} store must implement both ontology store contracts")
            self._stores[name] = store

        dialects = {getattr(store, "dialect", None) for store in self._stores.values()}
        if len(dialects) != 1 or None in dialects:
            raise ValueError(f"Graph planes must share one dialect, got {sorted(map(str, dialects))}")
        self._dialect = next(iter(dialects))
        self._order = sorted(self._planes, key=lambda name: self._planes[name].precedence, reverse=True)

    @property
    def dialect(self) -> str:
        """The dialect every plane shares."""
        return self._dialect

    @property
    def last_skipped(self) -> list[PlaneSkip]:
        """Optional planes omitted by the most recent read on this task."""
        return list(_PLANE_SKIPS.get() or [])

    def scoped(self, plane: str) -> "FederatedGraphStore":
        """Return a federation over one plane.

        Args:
            plane: Declared graph-plane name.

        Returns:
            A federation containing only ``plane``.

        Raises:
            KeyError: If ``plane`` is unknown.
        """
        return FederatedGraphStore(
            {plane: self._planes[plane]},
            strict_collections=self._strict,
            database_template=self._database_template,
            stores={plane: self._stores[plane]},
        )

    def writable_scope(self) -> "FederatedGraphStore":
        """Return a federation over the writable plane alone.

        Seeding reads back what it wrote, so it must not see other planes' documents or markers.

        Raises:
            PlaneReadOnlyError: If no plane is writable.
        """
        name, _ = self._writer(None)
        return self.scoped(name)

    @contextmanager
    def read_scope(self) -> Iterator[None]:
        """Group several reads so ``last_skipped`` accumulates the skips of all of them."""
        with self._read_scope():
            yield

    def _plane_ctx(self, name: str, ctx: TenantContext) -> TenantContext:
        """Map a caller context to the tenant and database of one plane."""
        plane_tenant = self._planes[name].tenant.format(tenant=ctx.tenant_id)
        if self._database_template is not None:
            database = self._database_template.format(tenant=plane_tenant)
        elif plane_tenant == ctx.tenant_id:
            database = ctx.arango_db
        else:
            database = ""
        return ctx.model_copy(update={"tenant_id": plane_tenant, "arango_db": database})

    def _owners(self, collection: str) -> list[str]:
        """Return collection owners from highest to lowest precedence."""
        return [name for name in self._order if self._owns(name, collection)]

    def _owns(self, name: str, collection: str) -> bool:
        """Whether a plane owns a collection; the seed state belongs to the writable plane only."""
        plane = self._planes[name]
        if collection == _SEED_STATE_COLLECTION:
            return plane.writable
        return plane.collections is None or collection in plane.collections

    def _strict_label(
        self,
        label: str,
        texts: Collection[str],
        binds: Mapping[str, str] | None = None,
    ) -> str:
        """Name the strict collection a query reads, else keep ``label``.

        A pattern or dynamic query has no collection argument, so the strict collections it
        reads are found in its text (a name, or a bind key that resolves to one). Matching is
        deliberately generous: a false positive only makes the read fail closed.
        """
        if not self._strict:
            return label
        joined = "\n".join(texts)
        for collection in sorted(self._strict):
            if re.search(rf"(?<!\w){re.escape(collection)}(?!\w)", joined):
                return collection
        for key, collection in (binds or {}).items():
            if collection in self._strict and key in joined:
                return collection
        return label

    def _failure(self, name: str, error: BaseException) -> PlaneSkip:
        """Describe one failed optional plane without exposing document data."""
        if isinstance(error, FileNotFoundError):
            reason: Literal["unbuilt", "unreachable", "invalid"] = "unbuilt"
        elif isinstance(error, ValueError):
            reason = "invalid"
        else:
            reason = "unreachable"
        plane = self._planes[name]
        hint = f"Ask {plane.owner!r} to build graph plane {name!r} for this tenant." if reason == "unbuilt" else ""
        return PlaneSkip(name=name, owner=plane.owner, reason=reason, detail=str(error), hint=hint)

    def _evaluate_outcomes(
        self,
        collection: str,
        names: list[str],
        outcomes: list[Any],
    ) -> dict[str, Any]:
        """Apply the required, strict, and optional availability rules."""
        successes: dict[str, Any] = {}
        pending_skips: list[PlaneSkip] = []
        for name, outcome in zip(names, outcomes, strict=True):
            if isinstance(outcome, asyncio.CancelledError):
                raise outcome
            if isinstance(outcome, BaseException):
                plane = self._planes[name]
                if plane.required or collection in self._strict:
                    raise PlaneUnavailableError(
                        f"Graph plane {name!r} owned by {plane.owner!r} is unavailable for collection {collection!r}"
                    ) from outcome
                pending_skips.append(self._failure(name, outcome))
                continue
            successes[name] = outcome

        notes = _PLANE_SKIPS.get()
        if notes is None:
            notes = []
            _PLANE_SKIPS.set(notes)
        for skip in pending_skips:
            if not any(existing.name == skip.name for existing in notes):
                notes.append(skip)
                self.logger.warning(
                    "Skipping optional graph plane %s owned by %s: %s",
                    skip.name,
                    skip.owner,
                    skip.reason,
                )
        return successes

    async def _gather(self, collection: str, calls: dict[str, Awaitable[Any]]) -> dict[str, Any]:
        """Run plane calls concurrently and apply the shared availability rule."""
        names = list(calls)
        outcomes = await asyncio.gather(*(calls[name] for name in names), return_exceptions=True)
        return self._evaluate_outcomes(collection, names, outcomes)

    @staticmethod
    def _build_winners(
        order: Collection[str],
        rows_by_plane: Mapping[str, list[dict[str, Any]]],
    ) -> dict[str, tuple[str, dict[str, Any]]]:
        """Build the precedence winner map from complete successful plane rows."""
        winners: dict[str, tuple[str, dict[str, Any]]] = {}
        for name in order:
            for document in rows_by_plane.get(name, []):
                document_id = document.get("_id")
                if isinstance(document_id, str) and document_id not in winners:
                    winners[document_id] = (name, document)
        return winners

    async def _winners(
        self,
        ctx: TenantContext,
        collection: str,
    ) -> dict[str, tuple[str, dict[str, Any]]]:
        """Read complete owner collections and select one winner per document id."""
        owners = self._owners(collection)
        rows_by_plane = await self._gather(
            collection,
            {name: self._stores[name].get_all_nodes(self._plane_ctx(name, ctx), collection) for name in owners},
        )
        return self._build_winners(owners, rows_by_plane)

    @staticmethod
    def _check_limit(limit: Any) -> None:
        """Reject the limits a single store rejects; the caller's limit never reaches a backend."""
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError(f"limit must be a positive integer, got {limit!r}")

    @staticmethod
    def _sort_value(value: Any) -> tuple[int, Any]:
        """Approximate SQLite JSON value ordering with nulls last for descending reads."""
        if value is None:
            return (0, 0)
        if isinstance(value, bool):
            return (1, int(value))
        if isinstance(value, (int, float)):
            return (1, value)
        if isinstance(value, str):
            return (2, value)
        return (2, json.dumps(value, sort_keys=True, separators=(",", ":"), default=str))

    async def _select(
        self,
        ctx: TenantContext,
        collection: str,
        call: Callable[[str, TenantContext, int], Awaitable[list[dict[str, Any]]]],
        sort_key: Callable[[dict[str, Any]], Any],
        descending: bool,
        limit: int | None,
    ) -> list[dict[str, Any]]:
        """Filter backend candidates against winners, then order and limit globally."""
        owners = self._owners(collection)
        rows_by_plane = await self._gather(
            collection,
            {name: self._stores[name].get_all_nodes(self._plane_ctx(name, ctx), collection) for name in owners},
        )
        candidate_names = [name for name in owners if name in rows_by_plane]
        candidate_calls = {
            name: call(name, self._plane_ctx(name, ctx), len(rows_by_plane[name])) for name in candidate_names
        }
        raw_outcomes = await asyncio.gather(
            *(candidate_calls[name] for name in candidate_names),
            return_exceptions=True,
        )
        for outcome in raw_outcomes:
            if isinstance(outcome, asyncio.CancelledError):
                raise outcome
            if isinstance(outcome, ValueError):
                raise outcome
        candidates = self._evaluate_outcomes(collection, candidate_names, raw_outcomes)

        active_names = [name for name in candidate_names if name in candidates]
        winners = self._build_winners(active_names, rows_by_plane)
        selected = [
            document
            for name in active_names
            for document in candidates[name]
            if isinstance(document.get("_id"), str) and winners.get(document["_id"], (None,))[0] == name
        ]
        selected.sort(key=lambda document: str(document.get("_id", "")))
        if descending:
            selected.sort(key=lambda document: self._sort_value(sort_key(document)), reverse=True)
        else:
            selected.sort(key=sort_key)
        return selected if limit is None else selected[:limit]

    def _writer(self, collection: str | None) -> tuple[str, GraphDocumentStore]:
        """Resolve the single writable plane and verify collection ownership."""
        writable = [name for name in self._order if self._planes[name].writable]
        if not writable:
            raise PlaneReadOnlyError("Federated graph store has no writable plane")
        name = writable[0]
        if collection is not None and not self._owns(name, collection):
            raise PlaneReadOnlyError(f"Writable graph plane {name!r} does not own collection {collection!r}")
        return name, self._stores[name]

    @contextmanager
    def _read_scope(self) -> Iterator[None]:
        """Reset skips for a top-level read while nested reads accumulate them."""
        depth = _READ_DEPTH.get()
        if depth == 0:
            _PLANE_SKIPS.set([])
        token = _READ_DEPTH.set(depth + 1)
        try:
            yield
        finally:
            _READ_DEPTH.reset(token)

    async def initialize_tenant(self, ctx: TenantContext) -> None:
        """Initialize the writable plane for a tenant."""
        name, store = self._writer(None)
        await store.initialize_tenant(self._plane_ctx(name, ctx))

    async def ensure_collection(self, ctx: TenantContext, name: str, edge: bool = False) -> None:
        """Ensure a collection on the writable plane."""
        plane, store = self._writer(name)
        await store.ensure_collection(self._plane_ctx(plane, ctx), name, edge=edge)

    async def upsert_nodes(
        self,
        ctx: TenantContext,
        collection: str,
        nodes: list[dict[str, Any]],
        key_field: str,
    ) -> UpsertResult:
        """Upsert nodes on the writable plane."""
        name, store = self._writer(collection)
        return await store.upsert_nodes(self._plane_ctx(name, ctx), collection, nodes, key_field)

    async def create_edges(self, ctx: TenantContext, edge_collection: str, edges: list[dict[str, Any]]) -> int:
        """Validate endpoints through the layered view, then write once to the writable plane.

        Every ``_from``/``_to`` id must resolve to an active document somewhere in the
        federation before anything is written. Endpoints the writable plane does not hold
        (including ids of collections it does not own) form ``external_endpoint_ids``;
        when that set is empty the writer's ordinary ``create_edges`` runs, otherwise the
        writer must be an ``ExternalEndpointEdgeStore`` and is called exactly once.
        Endpoint verification and insertion are not a cross-plane transaction.
        """
        endpoint_ids: list[str] = []
        for edge in edges:
            if not isinstance(edge, dict):
                raise ValueError("create_edges: every edge must be a mapping")
            from_id = edge.get("_from")
            to_id = edge.get("_to")
            if not from_id or not to_id:
                raise ValueError("create_edges: every edge requires '_from' and '_to'")
            endpoint_ids.append(str(from_id))
            endpoint_ids.append(str(to_id))
        with self._read_scope():
            for endpoint_id in dict.fromkeys(endpoint_ids):
                if await self.get_document_by_id(ctx, endpoint_id) is None:
                    raise ValueError(f"create_edges: endpoint {endpoint_id!r} does not exist")
            name, store = self._writer(edge_collection)
            plane_ctx = self._plane_ctx(name, ctx)
            owned = self._planes[name].collections
            external: set[str] = set()
            for endpoint_id in dict.fromkeys(endpoint_ids):
                collection = endpoint_id.split("/", 1)[0]
                if owned is not None and collection not in owned:
                    external.add(endpoint_id)
                    continue
                if await store.get_document_by_id(plane_ctx, endpoint_id) is None:
                    external.add(endpoint_id)
            if not external:
                return await store.create_edges(plane_ctx, edge_collection, edges)
            if not isinstance(store, ExternalEndpointEdgeStore):
                raise NotImplementedError(
                    f"Writable graph plane {name!r} cannot accept external endpoints {sorted(external)}"
                )
            return await store.create_edges_with_external_endpoints(
                plane_ctx,
                edge_collection,
                edges,
                external_endpoint_ids=frozenset(external),
            )

    async def get_all_nodes(self, ctx: TenantContext, collection: str) -> list[dict[str, Any]]:
        """Return active winner documents ordered by id."""
        with self._read_scope():
            winners = await self._winners(ctx, collection)
            return [winners[document_id][1] for document_id in sorted(winners)]

    async def soft_delete_nodes(self, ctx: TenantContext, collection: str, keys: list[str]) -> None:
        """Soft-delete nodes on the writable plane."""
        name, store = self._writer(collection)
        await store.soft_delete_nodes(self._plane_ctx(name, ctx), collection, keys)

    async def get_document(self, ctx: TenantContext, collection: str, key: str) -> dict[str, Any] | None:
        """Return the highest-precedence active document by key."""
        with self._read_scope():
            owners = self._owners(collection)
            if collection in self._strict:
                documents = await self._gather(
                    collection,
                    {
                        name: self._stores[name].get_document(self._plane_ctx(name, ctx), collection, key)
                        for name in owners
                    },
                )
                return next((documents[name] for name in owners if documents.get(name) is not None), None)
            for name in owners:
                documents = await self._gather(
                    collection,
                    {name: self._stores[name].get_document(self._plane_ctx(name, ctx), collection, key)},
                )
                if documents.get(name) is not None:
                    return documents[name]
            return None

    async def upsert_document(self, ctx: TenantContext, collection: str, doc: dict[str, Any]) -> None:
        """Upsert one document on the writable plane."""
        name, store = self._writer(collection)
        await store.upsert_document(self._plane_ctx(name, ctx), collection, doc)

    async def insert_document(self, ctx: TenantContext, collection: str, doc: dict[str, Any]) -> None:
        """Insert one document on the writable plane."""
        name, store = self._writer(collection)
        await store.insert_document(self._plane_ctx(name, ctx), collection, doc)

    async def remove_document(self, ctx: TenantContext, collection: str, key: str) -> bool:
        """Remove one document from the writable plane."""
        name, store = self._writer(collection)
        return await store.remove_document(self._plane_ctx(name, ctx), collection, key)

    async def query_documents(
        self,
        ctx: TenantContext,
        collection: str,
        filters: dict[str, Any] | None = None,
        sort_desc: str | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        """Query winner documents with backend predicates and global ordering."""
        if limit is not None:
            self._check_limit(limit)

        async def query(name: str, plane_ctx: TenantContext, active_count: int) -> list[dict[str, Any]]:
            """Run the backend predicate without a per-plane caller limit."""
            del active_count
            return await self._stores[name].query_documents(
                plane_ctx,
                collection,
                filters=filters,
                sort_desc=sort_desc,
                limit=None,
            )

        with self._read_scope():
            return await self._select(
                ctx,
                collection,
                query,
                (lambda document: document.get(sort_desc)) if sort_desc else (lambda document: document["_id"]),
                sort_desc is not None,
                limit,
            )

    async def get_all_edges(self, ctx: TenantContext, collection: str) -> list[dict[str, Any]]:
        """Return the deduplicated union of an edge collection."""
        with self._read_scope():
            owners = self._owners(collection)
            rows = await self._gather(
                collection,
                {name: self._stores[name].get_all_edges(self._plane_ctx(name, ctx), collection) for name in owners},
            )
            return self._merge_edges(owners, rows)

    async def edges_incident(self, ctx: TenantContext, collection: str, node_id: str) -> list[dict[str, Any]]:
        """Return the deduplicated union of edges incident to a node."""
        with self._read_scope():
            owners = self._owners(collection)
            rows = await self._gather(
                collection,
                {
                    name: self._stores[name].edges_incident(self._plane_ctx(name, ctx), collection, node_id)
                    for name in owners
                },
            )
            return self._merge_edges(owners, rows)

    @staticmethod
    def _merge_edges(
        order: Collection[str],
        rows_by_plane: Mapping[str, list[dict[str, Any]]],
    ) -> list[dict[str, Any]]:
        """Deduplicate edges by the backend-neutral triple."""
        merged: dict[tuple[Any, Any, Any], dict[str, Any]] = {}
        for name in order:
            for edge in rows_by_plane.get(name, []):
                merged.setdefault((edge.get("_from"), edge.get("_to"), edge.get("kind")), edge)
        return sorted(merged.values(), key=lambda edge: str(edge.get("_id", "")))

    async def remove_edge_by_triple(
        self,
        ctx: TenantContext,
        collection: str,
        source_id: str,
        target_id: str,
        kind: str,
    ) -> bool:
        """Remove one edge triple from the writable plane."""
        name, store = self._writer(collection)
        return await store.remove_edge_by_triple(
            self._plane_ctx(name, ctx),
            collection,
            source_id,
            target_id,
            kind,
        )

    # ── OntologyTraversalStore ────────────────────────────────────────

    async def get_document_by_id(self, ctx: TenantContext, doc_id: str) -> dict[str, Any] | None:
        """Return the active document addressed by its full ``collection/key`` id.

        Owners of the id's collection are checked top-down; strict collections check
        every owner before answering.
        """
        if not isinstance(doc_id, str) or "/" not in doc_id:
            raise ValueError(f"get_document_by_id: invalid document id {doc_id!r}")
        collection, _, key = doc_id.partition("/")
        if not key:
            raise ValueError(f"get_document_by_id: invalid document id {doc_id!r}")
        with self._read_scope():
            owners = self._owners(collection)
            if collection in self._strict:
                documents = await self._gather(
                    collection,
                    {
                        name: self._stores[name].get_document_by_id(self._plane_ctx(name, ctx), doc_id)
                        for name in owners
                    },
                )
                return next((documents[name] for name in owners if documents.get(name) is not None), None)
            for name in owners:
                documents = await self._gather(
                    collection,
                    {name: self._stores[name].get_document_by_id(self._plane_ctx(name, ctx), doc_id)},
                )
                if documents.get(name) is not None:
                    return documents[name]
            return None

    async def find_by_field(
        self,
        ctx: TenantContext,
        collection: str,
        field: str,
        value: Any,
        *,
        filters: Mapping[str, Any] | None = None,
        limit: int = 2,
    ) -> list[dict[str, Any]]:
        """Find winner documents whose ``field`` equals ``value``, ordered by ``_id``."""
        self._check_limit(limit)

        async def call(plane: str, plane_ctx: TenantContext, active_count: int) -> list[dict[str, Any]]:
            """Run the backend predicate bounded by the plane's active row count."""
            return await self._stores[plane].find_by_field(
                plane_ctx,
                collection,
                field,
                value,
                filters=filters,
                limit=max(1, active_count),
            )

        with self._read_scope():
            return await self._select(
                ctx,
                collection,
                call,
                lambda document: document["_id"],
                False,
                limit,
            )

    async def search_by_name(
        self,
        ctx: TenantContext,
        collection: str,
        needle: str,
        *,
        field: str = "name",
        filters: Mapping[str, Any] | None = None,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """Find winner documents containing ``needle``, shortest field value first."""
        self._check_limit(limit)

        async def call(plane: str, plane_ctx: TenantContext, active_count: int) -> list[dict[str, Any]]:
            """Run the backend predicate bounded by the plane's active row count."""
            return await self._stores[plane].search_by_name(
                plane_ctx,
                collection,
                needle,
                field=field,
                filters=filters,
                limit=max(1, active_count),
            )

        with self._read_scope():
            return await self._select(
                ctx,
                collection,
                call,
                lambda document: (len(str(document.get(field) or "")), document["_id"]),
                False,
                limit,
            )

    async def execute_pattern(
        self,
        ctx: TenantContext,
        pattern: TraversalPattern,
        params: Mapping[str, Any],
        collection_binds: Mapping[str, str] | None = None,
    ) -> list[dict[str, Any]]:
        """Run a traversal pattern on one plane — never mixing rows from two planes.

        A pinned ``pattern.plane`` runs only there; otherwise graph planes are tried
        top-down and the first non-empty result wins.
        """
        with self._read_scope():
            if pattern.plane is not None:
                if pattern.plane not in self._planes:
                    raise KeyError(f"Unknown graph plane {pattern.plane!r}")
                names = [pattern.plane]
            else:
                names = self._order
            for name in names:
                rows = await self._rows_from_plane(
                    name,
                    self._strict_label(
                        pattern.description,
                        [pattern.query_template, *pattern.query_templates.values()],
                        collection_binds,
                    ),
                    self._stores[name].execute_pattern(self._plane_ctx(name, ctx), pattern, params, collection_binds),
                )
                if rows:
                    return rows
            return []

    async def _rows_from_plane(
        self,
        name: str,
        label: str,
        call: Awaitable[list[dict[str, Any]]],
    ) -> list[dict[str, Any]]:
        """Await one plane's query rows under the shared availability rule.

        Deterministic query errors propagate unchanged; any other failure raises
        ``PlaneUnavailableError`` for a required plane and records a skip (no rows)
        for an optional one. Cancellation is never intercepted.
        """
        try:
            return await call
        except _DETERMINISTIC_QUERY_ERRORS:
            raise
        except Exception as error:
            return self._evaluate_outcomes(label, [name], [error]).get(name, [])

    async def execute_query(self, ctx: TenantContext, query: DynamicQuery) -> list[dict[str, Any]]:
        """Execute a dynamic query on the first plane returning rows — never mixed."""
        with self._read_scope():
            for name in self._order:
                rows = await self._rows_from_plane(
                    name,
                    self._strict_label(
                        f"dynamic query dialect {query.dialect!r}", [query.text], query.collection_binds
                    ),
                    self._stores[name].execute_query(self._plane_ctx(name, ctx), query),
                )
                if rows:
                    return rows
            return []

    async def is_reachable(
        self,
        ctx: TenantContext,
        start_id: str,
        target_id: str,
        *,
        edge_collection: str,
        max_depth: int,
        direction: str = "outbound",
    ) -> bool:
        """Return whether ``target_id`` is reachable from ``start_id`` across planes.

        One breadth-first search over the federated ``edges_incident`` union; a node
        expands only while ``get_document_by_id`` resolves it to an active document,
        so an absent or inactive node can never bridge a path. A zero-hop match does
        not count: a node is not reachable from itself.
        """
        keyword = direction.lower()
        if keyword not in ("outbound", "inbound", "any"):
            raise ValueError(f"Unsupported traversal direction {direction!r}")
        if isinstance(max_depth, bool) or not isinstance(max_depth, int) or not 1 <= max_depth <= 10:
            raise ValueError("max_depth must be an integer between 1 and 10")
        with self._read_scope():
            if await self.get_document_by_id(ctx, start_id) is None:
                return False
            visited = {start_id}
            frontier = {start_id}
            for _ in range(max_depth):
                if not frontier:
                    break
                edge_rows: dict[str, list[dict[str, Any]]] = {}
                for node_id in sorted(frontier):
                    edge_rows[node_id] = await self.edges_incident(ctx, edge_collection, node_id)
                neighbours: set[str] = set()
                for edges in edge_rows.values():
                    for edge in edges:
                        if not edge.get("_active", True):
                            continue
                        from_id = edge.get("_from")
                        to_id = edge.get("_to")
                        if keyword in ("outbound", "any") and from_id in frontier:
                            if isinstance(to_id, str) and to_id not in visited:
                                neighbours.add(to_id)
                        if keyword in ("inbound", "any") and to_id in frontier:
                            if isinstance(from_id, str) and from_id not in visited:
                                neighbours.add(from_id)
                active: set[str] = set()
                for neighbour in sorted(neighbours):
                    if await self.get_document_by_id(ctx, neighbour) is not None:
                        active.add(neighbour)
                if target_id in active:
                    return True
                visited |= active
                frontier = active
            return False
