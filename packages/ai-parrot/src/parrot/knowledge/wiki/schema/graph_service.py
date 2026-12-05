"""Explicit graph catalog build and refresh orchestration."""

from __future__ import annotations

from typing import Any

from parrot.knowledge.wiki.schema.graph_adapters import BigQueryGraphAdapter, PgGraphAdapter
from parrot.knowledge.wiki.schema.graph_enrichment import (
    _MAX_DESCRIPTION_CHARS,
    _PROMPT_VERSION,
    GraphEnricher,
    _snapshot_digest,
)
from parrot.knowledge.wiki.schema.graph_models import (
    CatalogScan,
    ConnectionSpec,
    Evidence,
    GraphAccess,
    GraphError,
    GraphLimits,
    GraphSnapshot,
    RefreshReport,
    RelationRecord,
    SamplePolicy,
    TableNode,
    decode_table_id,
    encode_column_id,
)
from parrot.knowledge.wiki.schema.store import SchemaStore


_MAX_AUTHOR_CHARS = 64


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
        self._closing = False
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
        self._authorize(connection, sample_policy, access)
        await self.store.initialize_graph()
        previous = await self._read_optional(connection_id)
        return await self._refresh(connection, previous, (), full=True)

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
        self._authorize(connection, sample_policy, access)
        previous = await self.store.read_graph(connection_id)
        if table_ids and previous.generation != connection.generation:
            raise GraphError("stale_context", "A new connection generation requires a full build.")
        targets = self._targets(connection, previous, table_ids)
        return await self._refresh(connection, previous, targets, full=not table_ids)

    async def annotate_table(
        self,
        connection_id: str,
        table_id: str,
        *,
        author: str,
        description: str | None = None,
        category_ids: tuple[str, ...] | None = None,
        support_refs: tuple[str, ...] | None = None,
    ) -> RefreshReport:
        """Publish one revision carrying a human description and/or category annotation.

        Host-only. Validates that the table exists in the published snapshot, that every category id
        exists in the snapshot categories or the taxonomy, that the author is 1–64 printable characters after
        stripping, that the description is a non-empty single paragraph (no blank line) of at most
        _MAX_DESCRIPTION_CHARS, and that every support ref names a table or column of the same partition (default:
        the table id plus all of its column ids). At least one of description/category_ids is required.

        Args:
            connection_id: Configured connection whose published graph is annotated.
            table_id: Canonical table node id inside that partition.
            author: Host-side author label (stripped, 1–64 printable characters) recorded in the human evidence
                detail.
            description: New human description, or None to leave the description unchanged.
            category_ids: Categories to mark as human-assigned, or None to leave categories unchanged.
            support_refs: Table/column ids the description depends on; defaults to the whole table.

        Returns:
            The publication report of the new revision.

        Raises:
            GraphError: ``invalid_request`` on invalid input, ``stale_context`` on a generation mismatch,
                or the store's revision conflict when another publication won.
        """
        self._assert_open()
        connection = self._connection(connection_id)
        previous = await self.store.read_graph(connection_id)
        if previous.generation != connection.generation:
            raise GraphError("stale_context", "A new connection generation requires a full build.")

        table = next((item for item in previous.tables if item.node_id == table_id), None)
        if table is None:
            raise GraphError("invalid_request", "The table is not in the published graph.")
        author_label = author.strip()
        if not author_label or len(author_label) > _MAX_AUTHOR_CHARS or not author_label.isprintable():
            raise GraphError("invalid_request", "The author is invalid.")
        if description is None and not category_ids:
            raise GraphError("invalid_request", "A description or category annotation is required.")

        normalized_description = None
        if description is not None:
            # A blank line separates paragraphs; the contract accepts exactly one paragraph.
            multi_paragraph = any(not line.strip() for line in description.strip().splitlines())
            normalized_description = " ".join(description.split())
            if not normalized_description or multi_paragraph or len(normalized_description) > _MAX_DESCRIPTION_CHARS:
                raise GraphError("invalid_request", "The description is invalid.")

        taxonomy_categories = {category.category_id: category for category in self.enricher.taxonomy.categories}
        snapshot_categories = {category.category_id: category for category in previous.categories}
        known_categories = {**taxonomy_categories, **snapshot_categories}
        if category_ids is not None and any(category_id not in known_categories for category_id in category_ids):
            raise GraphError("invalid_request", "The category is not in the configured taxonomy.")

        allowed_refs = {item.node_id for item in previous.tables}
        allowed_refs.update(encode_column_id(column.ref) for item in previous.tables for column in item.columns)
        refs = (
            support_refs
            if support_refs is not None
            else (table_id, *(encode_column_id(column.ref) for column in table.columns))
        )
        if not refs or any(reference not in allowed_refs for reference in refs):
            raise GraphError("invalid_request", "A support reference is not in the published graph.")

        evidence = Evidence(
            kind="human",
            source_refs=tuple(sorted(refs)),
            detail=f"host annotation by {author_label}",
        )
        updated_categories = (
            tuple(sorted(set(table.category_ids) | set(category_ids)))
            if category_ids is not None
            else table.category_ids
        )
        updated_evidence = (
            {**table.category_evidence, **dict.fromkeys(category_ids, (evidence,))}
            if category_ids is not None
            else table.category_evidence
        )
        updated_table = table.model_copy(
            update={
                "description": normalized_description if normalized_description is not None else table.description,
                "description_evidence": (
                    (evidence,) if normalized_description is not None else table.description_evidence
                ),
                "category_ids": updated_categories,
                "category_evidence": updated_evidence,
            }
        )
        categories = dict(snapshot_categories)
        if category_ids is not None:
            categories.update({category_id: known_categories[category_id] for category_id in category_ids})
        snapshot = previous.model_copy(
            update={
                "tables": tuple(
                    sorted(
                        (updated_table if item.node_id == table_id else item for item in previous.tables),
                        key=lambda item: item.node_id,
                    )
                ),
                "categories": tuple(sorted(categories.values(), key=lambda category: category.category_id)),
                "revision": previous.revision + 1,
            }
        )
        snapshot = snapshot.model_copy(update={"enrichment_digest": _snapshot_digest(snapshot, snapshot.communities)})
        snapshot = GraphSnapshot.model_validate(snapshot.model_dump(mode="python"))
        return await self.store.publish_graph(snapshot, expected_revision=previous.revision)

    async def close(self) -> None:
        """Close only adapters owned by this service."""
        if self._closed:
            return
        self._closing = True
        failures: list[GraphError] = []
        for adapter in list(self._adapters.values()):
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
        *,
        full: bool,
    ) -> RefreshReport:
        """Scan, conservatively merge, enrich, and publish one candidate revision."""
        adapter = self._adapter(connection)
        scan = await adapter.scan(None if full else targets)
        self._validate_scan(connection, scan)
        old_revision = previous.revision if previous is not None else 0
        if previous is not None and previous.generation != connection.generation:
            # Facts from another destination must never be republished under the new generation.
            previous = None
        candidate = self._merge_scan(connection, previous, scan, old_revision + 1, full=full)

        unchanged = previous is not None and self._physical_signature(candidate) == self._physical_signature(previous)
        if unchanged and self._enrichment_current(previous) and not self._can_retry_enrichment(previous):
            return self._unchanged_report(previous, scan.failures)

        enriched = await self.enricher.enrich(candidate, previous)
        if enriched.connection_id != connection.connection_id or enriched.generation != connection.generation:
            raise GraphError("metadata_incomplete", "Enrichment returned metadata for another connection generation.")
        if enriched.revision != candidate.revision:
            raise GraphError("metadata_incomplete", "Enrichment changed the candidate graph revision.")
        if (
            unchanged
            and self._enrichment_current(previous)
            and self._enriched_facts(enriched) == self._enriched_facts(previous)
        ):
            return self._unchanged_report(previous, scan.failures)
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
        scanned = {table.node_id: table for table in scan.tables}
        # A table with a failed facet keeps its previous checked facts.
        preserved = {
            node_id
            for node_id, table in scanned.items()
            if node_id in previous_tables and any(facet.state == "failed" for facet in table.facets.values())
        }
        accepted = {node_id: table for node_id, table in scanned.items() if node_id not in preserved}
        tables = {**previous_tables, **accepted}

        removed: set[str] = set()
        if full:
            for node_id, table in previous_tables.items():
                if table.ref.schema_name in scan.complete_schemas and node_id not in scanned:
                    removed.add(node_id)
                    tables.pop(node_id, None)

        changed = removed | {
            node_id
            for node_id, table in accepted.items()
            if node_id not in previous_tables or table.structural_hash != previous_tables[node_id].structural_hash
        }
        relations = self._merged_relations(previous, scan, accepted, changed, preserved, tables)

        previous_failures = dict(previous.failed_objects) if previous is not None else {}
        if full:
            kept = set(tables) - set(accepted)
            failures = {key: value for key, value in previous_failures.items() if self._concerns(key, kept)}
        else:
            settled = set(accepted) | removed
            failures = {key: value for key, value in previous_failures.items() if not self._concerns(key, settled)}
        failures.update(scan.failures)
        for node_id in preserved:
            failures.setdefault(node_id, "facet_read_failed")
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
    def _concerns(key: str, node_ids: set[str]) -> bool:
        """Whether a failure key belongs to one of the tables or its facets."""
        return any(key == node_id or key.startswith(f"{node_id}:") for node_id in node_ids)

    @staticmethod
    def _merged_relations(
        previous: GraphSnapshot | None,
        scan: CatalogScan,
        accepted: dict[str, TableNode],
        changed: set[str],
        preserved: set[str],
        tables: dict[str, TableNode],
    ) -> tuple[RelationRecord, ...]:
        """Retain unproven-absent and human facts, then overlay scanned declarations."""
        columns = {table.ref: {column.ref.path for column in table.columns} for table in tables.values()}
        ids = {table.ref: node_id for node_id, table in tables.items()}
        records: dict[str, RelationRecord] = {}
        for relation in previous.relations if previous is not None else ():
            source, target = ids.get(relation.source), ids.get(relation.target)
            incident = source is None or target is None or source in changed or target in changed
            if any(evidence.kind == "human" for evidence in relation.evidence):
                records[relation.relation_id] = relation
            elif relation.kind == "declared-key":
                # Keys are declared on the source: its verified rescan is authoritative, and the scan re-adds survivors.
                if source in accepted:
                    facet = accepted[source].facets.get("foreign_keys")
                    if facet is not None and facet.state == "verified":
                        continue
                records[relation.relation_id] = relation.model_copy(update={"state": "stale"}) if incident else relation
            elif not incident:
                records[relation.relation_id] = relation
        records.update(
            {relation.relation_id: relation for relation in scan.relations if ids.get(relation.source) not in preserved}
        )
        return tuple(
            record
            for _key, record in sorted(records.items())
            if record.source in columns
            and record.target in columns
            and all(
                left.path in columns[record.source] and right.path in columns[record.target]
                for left, right in record.column_pairs
            )
        )

    @staticmethod
    def _physical_signature(snapshot: GraphSnapshot) -> tuple[Any, ...]:
        """Compare only checked physical facts and failures, excluding derived metadata."""
        tables = tuple(
            (
                table.node_id,
                table.structural_hash,
                table.object_kind,
                table.comment,
                tuple(table.columns),
                tuple(table.facets.items()),
            )
            for table in sorted(snapshot.tables, key=lambda item: item.node_id)
        )
        relations = tuple(
            relation
            for relation in sorted(snapshot.relations, key=lambda item: item.relation_id)
            if relation.kind == "declared-key" or any(item.kind == "human" for item in relation.evidence)
        )
        # Enrichment outcomes are not physical facts; they must not force a new revision.
        failures = tuple(
            sorted(
                (key, value)
                for key, value in snapshot.failed_objects.items()
                if key != "enrichment" and not key.startswith("relation:")
            )
        )
        return snapshot.generation, tables, relations, failures

    def _enrichment_current(self, snapshot: GraphSnapshot) -> bool:
        """Whether stored enrichment was produced under the configured taxonomy, model and prompt version."""
        if snapshot.taxonomy_version != self.enricher.taxonomy.version:
            return False
        prompt = f"prompt={_PROMPT_VERSION}"
        for table in snapshot.tables:
            evidence = (
                *table.description_evidence,
                *(item for values in table.category_evidence.values() for item in values),
            )
            if any(
                item.kind == "llm" and (item.model != self.enricher.model or item.detail != prompt) for item in evidence
            ):
                return False
        return True

    def _can_retry_enrichment(self, snapshot: GraphSnapshot) -> bool:
        """Whether a configured LLM client could still complete pending enrichment."""
        if self.enricher.client is None or self.enricher.model is None:
            return False
        return "enrichment" in snapshot.failed_objects or any(
            table.enrichment_state == "enrichment_pending" for table in snapshot.tables
        )

    @staticmethod
    def _enriched_facts(snapshot: GraphSnapshot) -> tuple[Any, ...]:
        """Compare the enrichment content of two snapshots, ignoring revision bookkeeping."""
        return (
            tuple(sorted(snapshot.tables, key=lambda item: item.node_id)),
            tuple(sorted(snapshot.relations, key=lambda item: item.relation_id)),
            snapshot.categories,
            snapshot.failed_objects,
        )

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

    @staticmethod
    def _authorize(connection: ConnectionSpec, sample_policy: SamplePolicy, access: GraphAccess) -> None:
        """Require an identified, connection-authorized caller and refuse sampling before any I/O."""
        if (
            access is None
            or not access.subject_id.strip()
            or not access.policy_revision.strip()
            or connection.connection_id not in access.connection_ids
        ):
            raise GraphError("access_denied", "The subject cannot administer this graph connection.")
        if sample_policy.enabled:
            # Enrichment is metadata-only in v1: reading rows would expose data for no benefit.
            raise GraphError("sampling_denied", "Sampling is not available in this version.")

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
        if self._closing or self._closed:
            raise GraphError("adapter_closed", "The graph service is closed.")


# shortcut: execute only scalar base tables; inventory unsupported sources without executing them.
