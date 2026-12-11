"""Model tests for FEAT-1008 knowledge planes (PlaneDef, plane_ref, TraversalPattern.plane)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from parrot.knowledge.ontology.schema import OntologyDefinition, PlaneDef, PropertyDef, TraversalPattern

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
