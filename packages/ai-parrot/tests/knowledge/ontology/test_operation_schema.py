"""FEAT-1007 M1: operation/governance schema, merge and integrity."""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest
from pydantic import ValidationError

from parrot.knowledge.ontology.exceptions import OntologyIntegrityError
from parrot.knowledge.ontology.merger import OntologyMerger
from parrot.knowledge.ontology.schema import (
    EntityDef,
    GovernanceDef,
    OntologyDefinition,
    OperationDef,
    PrincipalDef,
    PropertyDef,
    ToolGrant,
)


def _layer(name: str, entities: dict[str, EntityDef] | None = None, **extra) -> OntologyDefinition:
    """Minimal layer with Policy/Knowledge/Chapter/Employee entities; extra fields merged in.

    Chapter declares a ``title`` property so it can serve as ``group_entity``.
    Pass ``entities={}`` for a layer that declares no entities (e.g. an
    operation-only later layer or overlay, which must not re-declare the
    framework entities).
    """
    if entities is None:
        entities = {
            "Policy": EntityDef(
                collection="policies",
                key_field="policy_id",
                properties=[{"policy_id": PropertyDef(type="string", required=True)}],
            ),
            "Knowledge": EntityDef(
                collection="knowledge",
                key_field="knowledge_id",
                properties=[{"knowledge_id": PropertyDef(type="string", required=True)}],
            ),
            "Chapter": EntityDef(
                collection="chapters",
                key_field="chapter_id",
                properties=[
                    {"chapter_id": PropertyDef(type="string", required=True)},
                    {"title": PropertyDef(type="string")},
                ],
            ),
            "Employee": EntityDef(
                collection="employees",
                key_field="employee_id",
                properties=[
                    {"employee_id": PropertyDef(type="string", required=True)},
                    {"user_id": PropertyDef(type="string")},
                ],
            ),
        }
    base = {"entities": entities}
    base.update(extra)
    return OntologyDefinition(name=name, **base)


def _governance(**extra) -> GovernanceDef:
    """Governance section matching ``_layer`` entities with one 'hr' group."""
    base = {
        "policy_entity": "Policy",
        "knowledge_entity": "Knowledge",
        "groups": {"hr": "Human resources operations"},
    }
    base.update(extra)
    return GovernanceDef(**base)


def _operation(group: str = "hr", tools: list[ToolGrant] | None = None, **extra) -> OperationDef:
    """Single operation in the 'hr' group with the given grants."""
    return OperationDef(
        group=group,
        description=extra.pop("description", "test operation"),
        tools=tools or [],
        **extra,
    )


def _grant(**extra) -> ToolGrant:
    """Default grant of EmployeeToolkit.get_employee with the given overrides."""
    base = {"toolkit": "EmployeeToolkit", "method": "get_employee"}
    base.update(extra)
    return ToolGrant(**base)


_BASE_YAML = """\
    name: {name}
    version: "1.0"
    entities:
      Policy:
        collection: policies
        key_field: policy_id
        properties:
          - policy_id:
              type: string
              required: true
      Knowledge:
        collection: knowledge
        key_field: knowledge_id
        properties:
          - knowledge_id:
              type: string
              required: true
      Chapter:
        collection: chapters
        key_field: chapter_id
        properties:
          - chapter_id:
              type: string
              required: true
          - title:
              type: string
      Employee:
        collection: employees
        key_field: employee_id
        properties:
          - employee_id:
              type: string
              required: true
          - user_id:
              type: string
"""

_GOVERNANCE_YAML = """\
    governance:
      policy_entity: Policy
      knowledge_entity: Knowledge
      groups:
        hr: Human resources operations
"""


def _write_yaml(tmp_path: Path, filename: str, body: str) -> Path:
    """Write one ontology YAML layer into ``tmp_path`` and return its path."""
    path = tmp_path / filename
    path.write_text(textwrap.dedent(body))
    return path


def test_tool_grant_rejects_argument_in_two_guards() -> None:
    """One argument governed by two declarative guard kinds is rejected."""
    with pytest.raises(ValidationError, match="employee_id"):
        _grant(
            allowed_from={"employee_id": "employees"},
            principal_argument="employee_id",
        )
    with pytest.raises(ValidationError, match="limit"):
        _grant(
            allowed_from={"limit": "datasets"},
            max_rows_argument="limit",
        )
    with pytest.raises(ValidationError, match="employee_id"):
        _grant(
            principal_argument="employee_id",
            max_rows_argument="employee_id",
        )
    # The same argument in only one guard kind is accepted.
    grant = _grant(allowed_from={"employee_id": "employees"})
    assert grant.allowed_from == {"employee_id": "employees"}


def test_operation_def_rejects_duplicate_grant() -> None:
    """The same (toolkit, method) pair twice in one operation is rejected."""
    with pytest.raises(ValidationError, match="EmployeeToolkit.get_employee"):
        _operation(tools=[_grant(), _grant()])
    # Same toolkit, different methods is accepted.
    operation = _operation(tools=[_grant(), _grant(method="list_employees")])
    assert len(operation.tools) == 2


def test_merge_operation_later_layer_replaces(tmp_path: Path) -> None:
    """A later layer replaces a same-named operation whole, in all three entry points."""
    merger = OntologyMerger()
    base = _layer(
        "base",
        governance=_governance(),
        operations={
            "get_employee": _operation(
                description="base version",
                tools=[_grant(allowed_from={"employee_id": "employees"})],
            )
        },
    )
    client = _layer(
        "client",
        entities={},
        operations={"get_employee": _operation(description="client version", tools=[])},
    )

    # merge_definitions: whole replacement, no field-level merge.
    merged = merger.merge_definitions([base, client])
    assert merged.operations["get_employee"].description == "client version"
    assert merged.operations["get_employee"].tools == []
    # governance: last non-None wins (client declares none -> base's survives).
    assert merged.governance is not None
    assert merged.governance.policy_entity == "Policy"

    # merge (tmp YAML): same replacement semantics through the parser.
    base_yaml = _write_yaml(
        tmp_path,
        "base.ontology.yaml",
        _BASE_YAML.format(name="base")
        + _GOVERNANCE_YAML
        + """\
    operations:
      get_employee:
        group: hr
        description: base version
        tools:
          - toolkit: EmployeeToolkit
            method: get_employee
            allowed_from:
              employee_id: employees
    """,
    )
    client_yaml = _write_yaml(
        tmp_path,
        "client.ontology.yaml",
        """\
        name: client
        version: "1.0"
        operations:
          get_employee:
            group: hr
            description: client version
        """,
    )
    merged_yaml = merger.merge([base_yaml, client_yaml])
    assert merged_yaml.operations["get_employee"].description == "client version"
    assert merged_yaml.operations["get_employee"].tools == []
    assert merged_yaml.governance is not None
    assert merged_yaml.governance.policy_entity == "Policy"

    # merge_with_overlay: an overlay replaces the YAML-declared operation whole.
    overlay = _layer(
        "overlay",
        entities={},
        operations={"get_employee": _operation(description="overlay version", tools=[])},
    )
    merged_overlay = merger.merge_with_overlay([base_yaml], [overlay])
    assert merged_overlay.operations["get_employee"].description == "overlay version"
    assert merged_overlay.operations["get_employee"].tools == []
    assert merged_overlay.governance is not None
    assert merged_overlay.governance.policy_entity == "Policy"


def test_merge_rejects_unknown_group_or_entity() -> None:
    """Integrity errors for each dangling reference, and operations without governance."""
    merger = OntologyMerger()

    # operations declared but no governance section at all.
    with pytest.raises(OntologyIntegrityError, match="operations but no governance"):
        merger.merge_definitions([_layer("base", operations={"op": _operation()})])

    # dangling policy_entity.
    with pytest.raises(OntologyIntegrityError, match="policy_entity.*'Nope'"):
        merger.merge_definitions([_layer("base", governance=_governance(policy_entity="Nope"))])

    # dangling knowledge_entity.
    with pytest.raises(OntologyIntegrityError, match="knowledge_entity.*'Nope'"):
        merger.merge_definitions([_layer("base", governance=_governance(knowledge_entity="Nope"))])

    # dangling group_entity.
    with pytest.raises(OntologyIntegrityError, match="group_entity.*'Nope'"):
        merger.merge_definitions([_layer("base", governance=_governance(group_entity="Nope"))])

    # dangling principal.entity.
    with pytest.raises(OntologyIntegrityError, match="principal.entity.*'Nope'"):
        merger.merge_definitions(
            [_layer("base", governance=_governance(principal=PrincipalDef(entity="Nope")))]
        )

    # operation group missing from governance.groups.
    with pytest.raises(OntologyIntegrityError, match="'op'.*unknown group 'finance'"):
        merger.merge_definitions(
            [
                _layer(
                    "base",
                    governance=_governance(),
                    operations={"op": _operation(group="finance")},
                )
            ]
        )

    # group_entity without key_field.
    entities = _layer("base").entities
    entities["Chapter"] = EntityDef(
        collection="chapters",
        properties=[{"title": PropertyDef(type="string")}],
    )
    with pytest.raises(OntologyIntegrityError, match="group_entity 'Chapter'.*key_field"):
        merger.merge_definitions(
            [
                _layer(
                    "base",
                    entities=entities,
                    governance=_governance(group_entity="Chapter"),
                )
            ]
        )

    # group_title_field not declared on the group entity.
    entities = _layer("base").entities
    entities["Chapter"] = EntityDef(
        collection="chapters",
        key_field="chapter_id",
        properties=[{"chapter_id": PropertyDef(type="string", required=True)}],
    )
    with pytest.raises(OntologyIntegrityError, match="group_title_field 'title'"):
        merger.merge_definitions(
            [
                _layer(
                    "base",
                    entities=entities,
                    governance=_governance(group_entity="Chapter"),
                )
            ]
        )

    # A fully declared group_entity passes integrity.
    merged = merger.merge_definitions(
        [
            _layer(
                "base",
                governance=_governance(
                    group_entity="Chapter",
                    principal=PrincipalDef(entity="Employee"),
                ),
                operations={"op": _operation()},
            )
        ]
    )
    assert merged.governance is not None
    assert merged.governance.group_entity == "Chapter"


def test_merge_rejects_incompatible_shared_grants(tmp_path: Path) -> None:
    """Incompatible shared grants fail at merge: guard-field mismatch, guarded/unguarded, overlay."""
    merger = OntologyMerger()

    def _two_ops(first: ToolGrant, second: ToolGrant) -> list[OntologyDefinition]:
        return [
            _layer(
                "base",
                governance=_governance(),
                operations={
                    "op_one": _operation(tools=[first]),
                    "op_two": _operation(tools=[second]),
                },
            )
        ]

    # allowed_from mismatch.
    with pytest.raises(OntologyIntegrityError, match="EmployeeToolkit.get_employee.*'op_one'.*'op_two'"):
        merger.merge_definitions(
            _two_ops(
                _grant(allowed_from={"employee_id": "employees"}),
                _grant(allowed_from={"employee_id": "colleagues"}),
            )
        )

    # principal_argument mismatch.
    with pytest.raises(OntologyIntegrityError, match="Incompatible shared grants"):
        merger.merge_definitions(
            _two_ops(
                _grant(principal_argument="employee_id"),
                _grant(principal_argument="manager_id"),
            )
        )

    # max_rows_argument mismatch.
    with pytest.raises(OntologyIntegrityError, match="Incompatible shared grants"):
        merger.merge_definitions(
            _two_ops(
                _grant(max_rows_argument="limit"),
                _grant(max_rows_argument="top"),
            )
        )

    # ordered guards mismatch.
    with pytest.raises(OntologyIntegrityError, match="Incompatible shared grants"):
        merger.merge_definitions(
            _two_ops(
                _grant(guards=["audit", "rate_limit"]),
                _grant(guards=["rate_limit", "audit"]),
            )
        )

    # guarded grant next to an unguarded one.
    with pytest.raises(OntologyIntegrityError, match="Incompatible shared grants"):
        merger.merge_definitions(_two_ops(_grant(allowed_from={"employee_id": "employees"}), _grant()))

    # identical shared grants across operations are accepted.
    merged = merger.merge_definitions(
        _two_ops(
            _grant(allowed_from={"employee_id": "employees"}),
            _grant(allowed_from={"employee_id": "employees"}),
        )
    )
    assert set(merged.operations) == {"op_one", "op_two"}

    # overlay conflict: the overlay replaces one operation with an incompatible grant.
    base_yaml = _write_yaml(
        tmp_path,
        "base.ontology.yaml",
        _BASE_YAML.format(name="base")
        + _GOVERNANCE_YAML
        + """\
    operations:
      op_one:
        group: hr
        description: first
        tools:
          - toolkit: EmployeeToolkit
            method: get_employee
            allowed_from:
              employee_id: employees
      op_two:
        group: hr
        description: second
        tools:
          - toolkit: EmployeeToolkit
            method: get_employee
            allowed_from:
              employee_id: employees
    """,
    )
    overlay = _layer(
        "overlay",
        entities={},
        operations={"op_two": _operation(tools=[_grant()])},
    )
    with pytest.raises(OntologyIntegrityError, match="Incompatible shared grants"):
        merger.merge_with_overlay([base_yaml], [overlay])

    # An overlay replacing BOTH operations with identical grants passes.
    overlay_ok = _layer(
        "overlay",
        entities={},
        operations={
            "op_one": _operation(tools=[_grant(principal_argument="employee_id")]),
            "op_two": _operation(tools=[_grant(principal_argument="employee_id")]),
        },
    )
    merged_overlay = merger.merge_with_overlay([base_yaml], [overlay_ok])
    assert merged_overlay.operations["op_one"].tools[0].principal_argument == "employee_id"


def test_ontology_without_operations_loads_unchanged(tmp_path: Path) -> None:
    """Existing YAML files without the new sections parse and merge exactly as before."""
    merger = OntologyMerger()

    # Model level: defaults are an empty dict and None.
    layer = _layer("base")
    assert layer.operations == {}
    assert layer.governance is None

    # YAML level: a pre-FEAT-1007 file parses and merges unchanged.
    plain_yaml = _write_yaml(tmp_path, "plain.ontology.yaml", _BASE_YAML.format(name="plain"))
    merged = merger.merge([plain_yaml])
    assert merged.operations == {}
    assert merged.governance is None
    assert set(merged.entities) == {"Policy", "Knowledge", "Chapter", "Employee"}

    # merge_definitions and merge_with_overlay agree.
    merged_defs = merger.merge_definitions([_layer("base")])
    assert merged_defs.operations == {}
    assert merged_defs.governance is None
    merged_overlay = merger.merge_with_overlay([plain_yaml], [])
    assert merged_overlay.operations == {}
    assert merged_overlay.governance is None
