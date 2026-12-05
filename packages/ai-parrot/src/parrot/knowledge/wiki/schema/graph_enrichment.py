"""Metadata-first category enrichment, relation inference, and communities."""

from __future__ import annotations

import hashlib
import itertools
import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any

import rustworkx
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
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
    encode_column_id,
)

_COMMUNITY_ALGORITHM_VERSION = "louvain-v1"
_MAX_REPAIR_CALLS = 1
_MAX_PROVIDER_FAILURES = 3
MAX_DESCRIPTION_CHARS = 240
_MAX_COMPOSITE_OPTIONS = 64
_PROMPT_VERSION = "enrichment-v3"
_MAX_NEW_CATEGORIES = 8
_MAX_CATEGORY_TEXT = 64
_MAX_ALIASES = 5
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


class _ProposedCategory(BaseModel):
    """A category the LLM proposes; validated and deduplicated before use."""

    model_config = ConfigDict(extra="forbid")

    label: str
    description: str
    aliases: tuple[str, ...] = ()


class _EnrichmentOutput(BaseModel):
    """Private structured response accepted from the optional LLM call."""

    model_config = ConfigDict(extra="forbid")

    descriptions: dict[str, str] = Field(default_factory=dict)
    categories: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    new_categories: tuple[_ProposedCategory, ...] = ()

    @field_validator("new_categories", mode="before")
    @classmethod
    def _skip_malformed_proposals(cls, value: Any) -> tuple[_ProposedCategory, ...]:
        """Drop proposals that do not match the schema instead of rejecting the whole response."""
        if not isinstance(value, (list, tuple)):
            return ()
        accepted: list[_ProposedCategory] = []
        for entry in value:
            try:
                accepted.append(_ProposedCategory.model_validate(entry))
            except ValidationError:
                continue
        return tuple(accepted)


@dataclass
class _EnrichmentRun:
    """What one enrichment run obtained from its per-table LLM requests."""

    replies: dict[str, tuple[_EnrichmentOutput, str]] = field(default_factory=dict)
    failed: bool = False
    omitted: bool = False
    skipped: bool = False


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
        # How often each table was asked without an answer, so failing tables cannot starve the rest.
        self._unanswered: dict[str, int] = {}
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

        tables = _deterministic_tables(candidate.tables, self.taxonomy, previous, self.model)
        targets = _tables_needing_enrichment(tables, self.taxonomy, previous, self.model)
        run = await self._request_tables(targets, candidate.categories, samples)
        tables, proposed = _apply_llm_output(
            tables,
            targets,
            run.replies,
            self.taxonomy,
            samples,
            candidate.categories,
            model=self.model,
        )

        inferred = infer_relations(tables, self.taxonomy, self.limits)
        relations, stale = _merge_relations(tables, candidate.relations, inferred, previous)
        failed_objects = dict(candidate.failed_objects)
        failed_objects.pop("enrichment", None)
        failed_objects.update({f"relation:{relation_id}": "stale_human_relation" for relation_id in stale})
        pending = {table.node_id for table in tables if table.enrichment_state == "enrichment_pending"}
        incomplete = False
        if run.failed:
            failed_objects["enrichment"] = "llm_failed"
        elif targets and (self.client is None or self.model is None or self.limits.max_llm_calls <= 0):
            failed_objects["enrichment"] = "llm_unavailable"
        elif pending:
            incomplete = True
            if run.omitted:
                failed_objects["enrichment"] = "context_truncated"
            else:
                failed_objects["enrichment"] = "llm_budget_exhausted" if run.skipped else "incomplete_response"

        base = candidate.model_copy(
            update={
                "tables": tables,
                "relations": relations,
                "categories": _merge_categories(candidate.categories, self.taxonomy.categories, tables, proposed),
                "communities": (),
                "taxonomy_version": self.taxonomy.version,
                "failed_objects": failed_objects,
            }
        )
        communities = build_communities(base)
        enriched = base.model_copy(
            update={"communities": communities, "enrichment_digest": snapshot_digest(base, communities)}
        )
        enriched = GraphSnapshot.model_validate(enriched.model_dump(mode="python"))
        # Failed or partial LLM results must stay retryable.
        if not (run.failed or incomplete):
            self._cache[cache_key] = enriched
        return enriched

    async def _request_tables(
        self,
        targets: tuple[TableNode, ...],
        existing: tuple[CategoryRecord, ...],
        samples: dict[str, list[dict[str, Any]]] | None,
    ) -> _EnrichmentRun:
        """Ask about one table per prompt, within the call budget, so no reply can describe another table."""
        run = _EnrichmentRun()
        if self.client is None or self.model is None or self.limits.max_llm_calls <= 0:
            return run

        calls_left = self.limits.max_llm_calls
        repairs_left = _MAX_REPAIR_CALLS
        provider_failures = 0
        for table in sorted(targets, key=lambda item: self._unanswered.get(item.node_id, 0)):
            prompt = _enrichment_prompt(
                table,
                self.taxonomy,
                _own_categories(table, existing, self.taxonomy),
                samples,
                self.limits.max_context_chars - len(_REPAIR_PREFIX),
            )
            if prompt is None:
                run.omitted = True
                continue
            if calls_left <= 0 or provider_failures >= _MAX_PROVIDER_FAILURES:
                run.skipped = True
                continue
            output, sent, calls, unreachable = await self._request_enrichment(prompt, min(calls_left, 1 + repairs_left))
            calls_left -= calls
            repairs_left -= calls - 1
            provider_failures = provider_failures + 1 if unreachable else 0
            if output is None:
                run.failed = True
            else:
                run.replies[table.node_id] = (output, _prompt_digest(sent))
            if output is not None and _answers(output, table.node_id):
                self._unanswered.pop(table.node_id, None)
            else:
                self._unanswered[table.node_id] = self._unanswered.get(table.node_id, 0) + 1
        return run

    async def _request_enrichment(self, prompt: str, attempts: int) -> tuple[_EnrichmentOutput | None, str, int, bool]:
        """Send one table prompt, repairing at most ``attempts - 1`` times.

        Returns:
            The parsed reply or None, the last prompt sent, the calls made and whether every call raised.
        """
        sent = prompt
        raised = 0
        for attempt in range(attempts):
            sent = prompt if attempt == 0 else _REPAIR_PREFIX + prompt
            try:
                response = await self.client.ask(
                    prompt=sent,
                    model=self.model,
                    max_tokens=self.limits.max_llm_output_tokens,
                    structured_output=_EnrichmentOutput,
                    tools=[],
                    use_tools=False,
                )
                parsed = _parse_enrichment_response(response)
                if parsed is not None:
                    return parsed, sent, attempt + 1, False
            except Exception as exc:  # noqa: BLE001 - provider failures degrade to deterministic metadata
                # Only the exception type is logged: messages may echo prompt metadata.
                raised += 1
                self.logger.warning("Graph enrichment LLM call failed: %s", type(exc).__name__)
        return None, sent, attempts, raised == attempts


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


def _prompt_digest(prompt: str) -> str:
    """Return the SHA-256 hex digest of the exact prompt sent."""
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()


def _answers(output: _EnrichmentOutput, table_id: str) -> bool:
    """Whether a reply says anything about the table that was asked."""
    return table_id in output.descriptions or table_id in output.categories


def _comment_evidence(table: TableNode) -> tuple[Evidence, ...]:
    """Mark model values drawn from a commented prompt, which retrieval treats as partition-sensitive."""
    if not (table.comment and table.comment.strip()):
        return ()
    return (Evidence(kind="comment", source_refs=(table.node_id,), detail="table comment in prompt"),)


def _table_refs(table: TableNode) -> tuple[str, ...]:
    """Return the support references of everything one table's prompt line shows."""
    return tuple(sorted((table.node_id, *(encode_column_id(column.ref) for column in table.columns))))


def _is_llm_category(category: CategoryRecord, taxonomy: Taxonomy) -> bool:
    """Whether a snapshot category was created by the model rather than configured."""
    return category.category_id not in {item.category_id for item in taxonomy.categories} and any(
        item.kind == "llm" for item in category.evidence
    )


def _own_categories(
    table: TableNode, existing: tuple[CategoryRecord, ...], taxonomy: Taxonomy
) -> tuple[CategoryRecord, ...]:
    """Return model categories supported by this table alone; others would carry another table into its prompt."""
    refs = set(_table_refs(table))
    return tuple(
        category
        for category in sorted(existing, key=lambda item: item.category_id)
        if _is_llm_category(category, taxonomy)
        and all(item.source_refs and refs.issuperset(item.source_refs) for item in category.evidence)
    )


def _human_evidence(evidence: tuple[Evidence, ...]) -> bool:
    """Return whether a value was written by a human and must not be replaced."""
    return any(item.kind == "human" for item in evidence)


def _llm_evidence(table: TableNode, model: str | None, prompt_digest: str | None) -> Evidence:
    """Build provenance for an LLM value from the table and columns it received."""
    return Evidence(
        kind="llm",
        source_refs=_table_refs(table),
        detail=f"prompt={_PROMPT_VERSION}",
        model=model,
        prompt_digest=prompt_digest,
    )


def _enrichment_current(prior: TableNode, taxonomy: Taxonomy, previous: GraphSnapshot, model: str | None) -> bool:
    """Return whether non-human enrichment was produced under the current inputs."""
    if previous.taxonomy_version != taxonomy.version:
        return False
    evidence = (
        *prior.description_evidence,
        *(item for category_id in sorted(prior.category_evidence) for item in prior.category_evidence[category_id]),
    )
    return all(
        item.model == model and item.detail == f"prompt={_PROMPT_VERSION}" for item in evidence if item.kind == "llm"
    )


def snapshot_enrichment_current(snapshot: GraphSnapshot, taxonomy: Taxonomy, model: str | None) -> bool:
    """Whether a published snapshot's enrichment uses the current taxonomy, model, and prompt version.

    Args:
        snapshot: The published graph snapshot.
        taxonomy: The configured taxonomy; only its ``version`` is read.
        model: The configured enrichment model.

    Returns:
        False when the snapshot's taxonomy version differs, otherwise whether every table's LLM evidence names this
        model and the current prompt version.
    """
    return snapshot.taxonomy_version == taxonomy.version and all(
        _enrichment_current(table, taxonomy, snapshot, model) for table in snapshot.tables
    )


def _deterministic_tables(
    tables: tuple[TableNode, ...], taxonomy: Taxonomy, previous: GraphSnapshot | None, model: str | None
) -> tuple[TableNode, ...]:
    """Apply deterministic values while carrying human and current prior enrichment."""
    previous_by_id = {table.node_id: table for table in previous.tables} if previous is not None else {}
    result: list[TableNode] = []
    for table in sorted(tables, key=lambda item: item.node_id):
        prior = previous_by_id.get(table.node_id)
        human_categories = (
            {
                category_id: prior.category_evidence.get(category_id, ())
                for category_id in prior.category_ids
                if _human_evidence(prior.category_evidence.get(category_id, ()))
            }
            if prior is not None
            else {}
        )
        carry_prior = (
            prior is not None
            and previous is not None
            and prior.structural_hash == table.structural_hash
            and _enrichment_current(prior, taxonomy, previous, model)
        )

        if carry_prior:
            category_ids = set(prior.category_ids)
            category_evidence = {
                category_id: prior.category_evidence.get(category_id, ()) for category_id in prior.category_ids
            }
            description = prior.description
            description_evidence = prior.description_evidence
            enrichment_state = prior.enrichment_state
        else:
            category_ids = set(_matching_categories(table, taxonomy))
            category_evidence = {
                category_id: (Evidence(kind="name", source_refs=(table.node_id,), detail="taxonomy match"),)
                for category_id in category_ids
            }
            description = _deterministic_description(table)
            description_evidence = (
                Evidence(
                    kind="comment" if table.comment and table.comment.strip() else "name",
                    source_refs=(table.node_id,),
                    detail="table comment" if table.comment and table.comment.strip() else "table name",
                ),
            )
            enrichment_state = table.enrichment_state

        category_ids.update(human_categories)
        category_evidence.update(human_categories)
        if prior is not None and _human_evidence(prior.description_evidence):
            description = prior.description
            description_evidence = prior.description_evidence
        ordered_category_ids = tuple(sorted(category_ids))
        result.append(
            table.model_copy(
                update={
                    "category_ids": ordered_category_ids,
                    "category_evidence": {
                        category_id: category_evidence.get(category_id, ()) for category_id in ordered_category_ids
                    },
                    "description": description,
                    "description_evidence": description_evidence,
                    "enrichment_state": enrichment_state,
                }
            )
        )
    return tuple(result)


def _tables_needing_enrichment(
    tables: tuple[TableNode, ...], taxonomy: Taxonomy, previous: GraphSnapshot | None, model: str | None
) -> tuple[TableNode, ...]:
    """Select new, changed, pending, re-taxonomized, or stale-provenance tables."""
    if previous is None or previous.taxonomy_version != taxonomy.version:
        return tables
    previous_by_id = {table.node_id: table for table in previous.tables}
    return tuple(
        table
        for table in tables
        if (prior := previous_by_id.get(table.node_id)) is None
        or prior.enrichment_state == "enrichment_pending"
        or prior.structural_hash != table.structural_hash
        or not _enrichment_current(prior, taxonomy, previous, model)
    )


def _pruned_support(evidence: tuple[Evidence, ...], current_refs: set[str]) -> tuple[Evidence, ...]:
    """Drop support references to tables or columns that are no longer in the snapshot.

    Args:
        evidence: A category record's evidence.
        current_refs: Node ids and encoded column ids of every table in the snapshot.

    Returns:
        The evidence with stale physical references removed and emptied items dropped; unchanged items are
        returned as they are, so an unaffected record compares equal.
    """
    result: list[Evidence] = []
    for item in evidence:
        kept = tuple(
            ref for ref in item.source_refs if not (ref.startswith(("table:", "column:")) and ref not in current_refs)
        )
        if kept == item.source_refs:
            result.append(item)
        elif kept:
            result.append(item.model_copy(update={"source_refs": kept}))
    return tuple(result)


def _apply_llm_output(
    tables: tuple[TableNode, ...],
    targets: tuple[TableNode, ...],
    replies: dict[str, tuple[_EnrichmentOutput, str]],
    taxonomy: Taxonomy,
    samples: dict[str, list[dict[str, Any]]] | None,
    existing: tuple[CategoryRecord, ...],
    *,
    model: str | None,
) -> tuple[tuple[TableNode, ...], tuple[CategoryRecord, ...]]:
    """Apply validated replies and return updated tables and category records.

    Each target is updated only from its own validated reply that answers it (``_answers``), with model evidence
    from ``_llm_evidence`` plus ``_comment_evidence`` when its prompt showed a table comment. A target without
    such a reply stays ``enrichment_pending``; human descriptions and categories are never replaced.
    Proposals are accepted per reply through ``_accept_proposals``, capped at ``_MAX_NEW_CATEGORIES`` per run.
    A model category asserted by an answering target whose evidence cites a removed table or column is refreshed
    once by the first asserting target: stale references are pruned, the target's model evidence is used only when
    nothing remains, and comment provenance is retained with a marker on the target when needed.

    Args:
        tables: Current snapshot tables.
        targets: Tables selected for enrichment.
        replies: Validated replies and their prompt digests by target table id.
        taxonomy: Current category taxonomy.
        samples: Optional samples available to description cleaning.
        existing: Category records from the current snapshot.
        model: Model that produced the replies.

    Returns:
        Updated tables and accepted proposals followed by refreshed records.
    """
    proposed: list[CategoryRecord] = []
    mappings: dict[str, dict[str, str]] = {}
    for table in targets:
        # A reply that does not answer its table leaves it pending; its proposals would be unreferenced.
        if table.node_id not in replies or not _answers(replies[table.node_id][0], table.node_id):
            continue
        output, digest = replies[table.node_id]
        mappings[table.node_id], accepted = _accept_proposals(
            output,
            taxonomy,
            (*existing, *proposed),
            model,
            digest,
            samples,
            source_refs=_table_refs(table),
            extra_evidence=_comment_evidence(table),
            capacity=_MAX_NEW_CATEGORIES - len(proposed),
        )
        proposed.extend(accepted)

    current_refs = {ref for table in tables for ref in _table_refs(table)}
    existing_by_id = {category.category_id: category for category in existing}
    created = {category.category_id for category in proposed}
    refreshed: dict[str, CategoryRecord] = {}
    target_ids = {table.node_id for table in targets}
    known_ids = {category.category_id for category in taxonomy.categories}
    known_ids.update(category.category_id for category in existing if _is_llm_category(category, taxonomy))
    known_ids.update(category.category_id for category in proposed)
    result: list[TableNode] = []
    for table in tables:
        if table.node_id not in target_ids:
            result.append(table)
            continue
        output, prompt_digest = replies.get(table.node_id, (None, ""))
        if output is None or not _answers(output, table.node_id):
            result.append(table.model_copy(update={"enrichment_state": "enrichment_pending"}))
            continue
        mapping = mappings[table.node_id]
        valid_category_ids = known_ids | set(mapping.values())

        human_categories = {
            category_id: evidence
            for category_id, evidence in table.category_evidence.items()
            if _human_evidence(evidence)
        }
        deterministic_categories = {
            category_id
            for category_id in table.category_ids
            if category_id not in human_categories
            and not any(item.kind == "llm" for item in table.category_evidence.get(category_id, ()))
        }
        llm_categories = {
            mapping.get(_normalise(category_id).replace(" ", "_"), category_id)
            for category_id in output.categories.get(table.node_id, ())
        }
        llm_categories.intersection_update(valid_category_ids)
        category_ids = tuple(sorted(set(human_categories) | deterministic_categories | llm_categories))
        model_evidence = (_llm_evidence(table, model, prompt_digest), *_comment_evidence(table))
        for category_id in sorted(llm_categories):
            record = existing_by_id.get(category_id)
            if record is None or category_id in created or category_id in refreshed:
                continue
            if not _is_llm_category(record, taxonomy):
                continue
            pruned = _pruned_support(record.evidence, current_refs)
            if pruned != record.evidence:
                evidence = pruned or model_evidence
                # Text written from a commented prompt stays comment-derived (FEAT-976 R-E2 comment marker).
                if any(item.kind == "comment" for item in record.evidence) and all(
                    item.kind != "comment" for item in evidence
                ):
                    marker = Evidence(
                        kind="comment", source_refs=(table.node_id,), detail="record text from a commented prompt"
                    )
                    evidence = (*evidence, marker)
                refreshed[category_id] = record.model_copy(update={"evidence": evidence})
        category_evidence = {}
        for category_id in category_ids:
            current = table.category_evidence.get(category_id, ())
            if category_id in human_categories:
                category_evidence[category_id] = human_categories[category_id]
            elif category_id in llm_categories:
                # An independent match stays, so withholding the model support does not withdraw it.
                independent = tuple(item for item in current if item.kind not in {"llm", "comment"})
                category_evidence[category_id] = (*model_evidence, *independent)
            else:
                category_evidence[category_id] = current
        updates: dict[str, Any] = {
            "category_ids": category_ids,
            "category_evidence": category_evidence,
            "enrichment_state": "enriched",
        }
        description = _clean_description(output.descriptions.get(table.node_id), samples)
        if description and not _human_evidence(table.description_evidence):
            updates["description"] = description
            updates["description_evidence"] = model_evidence
        result.append(table.model_copy(update=updates))
    return tuple(result), (*proposed, *refreshed.values())


def _accept_proposals(
    output: _EnrichmentOutput,
    taxonomy: Taxonomy,
    existing: tuple[CategoryRecord, ...],
    model: str | None,
    prompt_digest: str | None,
    samples: dict[str, list[dict[str, Any]]] | None,
    *,
    source_refs: tuple[str, ...],
    extra_evidence: tuple[Evidence, ...],
    capacity: int,
) -> tuple[dict[str, str], tuple[CategoryRecord, ...]]:
    """Validate, deduplicate, and cap the categories one reply proposes.

    A proposal maps to a current taxonomy category or a model-created category when its normalized id, label, or
    alias matches. Otherwise, it is created within ``capacity`` with LLM evidence on ``source_refs`` plus
    ``extra_evidence``. A proposal matching a category the taxonomy removed is dropped while that category's record
    remains in ``existing``. Once no table references the removed record, ``_merge_categories`` removes it from the
    snapshot, and a later proposal with the same label creates a model category; this is the accepted FEAT-976 AC4
    limit.

    Args:
        output: Validated output from one enrichment reply.
        taxonomy: Current category taxonomy.
        existing: Category records in the snapshot and accepted earlier in this run.
        model: Model that produced the reply.
        prompt_digest: Digest of the prompt that produced the reply.
        samples: Optional samples available to description cleaning.
        source_refs: Current source references supporting a new category.
        extra_evidence: Additional evidence, such as a comment marker.
        capacity: Remaining number of new categories allowed in this run.

    Returns:
        Mapping from normalized proposal ids to category ids and accepted records.
    """
    # Only current taxonomy and model-created categories may absorb a proposal (FEAT-976 R-E1).
    records = {category.category_id: category for category in existing if _is_llm_category(category, taxonomy)}
    records.update({category.category_id: category for category in taxonomy.categories})
    known: dict[str, str] = {}
    for category_id in sorted(records):
        category = records[category_id]
        for value in (category.category_id, category.label, *category.aliases):
            normalized = _normalise(value).replace(" ", "_")
            if normalized:
                known.setdefault(normalized, category.category_id)

    # Any other existing category was removed from the taxonomy: a proposal must never revive it.
    blocked = {
        normalized
        for category in existing
        if category.category_id not in records
        for value in (category.category_id, category.label, *category.aliases)
        if (normalized := _normalise(value).replace(" ", "_"))
    }
    mapping: dict[str, str] = {}
    accepted: list[CategoryRecord] = []
    for proposal in output.new_categories:
        category_id = _normalise(proposal.label).replace(" ", "_")
        description = _clean_description(proposal.description, samples)
        if (
            not category_id
            or len(category_id) > _MAX_CATEGORY_TEXT
            or description is None
            or len(proposal.aliases) > _MAX_ALIASES
            or any(len(alias) > _MAX_CATEGORY_TEXT for alias in proposal.aliases)
        ):
            continue
        matches = {
            known[normalized]
            for value in (category_id, proposal.label, *proposal.aliases)
            if (normalized := _normalise(value).replace(" ", "_")) in known
        }
        if matches:
            mapping[category_id] = sorted(matches)[0]
            continue
        if any(
            _normalise(value).replace(" ", "_") in blocked for value in (category_id, proposal.label, *proposal.aliases)
        ):
            continue
        if len(accepted) >= capacity:
            continue
        record = CategoryRecord(
            category_id=category_id,
            label=proposal.label,
            aliases=proposal.aliases,
            description=description,
            evidence=(
                Evidence(
                    kind="llm",
                    source_refs=source_refs,
                    detail=f"prompt={_PROMPT_VERSION}",
                    model=model,
                    prompt_digest=prompt_digest,
                ),
                *extra_evidence,
            ),
        )
        accepted.append(record)
        mapping[category_id] = category_id
        for value in (record.category_id, record.label, *record.aliases):
            normalized = _normalise(value).replace(" ", "_")
            if normalized:
                known.setdefault(normalized, record.category_id)
    return mapping, tuple(accepted)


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
    if not value or len(value) > MAX_DESCRIPTION_CHARS:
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
            "new_categories": value.get("new_categories", ()),
        }
    try:
        parsed = _EnrichmentOutput.model_validate(value)
    except ValidationError:
        return None
    return parsed if parsed.descriptions or parsed.categories or parsed.new_categories else None


def _enrichment_prompt(
    table: TableNode,
    taxonomy: Taxonomy,
    own: tuple[CategoryRecord, ...],
    samples: dict[str, list[dict[str, Any]]] | None,
    limit: int,
) -> str | None:
    """Build the bounded metadata-only prompt of one whole table; sample values never enter it."""
    categories = "; ".join(f"{item.category_id} ({item.label})" for item in (*taxonomy.categories, *own))
    columns = ", ".join(f"{'.'.join(column.ref.path)} {column.data_type}" for column in table.columns)
    support = "; sample support authorized" if table.node_id in (samples or {}) else ""
    prompt = "\n".join(
        (
            "Classify one database table from metadata only. "
            "Return JSON with descriptions and categories keyed by table id.",
            f"Allowed category ids: {categories}",
            "You may propose new categories in new_categories (label, description, aliases); a proposal is kept "
            "only when categories references it by its label's normalized id (lowercase letters and digits, other "
            "characters replaced by underscores).",
            f"{table.node_id}: {table.ref.schema_name}.{table.ref.table}; "
            f"comment={table.comment or ''}; columns={columns}{support}",
        )
    )
    return prompt if len(prompt) <= limit else None


def _merge_categories(
    existing: tuple[CategoryRecord, ...],
    taxonomy: tuple[CategoryRecord, ...],
    tables: tuple[TableNode, ...],
    proposed: tuple[CategoryRecord, ...],
) -> tuple[CategoryRecord, ...]:
    """Publish taxonomy records and referenced non-taxonomy records only."""
    taxonomy_by_id = {category.category_id: category for category in taxonomy}
    records = {category.category_id: category for category in existing}
    records.update({category.category_id: category for category in proposed})
    records.update(taxonomy_by_id)
    referenced = {category_id for table in tables for category_id in table.category_ids}
    return tuple(
        records[category_id]
        for category_id in sorted(records)
        if category_id in taxonomy_by_id or category_id in referenced
    )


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


def snapshot_digest(snapshot: GraphSnapshot, communities: tuple[CommunityRecord, ...]) -> str:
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
