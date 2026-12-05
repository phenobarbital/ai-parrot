"""Authorized retrieval and bounded join-path discovery for schema graphs."""

from __future__ import annotations

import hashlib
import itertools
import json
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

from rapidfuzz import fuzz

from parrot.knowledge.wiki.schema.graph_models import (
    CategoryRecord,
    ColumnFact,
    ColumnGrant,
    ColumnRef,
    CommunityRecord,
    Evidence,
    FacetStatus,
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
_UNVERIFIED_CLARIFICATION = (
    "The join candidates are unverified and cannot be queried until the host confirms a relation."
)
_OMITTED_CLARIFICATION = "The ambiguous join options do not fit the context budget; request fewer tables."
_MAX_ALTERNATIVE_PATHS = 4
_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)
_STOPWORDS = frozenset(
    "a an and are as at be by do each every for from get give has have how id in is it list me many much of on or our "
    "per show table tables than that the their there to total was what when where which who with "
    "al con cual cuantos de del el en es la las los para por que se un una y".split()
)
_FUZZY_MIN_LENGTH = 5
_FUZZY_SCORE = 85.0
_NAME_WEIGHT = 3
_CATEGORY_WEIGHT = 2
_TEXT_WEIGHT = 1


@dataclass(frozen=True)
class _View:
    """Everything one caller may see from one snapshot, before any ranking or cap."""

    snapshot: GraphSnapshot
    tables: dict[str, TableNode]
    categories: dict[str, CategoryRecord]
    relations: dict[str, RelationRecord]


@dataclass(frozen=True)
class _Path:
    """One shortest join path and whether it is the only usable one."""

    relation_ids: tuple[str, ...]
    node_ids: tuple[str, ...]
    ambiguous: bool


_Alternatives = dict[tuple[str, str], tuple[tuple[str, ...], ...]]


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
        if request.table_ids and len(connection_ids) > 1:
            return _connection_clarification()

        ranked: list[tuple[_View, tuple[str, ...]]] = []
        searched: list[_View] = []
        for connection_id in connection_ids:
            view = await self._read_view(connection_id, access)
            if view is None or not view.tables:
                continue
            searched.append(view)
            candidates = _rank_tables(request, view)
            if candidates:
                ranked.append((view, candidates))

        if len(ranked) > 1:
            return _connection_clarification()
        if not ranked:
            if request.connection_id is not None and searched:
                return _empty_context(snapshot=searched[0].snapshot)
            return _empty_context(connection_id=request.connection_id)
        view, candidates = ranked[0]
        return self._build_context(view, candidates, access, explicit=bool(request.table_ids))

    async def describe(self, table_id: str, access: GraphAccess) -> TableNode:
        """Return filtered metadata while making unknown and forbidden IDs indistinguishable."""
        table_ref = decode_table_id(table_id)
        view = None
        if table_ref.connection_id in access.connection_ids:
            view = await self._read_view(table_ref.connection_id, access)
        table = view.tables.get(table_id) if view is not None else None
        if table is None:
            raise GraphError("access_denied", "Table metadata is unavailable.")
        capped = _cap_columns(table, self.limits.max_columns_per_table, set())
        return _sealed(capped if capped is not None else table)

    def _connection_ids(self, request: RetrievalRequest, access: GraphAccess) -> tuple[str, ...]:
        """Resolve only host-authorized partitions without exposing rejected names."""
        if request.connection_id is not None:
            return (request.connection_id,) if request.connection_id in access.connection_ids else ()
        if request.table_ids:
            requested = {decode_table_id(table_id).connection_id for table_id in request.table_ids}
            return tuple(sorted(requested & access.connection_ids))
        return tuple(sorted(access.connection_ids))

    async def _read_view(self, connection_id: str, access: GraphAccess) -> _View | None:
        """Read one coherent partition and filter it by grants before anything else looks at it."""
        try:
            snapshot = await self.store.read_graph(connection_id)
        except GraphError as exc:
            if exc.code == "graph_not_built":
                return None
            raise
        # Never slice silently: an oversized catalog is a configuration error, not a smaller catalog.
        if len(snapshot.tables) > self.limits.max_tables:
            raise GraphError("catalog_limit_exceeded", "The schema catalog exceeds the configured table limit.")
        return _build_view(snapshot, access)

    def _build_context(
        self, view: _View, candidates: tuple[str, ...], access: GraphAccess, *, explicit: bool
    ) -> GraphContext:
        """Select whole join paths, offer ambiguous ones, and pack a deterministic context."""
        cap = self.limits.max_context_tables
        over_cap = len(candidates) > cap
        if explicit and over_cap:
            return _empty_context(snapshot=view.snapshot, truncated=True)
        ranked, candidates = candidates, candidates[:cap]

        adjacency = _adjacency(view)
        unverified = frozenset(key for key, relation in view.relations.items() if relation.state != "eligible")
        pairs = itertools.combinations(candidates, 2)
        paths, ambiguous = _classify_pairs(view, adjacency, pairs, self.limits.max_hops, unverified)

        # Pass 1: the candidates and their unambiguous joins; alternative paths never count here (FEAT-976 R-R2).
        first_pass = _accept_candidates(candidates, paths, ambiguous, cap, explicit=explicit)
        if first_pass is None:
            return _empty_context(snapshot=view.snapshot, truncated=True)
        accepted, join_paths, stopped = first_pass

        # A route can end on a table the joins only bridge through, so every ranked candidate they show is judged.
        bridged = set().union(*(path.node_ids for path in join_paths))
        unjudged = (
            pair
            for pair in itertools.combinations([node for node in ranked if node in bridged], 2)
            if pair not in paths and pair not in ambiguous
        )
        routes = ambiguous | _classify_pairs(view, adjacency, unjudged, self.limits.max_hops, unverified)[1]

        # The request stays ambiguous even when a pair later loses an end (FEAT-976 AC8).
        had_pairs = bool(_accepted_pairs(ambiguous, accepted))
        truncated = over_cap or stopped
        while True:
            context = self._pack_alternatives(
                view,
                adjacency,
                ambiguous,
                routes,
                accepted,
                join_paths,
                had_pairs=had_pairs,
                explicit=explicit,
                truncated=truncated,
            )
            if context is not None:
                return context
            # Nothing fits: the worst-ranked candidate gives way, never down to a lone table.
            if explicit or len(accepted) <= 2:
                return _empty_context(snapshot=view.snapshot, truncated=True)
            dropped, accepted = accepted[-1], accepted[:-1]
            join_paths = [path for path in join_paths if dropped not in (path.node_ids[0], path.node_ids[-1])]
            truncated = True

    def _pack_alternatives(
        self,
        view: _View,
        adjacency: dict[str, list[tuple[str, str]]],
        ambiguous: _Alternatives,
        routes: _Alternatives,
        accepted: list[str],
        join_paths: list[_Path],
        *,
        had_pairs: bool,
        explicit: bool,
        truncated: bool,
    ) -> GraphContext | None:
        """Pass 2: give the alternatives of every accepted pair the tables that are left (FEAT-976 R-R2).

        Args:
            view: The caller's filtered view.
            adjacency: Undirected join adjacency of the view.
            ambiguous: Alternative paths of each ambiguous pair that may be offered.
            routes: Every ambiguous pair whose routes must not be shown as resolved.
            accepted: Candidates accepted by pass 1, in acceptance order.
            join_paths: Unambiguous join paths accepted by pass 1.
            had_pairs: Whether pass 1 accepted an ambiguous pair.
            explicit: Whether the tables were requested.
            truncated: Whether candidates were already left out.

        Returns:
            The first context that fits both budgets, or None when none does.
        """
        cap = self.limits.max_context_tables
        node_ids_by_ref = {table.ref: node_id for node_id, table in view.tables.items()}
        pairs = _accepted_pairs(ambiguous, accepted)
        groups = [ambiguous[pair] for pair in pairs]
        # The none rung always fits the table cap: pass 1 did, and withholding only removes.
        for offered in _alternative_budgets(groups):
            # Each rung withholds from the pass-1 result, so what one rung drops never depends on a wider one.
            rung_accepted, rung_paths = _withhold_routes(
                view, adjacency, routes, accepted, join_paths, offered, explicit=explicit
            )
            rung_pairs = _accepted_pairs(ambiguous, rung_accepted)
            # `offered` is a prefix of `pairs`; a pair that lost an end offers nothing.
            rung_offered = [group for pair, group in zip(pairs, offered, strict=False) if pair in rung_pairs]
            selected = set(rung_accepted).union(*(path.node_ids for path in rung_paths))
            offered_tables = _path_tables(view, node_ids_by_ref, [path for group in rung_offered for path in group])
            if len(selected | offered_tables) > cap:
                continue
            narrowed = rung_paths != join_paths
            context = self._pack_context(
                view,
                rung_accepted,
                rung_paths,
                rung_offered,
                {node_id for pair in rung_pairs for node_id in pair},
                ambiguous=had_pairs or narrowed,
                explicit=explicit,
                truncated=truncated or narrowed or offered != groups,
            )
            if context is not None:
                return context
        return None

    def _pack_context(
        self,
        view: _View,
        accepted: list[str],
        join_paths: list[_Path],
        offered: list[tuple[tuple[str, ...], ...]],
        pair_ends: set[str],
        *,
        ambiguous: bool,
        explicit: bool,
        truncated: bool,
    ) -> GraphContext | None:
        """Assemble one context with the offered alternatives; None when it cannot fit the budgets."""
        node_ids_by_ref = {table.ref: node_id for node_id, table in view.tables.items()}
        alternatives = tuple(sorted({path for group in offered for path in group}, key=lambda item: (len(item), item)))
        alternative_nodes = _path_tables(view, node_ids_by_ref, list(alternatives))
        joined = alternative_nodes.union(pair_ends, *(path.node_ids for path in join_paths))
        order = [*accepted, *sorted(joined - set(accepted))]
        relation_ids = sorted(
            {
                *(relation_id for path in join_paths for relation_id in path.relation_ids),
                *(relation_id for path in alternatives for relation_id in path),
            }
        )
        relations = [view.relations[relation_id] for relation_id in relation_ids]
        join_columns = {ref for relation in relations for pair in relation.column_pairs for ref in pair}

        tables: list[TableNode] = []
        for node_id in order:
            table = view.tables[node_id]
            essential = {ref for ref in join_columns if ref.table == table.ref}
            capped = _cap_columns(table, self.limits.max_columns_per_table, essential)
            if capped is None:
                return None
            truncated = truncated or len(capped.columns) < len(table.columns)
            tables.append(capped)

        path_ids = sorted({path.relation_ids for path in join_paths}, key=lambda item: (len(item), item))
        return self._fit_context(
            view,
            tables,
            relations,
            _visible_communities(view.snapshot, tables, relations),
            tuple(path_ids),
            join_columns,
            joined,
            alternatives=alternatives,
            clarification=_clarification(view, alternatives) if ambiguous else None,
            explicit=explicit,
            truncated=truncated,
        )

    def _fit_context(
        self,
        view: _View,
        tables: list[TableNode],
        relations: list[RelationRecord],
        communities: list[CommunityRecord],
        join_paths: tuple[tuple[str, ...], ...],
        join_columns: set[ColumnRef],
        joined: set[str],
        *,
        alternatives: tuple[tuple[str, ...], ...],
        clarification: str | None,
        explicit: bool,
        truncated: bool,
    ) -> GraphContext | None:
        """Shrink to the serialized budget without ever cutting a join path; None when it cannot."""
        while True:
            context = GraphContext(
                connection_id=view.snapshot.connection_id,
                generation=view.snapshot.generation,
                revision=view.snapshot.revision,
                tables=tuple(_sealed(table) for table in tables),
                relations=tuple(relations),
                communities=tuple(communities),
                join_paths=join_paths,
                status="needs_clarification" if clarification else "ready",
                clarification=clarification,
                truncated=truncated,
                alternatives=alternatives,
            )
            if len(context.model_dump_json()) <= self.limits.max_context_chars:
                return context
            truncated = True
            if communities:
                communities = communities[:-1]
                continue
            if _trim_one_column(tables, join_columns):
                continue
            # The first table is the best-ranked candidate and is never the one to go.
            removable = [index for index, table in enumerate(tables) if index and table.node_id not in joined]
            if explicit or len(tables) == 1 or not removable:
                return None
            del tables[removable[-1]]


def _path_tables(view: _View, node_ids_by_ref: dict[TableRef, str], paths: list[tuple[str, ...]]) -> set[str]:
    """Return the node ids of every table the given relation paths touch.

    Args:
        view: The caller's filtered view.
        node_ids_by_ref: Node id of each visible table, by table reference.
        paths: Relation-id paths of the view.

    Returns:
        The node ids of both ends of every relation on the paths.
    """
    return {
        node_ids_by_ref[table_ref]
        for path in paths
        for relation_id in path
        for table_ref in (view.relations[relation_id].source, view.relations[relation_id].target)
    }


def _classify_pairs(
    view: _View,
    adjacency: dict[str, list[tuple[str, str]]],
    pairs: Iterable[tuple[str, str]],
    max_hops: int,
    unverified: frozenset[str],
) -> tuple[dict[tuple[str, str], _Path], _Alternatives]:
    """Split table pairs into unambiguous joins and ambiguous ones with their alternatives.

    Args:
        view: The caller's filtered view.
        adjacency: Undirected join adjacency of the view.
        pairs: Candidate pairs, better-ranked table first.
        max_hops: Maximum path length in relations.
        unverified: Relation ids no query may use.

    Returns:
        The single join path of each unambiguous pair and the offerable paths of each ambiguous one;
        unconnected pairs appear in neither.
    """
    paths: dict[tuple[str, str], _Path] = {}
    ambiguous: _Alternatives = {}
    for left, right in pairs:
        path = _shortest_path(adjacency, view.relations, left, right, max_hops)
        if path is None:
            continue
        if path.ambiguous:
            ambiguous[left, right] = _shortest_paths(
                adjacency, left, right, max_hops, _MAX_ALTERNATIVE_PATHS, unverified=unverified
            )
            continue
        paths[left, right] = path
    return paths, ambiguous


def _accept_candidates(
    candidates: tuple[str, ...],
    paths: dict[tuple[str, str], _Path],
    ambiguous: _Alternatives,
    cap: int,
    *,
    explicit: bool,
) -> tuple[list[str], list[_Path], bool] | None:
    """Pass 1: accept candidates in rank order while their unambiguous joins fit the table cap.

    Args:
        candidates: Ranked candidate node ids, at most ``cap``.
        paths: Join path of each unambiguous pair.
        ambiguous: Alternative paths of each ambiguous pair.
        cap: Maximum number of context tables.
        explicit: Whether the tables were requested.

    Returns:
        The accepted candidates, their join paths and whether acceptance stopped early; None when
        no context can be built without cutting a required join.
    """
    accepted: list[str] = []
    selected: set[str] = set()
    join_paths: list[_Path] = []
    for candidate in candidates:
        linking = [paths[previous, candidate] for previous in accepted if (previous, candidate) in paths]
        found = any((previous, candidate) in ambiguous for previous in accepted)
        nodes = {candidate}.union(*(path.node_ids for path in linking))
        if len(selected | nodes) > cap:
            # A join is returned whole or not at all.
            if explicit or ((linking or found) and len(accepted) < 2):
                return None
            return accepted, join_paths, True
        accepted.append(candidate)
        selected |= nodes
        join_paths.extend(linking)
    return accepted, join_paths, False


def _accepted_pairs(ambiguous: _Alternatives, accepted: list[str]) -> list[tuple[str, str]]:
    """Return the ambiguous pairs whose two ends were accepted, best-ranked first.

    Args:
        ambiguous: Alternative paths of each ambiguous candidate pair.
        accepted: Accepted candidates, in acceptance order.

    Returns:
        The pairs ordered by the acceptance index of their later end, then of their earlier end.
    """
    chosen = set(accepted)
    return sorted(
        (pair for pair in ambiguous if set(pair) <= chosen),
        key=lambda pair: (accepted.index(pair[1]), accepted.index(pair[0])),
    )


def _withhold_routes(
    view: _View,
    adjacency: dict[str, list[tuple[str, str]]],
    routes: _Alternatives,
    accepted: list[str],
    join_paths: list[_Path],
    offered: list[tuple[tuple[str, ...], ...]],
    *,
    explicit: bool,
) -> tuple[list[str], list[_Path]]:
    """Drop what would show a non-offered shortest route as resolved joins (FEAT-976 R-R3).

    Args:
        view: The caller's filtered view.
        adjacency: Undirected join adjacency of the view.
        routes: Alternative paths of every ambiguous pair, accepted or only bridged through.
        accepted: Accepted candidates, in acceptance order.
        join_paths: Unambiguous join paths between accepted candidates.
        offered: Alternative path groups the context is going to offer.
        explicit: Whether the tables were requested; requested tables are never removed.

    Returns:
        The remaining candidates and join paths; the inputs are not modified.
    """
    node_ids_by_ref = {table.ref: node_id for node_id, table in view.tables.items()}
    offered_paths = {path for group in offered for path in group}
    while join_paths:
        join_relations = {relation_id for path in join_paths for relation_id in path.relation_ids}
        joined = {node: [edge for edge in edges if edge[1] in join_relations] for node, edges in adjacency.items()}
        # Search the shown joins themselves: a pair may have more shortest routes than it can offer.
        shown = [
            path
            for (left, right), group in routes.items()
            for path in _shortest_paths(joined, left, right, len(group[0]), len(offered_paths) + 1)
            if path not in offered_paths
        ]
        if not shown:
            return accepted, join_paths
        on_route = _path_tables(view, node_ids_by_ref, shown)
        removable = [] if explicit else [node for node in accepted[1:] if node in on_route]
        if removable:
            # Worst-ranked first, one per round; the best-ranked candidate is never traded away.
            removed = removable[-1]
            accepted = [node for node in accepted if node != removed]
            join_paths = [path for path in join_paths if removed not in path.node_ids]
        else:
            used = {relation_id for path in shown for relation_id in path}
            join_paths = [path for path in join_paths if not set(path.relation_ids) & used]
    return accepted, join_paths


def _alternative_budgets(
    groups: list[tuple[tuple[str, ...], ...]],
) -> Iterator[list[tuple[tuple[str, ...], ...]]]:
    """Yield the alternatives to offer, from all to none, dropping only whole paths.

    Args:
        groups: Alternative paths of each ambiguous pair, best-ranked pair first.

    Yields:
        All groups, then two paths per pair, then ever fewer whole pairs.
    """
    yield list(groups)
    narrowed = [group[:2] for group in groups]
    if narrowed != groups:
        yield narrowed
    for count in range(len(narrowed) - 1, -1, -1):
        yield narrowed[:count]


def _clarification(view: _View, alternatives: tuple[tuple[str, ...], ...]) -> str:
    """Word the question so that candidates no query may use are never offered as a choice."""
    if not alternatives:
        return _OMITTED_CLARIFICATION
    if any(all(view.relations[item].state == "eligible" for item in path) for path in alternatives):
        return _PATH_CLARIFICATION
    return _UNVERIFIED_CLARIFICATION


def _build_view(snapshot: GraphSnapshot, access: GraphAccess) -> _View:
    """Apply grants to tables, columns, categories, prose and relations."""
    grants: dict[str, dict[ColumnRef, ColumnGrant]] = {}
    for table in snapshot.tables:
        table_grants = access.table_grants.get(table.node_id, {})
        visible = {
            column.ref: grant
            for column in table.columns
            if (grant := table_grants.get(encode_column_id(column.ref))) is not None and (grant.project or grant.use)
        }
        if visible:
            grants[table.node_id] = visible

    support, hidden = _support_refs(snapshot, grants)
    # Stored prose without provenance, or drawn from a comment, may summarize any table of the partition.
    full_view = all(
        column.ref in grants.get(table.node_id, {}) and grants[table.node_id][column.ref].project
        for table in snapshot.tables
        for column in table.columns
    )
    categories = {
        category.category_id: category
        for category in snapshot.categories
        if all(item.kind != "sample" for item in category.evidence)
        and (full_view or not _comment_prompted(category.evidence))
        and not _depends_on_hidden(category.evidence, support, hidden)
    }
    tables = {
        table.node_id: _filter_table(
            _without_hidden_categories(table, support, hidden, full_view=full_view),
            grants[table.node_id],
            frozenset(categories),
            preserve_prose=full_view or _prose_supported(table, support, hidden),
            preserve_comment=full_view,
        )
        for table in snapshot.tables
        if table.node_id in grants
    }

    ids_by_ref = {table.ref: node_id for node_id, table in tables.items()}
    relations: dict[str, RelationRecord] = {}
    for relation in sorted(snapshot.relations, key=lambda item: item.relation_id):
        source_id = ids_by_ref.get(relation.source)
        target_id = ids_by_ref.get(relation.target)
        if relation.state not in {"eligible", "ambiguous"} or source_id is None or target_id is None:
            continue
        usable = relation.column_pairs and all(
            (source := grants[source_id].get(source_ref)) is not None
            and source.use
            and (target := grants[target_id].get(target_ref)) is not None
            and target.use
            for source_ref, target_ref in relation.column_pairs
        )
        evidence = tuple(
            item.model_copy(
                update={"detail": f"Visible {item.kind} metadata support.", "model": None, "prompt_digest": None}
            )
            for item in relation.evidence
            if item.kind != "sample"
        )
        if usable and evidence and not _depends_on_hidden(relation.evidence, support, hidden):
            relations[relation.relation_id] = relation.model_copy(update={"evidence": evidence})
    return _View(snapshot, tables, categories, relations)


def _support_refs(
    snapshot: GraphSnapshot, grants: dict[str, dict[ColumnRef, ColumnGrant]]
) -> tuple[set[str], set[str]]:
    """Collect the visible and hidden spellings of physical evidence references."""
    support: set[str] = set()
    hidden: set[str] = set()
    for table in snapshot.tables:
        visible = grants.get(table.node_id, {})
        (support if visible else hidden).update((table.node_id, _qualified(table.ref, ())))
        for column in table.columns:
            target = support if column.ref in visible else hidden
            target.update((encode_column_id(column.ref), _qualified(table.ref, column.ref.path)))
    # Quoted names may contain the separator; an ambiguous spelling counts as hidden.
    return support - hidden, hidden


def _qualified(table: TableRef, path: tuple[str, ...]) -> str:
    """Render the colon-separated support form used by graph enrichment evidence."""
    return ":".join((table.connection_id, table.database, table.schema_name, table.table, *path))


def _depends_on_hidden(evidence: tuple[Evidence, ...], support: set[str], hidden: set[str]) -> bool:
    """Whether any reference names a physical object that is not visible; configuration refs pass."""
    return any(
        ref in hidden or (ref not in support and (ref.startswith(("table:", "column:")) or ref.count(":") >= 3))
        for item in evidence
        for ref in item.source_refs
    )


def _prose_supported(table: TableNode, support: set[str], hidden: set[str]) -> bool:
    """Whether every support reference of a table's stored description is visible to the caller."""
    evidence = table.description_evidence
    return (
        bool(evidence)
        and all(item.source_refs and item.kind not in {"sample", "comment"} for item in evidence)
        and not _depends_on_hidden(evidence, support, hidden)
    )


def _comment_prompted(evidence: tuple[Evidence, ...]) -> bool:
    """Whether a model value was drawn from a prompt that included a table comment."""
    kinds = {item.kind for item in evidence}
    return {"llm", "comment"} <= kinds


def _without_hidden_categories(table: TableNode, support: set[str], hidden: set[str], *, full_view: bool) -> TableNode:
    """Withhold category evidence the caller may not rely on, and assignments left without any."""
    evidence: dict[str, tuple[Evidence, ...]] = {}
    withdrawn: set[str] = set()
    for category_id, items in table.category_evidence.items():
        kept = items
        if not full_view and _comment_prompted(items):
            kept = tuple(item for item in items if item.kind not in {"llm", "comment"})
        kept = tuple(item for item in kept if not _depends_on_hidden((item,), support, hidden))
        if items and not kept:
            withdrawn.add(category_id)
        else:
            evidence[category_id] = kept
    return table.model_copy(
        update={
            "category_ids": tuple(item for item in table.category_ids if item not in withdrawn),
            "category_evidence": evidence,
        }
    )


def _sanitized(evidence: tuple[Evidence, ...]) -> tuple[Evidence, ...]:
    """Strip detail, model, prompt digest and support references from evidence shown to a caller.

    Support references only decide visibility; returning them would spend the context budget on ids.
    """
    return tuple(
        item.model_copy(
            update={
                "source_refs": (),
                "detail": f"Visible {item.kind} metadata support.",
                "model": None,
                "prompt_digest": None,
            }
        )
        for item in evidence
        if item.kind != "sample"
    )


def _filter_table(
    table: TableNode,
    grants: dict[ColumnRef, ColumnGrant],
    category_ids: frozenset[str],
    *,
    preserve_prose: bool,
    preserve_comment: bool,
) -> TableNode:
    """Filter columns, keys, comments, facets and prose from one table."""
    visible = sorted((c for c in table.columns if c.ref in grants), key=lambda c: (c.ordinal, c.ref.path))
    # Ordinals are renumbered so that gaps do not reveal how many columns are hidden.
    columns = tuple(
        column.model_copy(
            update={"ordinal": ordinal, "project": grants[column.ref].project, "use": grants[column.ref].use}
            | ({} if grants[column.ref].project else {"comment": None, "default": None})
        )
        for ordinal, column in enumerate(visible, start=1)
    )
    # A partially visible composite key must not look like a smaller unique key.
    primary_keys = table.primary_keys if all(ref in grants for ref in table.primary_keys) else ()
    return table.model_copy(
        update={
            "columns": columns,
            "primary_keys": primary_keys,
            "unique_keys": tuple(key for key in table.unique_keys if key and all(ref in grants for ref in key)),
            "facets": {
                name: status.model_copy(update={"reason": None}) for name, status in sorted(table.facets.items())
            },
            "comment": table.comment if preserve_comment else None,
            "description": table.description if preserve_prose else _visible_description(table, columns),
            "category_ids": tuple(item for item in table.category_ids if item in category_ids),
            "description_evidence": _sanitized(table.description_evidence) if preserve_prose else (),
            "category_evidence": {
                key: _sanitized(value) for key, value in sorted(table.category_evidence.items()) if key in category_ids
            },
        }
    )


def _visible_description(table: TableNode, columns: Iterable[ColumnFact]) -> str:
    """Create deterministic prose from visible structure only."""
    names = ", ".join(".".join(column.ref.path) for column in columns)
    return f"Visible table {table.ref.schema_name}.{table.ref.table}; columns: {names}."


def _cap_columns(table: TableNode, limit: int, essential: set[ColumnRef]) -> TableNode | None:
    """Apply the column budget keeping join and key columns first; None when a join cannot fit."""
    if len(essential) > limit:
        return None
    if len(table.columns) <= limit:
        return table
    ranked = sorted(
        table.columns,
        key=lambda c: (c.ref not in essential, c.ref not in table.primary_keys, c.ordinal),
    )
    kept = {column.ref for column in ranked[:limit]}
    return _with_columns(table, tuple(column for column in table.columns if column.ref in kept))


def _with_columns(table: TableNode, columns: tuple[ColumnFact, ...]) -> TableNode:
    """Return a column-truncated view that says so and drops prose about removed columns."""
    refs = {column.ref for column in columns}
    facets = dict(table.facets)
    facets["columns"] = FacetStatus(state="failed", reason="column_limit_exceeded")
    return table.model_copy(
        update={
            "columns": columns,
            "primary_keys": table.primary_keys if all(ref in refs for ref in table.primary_keys) else (),
            "unique_keys": tuple(key for key in table.unique_keys if all(ref in refs for ref in key)),
            "facets": facets,
            "comment": None,
            "description": _visible_description(table, columns),
            # Generated visible prose has no stored provenance (FEAT-976 R-R1).
            "description_evidence": (),
        }
    )


def _trim_one_column(tables: list[TableNode], join_columns: set[ColumnRef]) -> bool:
    """Drop one non-join column from the lowest-ranked table that can spare it."""
    for index in range(len(tables) - 1, -1, -1):
        table = tables[index]
        if len(table.columns) <= 1:
            continue
        for column in reversed(table.columns):
            if column.ref not in join_columns:
                tables[index] = _with_columns(table, tuple(item for item in table.columns if item is not column))
                return True
    return False


def _sealed(table: TableNode) -> TableNode:
    """Replace the stored hash, which covers hidden columns, with one over the returned view."""
    payload = [
        table.node_id,
        table.object_kind,
        [(column.ref.path, column.data_type, column.nullable) for column in table.columns],
        [ref.path for ref in table.primary_keys],
        [[ref.path for ref in key] for key in table.unique_keys],
    ]
    digest = hashlib.sha256(json.dumps(payload, separators=(",", ":")).encode("utf-8")).hexdigest()
    return table.model_copy(update={"structural_hash": digest})


def _tokens(value: str) -> tuple[str, ...]:
    """Return casefolded content words; underscores separate words."""
    return tuple(token for token in _TOKEN_RE.findall(value.casefold()) if len(token) > 1 and token not in _STOPWORDS)


def _token_matches(query: str, words: set[str]) -> bool:
    """Match whole words, simple plurals, or near-identical long words."""
    if {query, f"{query}s", query.removesuffix("s")} & words:
        return True
    return len(query) >= _FUZZY_MIN_LENGTH and any(
        len(word) >= _FUZZY_MIN_LENGTH and fuzz.ratio(query, word) >= _FUZZY_SCORE for word in words
    )


def _score(query: set[str], table: TableNode, categories: dict[str, CategoryRecord]) -> int:
    """Weigh how many question words the visible metadata of one table covers."""
    assigned = [categories[item] for item in table.category_ids if item in categories]
    name = set(_tokens(table.ref.table))
    category = set(_tokens(" ".join(word for item in assigned for word in (item.label, *item.aliases))))
    # Generated "Visible table ..." prose adds no words of its own.
    description = "" if table.description.startswith("Visible table ") else table.description
    text = set(
        _tokens(
            " ".join(
                (
                    table.ref.database,
                    table.ref.schema_name,
                    table.comment or "",
                    description,
                    *(item.description for item in assigned),
                    *(f"{' '.join(column.ref.path)} {column.comment or ''}" for column in table.columns),
                )
            )
        )
    )
    total = 0
    for token in query:
        for weight, words in ((_NAME_WEIGHT, name), (_CATEGORY_WEIGHT, category), (_TEXT_WEIGHT, text)):
            if _token_matches(token, words):
                total += weight
                break
    return total


def _rank_tables(request: RetrievalRequest, view: _View) -> tuple[str, ...]:
    """Rank the caller's visible tables by score then ID; explicit targets are exact."""
    if request.table_ids:
        if any(table_id not in view.tables for table_id in request.table_ids):
            return ()
        return tuple(sorted(set(request.table_ids)))
    if not request.question.strip():
        return tuple(sorted(view.tables))
    query = set(_tokens(request.question))
    scored = ((_score(query, table, view.categories), node_id) for node_id, table in view.tables.items())
    return tuple(node_id for score, node_id in sorted(scored, key=lambda item: (-item[0], item[1])) if score > 0)


def _adjacency(view: _View) -> dict[str, list[tuple[str, str]]]:
    """Build the complete undirected join adjacency; capping it could hide an ambiguity."""
    ids_by_ref = {table.ref: node_id for node_id, table in view.tables.items()}
    adjacency: dict[str, list[tuple[str, str]]] = {}
    for relation_id, relation in view.relations.items():
        source, target = ids_by_ref[relation.source], ids_by_ref[relation.target]
        adjacency.setdefault(source, []).append((target, relation_id))
        adjacency.setdefault(target, []).append((source, relation_id))
    return adjacency


def _shortest_paths(
    adjacency: dict[str, list[tuple[str, str]]],
    source: str,
    target: str,
    max_hops: int,
    limit: int,
    *,
    unverified: frozenset[str] = frozenset(),
) -> tuple[tuple[str, ...], ...]:
    """Enumerate up to ``limit`` shortest relation-id paths between two tables within ``max_hops``.

    Args:
        adjacency: Undirected join adjacency from ``_adjacency``.
        source: Left table node id.
        target: Right table node id.
        max_hops: Maximum path length in relations.
        limit: Maximum number of paths returned.
        unverified: Relation ids no query may use; paths avoiding them come first.

    Returns:
        Fully usable paths first, each part sorted by relation ids; empty when the tables are not connected.
    """
    if limit <= 0 or source == target:
        return ()

    distances = {source: 0}
    parents: dict[str, list[tuple[str, str]]] = {}
    frontier = [source]
    for depth in range(max_hops):
        reached: set[str] = set()
        for node in sorted(frontier):
            for neighbor, relation_id in sorted(adjacency.get(node, ())):
                if neighbor not in distances:
                    distances[neighbor] = depth + 1
                    parents[neighbor] = [(node, relation_id)]
                    reached.add(neighbor)
                elif distances[neighbor] == depth + 1:
                    parents[neighbor].append((node, relation_id))
        if target in reached:
            break
        frontier = sorted(reached)
    else:
        return ()

    paths_by_node: dict[str, tuple[tuple[str, ...], ...]] = {source: ((),)}

    def preference(path: tuple[str, ...]) -> tuple[bool, tuple[str, ...]]:
        """Order usable paths before those holding an unverified relation."""
        return not unverified.isdisjoint(path), path

    def paths_to(node: str) -> tuple[tuple[str, ...], ...]:
        """Return the bounded most preferred paths to one BFS node."""
        if node in paths_by_node:
            return paths_by_node[node]
        extended = (prefix + (relation_id,) for parent, relation_id in parents[node] for prefix in paths_to(parent))
        paths = tuple(sorted(extended, key=preference)[:limit])
        paths_by_node[node] = paths
        return paths

    return paths_to(target)


def _shortest_path(
    adjacency: dict[str, list[tuple[str, str]]],
    relations: dict[str, RelationRecord],
    source: str,
    target: str,
    max_hops: int,
) -> _Path | None:
    """Level-wise search that counts shortest paths (capped at two) in linear time."""
    visited = {source}
    counts = {source: 1}
    parents: dict[str, tuple[str, str]] = {}
    frontier = [source]
    for _hop in range(max_hops):
        reached: dict[str, int] = {}
        for node in frontier:
            for neighbor, relation_id in adjacency.get(node, ()):
                if neighbor in visited:
                    continue
                reached[neighbor] = min(2, reached.get(neighbor, 0) + counts[node])
                parents.setdefault(neighbor, (node, relation_id))
        counts.update(reached)
        if target in reached:
            nodes, edges = [target], []
            while nodes[-1] != source:
                parent, relation_id = parents[nodes[-1]]
                nodes.append(parent)
                edges.append(relation_id)
            edges.reverse()
            ambiguous = counts[target] > 1 or any(relations[item].state != "eligible" for item in edges)
            return _Path(tuple(edges), tuple(reversed(nodes)), ambiguous)
        visited.update(reached)
        frontier = sorted(reached)
    return None


def _visible_communities(
    snapshot: GraphSnapshot, tables: list[TableNode], relations: list[RelationRecord]
) -> list[CommunityRecord]:
    """Project communities onto selected visible support with deterministic identity and prose."""
    table_by_id = {table.node_id: table for table in tables}
    relation_ids = {relation.relation_id for relation in relations}
    result: list[CommunityRecord] = []
    for community in snapshot.communities:
        members = tuple(sorted(item for item in community.member_ids if item in table_by_id))
        if not members:
            continue
        shown = tuple(sorted(item for item in community.relation_ids if item in relation_ids))
        names = ", ".join(f"{table_by_id[item].ref.schema_name}.{table_by_id[item].ref.table}" for item in members)
        # The stored ID hashes every member, so it would confirm guesses about hidden ones.
        identity = json.dumps([community.algorithm_version, *members], separators=(",", ":"))
        result.append(
            community.model_copy(
                update={
                    "community_id": hashlib.sha256(identity.encode("utf-8")).hexdigest(),
                    "member_ids": members,
                    "relation_ids": shown,
                    "description": f"Visible tables: {names}.",
                    "evidence_refs": tuple(sorted({*members, *shown} & set(community.evidence_refs))),
                }
            )
        )
    return sorted(result, key=lambda item: item.community_id)


def _connection_clarification() -> GraphContext:
    """Ask for one partition without naming any."""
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
    *, snapshot: GraphSnapshot | None = None, connection_id: str | None = None, truncated: bool = False
) -> GraphContext:
    """Return an empty result without graph object details."""
    return GraphContext(
        connection_id=snapshot.connection_id if snapshot is not None else connection_id,
        generation=snapshot.generation if snapshot is not None else None,
        revision=snapshot.revision if snapshot is not None else None,
        tables=(),
        relations=(),
        communities=(),
        join_paths=(),
        status="empty",
        clarification=None,
        truncated=truncated,
    )


# shortcut: views are built from whole snapshots bounded by max_tables; larger catalogs need indexed retrieval.
