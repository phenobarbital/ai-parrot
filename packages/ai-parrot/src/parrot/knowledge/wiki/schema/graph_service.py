"""Explicit graph catalog build and refresh orchestration."""

from __future__ import annotations

from typing import Any

from parrot.knowledge.wiki.schema.graph_adapters import BigQueryGraphAdapter, PgGraphAdapter
from parrot.knowledge.wiki.schema.graph_enrichment import GraphEnricher
from parrot.knowledge.wiki.schema.graph_models import (
    CatalogScan,
    ConnectionSpec,
    GraphAccess,
    GraphError,
    GraphLimits,
    GraphSnapshot,
    RefreshReport,
    RelationRecord,
    SamplePolicy,
    TableNode,
    decode_table_id,
)
from parrot.knowledge.wiki.schema.store import SchemaStore


class DatabaseGraphService:
    """Host-only graph administration; never exposed as an ``AbstractToolkit``."""

    def __init__(
        self,
        store: SchemaStore,
        connections: tuple[ConnectionSpec, ...],
        limits: GraphLimits,
        enricher: GraphEnricher,
    ) -> None:
        """Own one bounded adapter for each unique host connection.

        Args:
            store: Authoritative graph store.
            connections: Host-owned connection definitions.
            limits: Non-overridable catalog and execution limits.
            enricher: Metadata enrichment boundary.

        Raises:
            GraphError: If connection identities are duplicated or unsupported.
        """
        connection_map = {connection.connection_id: connection for connection in connections}
        if not connections or len(connection_map) != len(connections):
            raise GraphError("invalid_config", "Graph connections must have unique non-empty identities.")
        if any(not connection_id for connection_id in connection_map):
            raise GraphError("invalid_config", "Graph connections must have unique non-empty identities.")

        self.store = store
        self.limits = limits
        self.enricher = enricher
        self._connections = connection_map
        self._adapters: dict[str, PgGraphAdapter | BigQueryGraphAdapter] = {}
        self._closed = False

    async def build(
        self,
        connection_id: str,
        *,
        sample_policy: SamplePolicy,
        access: GraphAccess,
    ) -> RefreshReport:
        """Build a graph explicitly and publish it with one CAS operation."""
        self._assert_open()
        connection = self._connection(connection_id)
        await self.store.initialize_graph()
        previous = await self._read_optional(connection_id)
        return await self._refresh(connection, previous, (), sample_policy, access, full=True)

    async def refresh(
        self,
        connection_id: str,
        *,
        table_ids: tuple[str, ...] = (),
        sample_policy: SamplePolicy,
        access: GraphAccess,
    ) -> RefreshReport:
        """Refresh selected metadata while preserving unvisited and failed objects."""
        self._assert_open()
        connection = self._connection(connection_id)
        previous = await self.store.read_graph(connection_id)
        targets = self._targets(connection, previous, table_ids)
        return await self._refresh(connection, previous, targets, sample_policy, access, full=not table_ids)

    async def close(self) -> None:
        """Close only adapters owned by this service."""
        if self._closed:
            return
        failures: list[GraphError] = []
        for adapter in self._adapters.values():
            try:
                await adapter.close()
            except GraphError as exc:
                failures.append(exc)
        if failures:
            raise failures[0]
        self._closed = True

    async def _refresh(
        self,
        connection: ConnectionSpec,
        previous: GraphSnapshot | None,
        targets: tuple[Any, ...],
        sample_policy: SamplePolicy,
        access: GraphAccess,
        *,
        full: bool,
    ) -> RefreshReport:
        """Scan, conservatively merge, enrich, and publish one candidate revision."""
        adapter = self._adapter(connection)
        scan = await adapter.scan(None if full else targets)
        self._validate_scan(connection, scan)
        old_revision = previous.revision if previous is not None else 0
        candidate = self._merge_scan(connection, previous, scan, old_revision + 1, full=full)

        if previous is not None and self._physical_signature(candidate) == self._physical_signature(previous):
            return self._unchanged_report(previous, scan.failures)

        if sample_policy.enabled and (
            not access.subject_id.strip()
            or not access.policy_revision.strip()
            or connection.connection_id not in access.connection_ids
        ):
            raise GraphError("sampling_denied", "Sampling authorization is unavailable.")
        samples = await adapter.sample(candidate, sample_policy, access) if sample_policy.enabled else None
        enriched = await self.enricher.enrich(candidate, previous, samples=samples)
        if enriched.connection_id != connection.connection_id or enriched.generation != connection.generation:
            raise GraphError("metadata_incomplete", "Enrichment returned metadata for another connection generation.")
        if enriched.revision != candidate.revision:
            raise GraphError("metadata_incomplete", "Enrichment changed the candidate graph revision.")
        return await self.store.publish_graph(enriched, expected_revision=old_revision)

    def _merge_scan(
        self,
        connection: ConnectionSpec,
        previous: GraphSnapshot | None,
        scan: CatalogScan,
        revision: int,
        *,
        full: bool,
    ) -> GraphSnapshot:
        """Merge only complete absences and invalidate relations incident to changed facts."""
        previous_tables = {table.node_id: table for table in previous.tables} if previous is not None else {}
        tables = dict(previous_tables)
        scanned = {table.node_id: table for table in scan.tables}
        tables.update(scanned)

        removed: set[str] = set()
        if full:
            seen = set(scanned)
            for node_id, table in previous_tables.items():
                if table.ref.schema_name in scan.complete_schemas and node_id not in seen:
                    removed.add(node_id)
                    tables.pop(node_id, None)

        changed = removed | {
            node_id
            for node_id, table in scanned.items()
            if node_id not in previous_tables or table.structural_hash != previous_tables[node_id].structural_hash
        }
        table_refs = {table.ref for table in tables.values()}
        relations = self._merged_relations(previous, scan, changed, table_refs)

        failures = dict(previous.failed_objects) if previous is not None else {}
        for node_id in scanned:
            failures.pop(node_id, None)
        failures.update(scan.failures)
        return GraphSnapshot(
            connection_id=connection.connection_id,
            generation=connection.generation,
            revision=revision,
            tables=tuple(sorted(tables.values(), key=lambda table: table.node_id)),
            relations=relations,
            categories=previous.categories if previous is not None else (),
            communities=previous.communities if previous is not None and not changed else (),
            taxonomy_version=previous.taxonomy_version if previous is not None else self.enricher.taxonomy.version,
            enrichment_digest=previous.enrichment_digest if previous is not None else "pending",
            failed_objects=failures,
        )

    @staticmethod
    def _merged_relations(
        previous: GraphSnapshot | None,
        scan: CatalogScan,
        changed: set[str],
        table_refs: set[Any],
    ) -> tuple[RelationRecord, ...]:
        """Retain unaffected and human-authored relations, then overlay scanned facts."""
        records: dict[str, RelationRecord] = {}
        if previous is not None:
            for relation in previous.relations:
                authored = any(evidence.kind == "human" for evidence in relation.evidence)
                incident = any(
                    table.node_id in changed
                    for table in previous.tables
                    if table.ref in {relation.source, relation.target}
                )
                if authored or not incident:
                    records[relation.relation_id] = relation
        records.update({relation.relation_id: relation for relation in scan.relations})
        return tuple(
            records[relation_id]
            for relation_id in sorted(records)
            if records[relation_id].source in table_refs and records[relation_id].target in table_refs
        )

    @staticmethod
    def _physical_signature(snapshot: GraphSnapshot) -> tuple[Any, ...]:
        """Compare only checked physical facts and failures, excluding derived metadata."""
        tables = tuple(
            (table.node_id, table.structural_hash, table.object_kind, tuple(table.columns), tuple(table.facets.items()))
            for table in sorted(snapshot.tables, key=lambda item: item.node_id)
        )
        relations = tuple(
            relation
            for relation in sorted(snapshot.relations, key=lambda item: item.relation_id)
            if relation.kind == "declared-key" or any(item.kind == "human" for item in relation.evidence)
        )
        return snapshot.generation, tables, relations, tuple(sorted(snapshot.failed_objects.items()))

    @staticmethod
    def _unchanged_report(snapshot: GraphSnapshot, failures: dict[str, str]) -> RefreshReport:
        """Report an idempotent refresh without publication or enrichment."""
        return RefreshReport(
            connection_id=snapshot.connection_id,
            old_revision=snapshot.revision,
            new_revision=snapshot.revision,
            created=(),
            updated=(),
            removed=(),
            unchanged=tuple(sorted(table.node_id for table in snapshot.tables)),
            failures={**snapshot.failed_objects, **failures},
            enrichment_pending=tuple(
                sorted(table.node_id for table in snapshot.tables if table.enrichment_state == "enrichment_pending")
            ),
        )

    def _adapter(self, connection: ConnectionSpec) -> PgGraphAdapter | BigQueryGraphAdapter:
        """Lazily create exactly one adapter per connection."""
        adapter = self._adapters.get(connection.connection_id)
        if adapter is None:
            adapter = (
                PgGraphAdapter(connection, self.limits)
                if connection.driver == "pg"
                else BigQueryGraphAdapter(connection, self.limits)
            )
            self._adapters[connection.connection_id] = adapter
        return adapter

    def _connection(self, connection_id: str) -> ConnectionSpec:
        """Resolve one configured connection without exposing other identities."""
        connection = self._connections.get(connection_id)
        if connection is None:
            raise GraphError("invalid_config", "The graph connection is not configured.")
        return connection

    @staticmethod
    def _targets(
        connection: ConnectionSpec,
        snapshot: GraphSnapshot,
        table_ids: tuple[str, ...],
    ) -> tuple[Any, ...]:
        """Resolve canonical target IDs against the current snapshot."""
        if len(table_ids) != len(set(table_ids)):
            raise GraphError("invalid_identity", "Refresh target identities must be unique.")
        known = {table.node_id: table.ref for table in snapshot.tables}
        targets = []
        for table_id in table_ids:
            reference = decode_table_id(table_id)
            if reference.connection_id != connection.connection_id or known.get(table_id) != reference:
                raise GraphError("invalid_identity", "A refresh target is not in this graph snapshot.")
            targets.append(reference)
        return tuple(targets)

    @staticmethod
    def _validate_scan(connection: ConnectionSpec, scan: CatalogScan) -> None:
        """Reject driver output that crosses a configured connection generation."""
        if scan.connection_id != connection.connection_id or scan.generation != connection.generation:
            raise GraphError("metadata_incomplete", "The catalog scan does not match the configured generation.")

    async def _read_optional(self, connection_id: str) -> GraphSnapshot | None:
        """Read an existing snapshot while distinguishing a first explicit build."""
        try:
            return await self.store.read_graph(connection_id)
        except GraphError as exc:
            if exc.code == "graph_not_built":
                return None
            raise

    def _assert_open(self) -> None:
        """Reject operations after owned resources have closed."""
        if self._closed:
            raise GraphError("adapter_closed", "The graph service is closed.")


# shortcut: execute only scalar base tables; inventory unsupported sources without executing them.
