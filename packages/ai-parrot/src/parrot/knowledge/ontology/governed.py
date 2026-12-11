"""Governed ontology context for one authorized caller (FEAT-1007 M6)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import Any

from parrot.knowledge.ontology.guarded_tools import OntologyToolBundle
from parrot.knowledge.ontology.policy import GraphPolicy
from parrot.knowledge.ontology.principal import Principal
from parrot.knowledge.ontology.schema import ContextEnvelope, EnrichedContext, MergedOntology

_RESERVED_EXTRA = frozenset({"caller", "today", "authorized_groups"})


def build_governed_context(
    *,
    ontology: MergedOntology,
    tenant_id: str,
    principal: Principal,
    policies: Mapping[str, GraphPolicy],
    knowledge: Mapping[str, dict[str, Any]],
    group_titles: Mapping[str, str],
    skills: Mapping[str, str],
    bundle: OntologyToolBundle,
    today: date,
    extra: Mapping[str, Any] | None = None,
) -> ContextEnvelope:
    """Return ``state='ok'`` with ``context.source='ontology'``.

    ``graph_context[0]`` = {caller, today, authorized_groups, **extra}; then one row per
    authorized group, sorted: group, title, description, source_status, knowledge, skills,
    operations (policy_id, operation_id, revision, description, scope, max_rows, allowed_tools
    as ``'<toolkit>.<method>'``). ``tool_hint`` names ``bundle.authorized_tool_names`` or states
    that no business tool is available. ``metadata``: tenant, groups, policy_ids, revisions,
    operations, skills, authorized_tools, source_status.

    Args:
        ontology: Merged ontology containing ``governance`` and ``operations``.
        tenant_id: Active tenant identifier recorded in metadata.
        principal: Resolved authenticated principal for the turn.
        policies: Authorized policies keyed by operation id.
        knowledge: Knowledge documents keyed by knowledge id.
        group_titles: Optional display titles keyed by group id.
        skills: Loaded skill bodies keyed by skill name.
        bundle: Turn tool bundle providing ``source_status`` and ``authorized_tool_names``.
        today: Current date serialized as ISO-8601 in ``graph_context[0]``.
        extra: Optional extra keys merged into ``graph_context[0]``; must not use reserved keys.

    Returns:
        ``ContextEnvelope`` with ``state='ok'`` and ``EnrichedContext(source='ontology', ...)``.

    Raises:
        ValueError: When ``extra`` uses a reserved key.
    """
    extra_dict = dict(extra or {})
    reserved = _RESERVED_EXTRA.intersection(extra_dict)
    if reserved:
        raise ValueError(f"extra uses reserved context keys: {sorted(reserved)}")

    governance = ontology.governance
    group_descriptions = governance.groups if governance is not None else {}

    caller: dict[str, Any] = {"tenant": principal.tenant_id, "roles": list(principal.roles)}
    if principal.entity_key is not None:
        caller["entity_key"] = principal.entity_key
    if principal.record is not None:
        caller["record"] = dict(principal.record)
    if principal.login:
        caller["login"] = dict(principal.login)

    groups = sorted({ontology.operations[p.operation_id].group for p in policies.values()})
    group_rows: list[dict[str, Any]] = []
    rendered_skills: set[str] = set()
    for group in groups:
        group_policies = sorted(
            (p for p in policies.values() if ontology.operations[p.operation_id].group == group),
            key=lambda p: p.operation_id,
        )
        group_knowledge = [
            {
                "id": knowledge[knowledge_id].get("id") or knowledge_id,
                "title": knowledge[knowledge_id].get("title"),
                "body": knowledge[knowledge_id].get("body"),
                "source": knowledge[knowledge_id].get("source"),
            }
            for knowledge_id in sorted({kid for policy in group_policies for kid in policy.knowledge_ids})
            if knowledge_id in knowledge
        ]
        group_skill_names = sorted(
            {
                op_skill
                for policy in group_policies
                if (op_skill := ontology.operations[policy.operation_id].skill) is not None
            }
        )
        group_skills = {
            skill_name: skills[skill_name]
            for skill_name in group_skill_names
            if skill_name in skills
        }
        rendered_skills.update(group_skills)

        group_operations = []
        for policy in group_policies:
            operation_def = ontology.operations[policy.operation_id]
            group_operations.append(
                {
                    "policy_id": policy.policy_id,
                    "operation_id": policy.operation_id,
                    "revision": policy.revision,
                    "description": operation_def.description,
                    "scope": {scope_key: list(values) for scope_key, values in policy.scope.items()},
                    "max_rows": policy.max_rows,
                    "allowed_tools": [f"{grant.toolkit}.{grant.method}" for grant in operation_def.tools],
                }
            )

        raw_title = group_titles.get(group)
        title = raw_title if isinstance(raw_title, str) and raw_title.strip() else group
        group_rows.append(
            {
                "group": group,
                "title": title,
                "description": group_descriptions.get(group, ""),
                "source_status": bundle.source_status.get(group, "overview_only"),
                "knowledge": group_knowledge,
                "skills": group_skills,
                "operations": group_operations,
            }
        )

    graph_context: list[dict[str, Any]] = [
        {"caller": caller, "today": today.isoformat(), "authorized_groups": groups, **extra_dict},
        *group_rows,
    ]
    if bundle.authorized_tool_names:
        tool_hint = (
            f"Authorized ontology tools for this request: {', '.join(bundle.authorized_tool_names)}. "
            "Select and invoke only the tools required to answer the user's question, following each "
            "group's skill instructions and policy boundaries."
        )
    else:
        tool_hint = "No business tools are available for this request. Answer strictly from the ontology context."

    sorted_policies = sorted(policies.values(), key=lambda p: p.policy_id)
    metadata: dict[str, Any] = {
        "tenant": tenant_id,
        "groups": groups,
        "policy_ids": [p.policy_id for p in sorted_policies],
        "revisions": {p.policy_id: p.revision for p in sorted_policies},
        "operations": sorted(p.operation_id for p in policies.values()),
        "skills": sorted(rendered_skills),
        "authorized_tools": list(bundle.authorized_tool_names),
        "source_status": dict(bundle.source_status),
    }
    context = EnrichedContext(source="ontology", graph_context=graph_context, tool_hint=tool_hint, metadata=metadata)
    return ContextEnvelope(state="ok", context=context)
