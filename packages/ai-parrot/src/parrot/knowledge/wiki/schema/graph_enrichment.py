"""Metadata-first category enrichment, relation inference, and communities."""

from __future__ import annotations

import hashlib
import itertools
import json
import logging
import re
from typing import Any

import rustworkx
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from rapidfuzz import fuzz

from parrot.clients.base import AbstractClient
from parrot.knowledge.graphindex.communities import detect_communities
from parrot.knowledge.graphindex.schema import NodeKind, UniversalNode
from parrot.knowledge.wiki.schema.graph_models import (
    CategoryRecord,
    ColumnFact,
    ColumnRef,
    CommunityRecord,
    Evidence,
    GraphLimits,
    GraphSnapshot,
    RelationRecord,
    TableNode,
    Taxonomy,
)

_COMMUNITY_ALGORITHM_VERSION = "louvain-v1"
_MAX_REPAIR_CALLS = 2
_MAX_DESCRIPTION_CHARS = 240
_MAX_COMPOSITE_OPTIONS = 64
_PROMPT_VERSION = "enrichment-v2"
_REPAIR_PREFIX = "Repair the previous metadata-only response.\n"
_GENERIC_KEY_NAMES = frozenset({"id", "key", "code", "uuid", "pk"})
_TYPE_ALIASES = {
    "character varying": "varchar",
    "character": "char",
    "timestamp without time zone": "timestamp",
    "timestamp with time zone": "timestamptz",
    "time without time zone": "time",
    "time with time zone": "timetz",
    "double precision": "float8",
}


class _EnrichmentOutput(BaseModel):
    """Private structured response accepted from the optional LLM call."""

    model_config = ConfigDict(extra="forbid")

    descriptions: dict[str, str] = Field(default_factory=dict)
    categories: dict[str, tuple[str, ...]] = Field(default_factory=dict)


class _RelationCandidate:
    """Private scored candidate used before materializing a relation record."""

    def __init__(
        self,
        source: TableNode,
        target: TableNode,
        pairs: tuple[tuple[ColumnFact, ColumnFact], ...],
        score: float,
        name_score: float,
        type_score: float,
        comment_score: float,
    ) -> None:
        self.source = source
        self.target = target
        self.pairs = pairs
        self.score = score
        self.name_score = name_score
        self.type_score = type_score
        self.comment_score = comment_score

    @property
    def source_key(self) -> tuple[str, tuple[tuple[str, ...], ...]]:
        """Return the physical source key used to compare alternatives."""
        return (
            self.source.node_id,
            tuple(pair[0].ref.path for pair in self.pairs),
        )


class GraphEnricher:
    """Enrich checked metadata without changing physical identity or access."""

    def __init__(
        self, taxonomy: Taxonomy, limits: GraphLimits, client: AbstractClient | None, model: str | None
    ) -> None:
        """Configure deterministic enrichment and an optional structured LLM client."""
        self.taxonomy = taxonomy
        self.limits = limits
        self.client = client
        self.model = model
        self._cache: dict[str, GraphSnapshot] = {}
        self.logger = logging.getLogger(__name__)

    async def enrich(
        self,
        candidate: GraphSnapshot,
        previous: GraphSnapshot | None,
        *,
        samples: dict[str, list[dict[str, Any]]] | None = None,
    ) -> GraphSnapshot:
        """Enrich a snapshot using bounded metadata only and preserve human facts."""
        cache_key = _cache_key(candidate, previous, self.taxonomy, self.model, samples)
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        tables = _deterministic_tables(candidate.tables, self.taxonomy, previous)
        targets = _tables_needing_enrichment(tables, self.taxonomy, previous)
        prompt, prompted = _enrichment_prompt(
            targets, self.taxonomy, samples, self.limits.max_context_chars - len(_REPAIR_PREFIX)
        )
        llm_output, llm_failed = await self._request_enrichment(prompt) if prompted else (None, False)
        tables = _apply_llm_output(tables, targets, prompted, self.taxonomy, llm_output, samples)

        inferred = infer_relations(tables, self.taxonomy, self.limits)
        relations, stale = _merge_relations(tables, candidate.relations, inferred, previous)
        failed_objects = dict(candidate.failed_objects)
        failed_objects.pop("enrichment", None)
        failed_objects.update({f"relation:{relation_id}": "stale_human_relation" for relation_id in stale})
        pending = {table.node_id for table in tables if table.enrichment_state == "enrichment_pending"}
        incomplete = False
        if llm_failed:
            failed_objects["enrichment"] = "llm_failed"
        elif targets and (self.client is None or self.model is None or self.limits.max_llm_calls <= 0):
            failed_objects["enrichment"] = "llm_unavailable"
        elif pending:
            incomplete = True
            omitted = any(table.node_id not in prompted for table in targets)
            failed_objects["enrichment"] = "context_truncated" if omitted else "incomplete_response"

        base = candidate.model_copy(
            update={
                "tables": tables,
                "relations": relations,
                "categories": _merge_categories(candidate.categories, self.taxonomy.categories),
                "communities": (),
                "taxonomy_version": self.taxonomy.version,
                "failed_objects": failed_objects,
            }
        )
        communities = build_communities(base)
        enriched = base.model_copy(
            update={"communities": communities, "enrichment_digest": _snapshot_digest(base, communities)}
        )
        enriched = GraphSnapshot.model_validate(enriched.model_dump(mode="python"))
        # Failed or partial LLM results must stay retryable.
        if not (llm_failed or incomplete):
            self._cache[cache_key] = enriched
        return enriched

    async def _request_enrichment(self, prompt: str) -> tuple[_EnrichmentOutput | None, bool]:
        """Make at most one structured request and one bounded repair request."""
        if self.client is None or self.model is None or self.limits.max_llm_calls <= 0:
            return None, False

        for attempt in range(min(_MAX_REPAIR_CALLS, self.limits.max_llm_calls)):
            try:
                response = await self.client.ask(
                    prompt=prompt if attempt == 0 else _REPAIR_PREFIX + prompt,
                    model=self.model,
                    max_tokens=self.limits.max_llm_output_tokens,
                    structured_output=_EnrichmentOutput,
                    tools=[],
                    use_tools=False,
                )
                parsed = _parse_enrichment_response(response)
                if parsed is not None:
                    return parsed, False
            except Exception as exc:  # noqa: BLE001 - provider failures degrade to deterministic metadata
                # Only the exception type is logged: messages may echo prompt metadata.
                self.logger.warning("Graph enrichment LLM call failed: %s", type(exc).__name__)
        return None, True


def infer_relations(
    tables: tuple[TableNode, ...], taxonomy: Taxonomy, limits: GraphLimits
) -> tuple[RelationRecord, ...]:
    """Infer bounded typed key pairs with evidence and explicit ambiguity."""
    ordered_tables = tuple(sorted(tables, key=lambda table: table.node_id))
    candidates: list[_RelationCandidate] = []
    for source in ordered_tables:
        for target in ordered_tables:
            if source.ref == target.ref or not _same_partition(source, target):
                continue
            for target_key in _target_keys(target):
                for pairs in _candidate_pairs(source, target, target_key, taxonomy.fuzzy_threshold / 100.0):
                    name_score = sum(_name_similarity(src.ref, dst.ref, target.ref) for src, dst in pairs) / len(pairs)
                    type_score = sum(_type_similarity(src.data_type, dst.data_type) for src, dst in pairs) / len(pairs)
                    comment_score = sum(_comment_similarity(src, dst) for src, dst in pairs) / len(pairs)
                    category_score = 1.0 if set(source.category_ids) & set(target.category_ids) else 0.0
                    score = 0.45 * name_score + 0.20 * type_score + 0.20 + 0.10 * comment_score + 0.05 * category_score
                    candidates.append(
                        _RelationCandidate(
                            source,
                            target,
                            pairs,
                            round(min(score, 1.0), 6),
                            name_score,
                            type_score,
                            comment_score,
                        )
                    )

    unique: dict[tuple[str, str, tuple[tuple[tuple[str, ...], tuple[str, ...]], ...]], _RelationCandidate] = {}
    for candidate in candidates:
        key = (
            candidate.source.node_id,
            candidate.target.node_id,
            tuple((source.ref.path, target.ref.path) for source, target in candidate.pairs),
        )
        current = unique.get(key)
        if current is None or candidate.score > current.score:
            unique[key] = candidate

    grouped: dict[tuple[str, tuple[tuple[str, ...], ...]], list[_RelationCandidate]] = {}
    for candidate in unique.values():
        grouped.setdefault(candidate.source_key, []).append(candidate)

    selected: list[tuple[_RelationCandidate, str]] = []
    for alternatives in grouped.values():
        alternatives.sort(key=lambda item: (-item.score, item.target.node_id, _pair_key(item.pairs)))
        top = alternatives[0]
        if top.score < taxonomy.relation_threshold:
            continue
        # The margin is measured against every alternative, including sub-threshold ones.
        rivals = [item for item in alternatives[1:] if top.score - item.score < taxonomy.ambiguity_margin]
        if rivals:
            selected.extend((item, "ambiguous") for item in (top, *rivals))
        else:
            selected.append((top, "eligible"))

    by_source: dict[str, list[tuple[_RelationCandidate, str]]] = {}
    for candidate, state in selected:
        by_source.setdefault(candidate.source.node_id, []).append((candidate, state))

    records: list[RelationRecord] = []
    for source_candidates in by_source.values():
        source_candidates.sort(key=lambda item: (-item[0].score, item[0].target.node_id, _pair_key(item[0].pairs)))
        for candidate, state in source_candidates[: limits.max_candidates_per_table]:
            records.append(_materialize_relation(candidate, state, taxonomy))
    return tuple(sorted(records, key=lambda relation: relation.relation_id))


def build_communities(snapshot: GraphSnapshot) -> tuple[CommunityRecord, ...]:
    """Project eligible relations into deterministic Louvain communities."""
    tables = tuple(sorted(snapshot.tables, key=lambda table: table.node_id))
    nodes = [
        UniversalNode(
            node_id=table.node_id,
            kind=NodeKind.CONCEPT,
            title=table.ref.table,
            source_uri=f"table:{table.node_id}",
            summary=table.description,
            domain_tags={"table": True},
        )
        for table in tables
    ]
    graph = rustworkx.PyDiGraph()
    node_indices = {
        node.node_id: graph.add_node({"node_id": node.node_id, "kind": NodeKind.CONCEPT.value}) for node in nodes
    }
    table_ids = {table.ref: table.node_id for table in tables}
    edge_weights: dict[tuple[str, str], float] = {}
    for relation in snapshot.relations:
        if relation.state != "eligible":
            continue
        source_id = table_ids.get(relation.source)
        target_id = table_ids.get(relation.target)
        if source_id is None or target_id is None or source_id == target_id:
            continue
        pair = tuple(sorted((source_id, target_id)))
        weight = 1.0 if relation.kind == "declared-key" else relation.confidence
        edge_weights[pair] = edge_weights.get(pair, 0.0) + weight
    for (source_id, target_id), weight in sorted(edge_weights.items()):
        graph.add_edge(node_indices[source_id], node_indices[target_id], {"weight": float(weight)})

    result = detect_communities(
        graph,
        nodes,
        resolution=1.0,
        seed=42,
        write_back_to_nodes=False,
        algorithm="louvain",
    )
    relation_lookup = {
        relation.relation_id: relation for relation in snapshot.relations if relation.state == "eligible"
    }
    table_lookup = {table.node_id: table for table in tables}
    records: list[CommunityRecord] = []
    for community in result.communities:
        members = tuple(sorted(community.member_node_ids))
        member_set = set(members)
        relation_ids = tuple(
            sorted(
                relation_id
                for relation_id, relation in relation_lookup.items()
                if table_ids.get(relation.source) in member_set and table_ids.get(relation.target) in member_set
            )
        )
        names = tuple(sorted(table_lookup[member].ref.table for member in members if member in table_lookup))
        description = "Tables: " + ", ".join(names) if names else "Tables:"
        community_id = hashlib.sha256(
            json.dumps([_COMMUNITY_ALGORITHM_VERSION, *members], separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        records.append(
            CommunityRecord(
                community_id=community_id,
                member_ids=members,
                relation_ids=relation_ids,
                description=description,
                algorithm="louvain",
                seed=42,
                algorithm_version=_COMMUNITY_ALGORITHM_VERSION,
                evidence_refs=tuple(sorted((*members, *relation_ids))),
            )
        )
    return tuple(sorted(records, key=lambda community: community.community_id))


def _deterministic_tables(
    tables: tuple[TableNode, ...], taxonomy: Taxonomy, previous: GraphSnapshot | None
) -> tuple[TableNode, ...]:
    """Apply deterministic categories and descriptions, carrying over unchanged prior enrichment."""
    previous_by_id = {table.node_id: table for table in previous.tables} if previous is not None else {}
    result: list[TableNode] = []
    for table in sorted(tables, key=lambda item: item.node_id):
        prior = previous_by_id.get(table.node_id)
        if prior is not None and prior.structural_hash == table.structural_hash:
            update = {
                "category_ids": prior.category_ids,
                "description": prior.description,
                "enrichment_state": prior.enrichment_state,
            }
        else:
            categories = table.category_ids or _matching_categories(table, taxonomy)
            update = {
                "category_ids": tuple(sorted(set(categories))),
                "description": table.description.strip() or _deterministic_description(table),
            }
        result.append(table.model_copy(update=update))
    return tuple(result)


def _tables_needing_enrichment(
    tables: tuple[TableNode, ...], taxonomy: Taxonomy, previous: GraphSnapshot | None
) -> tuple[TableNode, ...]:
    """Select new, structurally changed, pending, or re-taxonomized tables."""
    if previous is None or previous.taxonomy_version != taxonomy.version:
        return tables
    settled = {
        table.node_id: table.structural_hash
        for table in previous.tables
        if table.enrichment_state != "enrichment_pending"
    }
    return tuple(table for table in tables if settled.get(table.node_id) != table.structural_hash)


def _apply_llm_output(
    tables: tuple[TableNode, ...],
    targets: tuple[TableNode, ...],
    prompted: frozenset[str],
    taxonomy: Taxonomy,
    output: _EnrichmentOutput | None,
    samples: dict[str, list[dict[str, Any]]] | None,
) -> tuple[TableNode, ...]:
    """Apply validated taxonomy IDs and short descriptions; unanswered targets stay pending."""
    target_ids = {table.node_id for table in targets}
    valid_category_ids = {category.category_id for category in taxonomy.categories}
    result: list[TableNode] = []
    for table in tables:
        if table.node_id not in target_ids:
            result.append(table)
            continue
        answered = (
            output is not None
            and table.node_id in prompted
            and (table.node_id in output.descriptions or table.node_id in output.categories)
        )
        if not answered:
            result.append(table.model_copy(update={"enrichment_state": "enrichment_pending"}))
            continue
        proposed = set(output.categories.get(table.node_id, ())) & valid_category_ids
        updates: dict[str, Any] = {
            "category_ids": tuple(sorted(set(table.category_ids) | proposed)),
            "enrichment_state": "enriched",
        }
        description = _clean_description(output.descriptions.get(table.node_id), samples)
        if description:
            updates["description"] = description
        result.append(table.model_copy(update=updates))
    return tuple(result)


def _is_human(relation: RelationRecord) -> bool:
    """Whether a person asserted or rejected this relation."""
    return any(item.kind == "human" for item in relation.evidence)


def _columns_exist(relation: RelationRecord, columns: dict[Any, set[tuple[str, ...]]]) -> bool:
    """Whether both tables and every paired column are still present."""
    if relation.source not in columns or relation.target not in columns:
        return False
    return all(
        source.path in columns[relation.source] and target.path in columns[relation.target]
        for source, target in relation.column_pairs
    )


def _is_superseded(inferred: RelationRecord, authority: RelationRecord) -> bool:
    """Whether a declared or human relation already answers an inferred one."""
    if inferred.source != authority.source:
        return False
    same = inferred.target == authority.target and inferred.column_pairs == authority.column_pairs
    if authority.kind != "declared-key" and authority.state != "eligible":
        return same
    claimed = {source.path for source, _target in authority.column_pairs}
    return same or any(source.path in claimed for source, _target in inferred.column_pairs)


def _merge_relations(
    tables: tuple[TableNode, ...],
    existing: tuple[RelationRecord, ...],
    inferred: tuple[RelationRecord, ...],
    previous: GraphSnapshot | None,
) -> tuple[tuple[RelationRecord, ...], tuple[str, ...]]:
    """Merge declared, human and inferred relations; report human relations whose columns vanished."""
    columns = {table.ref: {column.ref.path for column in table.columns} for table in tables}
    human = tuple(relation for relation in previous.relations if _is_human(relation)) if previous is not None else ()
    stale = tuple(sorted(relation.relation_id for relation in human if not _columns_exist(relation, columns)))
    # Inferred relations are recomputed every time, so a new rival revokes earlier eligibility.
    records = {
        relation.relation_id: relation
        for relation in existing
        if relation.kind != "inferred-key" or _is_human(relation)
    }
    records.update({relation.relation_id: relation for relation in human if relation.relation_id not in stale})
    authorities = tuple(item for item in records.values() if item.kind == "declared-key" or _is_human(item))
    for relation in inferred:
        if relation.relation_id not in records and not any(_is_superseded(relation, item) for item in authorities):
            records[relation.relation_id] = relation
    return tuple(records[key] for key in sorted(records)), stale


def _target_keys(table: TableNode) -> tuple[tuple[ColumnRef, ...], ...]:
    """Return deduplicated ordered primary and unique keys."""
    keys: list[tuple[ColumnRef, ...]] = []
    for key in (table.primary_keys, *table.unique_keys):
        key = tuple(key)
        if key and key not in keys:
            keys.append(key)
    return tuple(keys)


def _candidate_pairs(
    source: TableNode, target: TableNode, target_key: tuple[ColumnRef, ...], threshold: float
) -> tuple[tuple[tuple[ColumnFact, ColumnFact], ...], ...]:
    """Create ordered simple/composite candidates without Cartesian explosion."""
    target_columns = {column.ref.path: column for column in target.columns}
    options: list[list[ColumnFact]] = []
    for target_ref in target_key:
        target_column = target_columns.get(target_ref.path)
        if target_column is None:
            return ()
        compatible = [
            source_column
            for source_column in source.columns
            if _type_compatible(source_column.data_type, target_column.data_type)
            and _name_similarity(source_column.ref, target_column.ref, target.ref) >= threshold
        ]
        compatible.sort(
            key=lambda column: (-_name_similarity(column.ref, target_column.ref, target.ref), column.ref.path)
        )
        options.append(compatible[:4])
    if any(not option for option in options):
        return ()
    combinations = itertools.product(*options)
    result: list[tuple[tuple[ColumnFact, ColumnFact], ...]] = []
    for combination in itertools.islice(combinations, _MAX_COMPOSITE_OPTIONS):
        source_paths = tuple(column.ref.path for column in combination)
        if len(set(source_paths)) != len(source_paths):
            continue
        result.append(tuple(zip(combination, (target_columns[ref.path] for ref in target_key), strict=True)))
    return tuple(result)


def _materialize_relation(candidate: _RelationCandidate, state: str, taxonomy: Taxonomy) -> RelationRecord:
    """Create a stable relation record from a scored candidate."""
    source_key = _pair_key(candidate.pairs)
    relation_id = hashlib.sha256(
        json.dumps([candidate.source.node_id, candidate.target.node_id, source_key], separators=(",", ":")).encode(
            "utf-8"
        )
    ).hexdigest()
    source_columns = tuple(pair[0].ref for pair in candidate.pairs)
    source_unique = source_columns == tuple(candidate.source.primary_keys) or any(
        source_columns == tuple(key) for key in candidate.source.unique_keys
    )
    cardinality = "one-to-one" if source_unique else "many-to-one"
    evidence = [
        Evidence(
            kind="name",
            source_refs=tuple(_column_ref_text(column.ref) for pair in candidate.pairs for column in pair),
            detail="fuzzy metadata name match",
        ),
        Evidence(
            kind="type",
            source_refs=tuple(_column_ref_text(column.ref) for pair in candidate.pairs for column in pair),
            detail="compatible declared types",
        ),
        Evidence(
            kind="constraint",
            source_refs=tuple(_column_ref_text(column.ref) for pair in candidate.pairs for column in pair[1:]),
            detail="target primary or unique key",
        ),
    ]
    if candidate.comment_score:
        evidence.append(
            Evidence(
                kind="comment",
                source_refs=tuple(_column_ref_text(column.ref) for pair in candidate.pairs for column in pair),
                detail="corroborating metadata comment",
            )
        )
    return RelationRecord(
        relation_id=relation_id,
        source=candidate.source.ref,
        target=candidate.target.ref,
        kind="inferred-key",
        column_pairs=tuple((source.ref, target.ref) for source, target in candidate.pairs),
        confidence=candidate.score,
        evidence=tuple(evidence),
        state=state,
        cardinality=cardinality,
        enforced=False,
    )


def _matching_categories(table: TableNode, taxonomy: Taxonomy) -> tuple[str, ...]:
    """Return taxonomy categories whose labels or aliases match table metadata."""
    surfaces = [f"{table.ref.schema_name}.{table.ref.table}", table.ref.table]
    if table.comment:
        surfaces.append(table.comment)
    result: list[str] = []
    for category in taxonomy.categories:
        category_surfaces = (category.label, *category.aliases)
        score = max(
            fuzz.token_set_ratio(_normalise(surface), _normalise(candidate))
            for surface in surfaces
            for candidate in category_surfaces
        )
        if score >= taxonomy.fuzzy_threshold:
            result.append(category.category_id)
    return tuple(sorted(set(result)))


def _name_similarity(source: ColumnRef, target: ColumnRef, target_table: Any) -> float:
    """Score a column against its target column and qualified table aliases."""
    source_name = _normalise(source.path[-1])
    target_name = _normalise(target.path[-1])
    table_name = _normalise(getattr(target_table, "table", ""))
    variants = [f"{table_name} {target_name}", f"{_singular(table_name)} {target_name}"]
    # A bare surrogate key name says nothing about which table is referenced.
    if target_name not in _GENERIC_KEY_NAMES:
        variants.append(target_name)
    # Plain ratio: token-set scoring rates any token subset as a perfect match.
    return max(fuzz.ratio(source_name, variant) for variant in variants) / 100.0


def _type_similarity(source: str, target: str) -> float:
    """Return the bounded type component used in relation evidence."""
    return 1.0 if _type_compatible(source, target) else 0.0


def _type_compatible(source: str, target: str) -> bool:
    """Recognize exact types and integer/bigint families without coercing values."""
    left = _normalise_type(source)
    right = _normalise_type(target)
    if left == right:
        return True
    integer_types = {"smallint", "integer", "int", "bigint", "int2", "int4", "int8", "int64", "serial", "bigserial"}
    if left in integer_types and right in integer_types:
        return True
    numeric_types = {"numeric", "decimal", "number"}
    return left in numeric_types and right in numeric_types


def _comment_similarity(source: ColumnFact, target: ColumnFact) -> float:
    """Compare comments only when metadata comments exist."""
    if not source.comment and not target.comment:
        return 0.0
    left = _normalise(source.comment or source.ref.path[-1])
    right = _normalise(target.comment or target.ref.path[-1])
    return fuzz.token_set_ratio(left, right) / 100.0


def _same_partition(source: TableNode, target: TableNode) -> bool:
    """Restrict inference to one connection and database."""
    return source.ref.connection_id == target.ref.connection_id and source.ref.database == target.ref.database


def _pair_key(pairs: tuple[tuple[ColumnFact, ColumnFact], ...]) -> tuple[tuple[tuple[str, ...], tuple[str, ...]], ...]:
    """Return ordered physical paths for stable sorting and IDs."""
    return tuple((source.ref.path, target.ref.path) for source, target in pairs)


def _normalise(value: str) -> str:
    """Normalize metadata tokens for fuzzy matching."""
    return re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()


def _normalise_type(value: str) -> str:
    """Normalize a full catalog type name while ignoring precision decorations."""
    name = " ".join(re.sub(r"\([^)]*\)", " ", value.casefold()).split())
    return _TYPE_ALIASES.get(name, name)


def _singular(value: str) -> str:
    """Apply the deliberately small table-name alias used by key matching."""
    return value[:-1] if value.endswith("s") and not value.endswith("ss") else value


def _column_ref_text(ref: ColumnRef) -> str:
    """Render a metadata-only physical reference without sampled values."""
    table = ref.table
    return ":".join((table.connection_id, table.database, table.schema_name, table.table, *ref.path))


def _deterministic_description(table: TableNode) -> str:
    """Describe a table from safe metadata only."""
    return (
        table.comment.strip()
        if table.comment and table.comment.strip()
        else f"Table {table.ref.schema_name}.{table.ref.table}."
    )


def _clean_description(value: str | None, samples: dict[str, list[dict[str, Any]]] | None = None) -> str | None:
    """Keep a short non-empty model description and discard malformed output."""
    if not isinstance(value, str):
        return None
    value = " ".join(value.split())
    if not value or len(value) > _MAX_DESCRIPTION_CHARS:
        return None
    sample_values = {
        str(sample_value).casefold()
        for rows in (samples or {}).values()
        for row in rows
        for sample_value in row.values()
        if sample_value is not None
    }
    lowered = value.casefold()
    if any(
        sample_value and re.search(rf"(?<!\w){re.escape(sample_value)}(?!\w)", lowered)
        for sample_value in sample_values
    ):
        return None
    return value


def _parse_enrichment_response(response: Any) -> _EnrichmentOutput | None:
    """Extract and validate structured output across client response wrappers."""
    if isinstance(response, dict):
        value = response.get("output", response.get("structured_output", response))
    else:
        value = getattr(response, "output", response)
    if hasattr(value, "model_dump"):
        value = value.model_dump()
    if not isinstance(value, dict):
        return None
    if isinstance(value.get("tables"), list):
        table_entries = [entry for entry in value["tables"] if isinstance(entry, dict)]
        value = {
            "descriptions": {
                entry["table_id"]: entry["description"]
                for entry in table_entries
                if isinstance(entry.get("table_id"), str) and isinstance(entry.get("description"), str)
            },
            "categories": {
                entry["table_id"]: tuple(entry.get("category_ids", ()))
                for entry in table_entries
                if isinstance(entry.get("table_id"), str) and isinstance(entry.get("category_ids", ()), (list, tuple))
            },
        }
    try:
        parsed = _EnrichmentOutput.model_validate(value)
    except ValidationError:
        return None
    return parsed if parsed.descriptions or parsed.categories else None


def _enrichment_prompt(
    tables: tuple[TableNode, ...],
    taxonomy: Taxonomy,
    samples: dict[str, list[dict[str, Any]]] | None,
    limit: int,
) -> tuple[str, frozenset[str]]:
    """Build a bounded metadata-only prompt of whole table lines; sample values never enter it."""
    categories = "; ".join(f"{item.category_id} ({item.label})" for item in taxonomy.categories)
    lines = [
        "Classify database tables from metadata only. Return JSON with descriptions and categories keyed by table id.",
        f"Allowed category ids: {categories}",
    ]
    size = len("\n".join(lines))
    included: set[str] = set()
    for table in tables:
        columns = ", ".join(f"{'.'.join(column.ref.path)} {column.data_type}" for column in table.columns)
        support = "; sample support authorized" if table.node_id in (samples or {}) else ""
        line = (
            f"{table.node_id}: {table.ref.schema_name}.{table.ref.table}; "
            f"comment={table.comment or ''}; columns={columns}{support}"
        )
        if size + len(line) + 1 > limit:
            continue
        lines.append(line)
        size += len(line) + 1
        included.add(table.node_id)
    return "\n".join(lines), frozenset(included)


def _merge_categories(
    existing: tuple[CategoryRecord, ...], taxonomy: tuple[CategoryRecord, ...]
) -> tuple[CategoryRecord, ...]:
    """Deduplicate category records by ID while retaining supplied evidence."""
    categories = {category.category_id: category for category in existing}
    categories.update({category.category_id: category for category in taxonomy})
    return tuple(categories[key] for key in sorted(categories))


def _cache_key(
    snapshot: GraphSnapshot,
    previous: GraphSnapshot | None,
    taxonomy: Taxonomy,
    model: str | None,
    samples: dict[str, list[dict[str, Any]]] | None,
) -> str:
    """Cache by the full inputs, prompt version, model, and sample-support presence only."""
    payload = [
        _PROMPT_VERSION,
        snapshot.model_dump(mode="json"),
        previous.model_dump(mode="json") if previous is not None else None,
        taxonomy.model_dump(mode="json"),
        model,
        sorted((key, len(value)) for key, value in (samples or {}).items()),
    ]
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def _snapshot_digest(snapshot: GraphSnapshot, communities: tuple[CommunityRecord, ...]) -> str:
    """Produce a stable digest without storing raw samples or prompts."""
    payload = {
        "connection_id": snapshot.connection_id,
        "generation": snapshot.generation,
        "revision": snapshot.revision,
        "tables": [table.model_dump(mode="json") for table in snapshot.tables],
        "relations": [relation.model_dump(mode="json") for relation in snapshot.relations],
        "categories": [category.model_dump(mode="json") for category in snapshot.categories],
        "communities": [community.model_dump(mode="json") for community in communities],
        "taxonomy_version": snapshot.taxonomy_version,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
