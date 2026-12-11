"""Validated, idempotent graph seeding for governed ontologies (FEAT-1007 M10)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from parrot.knowledge.ontology.contracts import GraphDocumentStore
from parrot.knowledge.ontology.policy import GraphPolicy
from parrot.knowledge.ontology.schema import TenantContext

logger = logging.getLogger(__name__)

_STATE_COLLECTION = "bootstrap_state"
_STATE_KEY = "seed"


class StaleSeedError(ValueError):
    """The tenant graph was seeded from another revision or checksum."""


class GraphSeedLoader:
    """Validate a seed file against the merged ontology and publish it once."""

    def __init__(self, documents: GraphDocumentStore, tenant_ctx: TenantContext) -> None:
        self._documents = documents
        self._ctx = tenant_ctx
        self._ontology = tenant_ctx.ontology

    async def load(self, seed_path: Path, *, extra_checksum: str | None = None) -> bool:
        """Seed the tenant graph; return False when this seed was already published.

        Raises:
            ValueError: On any validation or persistence-verification failure.
            StaleSeedError: When the graph holds another revision or checksum.
        """
        text = await asyncio.to_thread(seed_path.read_text, encoding="utf-8")
        seed = json.loads(text)
        nodes, edges = self._validate(seed)
        checksum = self._checksum(seed, extra_checksum)
        revision = seed["revision"]
        await self._documents.initialize_tenant(self._ctx)
        await self._documents.ensure_collection(self._ctx, _STATE_COLLECTION)
        marker = await self._documents.get_document(self._ctx, _STATE_COLLECTION, _STATE_KEY)
        if marker is not None:
            if marker.get("revision") != revision or marker.get("checksum") != checksum:
                raise StaleSeedError(
                    "tenant graph was seeded from revision "
                    f"{marker.get('revision')!r} (checksum {marker.get('checksum')!r}); "
                    f"this seed is revision {revision!r} (checksum {checksum!r})"
                )
            if marker.get("ready") is True:
                return False
        await self._write_marker(revision, checksum, ready=False)
        for collection in nodes:
            await self._documents.ensure_collection(self._ctx, collection)
        for edge_collection in edges:
            await self._documents.ensure_collection(self._ctx, edge_collection, edge=True)
        for collection, (key_field, documents) in nodes.items():
            await self._documents.upsert_nodes(self._ctx, collection, documents, key_field)
        for edge_collection, edge_batch in edges.items():
            await self._documents.create_edges(self._ctx, edge_collection, edge_batch)
        await self._verify(nodes, edges)
        await self._write_marker(revision, checksum, ready=True)
        return True

    def _validate(
        self, seed: Any
    ) -> tuple[dict[str, tuple[str, list[dict[str, Any]]]], dict[str, list[dict[str, Any]]]]:
        """Return ({collection: (key_field, documents)}, {edge_collection: deduplicated edges}).

        Raises:
            ValueError: For every rule in Key Constraints.
        """
        if not isinstance(seed, dict):
            raise ValueError("seed must be a JSON object")
        revision = seed.get("revision")
        if isinstance(revision, bool) or not isinstance(revision, int) or revision < 1:
            raise ValueError(f"seed 'revision' must be an integer >= 1, got {revision!r}")
        relations_section = seed.get("relations")
        if relations_section is not None and not isinstance(relations_section, dict):
            raise ValueError("seed 'relations' must be an object mapping edge collections to edge lists")

        entities_by_collection: dict[str, tuple[str, Any]] = {}
        for entity_name, entity in self._ontology.entities.items():
            if entity.collection is not None:
                entities_by_collection[entity.collection] = (entity_name, entity)
        relations_by_edge_collection = {
            relation.edge_collection: relation for relation in self._ontology.relations.values()
        }

        nodes: dict[str, tuple[str, list[dict[str, Any]]]] = {}
        for key, value in seed.items():
            if key in ("revision", "relations"):
                continue
            if key == _STATE_COLLECTION:
                raise ValueError(f"seed collection {_STATE_COLLECTION!r} is reserved for bootstrap state")
            declared = entities_by_collection.get(key)
            if declared is None:
                raise ValueError(f"seed collection {key!r} is not the collection of a declared entity")
            entity_name, entity = declared
            if not isinstance(value, list):
                raise ValueError(f"seed collection {key!r} must map to a list of documents")
            key_field = entity.key_field or "_key"
            required = sorted(
                prop_name
                for prop_dict in entity.properties
                for prop_name, prop_def in prop_dict.items()
                if prop_def.required
            )
            documents: list[dict[str, Any]] = []
            seen_keys: list[Any] = []
            for index, document in enumerate(value):
                if not isinstance(document, dict):
                    raise ValueError(f"seed document {index} of collection {key!r} must be an object")
                key_value = document.get(key_field)
                if isinstance(key_value, bool) or not isinstance(key_value, (str, int)):
                    raise ValueError(
                        f"seed document {index} of collection {key!r} needs key field "
                        f"{key_field!r} with a string or integer value, got {key_value!r}"
                    )
                if any(key_value == seen for seen in seen_keys):
                    raise ValueError(
                        f"duplicate key {key_value!r} in seed collection {key!r} "
                        f"(key field {key_field!r})"
                    )
                seen_keys.append(key_value)
                for prop_name in required:
                    if prop_name not in document:
                        raise ValueError(
                            f"seed document {key_value!r} of collection {key!r} is missing "
                            f"required property {prop_name!r}"
                        )
                documents.append(document)
            nodes[key] = (key_field, documents)

        edges: dict[str, list[dict[str, Any]]] = {}
        for edge_collection, edge_list in (relations_section or {}).items():
            if edge_collection == _STATE_COLLECTION:
                raise ValueError(f"seed edge collection {_STATE_COLLECTION!r} is reserved for bootstrap state")
            relation = relations_by_edge_collection.get(edge_collection)
            if relation is None:
                raise ValueError(
                    f"seed relations key {edge_collection!r} is not the edge collection of a declared relation"
                )
            if not isinstance(edge_list, list):
                raise ValueError(f"seed relations key {edge_collection!r} must map to a list of edges")
            from_entity = self._ontology.entities.get(relation.from_entity)
            to_entity = self._ontology.entities.get(relation.to_entity)
            from_collection = from_entity.collection if from_entity is not None else None
            to_collection = to_entity.collection if to_entity is not None else None
            deduped: list[dict[str, Any]] = []
            for index, edge in enumerate(edge_list):
                if not isinstance(edge, dict):
                    raise ValueError(f"seed edge {index} of {edge_collection!r} must be an object")
                from_id = edge.get("_from")
                to_id = edge.get("_to")
                for endpoint_name, endpoint, expected_collection in (
                    ("_from", from_id, from_collection),
                    ("_to", to_id, to_collection),
                ):
                    if not isinstance(endpoint, str) or "/" not in endpoint:
                        raise ValueError(
                            f"seed edge {index} of {edge_collection!r} needs a string "
                            f"{endpoint_name} of the form '<collection>/<key>', got {endpoint!r}"
                        )
                    endpoint_collection, _, endpoint_key = endpoint.partition("/")
                    if endpoint_collection != expected_collection or not endpoint_key:
                        raise ValueError(
                            f"seed edge {index} of {edge_collection!r} has {endpoint_name} "
                            f"{endpoint!r}; expected a document of collection {expected_collection!r}"
                        )
                    endpoint_documents = nodes.get(endpoint_collection)
                    if endpoint_documents is None or not any(
                        str(document[key_field]) == endpoint_key
                        for key_field, documents in [endpoint_documents]
                        for document in documents
                    ):
                        raise ValueError(
                            f"seed edge {index} of {edge_collection!r} references {endpoint!r}, "
                            f"which is not a seeded document of collection {endpoint_collection!r}"
                        )
                payload = {field: value for field, value in edge.items() if field not in ("_from", "_to")}
                for existing in deduped:
                    if existing["_from"] == from_id and existing["_to"] == to_id:
                        existing_payload = {
                            field: value for field, value in existing.items() if field not in ("_from", "_to")
                        }
                        if existing_payload != payload:
                            raise ValueError(
                                f"conflicting payloads for seed edge ({edge_collection!r}, "
                                f"{from_id!r}, {to_id!r}); exact duplicates collapse to one, "
                                "different payloads are rejected"
                            )
                        break
                else:
                    deduped.append(edge)
            edges[edge_collection] = deduped

        governance = self._ontology.governance
        if governance is not None:
            policy_entity = self._ontology.entities.get(governance.policy_entity)
            policy_collection = policy_entity.collection if policy_entity is not None else None
            policy_batch = nodes.get(policy_collection) if policy_collection is not None else None
            if policy_batch is not None:
                seen_operations: list[str] = []
                for document in policy_batch[1]:
                    try:
                        policy = GraphPolicy.model_validate(document)
                    except ValidationError as exc:
                        raise ValueError(
                            f"seed policy {document.get('policy_id')!r} fails GraphPolicy validation: {exc}"
                        ) from exc
                    operation = self._ontology.operations.get(policy.operation_id)
                    if operation is None:
                        raise ValueError(
                            f"seed policy {policy.policy_id!r} references undeclared operation "
                            f"{policy.operation_id!r}"
                        )
                    if any(policy.operation_id == seen for seen in seen_operations):
                        raise ValueError(
                            f"duplicate seed policy for operation {policy.operation_id!r}; "
                            "each operation may have at most one policy in the seed"
                        )
                    seen_operations.append(policy.operation_id)
                    for grant in operation.tools:
                        for scope_key in grant.allowed_from.values():
                            if scope_key not in policy.scope:
                                raise ValueError(
                                    f"seed policy {policy.policy_id!r} is missing scope key "
                                    f"{scope_key!r} required by operation {policy.operation_id!r} "
                                    f"({grant.toolkit}.{grant.method} allowed_from)"
                                )
        return nodes, edges

    def _checksum(self, seed: dict[str, Any], extra_checksum: str | None) -> str:
        """sha256 over canonical seed, ontology (no layers / merge_timestamp) and extra_checksum."""
        ontology_dump = self._ontology.model_dump(
            mode="json",
            by_alias=True,
            exclude={"layers", "merge_timestamp"},
        )
        canonical = json.dumps(
            {"seed": seed, "ontology": ontology_dump, "extra_checksum": extra_checksum},
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    async def _write_marker(self, revision: int, checksum: str, *, ready: bool) -> None:
        """Upsert the marker, read it back, raise ValueError unless all three fields match."""
        await self._documents.upsert_document(
            self._ctx,
            _STATE_COLLECTION,
            {"_key": _STATE_KEY, "revision": revision, "checksum": checksum, "ready": ready},
        )
        marker = await self._documents.get_document(self._ctx, _STATE_COLLECTION, _STATE_KEY)
        if (
            marker is None
            or marker.get("revision") != revision
            or marker.get("checksum") != checksum
            or marker.get("ready") is not ready
        ):
            raise ValueError(
                f"bootstrap marker write (ready={ready}) was not persisted: read back {marker!r}"
            )

    async def _verify(
        self, nodes: dict[str, tuple[str, list[dict[str, Any]]]], edges: dict[str, list[dict[str, Any]]]
    ) -> None:
        """Read back every node and edge; raise ValueError on a missing or divergent one."""
        for collection, (key_field, documents) in nodes.items():
            for document in documents:
                key = str(document[key_field])
                persisted = await self._documents.get_document(self._ctx, collection, key)
                if persisted is None:
                    raise ValueError(f"seed node {collection}/{key} was not persisted")
                for field, value in document.items():
                    if persisted.get(field) != value:
                        raise ValueError(
                            f"seed node {collection}/{key} diverged on field {field!r}: "
                            f"expected {value!r}, persisted {persisted.get(field)!r}"
                        )
        for edge_collection, edge_batch in edges.items():
            persisted_edges = await self._documents.get_all_edges(self._ctx, edge_collection)
            for edge in edge_batch:
                match = None
                for persisted in persisted_edges:
                    if persisted.get("_from") == edge["_from"] and persisted.get("_to") == edge["_to"]:
                        match = persisted
                        break
                if match is None:
                    raise ValueError(
                        f"seed edge ({edge_collection!r}, {edge['_from']!r}, {edge['_to']!r}) was not persisted"
                    )
                for field, value in edge.items():
                    if match.get(field) != value:
                        raise ValueError(
                            f"seed edge ({edge_collection!r}, {edge['_from']!r}, {edge['_to']!r}) "
                            f"diverged on field {field!r}: expected {value!r}, persisted {match.get(field)!r}"
                        )
