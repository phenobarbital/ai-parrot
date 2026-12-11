"""Model tests for FEAT-1008 knowledge planes (PlaneDef, plane_ref, TraversalPattern.plane)."""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest
from pydantic import ValidationError

from parrot.knowledge.ontology.exceptions import OntologyIntegrityError, OntologyMergeError
from parrot.knowledge.ontology.merger import OntologyMerger
from parrot.knowledge.ontology.schema import (
    EntityDef,
    OntologyDefinition,
    PlaneDef,
    PropertyDef,
    TraversalPattern,
)

EXPECTED_PLANE_FIELDS = {
    "kind",
    "owner",
    "required",
    "backend",
    "options",
    "options_env",
    "tenant",
    "precedence",
    "collections",
    "writable",
    "wiki",
    "path",
}


def test_plane_def_has_no_backend_specific_field() -> None:
    """The field set is exactly the one of spec §2 Data Models (G8)."""
    assert set(PlaneDef.model_fields) == EXPECTED_PLANE_FIELDS


@pytest.mark.parametrize(
    "payload",
    [
        # wiki field on a graph plane
        {"kind": "graph", "owner": "platform", "wiki": {"store": "/var/parrot/planes/handbook"}},
        # schema field on a graph plane
        {"kind": "graph", "owner": "platform", "path": "/var/parrot/planes/schema"},
        # graph field on a wiki plane
        {"kind": "wiki", "owner": "people-team", "wiki": {"store": "/x"}, "writable": True},
        {"kind": "wiki", "owner": "people-team", "wiki": {"store": "/x"}, "backend": "arangodb"},
        {"kind": "wiki", "owner": "people-team", "wiki": {"store": "/x"}, "precedence": 10},
        # graph field on a schema plane
        {"kind": "schema", "owner": "data", "path": "/x", "tenant": "shared"},
        {"kind": "schema", "owner": "data", "path": "/x", "collections": ["policies"]},
        # wiki field on a schema plane
        {"kind": "schema", "owner": "data", "path": "/x", "wiki": {"store": "/x"}},
        # wiki plane without `wiki`
        {"kind": "wiki", "owner": "people-team"},
        # schema plane without `path`
        {"kind": "schema", "owner": "data"},
        # tenant with a placeholder other than {tenant}
        {"kind": "graph", "owner": "platform", "tenant": "{org}"},
        # tenant with an empty placeholder ("{}")
        {"kind": "graph", "owner": "platform", "tenant": "{}"},
        # key present in both options and options_env
        {
            "kind": "graph",
            "owner": "platform",
            "options": {"root": "/var/parrot/planes"},
            "options_env": {"root": "PLANES_SHARED_ROOT"},
        },
        # unknown extra key (extra="forbid")
        {"kind": "graph", "owner": "platform", "dsn": "sqlite:///x.db"},
    ],
)
def test_plane_def_kind_field_rules(payload: dict) -> None:
    with pytest.raises(ValidationError):
        PlaneDef(**payload)


def test_plane_def_valid_kinds() -> None:
    """A graph, a wiki and a schema plane from the spec §2 YAML example validate; defaults hold."""
    graph = PlaneDef(
        kind="graph",
        owner="platform",
        options_env={"root": "PLANES_SHARED_ROOT"},
        tenant="shared",
    )
    assert graph.backend == "sqlite"
    assert graph.required is True
    assert graph.options == {}
    assert graph.precedence == 0
    assert graph.collections is None
    assert graph.writable is False
    assert graph.wiki is None
    assert graph.path is None

    writable_graph = PlaneDef(
        kind="graph",
        owner="acme",
        options={"root": "/var/parrot/planes/tenants"},
        precedence=10,
        writable=True,
    )
    assert writable_graph.tenant == "{tenant}"
    assert writable_graph.writable is True

    wiki = PlaneDef(kind="wiki", owner="people-team", wiki={"store": "/var/parrot/planes/handbook"})
    assert wiki.wiki == {"store": "/var/parrot/planes/handbook"}

    schema = PlaneDef(kind="schema", owner="data", path="/var/parrot/planes/schema")
    assert schema.path == "/var/parrot/planes/schema"


def test_plane_ref_property_type() -> None:
    assert PropertyDef(type="plane_ref").type == "plane_ref"


def test_traversal_pattern_plane_defaults_to_none() -> None:
    pattern = TraversalPattern(description="d", query_template="FOR e IN c RETURN e")
    assert pattern.plane is None
    pinned = TraversalPattern(description="d", query_template="FOR e IN c RETURN e", plane="shared")
    assert pinned.plane == "shared"


def test_ontology_without_planes_unchanged() -> None:
    """An ontology YAML without `planes` parses exactly as before (G7, AC1)."""
    base = OntologyDefinition(name="base")
    assert base.planes == {}
    layer = OntologyDefinition(
        name="layer",
        entities={"Employee": {"collection": "employees"}},
    )
    assert layer.planes == {}


def test_ontology_with_planes_validates() -> None:
    """AC1 (model half): an OntologyDefinition with `planes` validates."""
    ontology = OntologyDefinition(
        name="base",
        planes={
            "shared": {"kind": "graph", "owner": "platform", "tenant": "shared"},
            "handbook": {"kind": "wiki", "owner": "people-team", "wiki": {"store": "/var/parrot/planes/handbook"}},
            "catalog": {"kind": "schema", "owner": "data", "path": "/var/parrot/planes/schema"},
        },
    )
    assert set(ontology.planes) == {"shared", "handbook", "catalog"}
    assert ontology.planes["shared"].kind == "graph"
    assert ontology.planes["handbook"].kind == "wiki"
    assert ontology.planes["catalog"].kind == "schema"


# ── Merge and integrity tests (TASK-6336: AC2, AC3) ──


def _layer_with_plane(name: str, planes: dict) -> OntologyDefinition:
    """Build a minimal layer declaring the given planes."""
    return OntologyDefinition(name=name, planes=planes)


def test_merge_planes_later_layer_adds_and_cannot_redeclare() -> None:
    """AC2: a later layer adds planes; redeclaring an earlier name raises OntologyMergeError."""
    merger = OntologyMerger()
    base = _layer_with_plane(
        "base",
        {"shared": {"kind": "graph", "owner": "platform", "tenant": "shared"}},
    )
    later = _layer_with_plane(
        "domain",
        {"handbook": {"kind": "wiki", "owner": "people-team", "wiki": {"store": "/var/parrot/planes/handbook"}}},
    )
    merged = merger.merge_definitions([base, later])
    assert set(merged.planes) == {"shared", "handbook"}
    assert merged.planes["shared"].kind == "graph"
    assert merged.planes["handbook"].kind == "wiki"

    redeclaring = _layer_with_plane(
        "client",
        {"shared": {"kind": "graph", "owner": "acme", "precedence": 5}},
    )
    with pytest.raises(OntologyMergeError, match="shared"):
        merger.merge_definitions([base, redeclaring])


def test_planes_survive_all_merge_entry_points(tmp_path: Path) -> None:
    """AC2: planes survive merge (YAML), merge_definitions and merge_with_overlay."""
    merger = OntologyMerger()
    base_yaml = tmp_path / "base.ontology.yaml"
    base_yaml.write_text(
        textwrap.dedent("""
        name: base
        version: "1.0"
        planes:
          shared:
            kind: graph
            owner: platform
            tenant: shared
        """)
    )
    domain_yaml = tmp_path / "domain.ontology.yaml"
    domain_yaml.write_text(
        textwrap.dedent("""
        name: domain
        version: "1.0"
        planes:
          handbook:
            kind: wiki
            owner: people-team
            wiki:
              store: /var/parrot/planes/handbook
        """)
    )

    # Entry point 1: merge(yaml_paths)
    merged_yaml = merger.merge([base_yaml, domain_yaml])
    assert set(merged_yaml.planes) == {"shared", "handbook"}

    # Entry point 2: merge_definitions
    base_def = OntologyDefinition(
        name="base",
        planes={"shared": PlaneDef(kind="graph", owner="platform", tenant="shared")},
    )
    domain_def = OntologyDefinition(
        name="domain",
        planes={"handbook": PlaneDef(kind="wiki", owner="people-team", wiki={"store": "/var/parrot/planes/handbook"})},
    )
    merged_defs = merger.merge_definitions([base_def, domain_def])
    assert set(merged_defs.planes) == {"shared", "handbook"}

    # Entry point 3: merge_with_overlay (overlay adds its own plane)
    overlay = OntologyDefinition(
        name="pg_overlay",
        planes={"catalog": PlaneDef(kind="schema", owner="data", path="/var/parrot/planes/schema")},
    )
    merged_overlay = merger.merge_with_overlay([base_yaml], [overlay])
    assert set(merged_overlay.planes) == {"shared", "catalog"}


def test_merge_rejects_two_writable_or_equal_precedence() -> None:
    """AC3: two writable graph planes and duplicate graph precedences are rejected."""
    merger = OntologyMerger()
    two_writable = _layer_with_plane(
        "base",
        {
            "shared": {"kind": "graph", "owner": "platform", "writable": True, "precedence": 0},
            "tenant": {"kind": "graph", "owner": "acme", "writable": True, "precedence": 10},
        },
    )
    with pytest.raises(OntologyIntegrityError, match="writable"):
        merger.merge_definitions([two_writable])

    equal_precedence = _layer_with_plane(
        "base",
        {
            "shared": {"kind": "graph", "owner": "platform", "precedence": 5},
            "tenant": {"kind": "graph", "owner": "acme", "precedence": 5},
        },
    )
    with pytest.raises(OntologyIntegrityError, match="precedence"):
        merger.merge_definitions([equal_precedence])


def test_merge_rejects_unknown_plane_reference() -> None:
    """AC3: a TraversalPattern.plane that is not a declared graph plane is rejected."""
    merger = OntologyMerger()
    layer = OntologyDefinition(
        name="base",
        planes={"shared": PlaneDef(kind="graph", owner="platform")},
        traversal_patterns={
            "find_team": TraversalPattern(
                description="Find team",
                query_template="FOR v IN c RETURN v",
                plane="nonexistent",
            ),
        },
    )
    with pytest.raises(OntologyIntegrityError, match="nonexistent"):
        merger.merge_definitions([layer])

    # A wiki plane is not a valid pattern plane either (graph planes only).
    wiki_only = OntologyDefinition(
        name="base",
        planes={"handbook": PlaneDef(kind="wiki", owner="people-team", wiki={"store": "/x"})},
        traversal_patterns={
            "find_team": TraversalPattern(
                description="Find team",
                query_template="FOR v IN c RETURN v",
                plane="handbook",
            ),
        },
    )
    with pytest.raises(OntologyIntegrityError, match="handbook"):
        merger.merge_definitions([wiki_only])


def test_plane_ref_property_requires_page_plane() -> None:
    """AC3: a plane_ref property with no wiki/schema plane declared is rejected."""
    merger = OntologyMerger()
    without_page_plane = OntologyDefinition(
        name="base",
        entities={
            "Policy": EntityDef(
                collection="policies",
                properties=[{"handbook_page": PropertyDef(type="plane_ref")}],
            ),
        },
        planes={"shared": PlaneDef(kind="graph", owner="platform")},
    )
    with pytest.raises(OntologyIntegrityError, match="plane_ref"):
        merger.merge_definitions([without_page_plane])

    # Declaring a wiki plane makes the same ontology valid.
    with_page_plane = OntologyDefinition(
        name="base",
        entities={
            "Policy": EntityDef(
                collection="policies",
                properties=[{"handbook_page": PropertyDef(type="plane_ref")}],
            ),
        },
        planes={
            "shared": PlaneDef(kind="graph", owner="platform"),
            "handbook": PlaneDef(kind="wiki", owner="people-team", wiki={"store": "/x"}),
        },
    )
    merged = merger.merge_definitions([with_page_plane])
    assert set(merged.planes) == {"shared", "handbook"}


def test_plane_collections_must_be_declared() -> None:
    """AC3: a plane collections entry must be an entity collection or relation edge_collection."""
    merger = OntologyMerger()
    bad = OntologyDefinition(
        name="base",
        entities={"Employee": EntityDef(collection="employees")},
        planes={
            "shared": PlaneDef(kind="graph", owner="platform", collections=["employees", "unknown_collection"]),
        },
    )
    with pytest.raises(OntologyIntegrityError, match="unknown_collection"):
        merger.merge_definitions([bad])

    good = OntologyDefinition(
        name="base",
        entities={"Employee": EntityDef(collection="employees")},
        planes={"shared": PlaneDef(kind="graph", owner="platform", collections=["employees"])},
    )
    merged = merger.merge_definitions([good])
    assert merged.planes["shared"].collections == ["employees"]


def test_later_layer_sets_pattern_plane() -> None:
    """A later layer pins a pattern's plane through _merge_patterns."""
    merger = OntologyMerger()
    base = OntologyDefinition(
        name="base",
        planes={"shared": PlaneDef(kind="graph", owner="platform")},
        traversal_patterns={
            "find_team": TraversalPattern(
                description="Find team",
                query_template="FOR v IN c RETURN v",
            ),
        },
    )
    later = OntologyDefinition(
        name="domain",
        traversal_patterns={
            "find_team": TraversalPattern(
                description="Find team (pinned)",
                query_template="FOR v IN c RETURN v",
                plane="shared",
            ),
        },
    )
    merged = merger.merge_definitions([base, later])
    assert merged.traversal_patterns["find_team"].plane == "shared"
