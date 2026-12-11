"""Multi-layer YAML ontology composition engine.

Merges base → domain → client ontology layers into a single MergedOntology
with deterministic rules for entity extension, relation concatenation, and
traversal pattern overrides.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from datetime import datetime, timezone
from pathlib import Path

from .exceptions import FrameworkOverrideError, OntologyIntegrityError, OntologyMergeError
from .parser import OntologyParser
from .schema import (
    EntityDef,
    GovernanceDef,
    MergedOntology,
    OntologyDefinition,
    OperationDef,
    PlaneDef,
    RelationDef,
    SearchViewDef,
    ToolGrant,
    TraversalPattern,
    merge_link_field,
)

logger = logging.getLogger("Parrot.Ontology.Merger")


def _grant_signature(grant: ToolGrant) -> tuple:
    """Return the comparable guard declaration of a ``ToolGrant`` (FEAT-1007 M1).

    Two grants of the same ``(toolkit, method)`` are compatible only when
    their signatures are identical: same ``allowed_from`` mapping, same
    ``principal_argument`` and ``max_rows_argument``, and the same ordered
    ``guards`` list. An unguarded grant (empty signature) next to a guarded
    one is therefore incompatible.

    Args:
        grant: The tool grant to fingerprint.

    Returns:
        A hashable tuple capturing the full declarative guard declaration.
    """
    return (
        tuple(sorted(grant.allowed_from.items())),
        grant.principal_argument,
        grant.max_rows_argument,
        tuple(grant.guards),
    )


@dataclass
class _MergeAccumulator:
    """Running state of one merge, shared by every public entry point."""

    entities: dict[str, EntityDef] = dataclass_field(default_factory=dict)
    relations: dict[str, RelationDef] = dataclass_field(default_factory=dict)
    patterns: dict[str, TraversalPattern] = dataclass_field(default_factory=dict)
    search_views: dict[str, SearchViewDef] = dataclass_field(default_factory=dict)
    planes: dict[str, PlaneDef] = dataclass_field(default_factory=dict)
    operations: dict[str, OperationDef] = dataclass_field(default_factory=dict)
    governance: GovernanceDef | None = None
    layers: list[str] = dataclass_field(default_factory=list)
    last_name: str = "unnamed"


class OntologyMerger:
    """Merge multiple ontology YAML layers into a single MergedOntology.

    Merge rules:

    **Entities with extend=True:**
        - properties: concatenated (no name collisions allowed)
        - vectorize: unioned
        - source: overridden (last layer wins)
        - key_field, collection: immutable

    **Entities without extend=True:**
        - If entity already exists → OntologyMergeError
        - If entity is new → added

    **Relations:**
        - New relation → added (endpoints validated)
        - Same name → from/to immutable, discovery.rules concatenated

    **Traversal patterns:**
        - New → added
        - Same name → trigger_intents concatenated (deduped),
          query_template overridden, post_action overridden
    """

    def merge(self, yaml_paths: list[Path]) -> MergedOntology:
        """Merge multiple YAML layers sequentially into a MergedOntology.

        Args:
            yaml_paths: Ordered list of YAML file paths (base first, client last).

        Returns:
            Fully merged and validated MergedOntology.

        Raises:
            OntologyMergeError: If merge rules are violated.
            OntologyIntegrityError: If the final result fails integrity checks.
        """
        acc = _MergeAccumulator()

        for path in yaml_paths:
            layer = OntologyParser.load(path)
            self._apply_layer(acc, layer, path, str(path))
            acc.last_name = layer.name

        merged = self._finalize(acc)
        logger.info(
            "Merged %d layers into ontology '%s': %d entities, %d relations, %d patterns",
            len(acc.layers),
            acc.last_name,
            len(acc.entities),
            len(acc.relations),
            len(acc.patterns),
        )
        return merged

    def merge_definitions(self, definitions: list[OntologyDefinition]) -> MergedOntology:
        """Merge pre-loaded OntologyDefinition objects (no file I/O).

        Args:
            definitions: Ordered list of OntologyDefinition instances.

        Returns:
            Fully merged and validated MergedOntology.
        """
        acc = _MergeAccumulator()

        for layer in definitions:
            self._apply_layer(acc, layer, Path(layer.name), layer.name)
            acc.last_name = layer.name

        return self._finalize(acc)

    def merge_with_overlay(
        self,
        yaml_paths: list[Path],
        overlay_defs: list[OntologyDefinition],
    ) -> MergedOntology:
        """Merge YAML layers + in-memory PG-sourced overlay definitions.

        First merges all YAML layers via the standard merge() logic, identifying
        the framework layer (first YAML path) whose entity/relation/pattern keys
        are immutable. Then merges each overlay definition on top, raising
        FrameworkOverrideError if any overlay attempts to redefine a framework item.

        Regression safety: when overlay_defs is empty, the output is identical
        to merge(yaml_paths).

        Args:
            yaml_paths: Ordered list of YAML file paths (base first, client last).
            overlay_defs: Ordered list of in-memory OntologyDefinition overlays
                (e.g. approved PG rows). Applied left-to-right on top of the YAML chain.

        Returns:
            Fully merged and validated MergedOntology including overlay content.

        Raises:
            FrameworkOverrideError: An overlay attempts to mutate a framework
                entity, relation, or traversal pattern.
            OntologyMergeError: If merge rules are violated within the YAML chain.
            OntologyIntegrityError: If the final result fails integrity checks.
        """
        # Step 1: Identify framework (base) keys from the first YAML layer.
        framework_entity_keys: set[str] = set()
        framework_relation_keys: set[str] = set()
        framework_pattern_keys: set[str] = set()

        if yaml_paths:
            try:
                base_layer = OntologyParser.load(yaml_paths[0])
                framework_entity_keys = set(base_layer.entities.keys())
                framework_relation_keys = set(base_layer.relations.keys())
                framework_pattern_keys = set(base_layer.traversal_patterns.keys())
            except Exception as exc:
                # S6 fix: log the failure so operators know the guard is disabled.
                # The standard merge() call below will surface the real parse error.
                logger.warning(
                    "Could not load base layer '%s' for FrameworkOverrideError guard — "
                    "protection disabled for this merge: %s",
                    yaml_paths[0],
                    exc,
                )

        # Step 2: Merge all YAML layers normally.
        acc = _MergeAccumulator()

        for path in yaml_paths:
            layer = OntologyParser.load(path)
            self._apply_layer(acc, layer, path, str(path))
            acc.last_name = layer.name

        # Step 3: Apply each overlay definition on top.
        for overlay in overlay_defs:
            # Framework-override guard — overlays may NOT redefine framework items.
            for name in overlay.entities:
                if name in framework_entity_keys:
                    raise FrameworkOverrideError(
                        f"Overlay '{overlay.name}' attempts to override framework "
                        f"entity '{name}'. Framework items are immutable.",
                        entity_name=name,
                    )
            for name in overlay.relations:
                if name in framework_relation_keys:
                    raise FrameworkOverrideError(
                        f"Overlay '{overlay.name}' attempts to override framework "
                        f"relation '{name}'. Framework items are immutable.",
                        entity_name=name,
                    )
            for name in overlay.traversal_patterns:
                if name in framework_pattern_keys:
                    raise FrameworkOverrideError(
                        f"Overlay '{overlay.name}' attempts to override framework "
                        f"traversal pattern '{name}'. Framework items are immutable.",
                        entity_name=name,
                    )

            # Merge overlay content using the standard helpers.
            self._apply_layer(acc, overlay, Path(overlay.name), overlay.name)
            acc.last_name = overlay.name or acc.last_name

        merged = self._finalize(acc)
        logger.info(
            "merge_with_overlay: %d YAML layers + %d overlays → ontology '%s': "
            "%d entities, %d relations, %d patterns",
            len(yaml_paths),
            len(overlay_defs),
            acc.last_name,
            len(acc.entities),
            len(acc.relations),
            len(acc.patterns),
        )
        return merged

    def _apply_layer(self, acc: _MergeAccumulator, layer: OntologyDefinition, source_path: Path, label: str) -> None:
        """Apply one layer's content in the existing order: entities, relations, patterns, search views, planes.

        Args:
            acc: The shared merge accumulator, mutated in place.
            layer: The layer whose content is merged.
            source_path: Path (or synthetic path) of the layer, for error messages.
            label: Provenance label appended to ``acc.layers``.
        """
        acc.layers.append(label)
        self._merge_entities(acc.entities, layer.entities, source_path)
        self._merge_relations(acc.relations, layer.relations, acc.entities, source_path)
        self._merge_patterns(acc.patterns, layer.traversal_patterns)
        self._merge_search_views(acc.search_views, layer.search_views)
        self._merge_operations(acc.operations, layer.operations, label)
        if layer.governance is not None:
            acc.governance = layer.governance
        self._merge_planes(acc.planes, layer.planes)

    def _finalize(self, acc: _MergeAccumulator) -> MergedOntology:
        """Construct the MergedOntology once and run the final integrity validation.

        Args:
            acc: The fully populated merge accumulator.

        Returns:
            The validated MergedOntology.

        Raises:
            OntologyIntegrityError: If the final result fails integrity checks.
        """
        merged = MergedOntology(
            name=acc.last_name,
            version="1.0",
            entities=acc.entities,
            relations=acc.relations,
            traversal_patterns=acc.patterns,
            search_views=acc.search_views,
            planes=acc.planes,
            operations=acc.operations,
            governance=acc.governance,
            layers=acc.layers,
            merge_timestamp=datetime.now(timezone.utc),
        )
        self._validate_integrity(merged)
        return merged

    # ── Entity merging ──

    def _merge_entities(
        self,
        target: dict[str, EntityDef],
        source: dict[str, EntityDef],
        source_path: Path,
    ) -> None:
        """Merge entities from a layer into the target dict."""
        for name, entity in source.items():
            if name in target:
                if not entity.extend:
                    raise OntologyMergeError(
                        f"Entity '{name}' exists in parent layer. " f"Set 'extend: true' in {source_path} to modify it."
                    )
                self._extend_entity(target[name], entity, name)
            else:
                target[name] = entity.model_copy(deep=True)

    def _extend_entity(self, existing: EntityDef, extension: EntityDef, name: str) -> None:
        """Apply entity extension merge rules.

        - properties: concatenated (no name collisions)
        - vectorize: unioned
        - source: overridden if provided
        - key_field, collection: immutable
        """
        # Immutability checks
        if extension.key_field and extension.key_field != existing.key_field:
            raise OntologyMergeError(
                f"Cannot change key_field of entity '{name}': " f"'{existing.key_field}' → '{extension.key_field}'"
            )
        if extension.collection and extension.collection != existing.collection:
            raise OntologyMergeError(
                f"Cannot change collection name of entity '{name}': "
                f"'{existing.collection}' → '{extension.collection}'"
            )

        # Concatenate properties (check for name collisions)
        existing_prop_names = existing.get_property_names()
        for prop_dict in extension.properties:
            for prop_name in prop_dict:
                if prop_name in existing_prop_names:
                    raise OntologyMergeError(
                        f"Property '{prop_name}' already exists in entity "
                        f"'{name}'. Cannot override properties via extend."
                    )
            existing.properties.append(prop_dict)

        # Union vectorize fields
        existing.vectorize = list(set(existing.vectorize + extension.vectorize))

        # Override source if provided
        if extension.source:
            existing.source = extension.source

    # ── Relation merging ──

    def _merge_relations(
        self,
        target: dict[str, RelationDef],
        source: dict[str, RelationDef],
        entities: dict[str, EntityDef],
        source_path: Path,
    ) -> None:
        """Merge relations from a layer into the target dict."""
        for name, relation in source.items():
            if name in target:
                existing = target[name]
                # Validate endpoints haven't changed
                if relation.from_entity != existing.from_entity or relation.to_entity != existing.to_entity:
                    raise OntologyMergeError(
                        f"Relation '{name}' endpoints cannot change. "
                        f"Expected {existing.from_entity} → {existing.to_entity}, "
                        f"got {relation.from_entity} → {relation.to_entity} "
                        f"in {source_path}."
                    )
                # Concatenate discovery rules
                existing.discovery.rules.extend(relation.discovery.rules)
            else:
                # Validate that referenced entities exist
                self._validate_relation_endpoints(relation, entities, source_path)
                target[name] = relation.model_copy(deep=True)

    def _validate_relation_endpoints(
        self,
        relation: RelationDef,
        entities: dict[str, EntityDef],
        source_path: Path,
    ) -> None:
        """Check that from/to entities exist in the merged entity set."""
        if relation.from_entity not in entities:
            raise OntologyMergeError(
                f"Relation references unknown entity '{relation.from_entity}' "
                f"in {source_path}. Define the entity first."
            )
        if relation.to_entity not in entities:
            raise OntologyMergeError(
                f"Relation references unknown entity '{relation.to_entity}' "
                f"in {source_path}. Define the entity first."
            )

    # ── Pattern merging ──

    def _merge_patterns(
        self,
        target: dict[str, TraversalPattern],
        source: dict[str, TraversalPattern],
    ) -> None:
        """Merge traversal patterns from a layer into the target dict."""
        for name, pattern in source.items():
            if name in target:
                existing = target[name]
                # Concatenate trigger intents (dedup)
                existing.trigger_intents = list(set(existing.trigger_intents + pattern.trigger_intents))
                # Override template and post-action
                if pattern.query_template:
                    existing.query_template = pattern.query_template
                if pattern.post_action:
                    existing.post_action = pattern.post_action
                if pattern.post_query is not None:
                    existing.post_query = pattern.post_query
                if pattern.plane is not None:
                    existing.plane = pattern.plane
            else:
                target[name] = pattern.model_copy(deep=True)

    # ── Operation merging (FEAT-1007 M1) ──

    def _merge_operations(self, result: dict[str, OperationDef], layer: dict[str, OperationDef], source: str) -> None:
        """Merge a layer's operations into ``result``.

        A later layer replaces an operation of the same name whole; no field-level merge.

        Args:
            result: Accumulated operations, mutated in place.
            layer: Operations declared by the layer being merged.
            source: Layer name or path, for the debug log.
        """
        for name, operation in layer.items():
            if name in result:
                logger.debug("Operation '%s' replaced by layer %s", name, source)
            result[name] = operation.model_copy(deep=True)

    # ── Search view merging (FEAT-449 R15) ──

    def _merge_search_views(
        self,
        target: dict[str, SearchViewDef],
        source: dict[str, SearchViewDef],
    ) -> None:
        """Merge declarative search views from a layer into the target dict.

        Name-keyed union: a later layer's same-named view REPLACES the
        earlier one wholesale (whole-view replacement, not link-level
        merge) — mirroring ``_merge_patterns``' override semantics.
        """
        for name, view_def in source.items():
            target[name] = view_def.model_copy(deep=True)

    # ── Plane merging (FEAT-1008) ──

    def _merge_planes(self, target: dict[str, PlaneDef], source: dict[str, PlaneDef]) -> None:
        """A later layer adds planes. Redeclaring a name from an earlier layer raises OntologyMergeError."""
        for name, plane in source.items():
            if name in target:
                raise OntologyMergeError(
                    f"Plane '{name}' is already declared by an earlier layer; a layer may only add planes."
                )
            target[name] = plane.model_copy(deep=True)

    # ── Integrity validation ──

    def _validate_integrity(self, merged: MergedOntology) -> None:
        """Cross-validate the fully merged ontology.

        Checks:
            1. All relation endpoints reference existing entities.
            2. All vectorize fields reference existing entity properties.
            3. All search_views link entities exist and every field path
               matches the supported one-level grammar (FEAT-449 R15).
            4. Plane integrity (FEAT-1008): at most one writable graph plane;
               graph-plane precedences are unique; ``plane_ref`` properties
               require a wiki or schema plane; ``TraversalPattern.plane``
               references a declared graph plane; every ``collections`` entry
               of a plane is a declared entity collection or relation edge
               collection.

        Raises:
            OntologyIntegrityError: If any check fails.
        """
        entity_names = set(merged.entities.keys())

        # Check relation endpoints
        for name, rel in merged.relations.items():
            if rel.from_entity not in entity_names:
                raise OntologyIntegrityError(f"Relation '{name}' references unknown entity " f"'{rel.from_entity}'")
            if rel.to_entity not in entity_names:
                raise OntologyIntegrityError(f"Relation '{name}' references unknown entity " f"'{rel.to_entity}'")

        # Check vectorize fields
        for name, entity in merged.entities.items():
            prop_names = entity.get_property_names()
            for vec_field in entity.vectorize:
                if vec_field not in prop_names:
                    raise OntologyIntegrityError(
                        f"Entity '{name}' vectorize field '{vec_field}' "
                        f"not found in properties: {sorted(prop_names)}"
                    )

        # Check search_views: every link entity exists and every field path
        # matches the supported one-level grammar (FEAT-449 R15).
        for view_name, view_def in merged.search_views.items():
            for link in view_def.links:
                if link.entity not in entity_names:
                    raise OntologyIntegrityError(
                        f"search_views view '{view_name}' links unknown entity '{link.entity}'"
                    )
                for field in link.fields:
                    try:
                        merge_link_field({}, field.path)
                    except ValueError as exc:
                        raise OntologyIntegrityError(
                            f"search_views view '{view_name}' link entity "
                            f"'{link.entity}' has an invalid field path "
                            f"{field.path!r}: {exc}"
                        ) from exc

        # Check planes (FEAT-1008): writable uniqueness, precedence uniqueness,
        # plane_ref backing, pattern plane references and collections ownership.
        graph_planes = {name: p for name, p in merged.planes.items() if p.kind == "graph"}

        writable_planes = sorted(name for name, plane in graph_planes.items() if plane.writable)
        if len(writable_planes) > 1:
            raise OntologyIntegrityError(
                f"More than one writable graph plane declared: {writable_planes}; "
                "exactly one graph plane may accept writes."
            )

        precedences: dict[int, str] = {}
        for name, plane in graph_planes.items():
            other = precedences.get(plane.precedence)
            if other is not None:
                raise OntologyIntegrityError(
                    f"Graph planes '{other}' and '{name}' declare the same precedence "
                    f"{plane.precedence}; precedences must be unique."
                )
            precedences[plane.precedence] = name

        has_page_plane = any(plane.kind in ("wiki", "schema") for plane in merged.planes.values())
        for entity_name, entity in merged.entities.items():
            for prop_dict in entity.properties:
                for prop_name, prop_def in prop_dict.items():
                    if prop_def.type == "plane_ref" and not has_page_plane:
                        raise OntologyIntegrityError(
                            f"Entity '{entity_name}' property '{prop_name}' is of type 'plane_ref' "
                            "but no wiki or schema plane is declared to back it."
                        )

        for pattern_name, pattern in merged.traversal_patterns.items():
            if pattern.plane is not None and pattern.plane not in graph_planes:
                raise OntologyIntegrityError(
                    f"Traversal pattern '{pattern_name}' references unknown graph plane '{pattern.plane}'."
                )

        allowed_collections = {e.collection for e in merged.entities.values() if e.collection} | {
            r.edge_collection for r in merged.relations.values()
        }
        for plane_name, plane in merged.planes.items():
            for collection in plane.collections or []:
                if collection not in allowed_collections:
                    raise OntologyIntegrityError(
                        f"Plane '{plane_name}' declares collection '{collection}' which is not an "
                        "entity collection or relation edge collection of the merged ontology."
                    )

        self._validate_governance(merged)

    def _validate_governance(self, merged: MergedOntology) -> None:
        """Cross-check ``governance`` and ``operations`` (FEAT-1007 M1).

        Rules:
            1. Operations without a governance section are rejected.
            2. ``policy_entity``, ``knowledge_entity``, ``group_entity`` (when
               set) and ``principal.entity`` (when set) must be declared
               entities.
            3. When ``group_entity`` is set, that entity must declare a
               ``key_field`` and declare ``group_title_field`` among its
               properties.
            4. Every ``operation.group`` must be a key of
               ``governance.groups``.
            5. Shared-grant compatibility: all grants of the same
               ``(toolkit, method)`` across ALL merged operations must have
               identical guard declarations (``_grant_signature``); a guarded
               grant next to an unguarded one is also incompatible.

        Args:
            merged: The fully merged ontology to validate.

        Raises:
            OntologyIntegrityError: On any rule above.
        """
        if merged.operations and merged.governance is None:
            raise OntologyIntegrityError("Ontology declares operations but no governance section")
        governance = merged.governance
        if governance is None:
            return
        entity_names = set(merged.entities)

        # Rule 2: every governance entity reference must be declared.
        for label, entity_name in (
            ("policy_entity", governance.policy_entity),
            ("knowledge_entity", governance.knowledge_entity),
            ("group_entity", governance.group_entity),
        ):
            if entity_name is not None and entity_name not in entity_names:
                raise OntologyIntegrityError(f"governance.{label} references unknown entity '{entity_name}'")
        if governance.principal is not None and governance.principal.entity not in entity_names:
            raise OntologyIntegrityError(
                f"governance.principal.entity references unknown entity '{governance.principal.entity}'"
            )

        # Rule 3: the group entity must declare key_field and the title property.
        if governance.group_entity is not None:
            group_entity = merged.entities[governance.group_entity]
            if not group_entity.key_field:
                raise OntologyIntegrityError(
                    f"governance.group_entity '{governance.group_entity}' must declare a "
                    "key_field (it stores the YAML group id)"
                )
            if governance.group_title_field not in group_entity.get_property_names():
                raise OntologyIntegrityError(
                    f"governance.group_title_field '{governance.group_title_field}' is not a "
                    f"declared property of entity '{governance.group_entity}'"
                )

        # Rule 4: every operation group must be declared in governance.groups.
        for operation_name, operation in merged.operations.items():
            if operation.group not in governance.groups:
                raise OntologyIntegrityError(
                    f"Operation '{operation_name}' references unknown group "
                    f"'{operation.group}' (not declared in governance.groups)"
                )

        # Rule 5: shared-grant compatibility across all merged operations.
        grants_by_tool: dict[tuple[str, str], list[tuple[str, ToolGrant]]] = {}
        for operation_name, operation in merged.operations.items():
            for grant in operation.tools:
                grants_by_tool.setdefault((grant.toolkit, grant.method), []).append((operation_name, grant))
        for (toolkit, method), grants in grants_by_tool.items():
            first_operation, first_grant = grants[0]
            first_signature = _grant_signature(first_grant)
            for operation_name, grant in grants[1:]:
                if _grant_signature(grant) != first_signature:
                    raise OntologyIntegrityError(
                        f"Incompatible shared grants for '{toolkit}.{method}': operations "
                        f"'{first_operation}' and '{operation_name}' declare different guards "
                        "for the same tool; all grants of one (toolkit, method) must be identical"
                    )
