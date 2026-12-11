"""FEAT-1007 M6: governed context."""

from __future__ import annotations

from datetime import date

import pytest

from parrot.knowledge.ontology.governed import build_governed_context
from parrot.knowledge.ontology.guarded_tools import OntologyToolBundle
from parrot.knowledge.ontology.merger import OntologyMerger
from parrot.knowledge.ontology.policy import GraphPolicy
from parrot.knowledge.ontology.principal import Principal
from parrot.knowledge.ontology.schema import (
    AuthorizationRule,
    AuthorizationSpec,
    EntityDef,
    GovernanceDef,
    MergedOntology,
    OntologyDefinition,
    OperationDef,
    PropertyDef,
    ToolGrant,
)


def _two_group_ontology() -> MergedOntology:
    """Build a two-group MergedOntology via OntologyMerger().merge_definitions([...])."""
    layer = OntologyDefinition(
        name="governed-test",
        entities={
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
        },
        governance=GovernanceDef(
            policy_entity="Policy",
            knowledge_entity="Knowledge",
            groups={
                "finance": "Read-only finance summaries by period.",
                "labor": "Self-service or HR-authorized labor records.",
            },
        ),
        operations={
            "finance_summary": OperationDef(
                group="finance",
                description="Actual revenue and expenses per currency.",
                skill="finance-analysis",
                tools=[
                    ToolGrant(
                        toolkit="DatasetManager",
                        method="fetch_dataset",
                        allowed_from={"name": "datasets"},
                    ),
                ],
            ),
            "finance_notes": OperationDef(
                group="finance",
                description="Narrative finance guidance.",
                skill=None,
                tools=[],
            ),
            "labor_records": OperationDef(
                group="labor",
                description="Employee contracts and leave balances.",
                skill="labor-management",
                tools=[
                    ToolGrant(
                        toolkit="WorkforceToolkit",
                        method="labor_records",
                        principal_argument="employee_id",
                    ),
                ],
            ),
        },
    )
    return OntologyMerger().merge_definitions([layer])


def _two_policies() -> dict[str, GraphPolicy]:
    """Return two authorized GraphPolicy rows across two groups (inserted out of order)."""
    return {
        "labor_records": GraphPolicy(
            policy_id="pol-labor-1",
            operation_id="labor_records",
            revision=2,
            enabled=True,
            knowledge_ids=["kn-labor-b", "kn-labor-a", "kn-missing"],
            authorization=AuthorizationSpec(rules=[AuthorizationRule(rule="target_is_self")], default_deny=True),
            scope={"departments": ["engineering"]},
            max_rows=50,
        ),
        "finance_summary": GraphPolicy(
            policy_id="pol-fin-1",
            operation_id="finance_summary",
            revision=3,
            enabled=True,
            knowledge_ids=["kn-fin-1"],
            authorization=AuthorizationSpec(
                rules=[AuthorizationRule(rule="has_role", role="finance_reader")],
                default_deny=True,
            ),
            scope={"datasets": ["gl_monthly", "budget"]},
            max_rows=200,
        ),
    }


def test_governed_context_shape() -> None:
    """Caller row, sorted group rows, title fallback, tool hints, metadata and vector_context=None (AC16, AC41)."""
    ontology = _two_group_ontology()
    policies = _two_policies()
    principal = Principal(
        user_id="u-42",
        tenant_id="acme",
        roles=["employee", "finance_reader"],
        entity_key="E-42",
        record={"name": "Ada", "department": "Finance"},
        login={"user_id": "u-42", "email": "ada@acme.test"},
    )
    knowledge = {
        "kn-fin-1": {"id": "kn-fin-1", "title": "GL Guide", "body": "Use EUR.", "source": "finance", "ignored": 1},
        "kn-labor-a": {"id": "kn-labor-a", "title": "Leave Policy", "body": "20 days.", "source": "hr"},
        "kn-labor-b": {"id": "kn-labor-b", "title": "Contracts", "body": "Standard.", "source": "hr"},
    }
    bundle = OntologyToolBundle(
        source_status={"finance": "available"},
        authorized_tool_names=["DatasetManager.fetch_dataset", "WorkforceToolkit.labor_records"],
    )

    envelope = build_governed_context(
        ontology=ontology,
        tenant_id="acme",
        principal=principal,
        policies=policies,
        knowledge=knowledge,
        group_titles={"finance": "Finance & Accounting"},  # labor intentionally missing -> falls back to "labor"
        skills={
            "finance-analysis": "Finance skill body",
            "labor-management": "Labor skill body",
        },
        bundle=bundle,
        today=date(2026, 12, 11),
        extra={"mode": "demo"},
    )

    assert envelope.state == "ok"
    assert envelope.context is not None
    ctx = envelope.context
    assert ctx.source == "ontology"
    assert ctx.vector_context is None
    assert ctx.graph_context is not None
    assert len(ctx.graph_context) == 3

    # Header row: caller + today + authorized_groups + extra.
    header = ctx.graph_context[0]
    assert header == {
        "caller": {
            "tenant": "acme",
            "roles": ["employee", "finance_reader"],
            "entity_key": "E-42",
            "record": {"name": "Ada", "department": "Finance"},
            "login": {"user_id": "u-42", "email": "ada@acme.test"},
        },
        "today": "2026-12-11",
        "authorized_groups": ["finance", "labor"],
        "mode": "demo",
    }

    # Sorted group rows: finance first, labor second.
    fin_row, labor_row = ctx.graph_context[1], ctx.graph_context[2]
    assert fin_row == {
        "group": "finance",
        "title": "Finance & Accounting",
        "description": "Read-only finance summaries by period.",
        "source_status": "available",
        "knowledge": [{"id": "kn-fin-1", "title": "GL Guide", "body": "Use EUR.", "source": "finance"}],
        "skills": {"finance-analysis": "Finance skill body"},
        "operations": [
            {
                "policy_id": "pol-fin-1",
                "operation_id": "finance_summary",
                "revision": 3,
                "description": "Actual revenue and expenses per currency.",
                "scope": {"datasets": ["gl_monthly", "budget"]},
                "max_rows": 200,
                "allowed_tools": ["DatasetManager.fetch_dataset"],
            }
        ],
    }
    assert labor_row == {
        "group": "labor",
        "title": "labor",  # missing title falls back to group id (AC41)
        "description": "Self-service or HR-authorized labor records.",
        "source_status": "overview_only",  # missing bundle status defaults to overview_only
        "knowledge": [
            {"id": "kn-labor-a", "title": "Leave Policy", "body": "20 days.", "source": "hr"},
            {"id": "kn-labor-b", "title": "Contracts", "body": "Standard.", "source": "hr"},
        ],
        "skills": {"labor-management": "Labor skill body"},
        "operations": [
            {
                "policy_id": "pol-labor-1",
                "operation_id": "labor_records",
                "revision": 2,
                "description": "Employee contracts and leave balances.",
                "scope": {"departments": ["engineering"]},
                "max_rows": 50,
                "allowed_tools": ["WorkforceToolkit.labor_records"],
            }
        ],
    }

    # Tool hint with authorized tools names them and uses group wording.
    assert ctx.tool_hint is not None
    assert "DatasetManager.fetch_dataset, WorkforceToolkit.labor_records" in ctx.tool_hint
    assert "group's skill instructions" in ctx.tool_hint
    assert "chapter" not in ctx.tool_hint

    # Metadata keys and values.
    assert ctx.metadata == {
        "tenant": "acme",
        "groups": ["finance", "labor"],
        "policy_ids": ["pol-fin-1", "pol-labor-1"],
        "revisions": {"pol-fin-1": 3, "pol-labor-1": 2},
        "operations": ["finance_summary", "labor_records"],
        "skills": ["finance-analysis", "labor-management"],
        "authorized_tools": ["DatasetManager.fetch_dataset", "WorkforceToolkit.labor_records"],
        "source_status": {"finance": "available"},
    }

    # Unbound principal without login and empty bundle: caller omits optional keys, fallback tool_hint.
    unbound = Principal(user_id="u-anon", tenant_id="acme", roles=["employee"])
    empty_bundle = OntologyToolBundle(source_status={}, authorized_tool_names=[])
    no_tools_env = build_governed_context(
        ontology=ontology,
        tenant_id="acme",
        principal=unbound,
        policies={"finance_summary": policies["finance_summary"]},
        knowledge={},
        group_titles={"finance": "   "},  # blank title also falls back to group id
        skills={},
        bundle=empty_bundle,
        today=date(2026, 12, 11),
    )
    assert no_tools_env.context is not None
    assert no_tools_env.context.graph_context is not None
    assert no_tools_env.context.graph_context[0]["caller"] == {"tenant": "acme", "roles": ["employee"]}
    assert "user_id" not in no_tools_env.context.graph_context[0]["caller"]
    assert no_tools_env.context.graph_context[1]["title"] == "finance"
    assert (
        no_tools_env.context.tool_hint
        == "No business tools are available for this request. Answer strictly from the ontology context."
    )


def test_governed_context_skills_from_operations() -> None:
    """Only authorized operations' OperationDef.skill are rendered; reserved extra keys raise ValueError (AC39)."""
    ontology = _two_group_ontology()
    # Authorize only finance_summary (skill='finance-analysis') and finance_notes (skill=None);
    # labor_records (skill='labor-management') is NOT authorized.
    policies = {
        "finance_summary": _two_policies()["finance_summary"],
        "finance_notes": GraphPolicy(
            policy_id="pol-fin-notes",
            operation_id="finance_notes",
            revision=1,
            enabled=True,
            knowledge_ids=[],
            authorization=AuthorizationSpec(rules=[AuthorizationRule(rule="always")], default_deny=True),
            scope={},
            max_rows=10,
        ),
    }
    principal = Principal(user_id="u-1", tenant_id="acme", roles=["finance_reader"])
    bundle = OntologyToolBundle(source_status={"finance": "available"}, authorized_tool_names=[])

    envelope = build_governed_context(
        ontology=ontology,
        tenant_id="acme",
        principal=principal,
        policies=policies,
        knowledge={},
        group_titles={},
        skills={
            "finance-analysis": "Finance instructions",
            "labor-management": "Should not appear because labor_records is unauthorized",
            "unreferenced-skill": "Should not appear because no operation declares it",
        },
        bundle=bundle,
        today=date(2026, 12, 11),
    )
    assert envelope.context is not None
    assert envelope.context.graph_context is not None
    assert len(envelope.context.graph_context) == 2
    fin_row = envelope.context.graph_context[1]
    assert fin_row["skills"] == {"finance-analysis": "Finance instructions"}
    assert [op["operation_id"] for op in fin_row["operations"]] == ["finance_notes", "finance_summary"]
    assert envelope.context.metadata["skills"] == ["finance-analysis"]

    # When an authorized operation's skill is absent from the skills mapping, it is skipped cleanly.
    missing_skill_env = build_governed_context(
        ontology=ontology,
        tenant_id="acme",
        principal=principal,
        policies=policies,
        knowledge={},
        group_titles={},
        skills={"labor-management": "Unrelated"},
        bundle=bundle,
        today=date(2026, 12, 11),
    )
    assert missing_skill_env.context is not None
    assert missing_skill_env.context.graph_context is not None
    assert missing_skill_env.context.graph_context[1]["skills"] == {}
    assert missing_skill_env.context.metadata["skills"] == []

    # Reserved extra keys raise ValueError.
    for reserved_key in ("caller", "today", "authorized_groups"):
        with pytest.raises(ValueError, match="reserved"):
            build_governed_context(
                ontology=ontology,
                tenant_id="acme",
                principal=principal,
                policies=policies,
                knowledge={},
                group_titles={},
                skills={},
                bundle=bundle,
                today=date(2026, 12, 11),
                extra={reserved_key: "override"},
            )
