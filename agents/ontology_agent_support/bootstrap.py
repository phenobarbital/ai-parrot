"""Validated immutable seed and request-scoped finance dataset setup."""

from __future__ import annotations

import asyncio
import fcntl
import hashlib
import json
import logging
import os
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from parrot.knowledge.ontology.schema import TenantContext
from parrot.knowledge.ontology.sqlite_store import SQLiteOntologyGraphStore
from parrot.knowledge.ontology.tenant import TenantOntologyManager
from parrot.skills.file_registry import SkillFileRegistry
from parrot.tools.dataset_manager import DatasetManager

from .models import CompanyAgentConfig, CompanyPolicy

_CHAPTERS = {"finance", "hr", "labor", "operations"}
_SKILL_METHODS = {
    "finance-analysis": ("DatasetManager.get_metadata", "DatasetManager.fetch_dataset"),
    "employee-directory": (
        "DemoWorkforceToolkit.employee_profile",
        "DemoWorkforceToolkit.employees_by_department",
    ),
    "labor-management": ("DemoWorkforceToolkit.labor_records",),
    "jira-operations": (
        "JiraToolkit.jira_search_issues",
        "JiraToolkit.jira_count_issues",
        "JiraToolkit.jira_aggregate_data",
    ),
}
_ALLOWED_METHODS = {
    "DatasetManager": {"get_metadata", "fetch_dataset"},
    "DemoWorkforceToolkit": {"employee_profile", "employees_by_department", "labor_records"},
    "JiraToolkit": {"jira_search_issues", "jira_count_issues", "jira_aggregate_data"},
}
_OPERATION_CONTRACTS: dict[str, tuple[str, str, tuple[tuple[str, str], ...], tuple[str, ...]]] = {
    "finance_overview": ("finance", "finance-analysis", (), ()),
    "finance_monthly_summary": (
        "finance",
        "finance-analysis",
        (("DatasetManager", "fetch_dataset"),),
        ("finance_actuals",),
    ),
    "finance_budget_variance": (
        "finance",
        "finance-analysis",
        (("DatasetManager", "fetch_dataset"), ("DatasetManager", "fetch_dataset")),
        ("finance_actuals", "finance_budget"),
    ),
    "employee_profile": (
        "hr",
        "employee-directory",
        (("DemoWorkforceToolkit", "employee_profile"),),
        (),
    ),
    "employees_by_department": (
        "hr",
        "employee-directory",
        (("DemoWorkforceToolkit", "employees_by_department"),),
        (),
    ),
    "labor_records": (
        "labor",
        "labor-management",
        (("DemoWorkforceToolkit", "labor_records"),),
        (),
    ),
    "jira_search": (
        "operations",
        "jira-operations",
        (("JiraToolkit", "jira_search_issues"),),
        (),
    ),
    "jira_count_by_status": (
        "operations",
        "jira-operations",
        (("JiraToolkit", "jira_count_issues"),),
        (),
    ),
    "jira_search_aggregate": (
        "operations",
        "jira-operations",
        (("JiraToolkit", "jira_search_issues"), ("JiraToolkit", "jira_aggregate_data")),
        (),
    ),
}
_FINANCE_COLUMNS = ["tenant_id", "period_start", "account", "category", "amount", "currency"]
_STATE_COLLECTION = "bootstrap_state"
_STATE_KEY = "company-seed"
_LOGGER = logging.getLogger(__name__)


class _Chapter(BaseModel):
    """Validated chapter seed document."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    key: str = Field(alias="_key")
    title: str


class _Knowledge(BaseModel):
    """Validated human-knowledge seed document."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    key: str = Field(alias="_key")
    title: str
    body: str
    source: str


class _Source(BaseModel):
    """Validated bounded business-source seed document."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    key: str = Field(alias="_key")
    title: str
    kind: Literal["dataset", "workforce", "jira"]
    datasets: list[str] = Field(default_factory=list)
    projects: list[str] = Field(default_factory=list)
    synthetic: bool


class _Skill(BaseModel):
    """Validated local skill reference."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    key: str = Field(alias="_key")
    name: str
    path: str


class _Employee(BaseModel):
    """Minimal fictional identity used only for authorization mapping."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    key: str = Field(alias="_key", pattern=r"^E[0-9]{3}$")
    user_id: str
    name: str
    department: str
    roles: list[str]


class _SeedEdge(BaseModel):
    """Validated relation endpoint pair."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    source: str = Field(alias="_from")
    target: str = Field(alias="_to")
    kind: str


class _SeedRelations(BaseModel):
    """All relation collections in the immutable company seed."""

    model_config = ConfigDict(extra="forbid")

    governed_by: list[_SeedEdge]
    has_knowledge: list[_SeedEdge]
    uses_source: list[_SeedEdge]
    requires_skill: list[_SeedEdge]


class _CompanySeed(BaseModel):
    """Complete company graph seed validated before the first store write."""

    model_config = ConfigDict(extra="forbid")

    revision: int = Field(ge=1)
    chapters: list[_Chapter]
    knowledge: list[_Knowledge]
    policies: list[CompanyPolicy]
    sources: list[_Source]
    skills: list[_Skill]
    employees: list[_Employee]
    relations: _SeedRelations


class _FinanceRow(BaseModel):
    """One exact synthetic finance record."""

    model_config = ConfigDict(extra="forbid")

    tenant_id: str
    period_start: date
    account: str
    category: Literal["revenue", "expense"]
    amount: str
    currency: Literal["EUR", "USD"]

    @field_validator("amount")
    @classmethod
    def _validate_amount(cls, value: str) -> str:
        """Require a non-negative two-decimal amount encoded as a string."""
        try:
            amount = Decimal(value)
        except InvalidOperation as exc:
            raise ValueError("amount must be a decimal string") from exc
        if amount < 0 or amount.as_tuple().exponent != -2:
            raise ValueError("amount must be non-negative with exactly two decimal places")
        return value


class _FinanceFixture(BaseModel):
    """Synthetic actual and budget rows with independently checked totals."""

    model_config = ConfigDict(extra="forbid")

    synthetic: Literal[True]
    finance_actuals: list[_FinanceRow]
    finance_budget: list[_FinanceRow]
    expected_totals: dict[str, dict[str, dict[str, str]]]

    @model_validator(mode="after")
    def _validate_coverage_and_totals(self) -> "_FinanceFixture":
        """Require two periods, two currencies, both categories and exact totals."""
        groups = {"actuals": self.finance_actuals, "budget": self.finance_budget}
        for group_name, rows in groups.items():
            periods = {row.period_start.isoformat() for row in rows}
            currencies = {row.currency for row in rows}
            categories = {row.category for row in rows}
            if periods != {"2026-01-01", "2026-02-01"}:
                raise ValueError(f"{group_name} must contain January and February 2026")
            if currencies != {"EUR", "USD"} or categories != {"revenue", "expense"}:
                raise ValueError(f"{group_name} must contain EUR/USD revenue and expense rows")
            totals: dict[str, dict[str, Decimal]] = {
                currency: {category: Decimal("0.00") for category in categories} for currency in currencies
            }
            for row in rows:
                if row.tenant_id != "demo-company":
                    raise ValueError("synthetic finance rows must belong to demo-company")
                totals[row.currency][row.category] += Decimal(row.amount)
            expected = self.expected_totals.get(group_name)
            if expected is None:
                raise ValueError(f"missing expected totals for {group_name}")
            normalized = {
                currency: {category: f"{amount:.2f}" for category, amount in values.items()}
                for currency, values in totals.items()
            }
            if normalized != expected:
                raise ValueError(f"expected totals do not match {group_name} rows")
        return self


def _asset_path(assets_dir: Path, relative_path: str) -> Path:
    """Resolve one required asset beneath ``assets_dir`` without using cwd."""
    root = assets_dir.resolve()
    path = (root / relative_path).resolve()
    if path != root and root not in path.parents:
        raise ValueError(f"asset path {relative_path!r} escapes assets_dir")
    return path


async def _read_text(path: Path) -> str:
    """Read a small committed asset without blocking the event loop."""
    return await asyncio.to_thread(path.read_text, encoding="utf-8")


def _load_ontology(assets_dir: Path, tenant_id: str) -> Any:
    """Load the ontology through the verified repository parser/manager path."""
    manager = TenantOntologyManager(
        ontology_dir=assets_dir,
        base_file="company.ontology.yaml",
        domains_dir="__no_domains__",
        clients_dir="__no_clients__",
    )
    return manager.resolve(tenant_id).ontology


def _require_unique(values: list[str], label: str) -> set[str]:
    """Return unique values or reject duplicate persisted identifiers."""
    unique = set(values)
    if len(unique) != len(values):
        raise ValueError(f"{label} contains duplicate identifiers")
    return unique


def _validate_skill_text(name: str, text: str) -> None:
    """Validate skill identity, exact method names and prohibited claims."""
    if not text.startswith("---\n") or f"\nname: {name}\n" not in text:
        raise ValueError(f"skill {name!r} has invalid frontmatter")
    for method in _SKILL_METHODS[name]:
        if method not in text:
            raise ValueError(f"skill {name!r} does not document {method}")
    unfinished_markers = ("FILL" + " IN", "TO" + "DO")
    if any(marker in text for marker in unfinished_markers):
        raise ValueError(f"skill {name!r} contains an unfinished marker")
    if name == "jira-operations" and "fetch_all" in text:
        raise ValueError("jira-operations must not advertise unsupported fetch_all")
    if "esta skill no concede acceso" not in text.lower():
        raise ValueError(f"skill {name!r} must state that policy authorization prevails")


def _validate_policy_authorization(policy: CompanyPolicy) -> None:
    """Require the initial fail-closed role/self authorization matrix."""
    rules = {(rule.rule, rule.role) for rule in policy.authorization.rules}
    expected = {
        "finance": {("has_role", "finance_reader")},
        "operations": {("has_role", "operations_reader")},
        "hr": {("has_role", "employee"), ("has_role", "hr_reader")},
        "labor": {("target_is_self", None), ("has_role", "hr_reader")},
    }[policy.chapter]
    if not policy.authorization.default_deny or rules != expected:
        raise ValueError(f"policy {policy.policy_id!r} has an invalid authorization matrix")


def _validate_step_parameters(policy: CompanyPolicy) -> None:
    """Reject free-form or cross-operation templates before they reach a tool."""
    allowed_placeholders = (
        "{{ extras.arguments.employee_id }}",
        "{{ extras.arguments.department }}",
        "{{ extras.arguments.start_date }}",
        "{{ extras.arguments.end_date }}",
        "{{ extras.arguments.project }}",
        "{{ extras.arguments.record_kind }}",
        "{{ extras.request_id }}",
    )
    for step in policy.steps:
        serialized = json.dumps(step.parameters, sort_keys=True)
        remaining = serialized
        for placeholder in allowed_placeholders:
            remaining = remaining.replace(placeholder, "")
        if "{{" in remaining or "}}" in remaining:
            raise ValueError(f"policy {policy.policy_id!r} contains an unapproved template namespace")

        if step.toolkit == "DatasetManager":
            name = step.parameters.get("name")
            sql = step.parameters.get("sql")
            if name not in policy.dataset_names or not isinstance(sql, str):
                raise ValueError(f"policy {policy.policy_id!r} has an invalid dataset step")
            lowered = sql.lower()
            if (
                not lowered.startswith("select ")
                or f"company_demo.{name}" not in lowered
                or "group by period_start, currency, category" not in lowered
                or "limit 1000" not in lowered
                or any(token in lowered for token in (";", "--", "/*", " drop ", " delete ", " update ", " insert "))
            ):
                raise ValueError(f"policy {policy.policy_id!r} has an unsafe finance SQL template")
        elif step.toolkit == "DemoWorkforceToolkit":
            expected_keys = {
                "employee_profile": {"employee_id"},
                "employees_by_department": {"department"},
                "labor_records": {"employee_id", "record_kind", "start_date", "end_date"},
            }[step.method]
            if set(step.parameters) != expected_keys:
                raise ValueError(f"policy {policy.policy_id!r} has invalid workforce parameters")
        elif step.toolkit == "JiraToolkit":
            if step.method in {"jira_search_issues", "jira_count_issues"}:
                jql = step.parameters.get("jql")
                if not isinstance(jql, str) or not jql.startswith("project = '{{ extras.arguments.project }}'"):
                    raise ValueError(f"policy {policy.policy_id!r} has an unbounded Jira project")
                lowered = jql.lower()
                if "updated >=" not in lowered or "updated <=" not in lowered or ";" in jql:
                    raise ValueError(f"policy {policy.policy_id!r} has an unsafe Jira window")
            if step.method == "jira_search_issues":
                max_results = step.parameters.get("max_results")
                if isinstance(max_results, bool) or not isinstance(max_results, int) or max_results > policy.max_rows:
                    raise ValueError(f"policy {policy.policy_id!r} exceeds its Jira row limit")
            if (
                step.method == "jira_aggregate_data"
                and step.parameters.get("dataframe_name") != "jira_{{ extras.request_id }}"
            ):
                raise ValueError(f"policy {policy.policy_id!r} does not isolate its Jira dataframe")


def _validate_seed(seed: _CompanySeed, ontology: Any, skill_texts: dict[str, str]) -> None:
    """Cross-check every graph, policy, ontology and skill reference."""
    chapter_ids = _require_unique([chapter.key for chapter in seed.chapters], "chapters")
    knowledge_ids = _require_unique([item.key for item in seed.knowledge], "knowledge")
    policy_ids = _require_unique([policy.policy_id for policy in seed.policies], "policies")
    source_ids = _require_unique([source.key for source in seed.sources], "sources")
    skill_ids = _require_unique([skill.key for skill in seed.skills], "skills")
    employee_ids = _require_unique([employee.key for employee in seed.employees], "employees")
    operation_ids = _require_unique([policy.operation_id for policy in seed.policies], "operations")

    if chapter_ids != _CHAPTERS:
        raise ValueError("seed must contain exactly finance, hr, labor and operations chapters")
    if skill_ids != set(_SKILL_METHODS) or set(skill_texts) != skill_ids:
        raise ValueError("seed and assets must contain exactly the four declared skills")
    if not employee_ids:
        raise ValueError("seed must contain minimal fictional employees")
    if not any(not policy.steps for policy in seed.policies):
        raise ValueError("seed must contain a zero-step knowledge-only policy")

    for skill in seed.skills:
        expected_path = f"skills/{skill.name}/SKILL.md"
        if skill.key != skill.name or skill.path != expected_path:
            raise ValueError(f"skill reference {skill.key!r} is inconsistent")

    allowed_documents = {
        "Chapter": {f"chapters/{value}" for value in chapter_ids},
        "Policy": {f"policies/{value}" for value in policy_ids},
        "Knowledge": {f"knowledge/{value}" for value in knowledge_ids},
        "Source": {f"sources/{value}" for value in source_ids},
        "Skill": {f"skills/{value}" for value in skill_ids},
        "Employee": {f"employees/{value}" for value in employee_ids},
    }
    relation_sets: dict[str, set[tuple[str, str]]] = {}
    for relation_name in ("governed_by", "has_knowledge", "uses_source", "requires_skill"):
        relation = ontology.relations.get(relation_name)
        if relation is None:
            raise ValueError(f"ontology is missing relation {relation_name!r}")
        edges = getattr(seed.relations, relation_name)
        pairs = {(edge.source, edge.target) for edge in edges}
        if len(pairs) != len(edges):
            raise ValueError(f"relation {relation_name!r} contains duplicate edges")
        for edge in edges:
            if edge.kind != relation_name:
                raise ValueError(f"relation {relation_name!r} contains a mismatched kind")
            if edge.source not in allowed_documents[relation.from_entity]:
                raise ValueError(f"relation {relation_name!r} has an unknown source {edge.source!r}")
            if edge.target not in allowed_documents[relation.to_entity]:
                raise ValueError(f"relation {relation_name!r} has an unknown target {edge.target!r}")
        relation_sets[relation_name] = pairs

    source_by_key = {source.key: source for source in seed.sources}
    for policy in seed.policies:
        _validate_policy_authorization(policy)
        contract = _OPERATION_CONTRACTS.get(policy.operation_id)
        if contract is None:
            raise ValueError(f"policy {policy.policy_id!r} uses an unknown operation")
        expected_chapter, expected_skill, expected_steps, expected_datasets = contract
        actual_steps = tuple((step.toolkit, step.method) for step in policy.steps)
        if (
            policy.chapter != expected_chapter
            or policy.skill_names != [expected_skill]
            or actual_steps != expected_steps
            or tuple(policy.dataset_names) != expected_datasets
            or policy.revision != seed.revision
        ):
            raise ValueError(f"policy {policy.policy_id!r} does not match its operation contract")
        if not policy.enabled:
            raise ValueError(f"initial policy {policy.policy_id!r} must be enabled")
        if not policy.knowledge_ids or not set(policy.knowledge_ids) <= knowledge_ids:
            raise ValueError(f"policy {policy.policy_id!r} has invalid knowledge references")
        if not set(policy.skill_names) <= skill_ids:
            raise ValueError(f"policy {policy.policy_id!r} has invalid skill references")
        if any(step.credential_mode != "requesting_user" for step in policy.steps):
            raise ValueError(f"policy {policy.policy_id!r} must use requesting_user credentials")
        for step in policy.steps:
            if step.method not in _ALLOWED_METHODS.get(step.toolkit, set()):
                raise ValueError(f"policy {policy.policy_id!r} contains a forbidden tool method")
            if "fetch_all" in step.parameters:
                raise ValueError(f"policy {policy.policy_id!r} contains unsupported fetch_all")
        _validate_step_parameters(policy)

        policy_ref = f"policies/{policy.policy_id}"
        chapter_ref = f"chapters/{policy.chapter}"
        if (chapter_ref, policy_ref) not in relation_sets["governed_by"]:
            raise ValueError(f"policy {policy.policy_id!r} is not governed by its chapter")
        for knowledge_id in policy.knowledge_ids:
            if (chapter_ref, f"knowledge/{knowledge_id}") not in relation_sets["has_knowledge"]:
                raise ValueError(f"policy {policy.policy_id!r} has unlinked knowledge")
        for skill_name in policy.skill_names:
            if (policy_ref, f"skills/{skill_name}") not in relation_sets["requires_skill"]:
                raise ValueError(f"policy {policy.policy_id!r} has an unlinked skill")

        if policy.dataset_names:
            if not set(policy.dataset_names) <= {"finance_actuals", "finance_budget"}:
                raise ValueError(f"policy {policy.policy_id!r} has an invalid dataset")
            expected_source = "finance-datasets"
        elif policy.projects:
            expected_source = "jira"
            if not set(policy.projects) <= set(source_by_key[expected_source].projects):
                raise ValueError(f"policy {policy.policy_id!r} has a project outside its source")
        elif policy.chapter in {"hr", "labor"}:
            expected_source = "demo-workforce"
        else:
            expected_source = None
        if (
            expected_source is not None
            and (policy_ref, f"sources/{expected_source}") not in relation_sets["uses_source"]
        ):
            raise ValueError(f"policy {policy.policy_id!r} has no coherent source relation")

    if set(ontology.traversal_patterns) != operation_ids:
        raise ValueError("ontology must declare one traversal pattern per seeded operation")
    trigger_tokens: list[str] = []
    for operation_id, pattern in ontology.traversal_patterns.items():
        if pattern.query_template != "" or not pattern.query_templates.get("sqlite"):
            raise ValueError(f"pattern {operation_id!r} must declare an explicit SQLite query")
        if pattern.post_action != "tool_call" or pattern.tool_call is not None:
            raise ValueError(f"pattern {operation_id!r} must defer tool construction to the graph policy")
        if len(pattern.trigger_intents) != 1:
            raise ValueError(f"pattern {operation_id!r} must use one internal trigger token")
        token = pattern.trigger_intents[0]
        if not token.startswith("__company_op_") or not token.endswith("__"):
            raise ValueError(f"pattern {operation_id!r} has an invalid internal trigger token")
        trigger_tokens.append(token)
    _require_unique(trigger_tokens, "traversal trigger tokens")


def _validate_context_ontology(ctx: TenantContext, ontology: Any) -> None:
    """Ensure the runtime context carries the same required company schema."""
    for name in ontology.entities:
        if name not in ctx.ontology.entities:
            raise ValueError(f"tenant context is missing ontology entity {name!r}")
    for name in ontology.relations:
        if name not in ctx.ontology.relations:
            raise ValueError(f"tenant context is missing ontology relation {name!r}")
    for name in ontology.traversal_patterns:
        if name not in ctx.ontology.traversal_patterns:
            raise ValueError(f"tenant context is missing traversal pattern {name!r}")


def _validate_schema_sql(schema_sql: str, fixture: _FinanceFixture) -> None:
    """Check that administrative SQL is explicit and matches every fixture row."""
    required = (
        "CREATE SCHEMA IF NOT EXISTS company_demo",
        "CREATE TABLE IF NOT EXISTS company_demo.finance_actuals",
        "CREATE TABLE IF NOT EXISTS company_demo.finance_budget",
        "readonly",
    )
    if any(fragment not in schema_sql for fragment in required):
        raise ValueError("finance.schema.sql is incomplete")
    for table_name, rows in (("finance_actuals", fixture.finance_actuals), ("finance_budget", fixture.finance_budget)):
        if f"INSERT INTO company_demo.{table_name}" not in schema_sql:
            raise ValueError(f"finance.schema.sql is missing rows for {table_name}")
        for row in rows:
            values = (
                f"('{row.tenant_id}', '{row.period_start.isoformat()}', '{row.account}', "
                f"'{row.category}', {row.amount}, '{row.currency}')"
            )
            if values not in schema_sql:
                raise ValueError(f"finance.schema.sql does not match fixture row {values}")


def _asset_checksum(
    seed: _CompanySeed,
    finance: _FinanceFixture,
    ontology: Any,
    skill_texts: dict[str, str],
    schema_sql: str,
) -> str:
    """Return a stable semantic checksum without runtime marker fields."""
    payload = {
        "seed": seed.model_dump(mode="json", by_alias=True),
        "finance": finance.model_dump(mode="json"),
        "ontology": ontology.model_dump(mode="json", exclude={"layers", "merge_timestamp"}),
        "skills": {name: "\n".join(line.rstrip() for line in text.splitlines()) for name, text in skill_texts.items()},
        "schema_sql": " ".join(schema_sql.split()),
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


async def _validated_assets(
    ctx: TenantContext,
    assets_dir: Path,
) -> tuple[_CompanySeed, _FinanceFixture, Any, dict[str, str], str, str]:
    """Read and validate the complete committed asset set before any write."""
    seed_path = _asset_path(assets_dir, "company.seed.json")
    finance_path = _asset_path(assets_dir, "finance.fixture.json")
    schema_path = _asset_path(assets_dir, "finance.schema.sql")
    skill_paths = {name: _asset_path(assets_dir, f"skills/{name}/SKILL.md") for name in _SKILL_METHODS}
    seed_text, finance_text, schema_sql, skill_values = await asyncio.gather(
        _read_text(seed_path),
        _read_text(finance_path),
        _read_text(schema_path),
        asyncio.gather(*(_read_text(path) for path in skill_paths.values())),
    )
    seed = _CompanySeed.model_validate_json(seed_text)
    finance = _FinanceFixture.model_validate_json(finance_text)
    skill_texts = dict(zip(skill_paths, skill_values, strict=True))
    for name, text in skill_texts.items():
        _validate_skill_text(name, text)
    skill_registry = SkillFileRegistry(assets_dir / "skills")
    await skill_registry.load()
    loaded_skills = {skill.name for skill in skill_registry.list_skills()}
    if skill_registry.rejects or loaded_skills != set(_SKILL_METHODS):
        raise ValueError("company skills are not a complete loadable registry")
    ontology = await asyncio.to_thread(_load_ontology, assets_dir, ctx.tenant_id)
    _validate_seed(seed, ontology, skill_texts)
    _validate_context_ontology(ctx, ontology)
    _validate_schema_sql(schema_sql, finance)
    checksum = _asset_checksum(seed, finance, ontology, skill_texts, schema_sql)
    return seed, finance, ontology, skill_texts, schema_sql, checksum


class _StaleSeedError(ValueError):
    """The tenant database was seeded from a different revision or checksum."""


def _lock_seed(lock_path: Path) -> int:
    """Take the exclusive cross-process seed lock and return its descriptor."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
    except BaseException:
        os.close(descriptor)
        raise
    return descriptor


def _remove_tenant_database(path: Path) -> None:
    """Delete a tenant database file together with its WAL sidecars."""
    for candidate in (path, path.with_name(f"{path.name}-wal"), path.with_name(f"{path.name}-shm")):
        candidate.unlink(missing_ok=True)


async def bootstrap_company_graph(
    store: SQLiteOntologyGraphStore,
    ctx: TenantContext,
    assets_dir: Path,
    *,
    recreate_stale: bool = False,
) -> None:
    """Validate and seed by checksum, publishing the ready marker last.

    A failed seed remains marked ``ready=False`` and cannot be mistaken for a
    usable graph. Replaying the same checksum resumes idempotently; changing
    either revision or checksum requires a new tenant database.

    Args:
        store: SQLite graph store that owns the tenant database.
        ctx: Tenant context resolved from the company ontology.
        assets_dir: Directory holding the committed seed assets.
        recreate_stale: When true, a database seeded from another revision or
            checksum is deleted and seeded again instead of raising. Only for
            databases that hold nothing but the committed seed (demo mode).

    Raises:
        ValueError: If the assets are invalid, or the database was seeded from
            another revision or checksum and ``recreate_stale`` is false.
    """
    seed, _finance, ontology, _skills, _schema_sql, checksum = await _validated_assets(ctx, assets_dir)
    if not recreate_stale:
        await _seed_company_graph(store, ctx, seed, ontology, checksum)
        return

    # The store exposes no drop-tenant operation; it opens one connection per
    # call, so the file can be replaced between calls. The lock keeps two
    # server workers from recreating the same file at once.
    database_path = store._tenant_path(ctx)
    descriptor = await asyncio.to_thread(_lock_seed, database_path.with_name(f"{database_path.name}.seed.lock"))
    try:
        try:
            await _seed_company_graph(store, ctx, seed, ontology, checksum)
        except _StaleSeedError:
            _LOGGER.warning(
                "Company seed changed for tenant %r; recreating the demo graph database %s",
                ctx.tenant_id,
                database_path,
            )
            await asyncio.to_thread(_remove_tenant_database, database_path)
            await _seed_company_graph(store, ctx, seed, ontology, checksum)
    finally:
        await asyncio.to_thread(os.close, descriptor)


async def _seed_company_graph(
    store: SQLiteOntologyGraphStore,
    ctx: TenantContext,
    seed: _CompanySeed,
    ontology: Any,
    checksum: str,
) -> None:
    """Write the validated seed, or return early when it is already published."""
    await store.initialize_tenant(ctx)
    await store.ensure_collection(ctx, _STATE_COLLECTION)
    state = await store.get_document(ctx, _STATE_COLLECTION, _STATE_KEY)
    if state is not None:
        if state.get("revision") != seed.revision or state.get("checksum") != checksum:
            raise _StaleSeedError("company seed revision or checksum changed; stop the agent and use a new database")
        if state.get("ready") is True:
            return
    else:
        await store.upsert_document(
            ctx,
            _STATE_COLLECTION,
            {"_key": _STATE_KEY, "revision": seed.revision, "checksum": checksum, "ready": False},
        )

    for entity in ontology.entities.values():
        if not entity.collection:
            raise ValueError("company ontology entities must declare collections")
        await store.ensure_collection(ctx, entity.collection)
    for relation in ontology.relations.values():
        await store.ensure_collection(ctx, relation.edge_collection, edge=True)

    document_batches: tuple[tuple[str, list[dict[str, Any]], str], ...] = (
        ("chapters", [item.model_dump(by_alias=True) for item in seed.chapters], "_key"),
        ("knowledge", [item.model_dump(by_alias=True) for item in seed.knowledge], "_key"),
        ("policies", [item.model_dump(mode="json") for item in seed.policies], "policy_id"),
        ("sources", [item.model_dump(by_alias=True) for item in seed.sources], "_key"),
        ("skills", [item.model_dump(by_alias=True) for item in seed.skills], "_key"),
        ("employees", [item.model_dump(by_alias=True) for item in seed.employees], "_key"),
    )
    for collection, documents, key_field in document_batches:
        await store.upsert_nodes(ctx, collection, documents, key_field)

    for relation_name in ("governed_by", "has_knowledge", "uses_source", "requires_skill"):
        edges = [edge.model_dump(by_alias=True) for edge in getattr(seed.relations, relation_name)]
        await store.create_edges(ctx, relation_name, edges)

    await store.upsert_document(
        ctx,
        _STATE_COLLECTION,
        {"_key": _STATE_KEY, "revision": seed.revision, "checksum": checksum, "ready": True},
    )


async def configure_finance_datasets(
    manager: DatasetManager,
    config: CompanyAgentConfig,
    assets_dir: Path,
) -> None:
    """Register synthetic frames or tenant-filtered read-only PostgreSQL tables."""
    if config.mode == "demo":
        fixture_text = await _read_text(_asset_path(assets_dir, "finance.fixture.json"))
        fixture = _FinanceFixture.model_validate_json(fixture_text)
        metadata = {
            "synthetic": True,
            "source": "finance.fixture.json",
            "tenant_id": config.tenant_id,
            "expected_totals": fixture.expected_totals,
        }
        manager.add_dataframe(
            "finance_actuals",
            pd.DataFrame([row.model_dump(mode="json") for row in fixture.finance_actuals], columns=_FINANCE_COLUMNS),
            description="Synthetic monthly finance actuals grouped by currency.",
            metadata={**metadata, "kind": "actuals"},
            usage_guidance={"do": ["Aggregate by period and currency"], "dont": ["Combine currencies"]},
        )
        manager.add_dataframe(
            "finance_budget",
            pd.DataFrame([row.model_dump(mode="json") for row in fixture.finance_budget], columns=_FINANCE_COLUMNS),
            description="Synthetic monthly finance budget grouped by currency.",
            metadata={**metadata, "kind": "budget"},
            usage_guidance={"do": ["Compare with actuals by period and currency"], "dont": ["Combine currencies"]},
        )
        return

    dsn = os.getenv("COMPANY_FINANCE_DSN", "").strip()
    if not dsn:
        raise ValueError("COMPANY_FINANCE_DSN is required in connected mode")
    common = {
        "driver": "pg",
        "dsn": dsn,
        "strict_schema": True,
        "permanent_filter": {"tenant_id": config.tenant_id},
        "allowed_columns": _FINANCE_COLUMNS,
        "no_cache": True,
        "metadata": {"synthetic": False, "tenant_id": config.tenant_id},
        "usage_guidance": {"do": ["Aggregate by period and currency"], "dont": ["Combine currencies"]},
    }
    await manager.add_table_source(
        "finance_actuals",
        "company_demo.finance_actuals",
        description="Read-only connected finance actuals.",
        **common,
    )
    await manager.add_table_source(
        "finance_budget",
        "company_demo.finance_budget",
        description="Read-only connected finance budget.",
        **common,
    )


__all__ = ["bootstrap_company_graph", "configure_finance_datasets"]
