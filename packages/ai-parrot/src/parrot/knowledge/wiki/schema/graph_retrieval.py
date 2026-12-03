"""Authorized retrieval and bounded join-path discovery for schema graphs."""

from __future__ import annotations

import itertools
import re
from collections import deque

from rapidfuzz import fuzz

from parrot.knowledge.wiki.schema.graph_models import (
    CategoryRecord,
    ColumnFact,
    ColumnRef,
    CommunityRecord,
    Evidence,
    GraphAccess,
    GraphContext,
    GraphError,
    GraphLimits,
    GraphSnapshot,
    RelationRecord,
    RetrievalRequest,
    TableNode,
    TableRef,
    decode_table_id,
    encode_column_id,
)
from parrot.knowledge.wiki.schema.store import SchemaStore

_CONNECTION_CLARIFICATION = "Specify one authorized connection."
_PATH_CLARIFICATION = "Specify which authorized join path to use."
_TOKEN_RE = re.compile(r"\w+", re.UNICODE)


class GraphRetriever:
    """Filter before ranking/context construction and preserve one snapshot."""

    def __init__(self, store: SchemaStore, limits: GraphLimits) -> None:
        """Use the existing store without maintaining another catalog."""
        self.store = store
        self.limits = limits

    async def retrieve(self, request: RetrievalRequest, access: GraphAccess) -> GraphContext:
        """Return one authorized context or a sanitized clarification result."""
        connection_ids = self._connection_ids(request, access)
        if not connection_ids:
            return _empty_context()

        snapshots: list[tuple[GraphSnapshot, tuple[TableNode, ...], dict[str, CategoryRecord], bool]] = []
        for connection_id in connection_ids:
            snapshot = await self._read_snapshot(connection_id)
            if snapshot is None:
                continue
            tables, categories, truncated = self._visible_tables(snapshot, access)
            if tables:
                snapshots.append((snapshot, tables, categories, truncated))

        if not snapshots:
            return _empty_context(connection_id=request.connection_id)

        visible_ids = {table.node_id for _snapshot, tables, _categories, _truncated in snapshots for table in tables}
        fts_ids = await self._visible_fts_matches(request.question, visible_ids, snapshots)
        ranked: list[
            tuple[GraphSnapshot, tuple[TableNode, ...], dict[str, CategoryRecord], tuple[TableNode, ...], bool]
        ] = []
        for snapshot, tables, categories, truncated in snapshots:
            candidates = self._rank_tables(request, tables, categories, fts_ids)
            if candidates:
                ranked.append((snapshot, tables, categories, candidates, truncated))

        if not ranked:
            snapshot = snapshots[0][0] if request.connection_id is not None and len(snapshots) == 1 else None
            return _empty_context(snapshot=snapshot, connection_id=request.connection_id)
        if len(ranked) > 1:
            return GraphContext(
                connection_id=None,
                tables=(),
                relations=(),
                communities=(),
                join_paths=(),
                status="needs_clarification",
                clarification=_CONNECTION_CLARIFICATION,
                truncated=False,
            )

        snapshot, visible_tables, _categories, candidates, truncated = ranked[0]
        return self._build_context(snapshot, visible_tables, candidates, access, truncated)

    async def describe(self, table_id: str, access: GraphAccess) -> TableNode:
        """Return filtered metadata while making unknown and forbidden IDs indistinguishable."""
        table_ref = decode_table_id(table_id)
        if table_ref.connection_id not in access.connection_ids:
            raise GraphError("access_denied", "Table metadata is unavailable.")
        snapshot = await self._read_snapshot(table_ref.connection_id)
        if snapshot is None:
            raise GraphError("access_denied", "Table metadata is unavailable.")
        tables, _categories, _truncated = self._visible_tables(snapshot, access)
        table = next((item for item in tables if item.node_id == table_id), None)
        if table is None:
            raise GraphError("access_denied", "Table metadata is unavailable.")
        return table

    def _connection_ids(self, request: RetrievalRequest, access: GraphAccess) -> tuple[str, ...]:
        """Resolve only host-authorized partitions without exposing rejected names."""
        if request.connection_id is not None:
            if request.connection_id not in access.connection_ids:
                return ()
            return (request.connection_id,)
        if request.table_ids:
            requested = {decode_table_id(table_id).connection_id for table_id in request.table_ids}
            return tuple(sorted(requested & access.connection_ids))
        return tuple(sorted(access.connection_ids))

    async def _read_snapshot(self, connection_id: str) -> GraphSnapshot | None:
        """Read one transactionally coherent partition from the authoritative store."""
        try:
            return await self.store.read_graph(connection_id)
        except GraphError as exc:
            if exc.code == "graph_not_built":
                return None
            raise

    def _visible_tables(
        self, snapshot: GraphSnapshot, access: GraphAccess
    ) -> tuple[tuple[TableNode, ...], dict[str, CategoryRecord], bool]:
        """Create a bounded permission-filtered view before any relevance scoring."""
        source_tables = tuple(sorted(snapshot.tables, key=lambda table: table.node_id))
        table_limit_hit = len(source_tables) > self.limits.max_tables
        source_tables = source_tables[: self.limits.max_tables]

        visible_support: set[str] = set()
        visible_columns: dict[str, set[str]] = {}
        for table in source_tables:
            grants = access.table_grants.get(table.node_id, {})
            column_ids = {
                encode_column_id(column.ref)
                for column in table.columns
                if (grant := grants.get(encode_column_id(column.ref))) is not None and (grant.project or grant.use)
            }
            if column_ids:
                visible_support.add(table.node_id)
                visible_support.update(column_ids)
                visible_support.update(
                    _column_support_ref(column.ref)
                    for column in table.columns
                    if encode_column_id(column.ref) in column_ids
                )
                visible_columns[table.node_id] = column_ids

        categories = {
            category.category_id: category
            for category in snapshot.categories
            if _evidence_is_visible(category.evidence, visible_support)
        }
        safe_prose_ids = set(visible_columns)
        table_ids_by_ref = {table.ref: table.node_id for table in snapshot.tables}
        for relation in snapshot.relations:
            endpoint_ids = {table_ids_by_ref[relation.source], table_ids_by_ref[relation.target]}
            if not endpoint_ids.issubset(visible_columns):
                safe_prose_ids.difference_update(endpoint_ids)
        for community in snapshot.communities:
            member_ids = set(community.member_ids)
            if not member_ids.issubset(visible_columns):
                safe_prose_ids.difference_update(member_ids)
        for table in source_tables:
            if any(category_id not in categories for category_id in table.category_ids):
                safe_prose_ids.discard(table.node_id)
        tables: list[TableNode] = []
        truncated = table_limit_hit
        for table in source_tables:
            column_ids = visible_columns.get(table.node_id)
            if not column_ids:
                continue
            filtered, column_limit_hit = self._filter_table(
                table,
                access,
                column_ids,
                frozenset(categories),
                preserve_prose=table.node_id in safe_prose_ids,
            )
            tables.append(filtered)
            truncated = truncated or column_limit_hit
        return tuple(tables), categories, truncated

    def _filter_table(
        self,
        table: TableNode,
        access: GraphAccess,
        visible_column_ids: set[str],
        visible_category_ids: frozenset[str],
        *,
        preserve_prose: bool,
    ) -> tuple[TableNode, bool]:
        """Filter columns, keys, comments, facets, and prose from one table."""
        grants = access.table_grants[table.node_id]
        visible_columns = [column for column in table.columns if encode_column_id(column.ref) in visible_column_ids]
        visible_columns.sort(key=lambda column: (column.ordinal, column.ref.path))
        column_limit_hit = len(visible_columns) > self.limits.max_columns_per_table
        visible_columns = visible_columns[: self.limits.max_columns_per_table]
        kept_ids = {encode_column_id(column.ref) for column in visible_columns}
        fully_projectable = (
            preserve_prose
            and len(kept_ids) == len(table.columns)
            and all(grants[column_id].project for column_id in kept_ids)
        )

        columns = tuple(
            (
                column
                if grants[encode_column_id(column.ref)].project
                else column.model_copy(update={"comment": None, "default": None})
            )
            for column in visible_columns
        )
        primary_keys = tuple(ref for ref in table.primary_keys if encode_column_id(ref) in kept_ids)
        unique_keys = tuple(
            key for key in table.unique_keys if key and all(encode_column_id(ref) in kept_ids for ref in key)
        )
        description = table.description if fully_projectable else _visible_table_description(table, columns)
        comment = table.comment if fully_projectable else None
        facets = {name: status.model_copy(update={"reason": None}) for name, status in sorted(table.facets.items())}
        return (
            table.model_copy(
                update={
                    "columns": columns,
                    "primary_keys": primary_keys,
                    "unique_keys": unique_keys,
                    "facets": facets,
                    "comment": comment,
                    "description": description,
                    "category_ids": tuple(
                        category_id for category_id in table.category_ids if category_id in visible_category_ids
                    ),
                }
            ),
            column_limit_hit,
        )

    async def _visible_fts_matches(
        self,
        question: str,
        visible_ids: set[str],
        snapshots: list[tuple[GraphSnapshot, tuple[TableNode, ...], dict[str, CategoryRecord], bool]],
    ) -> frozenset[str]:
        """Reuse safe FTS token matching, accepting hits only when visible text matched."""
        if not _tokens(question):
            return frozenset()
        hits = await self.store.search_fts(question, category="table", limit=self.limits.max_tables)
        safe_text = {
            table.node_id: self._search_text(table, categories)
            for _snapshot, tables, categories, _truncated in snapshots
            for table in tables
        }
        query_tokens = set(_tokens(question))
        return frozenset(
            node_id
            for hit in hits
            if (node_id := hit.get("node_id")) in visible_ids and query_tokens.intersection(_tokens(safe_text[node_id]))
        )

    def _rank_tables(
        self,
        request: RetrievalRequest,
        tables: tuple[TableNode, ...],
        categories: dict[str, CategoryRecord],
        fts_ids: frozenset[str],
    ) -> tuple[TableNode, ...]:
        """Rank visible metadata deterministically and retain explicit targets exactly."""
        by_id = {table.node_id: table for table in tables}
        if request.table_ids:
            if any(table_id not in by_id for table_id in request.table_ids):
                return ()
            return tuple(by_id[table_id] for table_id in sorted(set(request.table_ids)))
        if not request.question.strip():
            return tuple(sorted(tables, key=lambda table: table.node_id)[: self.limits.max_context_tables])

        ranked: list[tuple[float, str, TableNode]] = []
        query_tokens = _tokens(request.question)
        for table in tables:
            text = self._search_text(table, categories)
            score = max(
                fuzz.WRatio(request.question, text),
                fuzz.token_set_ratio(request.question, text),
                *(fuzz.partial_ratio(token, text) for token in query_tokens),
            )
            if table.node_id in fts_ids:
                score = max(score, 100.0)
            if score >= 80.0:
                ranked.append((score, table.node_id, table))
        ranked.sort(key=lambda item: (-item[0], item[1]))
        return tuple(item[2] for item in ranked[: self.limits.max_context_tables])

    @staticmethod
    def _search_text(table: TableNode, categories: dict[str, CategoryRecord]) -> str:
        """Build relevance text exclusively from the filtered table view."""
        category_text = " ".join(
            " ".join((category.label, *category.aliases, category.description))
            for category_id in table.category_ids
            if (category := categories.get(category_id)) is not None
        )
        columns = " ".join(
            " ".join((*column.ref.path, column.data_type, column.comment or "")) for column in table.columns
        )
        return " ".join(
            (
                table.ref.database,
                table.ref.schema_name,
                table.ref.table,
                table.object_kind,
                table.comment or "",
                table.description,
                columns,
                category_text,
            )
        )

    def _build_context(
        self,
        snapshot: GraphSnapshot,
        visible_tables: tuple[TableNode, ...],
        candidates: tuple[TableNode, ...],
        access: GraphAccess,
        truncated: bool,
    ) -> GraphContext:
        """Find bounded paths, reject ambiguity, and pack a deterministic context."""
        visible_by_ref = {table.ref: table for table in visible_tables}
        relations = tuple(
            relation
            for relation in sorted(snapshot.relations, key=lambda item: item.relation_id)
            if self._relation_is_visible(relation, visible_by_ref, access)
        )
        adjacency, adjacency_truncated = self._adjacency(relations, visible_by_ref)
        truncated = truncated or adjacency_truncated

        selected_ids = {table.node_id for table in candidates}
        selected_relation_ids: set[str] = set()
        join_paths: list[tuple[str, ...]] = []
        for left, right in itertools.combinations(candidates, 2):
            paths = _shortest_paths(adjacency, left.node_id, right.node_id, self.limits.max_hops)
            if not paths:
                continue
            if len(paths) > 1 or any(
                relation.state != "eligible"
                for relation_id in paths[0][0]
                if (relation := next((item for item in relations if item.relation_id == relation_id), None)) is not None
            ):
                return _clarification_context(snapshot, _PATH_CLARIFICATION, truncated)
            relation_path, node_path = paths[0]
            selected_relation_ids.update(relation_path)
            selected_ids.update(node_path)
            join_paths.append(relation_path)

        ordered_tables = tuple(
            sorted(
                (table for table in visible_tables if table.node_id in selected_ids),
                key=lambda table: (table.node_id not in {candidate.node_id for candidate in candidates}, table.node_id),
            )
        )
        if len(ordered_tables) > self.limits.max_context_tables:
            if join_paths:
                return _empty_context(snapshot=snapshot, truncated=True)
            ordered_tables = ordered_tables[: self.limits.max_context_tables]
            selected_ids = {table.node_id for table in ordered_tables}
            truncated = True

        selected_relations = tuple(
            _filter_relation_evidence(relation, ordered_tables)
            for relation in relations
            if relation.relation_id in selected_relation_ids
            and visible_by_ref[relation.source].node_id in selected_ids
            and visible_by_ref[relation.target].node_id in selected_ids
        )
        relation_ids = {relation.relation_id for relation in selected_relations}
        join_paths = [path for path in join_paths if all(relation_id in relation_ids for relation_id in path)]
        communities = _visible_communities(snapshot, ordered_tables, selected_relations)
        context = GraphContext(
            connection_id=snapshot.connection_id,
            generation=snapshot.generation,
            revision=snapshot.revision,
            tables=ordered_tables,
            relations=selected_relations,
            communities=communities,
            join_paths=tuple(sorted(set(join_paths))),
            status="ready",
            clarification=None,
            truncated=truncated,
        )
        return self._fit_context(context)

    @staticmethod
    def _relation_is_visible(
        relation: RelationRecord, visible_by_ref: dict[TableRef, TableNode], access: GraphAccess
    ) -> bool:
        """Require visible endpoints and explicit use grants for every join column."""
        if relation.state not in {"eligible", "ambiguous"}:
            return False
        source = visible_by_ref.get(relation.source)
        target = visible_by_ref.get(relation.target)
        if source is None or target is None or not relation.column_pairs:
            return False
        return all(
            access.table_grants.get(source.node_id, {}).get(encode_column_id(source_ref)) is not None
            and access.table_grants[source.node_id][encode_column_id(source_ref)].use
            and access.table_grants.get(target.node_id, {}).get(encode_column_id(target_ref)) is not None
            and access.table_grants[target.node_id][encode_column_id(target_ref)].use
            for source_ref, target_ref in relation.column_pairs
        )

    def _adjacency(
        self, relations: tuple[RelationRecord, ...], visible_by_ref: dict[TableRef, TableNode]
    ) -> tuple[dict[str, tuple[tuple[str, str], ...]], bool]:
        """Build an undirected, deterministically capped join adjacency."""
        adjacency: dict[str, list[tuple[str, str]]] = {}
        for relation in relations:
            source_id = visible_by_ref[relation.source].node_id
            target_id = visible_by_ref[relation.target].node_id
            adjacency.setdefault(source_id, []).append((target_id, relation.relation_id))
            adjacency.setdefault(target_id, []).append((source_id, relation.relation_id))
        truncated = False
        result: dict[str, tuple[tuple[str, str], ...]] = {}
        for table_id, edges in adjacency.items():
            edges.sort(key=lambda edge: (edge[1], edge[0]))
            truncated = truncated or len(edges) > self.limits.max_candidates_per_table
            result[table_id] = tuple(edges[: self.limits.max_candidates_per_table])
        return result, truncated

    def _fit_context(self, context: GraphContext) -> GraphContext:
        """Fit the serialized context budget without returning dangling graph references."""
        if len(context.model_dump_json()) <= self.limits.max_context_chars:
            return context
        tables = list(context.tables)
        relations = list(context.relations)
        communities: list[CommunityRecord] = []
        join_paths = list(context.join_paths)

        while tables:
            candidate = _context_with_members(context, tables, relations, communities, join_paths, truncated=True)
            if len(candidate.model_dump_json()) <= self.limits.max_context_chars:
                return candidate
            if len(tables) > 1:
                removed = tables.pop()
                relations = [
                    relation
                    for relation in relations
                    if relation.source != removed.ref and relation.target != removed.ref
                ]
                relation_ids = {relation.relation_id for relation in relations}
                join_paths = [path for path in join_paths if all(item in relation_ids for item in path)]
                continue
            table = tables[0]
            if table.columns:
                tables[0] = _trim_table(table)
                continue
            break
        return _empty_context(snapshot=context, connection_id=context.connection_id, truncated=True)


def _tokens(value: str) -> tuple[str, ...]:
    """Return normalized lexical tokens compatible with free-text FTS intent."""
    return tuple(token.casefold() for token in _TOKEN_RE.findall(value))


def _column_support_ref(ref: ColumnRef) -> str:
    """Render the metadata support form used by graph enrichment evidence."""
    table = ref.table
    return ":".join((table.connection_id, table.database, table.schema_name, table.table, *ref.path))


def _evidence_is_visible(evidence: tuple[Evidence, ...], visible_support: set[str]) -> bool:
    """Reject sampled or unresolved support before category ranking."""
    return all(
        item.kind != "sample" and all(source in visible_support for source in item.source_refs) for item in evidence
    )


def _visible_table_description(table: TableNode, columns: tuple[ColumnFact, ...]) -> str:
    """Create deterministic prose from visible structure only."""
    names = ", ".join(".".join(column.ref.path) for column in columns)
    return f"Visible table {table.ref.schema_name}.{table.ref.table}; columns: {names}."


def _shortest_paths(
    adjacency: dict[str, tuple[tuple[str, str], ...]], source_id: str, target_id: str, max_hops: int
) -> tuple[tuple[tuple[str, ...], tuple[str, ...]], ...]:
    """Return at most two shortest simple paths so ambiguity is explicit."""
    pending = deque([(source_id, (), (source_id,))])
    shortest: int | None = None
    found: list[tuple[tuple[str, ...], tuple[str, ...]]] = []
    while pending and len(found) < 2:
        node_id, relation_path, node_path = pending.popleft()
        if shortest is not None and len(relation_path) >= shortest:
            continue
        if len(relation_path) >= max_hops:
            continue
        for neighbor_id, relation_id in adjacency.get(node_id, ()):
            if neighbor_id in node_path:
                continue
            next_relations = (*relation_path, relation_id)
            next_nodes = (*node_path, neighbor_id)
            if neighbor_id == target_id:
                shortest = len(next_relations)
                found.append((next_relations, next_nodes))
            elif shortest is None:
                pending.append((neighbor_id, next_relations, next_nodes))
    return tuple(found)


def _filter_relation_evidence(relation: RelationRecord, tables: tuple[TableNode, ...]) -> RelationRecord:
    """Retain only visible provenance and replace free-form detail deterministically."""
    support = {table.node_id for table in tables}
    support.update(encode_column_id(column.ref) for table in tables for column in table.columns)
    support.update(_column_support_ref(column.ref) for table in tables for column in table.columns)
    evidence = tuple(
        item.model_copy(
            update={
                "detail": f"Visible {item.kind} metadata support.",
                "model": None,
                "prompt_digest": None,
            }
        )
        for item in relation.evidence
        if item.kind != "sample" and all(source in support for source in item.source_refs)
    )
    return relation.model_copy(update={"evidence": evidence})


def _visible_communities(
    snapshot: GraphSnapshot, tables: tuple[TableNode, ...], relations: tuple[RelationRecord, ...]
) -> tuple[CommunityRecord, ...]:
    """Project communities onto selected visible support with deterministic prose."""
    table_by_id = {table.node_id: table for table in tables}
    relation_ids = {relation.relation_id for relation in relations}
    result: list[CommunityRecord] = []
    for community in sorted(snapshot.communities, key=lambda item: item.community_id):
        members = tuple(member_id for member_id in community.member_ids if member_id in table_by_id)
        if not members:
            continue
        visible_relations = tuple(item for item in community.relation_ids if item in relation_ids)
        names = ", ".join(
            f"{table_by_id[member_id].ref.schema_name}.{table_by_id[member_id].ref.table}"
            for member_id in sorted(members)
        )
        support = set(members) | set(visible_relations)
        result.append(
            community.model_copy(
                update={
                    "member_ids": tuple(sorted(members)),
                    "relation_ids": tuple(sorted(visible_relations)),
                    "description": f"Visible tables: {names}.",
                    "evidence_refs": tuple(sorted(item for item in community.evidence_refs if item in support)),
                }
            )
        )
    return tuple(result)


def _context_with_members(
    original: GraphContext,
    tables: list[TableNode],
    relations: list[RelationRecord],
    communities: list[CommunityRecord],
    join_paths: list[tuple[str, ...]],
    *,
    truncated: bool,
) -> GraphContext:
    """Revalidate a context after budget-driven member removal."""
    return GraphContext(
        connection_id=original.connection_id,
        generation=original.generation,
        revision=original.revision,
        tables=tuple(tables),
        relations=tuple(relations),
        communities=tuple(communities),
        join_paths=tuple(join_paths),
        status="ready",
        clarification=None,
        truncated=truncated,
    )


def _trim_table(table: TableNode) -> TableNode:
    """Remove one lowest-priority visible column and dependent key metadata."""
    columns = table.columns[:-1]
    refs = {column.ref for column in columns}
    return table.model_copy(
        update={
            "columns": columns,
            "primary_keys": tuple(ref for ref in table.primary_keys if ref in refs),
            "unique_keys": tuple(key for key in table.unique_keys if key and all(ref in refs for ref in key)),
            "facets": {},
            "comment": None,
            "description": _visible_table_description(table, columns),
            "category_ids": (),
        }
    )


def _clarification_context(snapshot: GraphSnapshot, clarification: str, truncated: bool) -> GraphContext:
    """Return a partition-scoped clarification without object names."""
    return GraphContext(
        connection_id=snapshot.connection_id,
        generation=snapshot.generation,
        revision=snapshot.revision,
        tables=(),
        relations=(),
        communities=(),
        join_paths=(),
        status="needs_clarification",
        clarification=clarification,
        truncated=truncated,
    )


def _empty_context(
    *,
    snapshot: GraphSnapshot | object | None = None,
    connection_id: str | None = None,
    truncated: bool = False,
) -> GraphContext:
    """Return an empty result without graph object details."""
    return GraphContext(
        connection_id=getattr(snapshot, "connection_id", connection_id),
        generation=getattr(snapshot, "generation", None),
        revision=getattr(snapshot, "revision", None),
        tables=(),
        relations=(),
        communities=(),
        join_paths=(),
        status="empty",
        clarification=None,
        truncated=truncated,
    )


# shortcut: snapshot views are capped by configured max_tables/max_columns; larger catalogs need indexed retrieval.
