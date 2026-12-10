"""Company seed, finance setup and policy execution tests."""

from __future__ import annotations

import asyncio
import json
import re
import shutil
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from parrot.auth.exceptions import AuthorizationRequired
from parrot.knowledge.ontology.contracts import create_ontology_graph_store
from parrot.knowledge.ontology.sqlite_store import SQLiteOntologyGraphStore
from parrot.knowledge.ontology.tenant import TenantOntologyManager
from parrot.skills.file_registry import SkillFileRegistry
from parrot.skills.tools import SkillFileToolkit
from parrot.tools.abstract import ToolResult
from parrot.tools.dataset_manager import DatasetManager
from parrot.tools.manager import ToolManager
from parrot.tools.toolkit import AbstractToolkit


def _repo_root() -> Path:
    """Return the repository root derived from this test module."""
    return Path(__file__).resolve().parents[4]


def _assets_dir() -> Path:
    """Return the committed company asset directory without relying on cwd."""
    return _repo_root() / "agents" / "ontology_agent"


def _load_support(monkeypatch: pytest.MonkeyPatch) -> tuple[Any, Any]:
    """Import the task-local support package through the documented agents path."""
    monkeypatch.syspath_prepend(str(_repo_root() / "agents"))
    from ontology_agent_support import bootstrap, models

    return bootstrap, models


def _tenant_context(assets_dir: Path, tenant_id: str = "demo-company") -> Any:
    """Resolve the committed ontology through the production tenant manager."""
    manager = TenantOntologyManager(
        ontology_dir=assets_dir,
        base_file="company.ontology.yaml",
        domains_dir="__no_domains__",
        clients_dir="__no_clients__",
    )
    return manager.resolve(tenant_id)


def test_company_models_and_assets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Cinco modelos strict; cuatro capítulos y skills; relaciones válidas; 0–3 pasos y una política knowledge-only."""
    _bootstrap, models = _load_support(monkeypatch)
    assets_dir = _assets_dir()
    seed = json.loads((assets_dir / "company.seed.json").read_text(encoding="utf-8"))
    context = _tenant_context(assets_dir)

    config = models.CompanyAgentConfig(
        graph_root=tmp_path,
        tenant_id="demo-company",
        mode="demo",
        llm="test:model",
    )
    assert config.tenant_id == "demo-company"
    with pytest.raises(ValidationError):
        models.CompanyAgentConfig(
            graph_root=tmp_path,
            tenant_id="  ",
            mode="demo",
            llm="test:model",
        )
    with pytest.raises(ValidationError):
        models.CompanyArguments(employee_id="employee-1")
    with pytest.raises(ValidationError):
        models.CompanyArguments(start_date=date(2026, 2, 1), end_date=date(2026, 1, 1))
    with pytest.raises(ValidationError):
        models.CompanySelection(
            operation_id="employee_profile",
            arguments=models.CompanyArguments(employee_id="E001"),
            clarification=None,
        )
    with pytest.raises(ValidationError):
        models.CompanySelection(
            decision="operation",
            operation_id="",
            arguments=models.CompanyArguments(),
            clarification=None,
        )
    with pytest.raises(ValidationError):
        models.CompanySelection(
            decision="clarification",
            operation_id=None,
            arguments=models.CompanyArguments(),
            clarification="Which chapter?",
            invented=True,
        )

    policies = [models.CompanyPolicy.model_validate(policy) for policy in seed["policies"]]
    assert all(0 <= len(policy.steps) <= 3 for policy in policies)
    assert any(not policy.steps for policy in policies)
    too_many_steps = {**seed["policies"][1], "steps": seed["policies"][2]["steps"] * 2}
    with pytest.raises(ValidationError):
        models.CompanyPolicy.model_validate(too_many_steps)

    assert set(context.ontology.entities) == {"Chapter", "Policy", "Knowledge", "Source", "Skill", "Employee"}
    assert set(context.ontology.relations) == {"governed_by", "has_knowledge", "uses_source", "requires_skill"}
    assert set(context.ontology.traversal_patterns) == {policy.operation_id for policy in policies}
    assert {chapter["_key"] for chapter in seed["chapters"]} == {"finance", "hr", "labor", "operations"}
    assert {skill["name"] for skill in seed["skills"]} == {
        "finance-analysis",
        "employee-directory",
        "labor-management",
        "jira-operations",
    }
    assert models.__all__ == [
        "CompanyAgentConfig",
        "CompanyArguments",
        "CompanyExecution",
        "CompanyPolicy",
        "CompanySelection",
    ]


@pytest.mark.asyncio
async def test_seed_atomic_visibility(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Validar antes de escribir; mismo checksum idempotente; revisión distinta/seed parcial nunca sirve consultas."""
    bootstrap, _models = _load_support(monkeypatch)
    assets_dir = tmp_path / "assets"
    shutil.copytree(_assets_dir(), assets_dir)
    context = _tenant_context(assets_dir)
    store = create_ontology_graph_store("sqlite", root=tmp_path / "graph")
    assert isinstance(store, SQLiteOntologyGraphStore)

    await bootstrap.bootstrap_company_graph(store, context, assets_dir)
    ready = await store.get_document(context, "bootstrap_state", "company-seed")
    assert ready is not None and ready["ready"] is True
    assert len(await store.get_all_nodes(context, "chapters")) == 4
    await bootstrap.bootstrap_company_graph(store, context, assets_dir)
    assert len(await store.get_all_nodes(context, "policies")) == 9

    registry = SkillFileRegistry(assets_dir / "skills")
    await registry.load()
    assert not registry.rejects
    assert {skill.name for skill in registry.list_skills()} == {
        "finance-analysis",
        "employee-directory",
        "labor-management",
        "jira-operations",
    }

    pattern = context.ontology.traversal_patterns["finance_overview"]
    rows = await store.execute_pattern(
        context,
        pattern,
        {"operation_id": "finance_overview"},
        collection_binds={
            "policies": "policies",
            "governed_by": "governed_by",
            "has_knowledge": "has_knowledge",
            "knowledge": "knowledge",
            "uses_source": "uses_source",
            "sources": "sources",
            "requires_skill": "requires_skill",
            "skills": "skills",
        },
    )
    assert len(rows) == 1
    assert rows[0]["policy_id"] == "policy-finance-overview"
    assert json.loads(rows[0]["knowledge"])["title"] == "Lectura financiera"

    changed = json.loads((assets_dir / "company.seed.json").read_text(encoding="utf-8"))
    changed["revision"] = 2
    for policy in changed["policies"]:
        policy["revision"] = 2
    (assets_dir / "company.seed.json").write_text(json.dumps(changed), encoding="utf-8")
    with pytest.raises(ValueError, match="new database"):
        await bootstrap.bootstrap_company_graph(store, context, assets_dir)
    still_ready = await store.get_document(context, "bootstrap_state", "company-seed")
    assert still_ready is not None and still_ready["revision"] == 1 and still_ready["ready"] is True

    changed_checksum_assets = tmp_path / "changed-checksum-assets"
    shutil.copytree(_assets_dir(), changed_checksum_assets)
    changed_checksum = json.loads((changed_checksum_assets / "company.seed.json").read_text(encoding="utf-8"))
    changed_checksum["knowledge"][0]["body"] += " Contenido revisado."
    (changed_checksum_assets / "company.seed.json").write_text(json.dumps(changed_checksum), encoding="utf-8")
    with pytest.raises(ValueError, match="new database"):
        await bootstrap.bootstrap_company_graph(store, context, changed_checksum_assets)

    changed_context = _tenant_context(changed_checksum_assets)
    await bootstrap.bootstrap_company_graph(store, changed_context, changed_checksum_assets, recreate_stale=True)
    recreated = await store.get_document(changed_context, "bootstrap_state", "company-seed")
    assert recreated is not None and recreated["ready"] is True and recreated["checksum"] != ready["checksum"]
    knowledge = {node["_key"]: node for node in await store.get_all_nodes(changed_context, "knowledge")}
    assert knowledge["finance-guide"]["body"].endswith(" Contenido revisado.")
    assert len(await store.get_all_nodes(changed_context, "policies")) == 9
    await bootstrap.bootstrap_company_graph(store, changed_context, changed_checksum_assets, recreate_stale=True)
    assert (await store.get_document(changed_context, "bootstrap_state", "company-seed")) == recreated

    invalid_assets = tmp_path / "invalid-assets"
    shutil.copytree(_assets_dir(), invalid_assets)
    invalid_seed = json.loads((invalid_assets / "company.seed.json").read_text(encoding="utf-8"))
    invalid_seed["relations"]["uses_source"][0]["_to"] = "sources/missing"
    (invalid_assets / "company.seed.json").write_text(json.dumps(invalid_seed), encoding="utf-8")
    invalid_root = tmp_path / "invalid-graph"
    invalid_store = create_ontology_graph_store("sqlite", root=invalid_root)
    with pytest.raises(ValueError, match="unknown target"):
        await bootstrap.bootstrap_company_graph(invalid_store, _tenant_context(invalid_assets), invalid_assets)
    assert not invalid_root.exists()

    invalid_skill_assets = tmp_path / "invalid-skill-assets"
    shutil.copytree(_assets_dir(), invalid_skill_assets)
    skill_path = invalid_skill_assets / "skills" / "finance-analysis" / "SKILL.md"
    skill_path.write_text(
        skill_path.read_text(encoding="utf-8").replace("triggers: [/finance-analysis]\n", ""),
        encoding="utf-8",
    )
    invalid_skill_root = tmp_path / "invalid-skill-graph"
    invalid_skill_store = create_ontology_graph_store("sqlite", root=invalid_skill_root)
    with pytest.raises(ValueError, match="loadable registry"):
        await bootstrap.bootstrap_company_graph(
            invalid_skill_store,
            _tenant_context(invalid_skill_assets),
            invalid_skill_assets,
        )
    assert not invalid_skill_root.exists()

    partial_root = tmp_path / "partial-graph"
    partial_store = create_ontology_graph_store("sqlite", root=partial_root)
    partial_context = _tenant_context(_assets_dir())
    real_create_edges = partial_store.create_edges

    async def fail_edges(_ctx: Any, _collection: str, _edges: list[dict[str, Any]]) -> int:
        """Simulate interruption after documents but before graph publication."""
        raise RuntimeError("injected edge failure")

    monkeypatch.setattr(partial_store, "create_edges", fail_edges)
    with pytest.raises(RuntimeError, match="injected edge failure"):
        await bootstrap.bootstrap_company_graph(partial_store, partial_context, _assets_dir())
    partial = await partial_store.get_document(partial_context, "bootstrap_state", "company-seed")
    assert partial is not None and partial["ready"] is False
    monkeypatch.setattr(partial_store, "create_edges", real_create_edges)
    await bootstrap.bootstrap_company_graph(partial_store, partial_context, _assets_dir())
    resumed = await partial_store.get_document(partial_context, "bootstrap_state", "company-seed")
    assert resumed is not None and resumed["ready"] is True


@pytest.mark.asyncio
async def test_finance_modes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Demo usa dos DataFrames; connected registra pg con filtro tenant, columnas y no_cache; falta DSN no hace fallback."""
    bootstrap, models = _load_support(monkeypatch)
    demo_manager = DatasetManager(generate_guide=False)
    demo_config = models.CompanyAgentConfig(
        graph_root=tmp_path,
        tenant_id="demo-company",
        mode="demo",
        llm="test:model",
    )
    await bootstrap.configure_finance_datasets(demo_manager, demo_config, _assets_dir())
    assert set(demo_manager._datasets) >= {"finance_actuals", "finance_budget"}
    actuals = demo_manager._datasets["finance_actuals"]._df
    budget = demo_manager._datasets["finance_budget"]._df
    assert actuals is not None and budget is not None
    assert set(actuals["currency"]) == {"EUR", "USD"}
    assert set(actuals["period_start"]) == {"2026-01-01", "2026-02-01"}
    assert demo_manager._datasets["finance_actuals"].metadata["synthetic"] is True

    connected_manager = DatasetManager(generate_guide=False)
    registrations: list[tuple[str, str, dict[str, Any]]] = []

    async def capture_table(name: str, table: str, driver: str, **kwargs: Any) -> str:
        """Capture registration without connecting to PostgreSQL."""
        registrations.append((name, table, {"driver": driver, **kwargs}))
        return name

    monkeypatch.setattr(connected_manager, "add_table_source", capture_table)
    monkeypatch.setenv("COMPANY_FINANCE_DSN", "postgresql://readonly.example/company")
    connected_config = models.CompanyAgentConfig(
        graph_root=tmp_path,
        tenant_id="tenant-42",
        mode="connected",
        llm="test:model",
    )
    await bootstrap.configure_finance_datasets(connected_manager, connected_config, _assets_dir())
    assert [(name, table) for name, table, _kwargs in registrations] == [
        ("finance_actuals", "company_demo.finance_actuals"),
        ("finance_budget", "company_demo.finance_budget"),
    ]
    for _name, _table, kwargs in registrations:
        assert kwargs["driver"] == "pg"
        assert kwargs["permanent_filter"] == {"tenant_id": "tenant-42"}
        assert kwargs["allowed_columns"] == [
            "tenant_id",
            "period_start",
            "account",
            "category",
            "amount",
            "currency",
        ]
        assert kwargs["no_cache"] is True
        assert kwargs["metadata"]["synthetic"] is False

    monkeypatch.delenv("COMPANY_FINANCE_DSN")
    before = len(registrations)
    with pytest.raises(ValueError, match="COMPANY_FINANCE_DSN"):
        await bootstrap.configure_finance_datasets(connected_manager, connected_config, _assets_dir())
    assert len(registrations) == before


def _seed_policy(models: Any, operation_id: str) -> Any:
    """Return one validated committed policy by operation identifier."""
    seed = json.loads((_assets_dir() / "company.seed.json").read_text(encoding="utf-8"))
    payload = next(item for item in seed["policies"] if item["operation_id"] == operation_id)
    return models.CompanyPolicy.model_validate(payload)


async def _policy_executor(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    mode: str = "demo",
) -> tuple[Any, Any]:
    """Build an executor with the real skill registry and request-local assets."""
    _bootstrap, models = _load_support(monkeypatch)
    from ontology_agent_support.policy import CompanyPolicyExecutor

    registry = SkillFileRegistry(_assets_dir() / "skills")
    await registry.load()
    skill_toolkit = SkillFileToolkit(registry)
    config = models.CompanyAgentConfig(
        graph_root=tmp_path / "graph",
        tenant_id="demo-company",
        mode=mode,
        llm="test:model",
    )
    store = SQLiteOntologyGraphStore(root=tmp_path / "graph")
    return CompanyPolicyExecutor(config, store, skill_toolkit, _assets_dir()), models


def _user(user_id: str, *roles: str) -> dict[str, Any]:
    """Build a server-owned user context for executor tests."""
    return {
        "user_id": user_id,
        "tenant_id": "demo-company",
        "roles": list(roles),
        "channel": "test",
    }


def _knowledge() -> list[dict[str, Any]]:
    """Return one graph-shaped knowledge row for dispatcher graph namespaces."""
    return [{"_id": "knowledge/guide", "title": "Verified company guidance"}]


@pytest.mark.asyncio
async def test_preflight_has_zero_business_calls(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Disabled policy, denied user, invalid args, forbidden method/mode or missing skill call no business tool."""
    executor, models = await _policy_executor(tmp_path, monkeypatch)
    calls: list[str] = []

    async def dispatch_spy(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        """Record any business dispatch that escapes preflight."""
        calls.append("dispatch")
        return {}

    monkeypatch.setattr("ontology_agent_support.policy.ToolCallDispatcher.dispatch", dispatch_spy)
    finance = _seed_policy(models, "finance_monthly_summary")
    finance_selection = models.CompanySelection(
        decision="operation",
        operation_id="finance_monthly_summary",
        arguments=models.CompanyArguments(start_date=date(2026, 1, 1), end_date=date(2026, 2, 1)),
        clarification=None,
    )
    disabled = finance.model_copy(update={"enabled": False})
    assert (
        await executor.execute(disabled, finance_selection, _user("user-e001", "finance_reader"), _knowledge())
    ).state == "denied"
    assert (
        await executor.execute(finance, finance_selection, _user("user-e001", "employee"), _knowledge())
    ).state == "denied"

    profile = _seed_policy(models, "employee_profile")
    missing_argument = models.CompanySelection(
        decision="operation",
        operation_id="employee_profile",
        arguments=models.CompanyArguments(),
        clarification=None,
    )
    assert (
        await executor.execute(profile, missing_argument, _user("user-e001", "employee"), _knowledge())
    ).state == "denied"

    forbidden_step = finance.steps[0].model_copy(update={"method": "get_metadata"})
    forbidden = finance.model_copy(update={"steps": [forbidden_step]})
    assert (
        await executor.execute(forbidden, finance_selection, _user("user-e001", "finance_reader"), _knowledge())
    ).state == "denied"
    service_step = finance.steps[0].model_copy(update={"credential_mode": "service_account"})
    service_policy = finance.model_copy(update={"steps": [service_step]})
    assert (
        await executor.execute(service_policy, finance_selection, _user("user-e001", "finance_reader"), _knowledge())
    ).state == "denied"

    async def missing_skill(_name: str) -> ToolResult:
        """Return the real skill-tool failure shape."""
        return ToolResult(status="error", success=False, result=None, error="not found")

    monkeypatch.setattr(executor._skill_toolkit, "load_skill", missing_skill)
    unavailable = await executor.execute(finance, finance_selection, _user("user-e001", "finance_reader"), _knowledge())
    assert unavailable.state == "tool_failed"
    assert calls == []


@pytest.mark.asyncio
async def test_finance_and_labor_results(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Known totals per currency, self/HR/other access and four record kinds retain provenance."""
    executor, models = await _policy_executor(tmp_path, monkeypatch)
    finance_policy = _seed_policy(models, "finance_monthly_summary")
    finance_selection = models.CompanySelection(
        decision="operation",
        operation_id="finance_monthly_summary",
        arguments=models.CompanyArguments(start_date=date(2026, 1, 1), end_date=date(2026, 2, 1)),
        clarification=None,
    )
    finance = await executor.execute(
        finance_policy,
        finance_selection,
        _user("user-e001", "finance_reader"),
        _knowledge(),
    )
    assert finance.state == "ok", finance.error
    finance_result = finance.result["steps"]["finance_actuals"]
    assert finance_result["synthetic"] is True
    totals: dict[tuple[str, str], Decimal] = {}
    for row in finance_result["rows"]:
        key = (row["currency"], row["category"])
        totals[key] = totals.get(key, Decimal("0.00")) + Decimal(row["amount"])
    assert totals == {
        ("EUR", "expense"): Decimal("800.00"),
        ("EUR", "revenue"): Decimal("2200.00"),
        ("USD", "expense"): Decimal("650.00"),
        ("USD", "revenue"): Decimal("1700.00"),
    }

    labor_policy = _seed_policy(models, "labor_records")
    for record_kind in ("contracts", "time_entries", "leave_balances", "absences"):
        selection = models.CompanySelection(
            decision="operation",
            operation_id="labor_records",
            arguments=models.CompanyArguments(
                employee_id="E001",
                record_kind=record_kind,
                start_date=date(2026, 1, 1),
                end_date=date(2026, 12, 31),
            ),
            clarification=None,
        )
        own = await executor.execute(labor_policy, selection, _user("user-e001", "employee"), _knowledge())
        assert own.state == "ok"
        records = own.result["steps"]["labor_records"]
        assert records["record_kind"] == record_kind
        assert records["source"] == "demo_workforce" and records["synthetic"] is True

    other_selection = models.CompanySelection(
        decision="operation",
        operation_id="labor_records",
        arguments=models.CompanyArguments(employee_id="E001", record_kind="contracts"),
        clarification=None,
    )
    hr = await executor.execute(labor_policy, other_selection, _user("user-e002", "hr_reader"), _knowledge())
    denied = await executor.execute(labor_policy, other_selection, _user("user-e003", "employee"), _knowledge())
    assert hr.state == "ok"
    assert denied.state == "denied" and denied.result == {}


@pytest.mark.asyncio
async def test_jira_scope_and_completeness(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Read-only bounded JQL, two pages, complete counts and search→aggregate isolated dataframe."""
    executor, models = await _policy_executor(tmp_path, monkeypatch, mode="connected")
    calls: list[tuple[str, dict[str, Any]]] = []

    class JiraDouble(AbstractToolkit):
        """Exact read-only Jira surface with deterministic complete results."""

        read_tools = frozenset({"jira_search_issues", "jira_count_issues", "jira_aggregate_data"})

        def __init__(self, **kwargs: Any) -> None:
            kwargs.pop("verify_credentials", None)
            super().__init__(**kwargs)
            self._manager: ToolManager | None = None

        def set_tool_manager(self, manager: ToolManager) -> None:
            self._manager = manager

        async def jira_search_issues(
            self,
            jql: str,
            start_at: int = 0,
            max_results: int | None = 100,
            fields: str | None = None,
            expand: str | None = None,
            json_result: bool = True,
            store_as_dataframe: bool = False,
            dataframe_name: str | None = None,
            summary_only: bool = False,
            structured: Any = None,
        ) -> dict[str, Any]:
            kwargs = {
                "jql": jql,
                "start_at": start_at,
                "max_results": max_results,
                "fields": fields,
                "expand": expand,
                "json_result": json_result,
                "store_as_dataframe": store_as_dataframe,
                "dataframe_name": dataframe_name,
                "summary_only": summary_only,
                "structured": structured,
            }
            calls.append(("search", kwargs))
            return {
                "status": "ok",
                "data": {
                    "total": 2,
                    "pagination": {"start_at": 0, "max_results": 100, "returned": 2, "total": 2, "has_more": False},
                    "pages": [0, 1],
                    "dataframe_name": kwargs.get("dataframe_name"),
                },
                "query": kwargs["jql"],
                "message": "",
            }

        async def jira_count_issues(self, jql: str, group_by: list[str] | None = None) -> dict[str, Any]:
            kwargs = {"jql": jql, "group_by": group_by}
            calls.append(("count", kwargs))
            return {"total_count": 2, "fetched_count": 2, "by_status": {"Open": 1, "Done": 1}}

        async def jira_aggregate_data(
            self,
            dataframe_name: str = "jira_issues",
            group_by: list[str] | None = None,
            aggregations: dict[str, str] | None = None,
            sort_by: str | None = None,
            ascending: bool = False,
        ) -> dict[str, Any]:
            kwargs = {
                "dataframe_name": dataframe_name,
                "group_by": group_by,
                "aggregations": aggregations,
                "sort_by": sort_by,
                "ascending": ascending,
            }
            calls.append(("aggregate", kwargs))
            return {"rows": [{"status": "Open", "key": 1}, {"status": "Done", "key": 1}]}

    import parrot_tools.jiratoolkit as jira_module

    monkeypatch.setattr(jira_module, "JiraToolkit", JiraDouble)
    selection = models.CompanySelection(
        decision="operation",
        operation_id="jira_search_aggregate",
        arguments=models.CompanyArguments(
            project="DEMO",
            start_date=date(2026, 1, 1),
            end_date=date(2026, 1, 31),
        ),
        clarification=None,
    )
    aggregate = await executor.execute(
        _seed_policy(models, "jira_search_aggregate"),
        selection,
        _user("user-e003", "operations_reader"),
        _knowledge(),
    )
    assert aggregate.state == "ok"
    assert [name for name, _kwargs in calls] == ["search", "aggregate"]
    search_args = calls[0][1]
    aggregate_args = calls[1][1]
    assert (
        search_args["jql"]
        == "project = 'DEMO' AND updated >= '2026-01-01' AND updated <= '2026-01-31' ORDER BY updated DESC"
    )
    assert search_args["max_results"] == 100
    assert search_args["dataframe_name"].startswith("jira_")
    assert aggregate_args["dataframe_name"] == search_args["dataframe_name"]
    assert aggregate.result["steps"]["jira_page"]["pages"] == [0, 1]

    count_selection = selection.model_copy(update={"operation_id": "jira_count_by_status"})
    count = await executor.execute(
        _seed_policy(models, "jira_count_by_status"),
        count_selection,
        _user("user-e003", "operations_reader"),
        _knowledge(),
    )
    assert count.state == "ok"
    assert count.result["steps"]["jira_counts"]["total_count"] == 2

    out_of_scope = selection.model_copy(
        update={
            "arguments": models.CompanyArguments(
                project="OTHER", start_date=date(2026, 1, 1), end_date=date(2026, 1, 31)
            )
        }
    )
    before = len(calls)
    assert (
        await executor.execute(
            _seed_policy(models, "jira_search_aggregate"),
            out_of_scope,
            _user("user-e003", "operations_reader"),
            _knowledge(),
        )
    ).state == "denied"
    assert len(calls) == before


@pytest.mark.asyncio
async def test_cleanup_concurrency_and_failures(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Concurrent users have distinct managers/dataframes; error, OAuth and cancel stop later steps and clean up."""
    executor, models = await _policy_executor(tmp_path, monkeypatch, mode="connected")
    managers: list[int] = []
    dataframes: list[str] = []
    cleaned: list[int] = []
    aggregate_calls = 0
    entered = 0
    both_entered = asyncio.Event()
    one_entered = asyncio.Event()
    release = asyncio.Event()
    behavior = {"mode": "success"}

    real_cleanup = ToolManager.cleanup_toolkits

    async def cleanup_spy(manager: ToolManager) -> None:
        """Record cleanup while preserving production cleanup behavior."""
        cleaned.append(id(manager))
        await real_cleanup(manager)

    monkeypatch.setattr(ToolManager, "cleanup_toolkits", cleanup_spy)

    class ConcurrentJiraDouble(AbstractToolkit):
        """Jira double with barriers for identity and cancellation checks."""

        read_tools = frozenset({"jira_search_issues", "jira_aggregate_data"})

        def __init__(self, **kwargs: Any) -> None:
            kwargs.pop("verify_credentials", None)
            super().__init__(**kwargs)
            self._manager: ToolManager | None = None

        def set_tool_manager(self, manager: ToolManager) -> None:
            self._manager = manager
            managers.append(id(manager))

        async def jira_search_issues(
            self,
            jql: str,
            start_at: int = 0,
            max_results: int | None = 100,
            fields: str | None = None,
            expand: str | None = None,
            json_result: bool = True,
            store_as_dataframe: bool = False,
            dataframe_name: str | None = None,
            summary_only: bool = False,
            structured: Any = None,
        ) -> dict[str, Any]:
            nonlocal entered
            del start_at, max_results, fields, expand, json_result, summary_only, structured
            dataframes.append(dataframe_name or "")
            if behavior["mode"] == "error":
                return {"status": "error", "data": None, "message": "secret driver detail"}
            if behavior["mode"] == "oauth":
                raise AuthorizationRequired(
                    tool_name="jira_search_issues",
                    message="secret provider detail",
                    auth_url="https://auth.example/authorize?state=opaque",
                    provider="jira",
                    scopes=["read:jira-work"],
                )
            entered += 1
            one_entered.set()
            if entered >= 2:
                both_entered.set()
            await release.wait()
            return {
                "status": "ok",
                "data": {
                    "pagination": {"returned": 1, "total": 1, "has_more": False},
                    "dataframe_name": dataframe_name,
                },
            }

        async def jira_aggregate_data(
            self,
            dataframe_name: str = "jira_issues",
            group_by: list[str] | None = None,
            aggregations: dict[str, str] | None = None,
            sort_by: str | None = None,
            ascending: bool = False,
        ) -> dict[str, Any]:
            nonlocal aggregate_calls
            del group_by, aggregations, sort_by, ascending
            aggregate_calls += 1
            return {"rows": [{"dataframe_name": dataframe_name}]}

    import parrot_tools.jiratoolkit as jira_module

    monkeypatch.setattr(jira_module, "JiraToolkit", ConcurrentJiraDouble)
    policy = _seed_policy(models, "jira_search_aggregate")

    def selection(project: str = "DEMO") -> Any:
        return models.CompanySelection(
            decision="operation",
            operation_id="jira_search_aggregate",
            arguments=models.CompanyArguments(
                project=project,
                start_date=date(2026, 1, 1),
                end_date=date(2026, 1, 31),
            ),
            clarification=None,
        )

    first = asyncio.create_task(
        executor.execute(policy, selection(), _user("user-a", "operations_reader"), _knowledge())
    )
    second = asyncio.create_task(
        executor.execute(policy, selection(), _user("user-b", "operations_reader"), _knowledge())
    )
    await both_entered.wait()
    release.set()
    first_result, second_result = await asyncio.gather(first, second)
    assert first_result.state == second_result.state == "ok"
    assert len(set(managers[:2])) == 2
    assert len(set(dataframes[:2])) == 2
    assert set(managers[:2]) <= set(cleaned)

    behavior["mode"] = "error"
    before_aggregate = aggregate_calls
    failed = await executor.execute(policy, selection(), _user("user-c", "operations_reader"), _knowledge())
    assert failed.state == "tool_failed"
    assert "secret driver detail" not in (failed.error or "")
    assert aggregate_calls == before_aggregate

    behavior["mode"] = "oauth"
    auth_required = await executor.execute(policy, selection(), _user("user-c", "operations_reader"), _knowledge())
    assert auth_required.state == "auth_required"
    assert auth_required.auth_prompt == {
        "provider": "jira",
        "tool_name": "jira_search_issues",
        "scopes": ["read:jira-work"],
        "auth_url": "https://auth.example/authorize?state=opaque",
    }
    assert "secret provider detail" not in (auth_required.error or "")
    assert aggregate_calls == before_aggregate

    behavior["mode"] = "success"
    release.clear()
    entered = 0
    one_entered.clear()
    cancelled = asyncio.create_task(
        executor.execute(policy, selection(), _user("user-d", "operations_reader"), _knowledge())
    )
    await one_entered.wait()
    cancelled.cancel()
    with pytest.raises(asyncio.CancelledError):
        await cancelled
    assert managers[-1] in cleaned


@pytest.mark.asyncio
async def test_setup_is_bounded_by_execution_timeout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A hung connected-mode table registration or skill load times out, calls no business tool and cleans up."""
    executor, models = await _policy_executor(tmp_path, monkeypatch, mode="connected")
    monkeypatch.setattr("ontology_agent_support.policy._EXECUTION_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setenv("COMPANY_FINANCE_DSN", "postgresql://readonly.example/company")
    never = asyncio.Event()
    calls: list[str] = []
    cleaned: list[int] = []

    async def dispatch_spy(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        """Record any business dispatch that escapes a hung setup."""
        calls.append("dispatch")
        return {}

    real_cleanup = ToolManager.cleanup_toolkits

    async def cleanup_spy(manager: ToolManager) -> None:
        """Record cleanup while preserving production cleanup behavior."""
        cleaned.append(id(manager))
        await real_cleanup(manager)

    async def hung_table_source(_self: DatasetManager, *_args: Any, **_kwargs: Any) -> str:
        """Simulate a PostgreSQL registration that never answers."""
        await never.wait()
        return "unreachable"

    monkeypatch.setattr("ontology_agent_support.policy.ToolCallDispatcher.dispatch", dispatch_spy)
    monkeypatch.setattr(ToolManager, "cleanup_toolkits", cleanup_spy)
    monkeypatch.setattr(DatasetManager, "add_table_source", hung_table_source)
    finance = _seed_policy(models, "finance_monthly_summary")
    selection = models.CompanySelection(
        decision="operation",
        operation_id="finance_monthly_summary",
        arguments=models.CompanyArguments(start_date=date(2026, 1, 1), end_date=date(2026, 2, 1)),
        clarification=None,
    )
    user = _user("user-e001", "finance_reader")

    hung_tools = await asyncio.wait_for(executor.execute(finance, selection, user, _knowledge()), timeout=5)
    assert hung_tools.state == "tool_failed"
    assert hung_tools.error == "Company operation timed out."
    assert len(cleaned) == 1

    async def hung_skill(_name: str) -> ToolResult:
        """Simulate a skill registry that never answers."""
        await never.wait()
        return ToolResult(status="error", success=False, result=None, error="unreachable")

    monkeypatch.setattr(executor._skill_toolkit, "load_skill", hung_skill)
    hung_skills = await asyncio.wait_for(executor.execute(finance, selection, user, _knowledge()), timeout=5)
    assert hung_skills.state == "tool_failed"
    assert hung_skills.error == "Company operation timed out."
    assert calls == []
    assert len(cleaned) == 1


@pytest.mark.asyncio
async def test_request_ids_are_random_hex(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every execution gets a fresh UUID4 hex request id, never an object-address-derived one."""
    executor, models = await _policy_executor(tmp_path, monkeypatch)
    request_ids: list[str] = []

    async def dispatch_spy(
        _dispatcher: Any,
        _step: Any,
        _knowledge: list[dict[str, Any]],
        _user_context: dict[str, Any],
        extras: dict[str, Any],
    ) -> dict[str, Any]:
        """Capture the request id handed to business dispatch."""
        request_ids.append(extras["request_id"])
        return {}

    monkeypatch.setattr("ontology_agent_support.policy.ToolCallDispatcher.dispatch", dispatch_spy)
    finance = _seed_policy(models, "finance_monthly_summary")
    selection = models.CompanySelection(
        decision="operation",
        operation_id="finance_monthly_summary",
        arguments=models.CompanyArguments(start_date=date(2026, 1, 1), end_date=date(2026, 2, 1)),
        clarification=None,
    )
    for _ in range(2):
        await executor.execute(finance, selection, _user("user-e001", "finance_reader"), _knowledge())
    assert len(request_ids) == 2
    assert len(set(request_ids)) == 2
    assert all(re.fullmatch(r"[0-9a-f]{32}", request_id) for request_id in request_ids)


def test_arguments_blank_strings_become_none(monkeypatch: pytest.MonkeyPatch) -> None:
    """employee_id="" and start_date="  " -> None; employee_id="employee-1" still fails (AC14)."""
    _bootstrap, models = _load_support(monkeypatch)

    parsed = models.CompanyArguments.model_validate(
        {
            "employee_id": "",
            "department": " ",
            "start_date": "  ",
            "end_date": "\t",
            "project": "",
            "record_kind": "   ",
        }
    )
    assert parsed.employee_id is None
    assert parsed.department is None
    assert parsed.start_date is None
    assert parsed.end_date is None
    assert parsed.project is None
    assert parsed.record_kind is None

    with pytest.raises(ValidationError):
        models.CompanyArguments(employee_id="employee-1")
    with pytest.raises(ValidationError):
        models.CompanyArguments.model_validate({"start_date": "not-a-date"})
    with pytest.raises(ValidationError):
        models.CompanyArguments.model_validate({"invented": "value"})


def test_selection_decision_discriminator(monkeypatch: pytest.MonkeyPatch) -> None:
    """operation + stray clarification -> clarification None; clarification + operation_id -> operation_id None;
    empty named side fails; missing decision fails; extra field fails (AC15)."""
    _bootstrap, models = _load_support(monkeypatch)

    assert list(models.CompanySelection.model_fields)[0] == "decision"

    op_selection = models.CompanySelection(
        decision="operation",
        operation_id="  jira_count_by_status  ",
        arguments=models.CompanyArguments(
            project="DEMO",
            start_date=date(2026, 1, 1),
            end_date=date(2026, 1, 31),
        ),
        clarification="Stray explanation from the model.",
    )
    assert op_selection.decision == "operation"
    assert op_selection.operation_id == "jira_count_by_status"
    assert op_selection.clarification is None

    clar_selection = models.CompanySelection(
        decision="clarification",
        operation_id="jira_count_by_status",
        arguments=models.CompanyArguments(),
        clarification="  Which project and date range?  ",
    )
    assert clar_selection.decision == "clarification"
    assert clar_selection.operation_id is None
    assert clar_selection.clarification == "Which project and date range?"

    for bad_op in (None, "", "   "):
        with pytest.raises(ValidationError):
            models.CompanySelection(
                decision="operation",
                operation_id=bad_op,
                arguments=models.CompanyArguments(),
                clarification="Ignored",
            )

    for bad_clar in (None, "", "   "):
        with pytest.raises(ValidationError):
            models.CompanySelection(
                decision="clarification",
                operation_id="finance_overview",
                arguments=models.CompanyArguments(),
                clarification=bad_clar,
            )

    with pytest.raises(ValidationError):
        models.CompanySelection.model_validate(
            {
                "operation_id": "finance_overview",
                "arguments": {},
                "clarification": None,
            }
        )

    with pytest.raises(ValidationError):
        models.CompanySelection(
            decision="operation",
            operation_id="finance_overview",
            arguments=models.CompanyArguments(),
            invented=True,
        )
