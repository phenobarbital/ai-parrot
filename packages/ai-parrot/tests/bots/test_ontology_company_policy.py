"""Company seed, finance setup and policy execution tests."""

from __future__ import annotations

import json
import shutil
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from parrot.knowledge.ontology.contracts import create_ontology_graph_store
from parrot.knowledge.ontology.sqlite_store import SQLiteOntologyGraphStore
from parrot.knowledge.ontology.tenant import TenantOntologyManager
from parrot.skills.file_registry import SkillFileRegistry
from parrot.tools.dataset_manager import DatasetManager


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
            clarification="Which employee?",
        )
    with pytest.raises(ValidationError):
        models.CompanySelection(
            operation_id=None,
            arguments=models.CompanyArguments(),
            clarification=None,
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
