"""Company ontology agent identity, ontology-scoped tool exposure, policy guardrails, and isolation tests."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import shutil
import sys
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Iterator
from unittest.mock import AsyncMock, MagicMock

import pandas as pd
import pytest
import yaml

from parrot.clients.base import AbstractClient
from parrot.knowledge.ontology.schema import ContextEnvelope
from parrot.models import AIMessage
from parrot.models.responses import CompletionUsage
from parrot.registry.capabilities.models import RoutingType
from parrot.tools.ambient_context import _ambient, bind_ambient_permission_context
from parrot.tools.dataset_manager import DatasetManager


def _repo_root() -> Path:
    """Return the repository root derived from this test module."""
    return Path(__file__).resolve().parents[4]


def _assets_dir() -> Path:
    """Return the committed company asset directory without relying on cwd."""
    return _repo_root() / "agents" / "ontology_agent"


def _load_agent_module(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Import the example from its declared repository path without relying on cwd."""
    import parrot.conf as conf

    root = _repo_root()
    monkeypatch.setattr(conf, "AGENTS_DIR", root / "agents")
    monkeypatch.syspath_prepend(str(root / "agents"))
    module_name = "_test_company_ontology_agent"
    existing = sys.modules.get(module_name)
    if existing is not None:
        return existing
    spec = importlib.util.spec_from_file_location(module_name, root / "agents" / "ontology_agent.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("could not load agents/ontology_agent.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


@contextmanager
def _bound_context(permission_context: Any) -> Iterator[None]:
    """Bind an ambient permission context for one block and restore the prior value."""
    previous = _ambient.get()
    bind_ambient_permission_context(permission_context)
    try:
        yield
    finally:
        _ambient.set(previous)


class _StubOntologyClient(AbstractClient):
    """Offline client that captures ``ask`` and ``ask_stream`` kwargs (including ``tools`` and ``use_tools``)."""

    client_type = "company-test"
    supported_models = ["stub"]
    supports_enforced_request_tools = True

    def __init__(self) -> None:
        """Initialize an offline client with inspectable ``ask`` and ``ask_stream`` calls."""
        super().__init__(model="stub")
        self.ask_calls: list[dict[str, Any]] = []
        self.stream_calls: list[dict[str, Any]] = []
        self.on_ask: Any = None

    async def get_client(self) -> "_StubOntologyClient":
        """Return this in-process client."""
        return self

    async def ask(self, prompt: str, **kwargs: Any) -> AIMessage:
        """Record call kwargs and optionally invoke a test hook before returning a deterministic AIMessage."""
        record = {"prompt": prompt, **kwargs}
        self.ask_calls.append(record)
        if self.on_ask is not None:
            await self.on_ask(record)
        return AIMessage(
            input=prompt,
            output="ok",
            response="ok",
            model="stub",
            provider="stub",
            usage=CompletionUsage(),
        )

    async def ask_stream(self, prompt: str, **kwargs: Any) -> Any:
        """Record stream call kwargs and yield one deterministic synthesis chunk."""
        self.stream_calls.append({"prompt": prompt, **kwargs})
        yield "ok"

    async def resume(self, session_id: str, user_input: str, state: Any) -> Any:
        """Return a deterministic resumed synthesis value."""
        return "ok"

    async def invoke(self, prompt: str, **kwargs: Any) -> Any:
        """Satisfy the abstract structured-invocation contract."""
        return {"prompt": prompt, **kwargs}

    async def close(self) -> None:
        """Close no external resources."""


def _principal(
    user_id: str = "employee-1",
    *roles: str,
    tenant_id: str = "demo-company",
    channel: str = "test",
) -> dict[str, Any]:
    """Build the trusted ambient projection accepted by the example agent."""
    return {
        "user_id": user_id,
        "tenant_id": tenant_id,
        "roles": list(roles),
        "channel": channel,
    }


def _use_offline_jira(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the real Jira tool surface while never building a client that talks to a server."""
    from parrot_tools import jiratoolkit

    class _OfflineJira(jiratoolkit.JiraToolkit):
        def __init__(self, **kwargs: Any) -> None:
            super().__init__(server_url="https://jira.invalid", auth_type="token_auth", token="offline", **kwargs)

        def _set_jira_client(self) -> None:
            self.jira = MagicMock()

    monkeypatch.setattr(jiratoolkit, "JiraToolkit", _OfflineJira)


async def _configured_agent(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    mode: str = "demo",
    demo_principals: dict[str, str] | None = None,
    **agent_kwargs: Any,
) -> tuple[Any, Any, _StubOntologyClient]:
    """Load and configure one agent with an isolated real SQLite graph."""
    module = _load_agent_module(monkeypatch)
    from ontology_agent_support.models import CompanyAgentConfig

    if mode == "connected":
        _use_offline_jira(monkeypatch)
    client = _StubOntologyClient()
    config = CompanyAgentConfig(
        graph_root=tmp_path / "graph",
        tenant_id="demo-company",
        mode=mode,
        llm="stub",
        demo_principals=demo_principals,
    )
    agent = module.CompanyOntologyAgent(
        company_config=config,
        llm=client,
        injection_detection=False,
        **agent_kwargs,
    )
    await agent.configure()
    return module, agent, client


@pytest.mark.asyncio
async def test_identity_files_loaded_and_rendered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """IdentityMixin loads identity/*.md, preserves the tools stack, and logs only genuinely unguarded grants."""
    with caplog.at_level("WARNING"):
        _module, agent, _client = await _configured_agent(tmp_path, monkeypatch)

    unguarded_warnings = [record.message for record in caplog.records if "unguarded tool" in record.message]
    assert len(unguarded_warnings) == 1
    assert "jira_aggregate_data" in unguarded_warnings[0]

    assert agent.enable_identity is True
    assert agent.agent_id == "ontology_agent"
    assert agent.assets_dir == agent.agents_dir / "ontology_agent"
    assert agent.identity_dir is None
    assert agent._identity_dir_resolved == agent.assets_dir / "identity"
    assert "finance, HR directory, labor records and Jira operations" in agent.role
    assert "ontology-authorized chapters" in agent.goal
    assert "DatasetManager" in agent.capabilities
    assert "## ONTOLOGY PLANE" in agent.backstory
    assert "dataset_fetch_dataset" in agent.backstory
    assert "## ONTOLOGY & TOOL ROUTING" in agent.rationale

    assert agent.prompt_builder is not None
    assert "capabilities" in agent.prompt_builder.layer_names
    assert "knowledge_scope" not in agent.prompt_builder.layer_names
    assert "tools" in agent.prompt_builder.layer_names

    system_prompt = await agent.create_system_prompt(vector_context="probe")
    assert "<agent_identity>" in system_prompt
    assert "Company Ontology Agent" in system_prompt
    assert "<capabilities>" in system_prompt
    assert "JiraToolkit" in system_prompt
    assert "<response_style>" in system_prompt
    assert "## ONTOLOGY & TOOL ROUTING" in system_prompt
    assert "$current_date" not in system_prompt
    assert "$local_time" not in system_prompt
    assert date.today().isoformat() in system_prompt
    await agent.shutdown()

    # Explicit kwarg wins over identity/*.md file value
    _, custom_agent, _ = await _configured_agent(
        tmp_path / "custom",
        monkeypatch,
        role="a custom explicit role override",
    )
    assert custom_agent.role == "a custom explicit role override"
    await custom_agent.shutdown()


@pytest.mark.asyncio
async def test_identity_hot_reload(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Editing an identity/*.md file takes effect on the next system-prompt build without restart."""
    module = _load_agent_module(monkeypatch)
    from ontology_agent_support.models import CompanyAgentConfig

    identity_dir = tmp_path / "identity"
    identity_dir.mkdir()
    (identity_dir / "role.md").write_text("initial ontology role", encoding="utf-8")
    (identity_dir / "rationale.md").write_text("INITIAL_RATIONALE_MARKER", encoding="utf-8")

    class _LocalIdentityAgent(module.CompanyOntologyAgent):
        identity_dir = tmp_path / "identity"

    config = CompanyAgentConfig(
        graph_root=tmp_path / "graph",
        tenant_id="demo-company",
        mode="demo",
        llm="stub",
    )
    agent = _LocalIdentityAgent(company_config=config, llm=_StubOntologyClient(), injection_detection=False)
    await agent.configure()

    first = await agent.create_system_prompt(vector_context="probe")
    assert "INITIAL_RATIONALE_MARKER" in first

    (identity_dir / "rationale.md").write_text("RELOADED_RATIONALE_MARKER", encoding="utf-8")
    second = await agent.create_system_prompt(vector_context="probe")
    assert "RELOADED_RATIONALE_MARKER" in second
    assert "INITIAL_RATIONALE_MARKER" not in second
    await agent.shutdown()


@pytest.mark.asyncio
async def test_import_lifecycle_and_default_tools_enabled(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Import without credentials/network, enable_tools=True by default, global tool_manager stays empty."""
    _module, agent, _client = await _configured_agent(tmp_path, monkeypatch)

    assert agent.enable_tools is True
    assert agent.auto_tool_detection is True
    # Only the framework's compaction recovery tool may be registered globally; zero business tools.
    assert set(agent.tool_manager.list_tools()) <= {"read_omitted_content"}
    assert agent._discover_strategies("anything") == [RoutingType.GRAPH_PAGEINDEX]

    with _bound_context(_principal("finance-user", "finance_reader")):
        result = await agent.ontology_process("Explain the finance chapter", {}, "demo-company")

    assert isinstance(result, ContextEnvelope)
    assert result.state == "ok"
    assert result.context is not None
    assert result.context.source == "ontology"
    assert result.context.metadata["groups"] == ["finance"]
    assert result.context.graph_context[0]["authorized_groups"] == ["finance"]
    assert result.context.graph_context[0]["mode"] == "demo"
    assert result.context.graph_context[1]["group"] == "finance"
    assert result.context.graph_context[1]["title"] == "Finanzas"
    assert result.context.metadata["authorized_tools"] == [
        "DatasetManager.fetch_dataset",
        "DatasetManager.get_metadata",
    ]
    assert "DatasetManager.fetch_dataset" in (result.context.tool_hint or "")
    assert agent._current_turn_state() is None
    await agent.shutdown()
    assert agent._ontology_configured is False


@pytest.mark.asyncio
async def test_four_chapters_ontology_plane_by_role(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Each role receives only its authorized ontology groups, skills, and tools."""
    _module, demo_agent, _ = await _configured_agent(tmp_path / "demo", monkeypatch, mode="demo")

    # 1. Finance reader -> finance only
    with _bound_context(_principal("finance-user", "finance_reader")):
        fin = await demo_agent.ontology_process("finance summary", {}, "demo-company")
    assert fin.state == "ok" and fin.context is not None
    assert fin.context.metadata["groups"] == ["finance"]
    assert fin.context.graph_context[0]["authorized_groups"] == ["finance"]
    assert [row["group"] for row in fin.context.graph_context[1:]] == ["finance"]
    assert fin.context.metadata["skills"] == ["finance-analysis"]
    assert fin.context.metadata["authorized_tools"] == [
        "DatasetManager.fetch_dataset",
        "DatasetManager.get_metadata",
    ]

    # 2. Seed employee (Ana Demo) with only employee role -> hr + labor (self-service)
    with _bound_context(_principal("user-e001", "employee")):
        emp = await demo_agent.ontology_process("my contracts", {}, "demo-company")
    assert emp.state == "ok" and emp.context is not None
    assert emp.context.metadata["groups"] == ["hr", "labor"]
    assert emp.context.graph_context[0]["authorized_groups"] == ["hr", "labor"]
    assert [row["group"] for row in emp.context.graph_context[1:]] == ["hr", "labor"]
    assert set(emp.context.metadata["skills"]) == {"employee-directory", "labor-management"}
    assert emp.context.metadata["authorized_tools"] == [
        "DemoWorkforceToolkit.employee_profile",
        "DemoWorkforceToolkit.employees_by_department",
        "DemoWorkforceToolkit.labor_records",
    ]

    # 3. Operations reader in demo mode inside a turn scope -> Jira marked unavailable, zero Jira tools
    with _bound_context(_principal("ops-user", "operations_reader")):
        async with demo_agent._ontology_turn_scope():
            ops_demo = await demo_agent.ontology_process("list Jira incidents in NAV", {}, "demo-company")
    assert ops_demo.state == "ok" and ops_demo.context is not None
    assert ops_demo.context.metadata["groups"] == ["operations"]
    assert ops_demo.context.metadata["skills"] == ["jira-operations"]
    assert ops_demo.context.metadata["authorized_tools"] == []
    assert (
        ops_demo.context.metadata["source_status"]["operations"] == "unavailable: Jira is not connected in demo mode."
    )
    await demo_agent.shutdown()

    # 4. Operations reader in connected mode -> read-only Jira tools authorized
    _, connected_agent, _ = await _configured_agent(tmp_path / "connected", monkeypatch, mode="connected")
    with _bound_context(_principal("ops-user", "operations_reader")):
        ops_live = await connected_agent.ontology_process("list Jira incidents in NAV", {}, "demo-company")
    assert ops_live.state == "ok" and ops_live.context is not None
    assert ops_live.context.metadata["groups"] == ["operations"]
    assert ops_live.context.metadata["source_status"]["operations"] == "available"
    assert ops_live.context.metadata["authorized_tools"] == [
        "JiraToolkit.jira_aggregate_data",
        "JiraToolkit.jira_count_issues",
        "JiraToolkit.jira_search_issues",
    ]
    await connected_agent.shutdown()


@pytest.mark.asyncio
async def test_ask_and_stream_expose_ontology_tools_to_gemini(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """ask() and ask_stream() pass ontology-authorized tools to Gemini and disable tools when denied."""
    _module, agent, client = await _configured_agent(tmp_path / "demo", monkeypatch, mode="demo")

    # Finance caller gets DatasetManager read tools in ask()
    await agent.ask(
        "Summarize January 2026 finances",
        permission_context=_principal("finance-user", "finance_reader"),
        use_conversation_history=False,
    )
    assert len(client.ask_calls) == 1
    call = client.ask_calls[0]
    assert call["use_tools"] is True
    assert {tool.name for tool in call["tools"]} == {"dataset_get_metadata", "dataset_fetch_dataset"}
    governed_context = call["system_prompt"].split("<knowledge_context>\n", 1)[1].split("\n</knowledge_context>", 1)[0]
    assert "[Source: ontology]" in governed_context
    assert "finance-analysis" in governed_context
    assert "Tool hint:" in governed_context
    assert agent._current_turn_state() is None

    # Unauthenticated caller -> denied, use_tools=False, tools=[]
    await agent.ask(
        "Summarize January 2026 finances",
        permission_context=None,
        use_conversation_history=False,
    )
    assert len(client.ask_calls) == 2
    denied_call = client.ask_calls[1]
    assert denied_call["use_tools"] is False
    assert denied_call["tools"] == []
    denied_context = (
        denied_call["system_prompt"].split("<knowledge_context>\n", 1)[1].split("\n</knowledge_context>", 1)[0]
    )
    assert "Access denied" in denied_context
    assert "finance-analysis" not in denied_context

    # ask_stream() with employee gets HR + labor tools
    chunks = [
        chunk
        async for chunk in agent.ask_stream(
            "Show my contracts",
            permission_context=_principal("user-e001", "employee"),
            use_conversation_history=False,
        )
    ]
    assert chunks[0] == "ok"
    assert isinstance(chunks[-1], AIMessage)
    assert len(client.stream_calls) == 1
    stream_call = client.stream_calls[0]
    assert stream_call["use_tools"] is True
    assert {tool.name for tool in stream_call["tools"]} == {
        "employee_profile",
        "employees_by_department",
        "labor_records",
    }
    assert agent._current_turn_state() is None
    await agent.shutdown()

    # Connected mode: operations_reader gets JiraToolkit read-only tools in ask()
    _, connected_agent, connected_client = await _configured_agent(tmp_path / "conn", monkeypatch, mode="connected")
    await connected_agent.ask(
        "Show Jira incidents for project NAV this week",
        permission_context=_principal("ops-user", "operations_reader"),
        use_conversation_history=False,
    )
    assert len(connected_client.ask_calls) == 1
    jira_call = connected_client.ask_calls[0]
    assert jira_call["use_tools"] is True
    assert [tool.name for tool in jira_call["tools"]] == [
        "jira_aggregate_data",
        "jira_count_issues",
        "jira_search_issues",
    ]
    await connected_agent.shutdown()


@pytest.mark.asyncio
async def test_ontology_tool_policy_guardrails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Materialized tools enforce declarative and named guards for finance, labor, and Jira."""
    _module, demo_agent, demo_client = await _configured_agent(tmp_path / "demo", monkeypatch, mode="demo")

    # 1. Finance guardrail: allows finance_actuals SELECT, blocks unknown dataset and mutating SQL
    finance_outcomes: dict[str, Any] = {}

    async def _exercise_finance(call: dict[str, Any]) -> None:
        tools = {tool.name: tool for tool in call["tools"]}
        finance_outcomes["ok"] = await tools["dataset_fetch_dataset"].execute(
            name="finance_actuals",
            sql="SELECT period_start, currency, category, amount FROM finance_actuals LIMIT 5",
        )
        finance_outcomes["bad_dataset"] = await tools["dataset_fetch_dataset"].execute(
            name="secret_payroll",
            sql="SELECT * FROM secret_payroll",
        )
        finance_outcomes["bad_sql"] = await tools["dataset_fetch_dataset"].execute(
            name="finance_actuals",
            sql="DELETE FROM finance_actuals",
        )

    demo_client.on_ask = _exercise_finance
    await demo_agent.ask(
        "Show finance actuals",
        permission_context=_principal("finance-user", "finance_reader"),
        use_conversation_history=False,
    )
    assert finance_outcomes["ok"].status == "success"
    assert finance_outcomes["bad_dataset"].status == "error"
    assert "outside the authorized ontology scope" in (finance_outcomes["bad_dataset"].error or "")
    assert finance_outcomes["bad_sql"].status == "error"
    assert "Access denied" in (finance_outcomes["bad_sql"].error or "")

    # 2. Labor guardrail (principal_argument): E001 can read E001, denied on E002
    labor_outcomes: dict[str, Any] = {}

    async def _exercise_labor_self(call: dict[str, Any]) -> None:
        tools = {tool.name: tool for tool in call["tools"]}
        labor_outcomes["self"] = await tools["labor_records"].execute(
            employee_id="E001",
            record_kind="contracts",
        )
        labor_outcomes["other"] = await tools["labor_records"].execute(
            employee_id="E002",
            record_kind="contracts",
        )

    demo_client.on_ask = _exercise_labor_self
    await demo_agent.ask(
        "Show contracts",
        permission_context=_principal("user-e001", "employee"),
        use_conversation_history=False,
    )
    assert labor_outcomes["self"].status == "success"
    assert labor_outcomes["self"].result["employee_id"] == "E001"
    assert labor_outcomes["other"].status == "error"
    assert "authenticated principal" in (labor_outcomes["other"].error or "")

    # 3. Labor guardrail with hr_reader: allowed to read E002
    hr_outcomes: dict[str, Any] = {}

    async def _exercise_labor_hr(call: dict[str, Any]) -> None:
        tools = {tool.name: tool for tool in call["tools"]}
        hr_outcomes["other"] = await tools["labor_records"].execute(
            employee_id="E002",
            record_kind="contracts",
        )

    demo_client.on_ask = _exercise_labor_hr
    await demo_agent.ask(
        "Show E002 contracts",
        permission_context=_principal("user-e002", "hr_reader"),
        use_conversation_history=False,
    )
    assert hr_outcomes["other"].status == "success"
    assert hr_outcomes["other"].result["employee_id"] == "E002"
    await demo_agent.shutdown()

    # 4. Jira guardrail in connected mode: blocks unauthorized project, negated filter, and over-limit max_results
    _, connected_agent, connected_client = await _configured_agent(tmp_path / "conn", monkeypatch, mode="connected")
    jira_outcomes: dict[str, Any] = {}

    async def _exercise_jira_guards(call: dict[str, Any]) -> None:
        tools = {tool.name: tool for tool in call["tools"]}
        search = tools["jira_search_issues"]
        jira_outcomes["bad_project"] = await search.execute(jql="project = FINANCE AND updated >= -7d")
        jira_outcomes["no_project"] = await search.execute(jql="status = Open")
        jira_outcomes["negated"] = await search.execute(jql="project != NAV")
        jira_outcomes["too_many"] = await search.execute(jql="project = NAV", max_results=5000)

    connected_client.on_ask = _exercise_jira_guards
    await connected_agent.ask(
        "Search Jira issues",
        permission_context=_principal("ops-user", "operations_reader"),
        use_conversation_history=False,
    )
    for key in ("bad_project", "no_project", "negated"):
        assert jira_outcomes[key].status == "error"
        assert "Access denied" in (jira_outcomes[key].error or "")
    assert jira_outcomes["too_many"].status == "error"
    assert "exceeds the authorized row limit" in (jira_outcomes["too_many"].error or "")
    await connected_agent.shutdown()


@pytest.mark.asyncio
async def test_demo_alias_requires_demo_http_and_same_tenant(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Demo aliases require demo mode, HTTP channel, and matching tenant; original login is preserved."""
    from pydantic import ValidationError

    from parrot.auth.permission import PermissionContext, UserSession

    _module, agent, _client = await _configured_agent(
        tmp_path, monkeypatch, demo_principals={"35": "E001", "42": "user-e002"}
    )
    from ontology_agent_support.bootstrap import _resolve_demo_principal
    from ontology_agent_support.models import CompanyAgentConfig

    # 1. Valid demo HTTP caller on matching tenant resolves by key (E001), preserves original login, logs warning
    http_35 = PermissionContext(
        session=UserSession(
            user_id="35",
            tenant_id="demo-company",
            roles=frozenset(),
            metadata={"username": "jdoe", "email": "jdoe@example.com", "groups": []},
        ),
        channel="http",
    )
    with caplog.at_level("WARNING"), _bound_context(http_35):
        async with agent._ontology_turn_scope():
            envelope = await agent.ontology_process("Who am I?", {}, "demo-company")
            described = agent._describe_caller()

    assert envelope.state == "ok" and envelope.context is not None
    caller_block = envelope.context.graph_context[0]["caller"]
    assert caller_block["tenant"] == "demo-company"
    assert caller_block["roles"] == ["employee", "finance_reader"]
    assert caller_block["entity_key"] == "E001"
    assert caller_block["record"] == {"name": "Ana Demo", "department": "Finance"}
    assert caller_block["login"] == {"user_id": "35", "username": "jdoe", "email": "jdoe@example.com"}
    assert "finance" in envelope.context.metadata["groups"]
    assert any("HTTP user 35 acts as user-e001" in rec.message for rec in caplog.records)
    assert described["user_id"] == "35"
    assert described["assumed_principal"] == {
        "user_id": "user-e001",
        "roles": ["employee", "finance_reader"],
        "entity_key": "E001",
        "record": {"name": "Ana Demo", "department": "Finance"},
    }

    # 2. Alias by user_id ("user-e002") resolves via query_documents
    http_42 = PermissionContext(
        session=UserSession(user_id="42", tenant_id="demo-company", roles=frozenset()),
        channel="http",
    )
    with _bound_context(http_42):
        env_42 = await agent.ontology_process("HR records", {}, "demo-company")
    assert env_42.state == "ok" and env_42.context is not None
    assert env_42.context.graph_context[0]["caller"]["entity_key"] == "E002"
    assert env_42.context.graph_context[0]["caller"]["roles"] == ["employee", "hr_reader"]

    # 3. Cross-tenant HTTP alias is rejected BEFORE any graph lookup
    spy_get = AsyncMock(wraps=agent._ont_graph_store.get_document)
    spy_query = AsyncMock(wraps=agent._ont_graph_store.query_documents)
    monkeypatch.setattr(agent._ont_graph_store, "get_document", spy_get)
    monkeypatch.setattr(agent._ont_graph_store, "query_documents", spy_query)

    wrong_tenant_proj = {
        "user_id": "35",
        "tenant_id": "navigator",
        "roles": ["superuser"],
        "channel": "http",
    }
    direct_mismatch = await _resolve_demo_principal(
        agent._company_config,
        agent._principal_resolver,
        agent._ont_graph_store,
        agent._ontology_tenant_ctx,
        wrong_tenant_proj,
    )
    assert direct_mismatch is None
    spy_get.assert_not_awaited()
    spy_query.assert_not_awaited()

    http_wrong_tenant = PermissionContext(
        session=UserSession(user_id="35", tenant_id="navigator", roles=frozenset({"superuser"})),
        channel="http",
    )
    with _bound_context(http_wrong_tenant):
        denied_tenant = await agent.ontology_process("finance", {}, "demo-company")
    assert denied_tenant.state == "denied"
    spy_get.assert_not_awaited()
    spy_query.assert_not_awaited()

    # 4. Non-HTTP channel with matching tenant and mapped user_id does NOT assume alias
    non_http = _principal("35", tenant_id="demo-company", channel="test")
    with _bound_context(non_http):
        assert (await agent.ontology_process("finance", {}, "demo-company")).state == "denied"

    # 5. Unmapped HTTP user on matching tenant with no roles does NOT assume alias
    unmapped_http = PermissionContext(
        session=UserSession(user_id="99", tenant_id="demo-company", roles=frozenset()),
        channel="http",
    )
    with _bound_context(unmapped_http):
        assert (await agent.ontology_process("finance", {}, "demo-company")).state == "denied"

    # 6. Anonymous caller is denied
    with _bound_context(None):
        assert (await agent.ontology_process("finance", {}, "demo-company")).state == "denied"
    await agent.shutdown()

    # 7. CompanyAgentConfig preserves demo-mode gate and parsing validation
    with pytest.raises(ValidationError, match="demo mode"):
        CompanyAgentConfig(
            graph_root=tmp_path / "x",
            tenant_id="demo-company",
            mode="connected",
            llm="stub",
            demo_principals="35:E001",
        )
    parsed = CompanyAgentConfig(
        graph_root=tmp_path / "x",
        tenant_id="demo-company",
        mode="demo",
        llm="stub",
        demo_principals=" 35:E001 , 42:E002 ",
    )
    assert parsed.demo_principals == {"35": "E001", "42": "E002"}
    for malformed in ("35", "35:", ":E001", "35:E001,35:E002"):
        with pytest.raises(ValidationError, match="demo_principals"):
            CompanyAgentConfig(
                graph_root=tmp_path / "x",
                tenant_id="demo-company",
                mode="demo",
                llm="stub",
                demo_principals=malformed,
            )


@pytest.mark.asyncio
async def test_demo_alias_missing_or_ambiguous_is_terminal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Missing or ambiguous demo aliases fail terminally with no tools and no retrieval fallback."""
    from parrot.auth.permission import PermissionContext, UserSession

    # 1. Missing alias -> ValueError in helper, terminal tool_failed in ontology_process and ask()
    _module, missing_agent, missing_client = await _configured_agent(
        tmp_path / "missing", monkeypatch, demo_principals={"35": "E999"}
    )
    from ontology_agent_support.bootstrap import _resolve_demo_principal

    missing_agent._pageindex_retriever = AsyncMock()
    missing_agent._ont_vector_store = AsyncMock()
    http_35 = PermissionContext(
        session=UserSession(user_id="35", tenant_id="demo-company", roles=frozenset()),
        channel="http",
    )

    with pytest.raises(ValueError, match="did not match"):
        await _resolve_demo_principal(
            missing_agent._company_config,
            missing_agent._principal_resolver,
            missing_agent._ont_graph_store,
            missing_agent._ontology_tenant_ctx,
            {"user_id": "35", "tenant_id": "demo-company", "roles": [], "channel": "http"},
        )

    with _bound_context(http_35):
        missing_env = await missing_agent.ontology_process("finance", {}, "demo-company")
    assert missing_env.state == "tool_failed"

    await missing_agent.ask(
        "Show finance",
        permission_context=http_35,
        use_conversation_history=False,
    )
    assert len(missing_client.ask_calls) == 1
    assert missing_client.ask_calls[0]["use_tools"] is False
    assert missing_client.ask_calls[0]["tools"] == []
    missing_agent._pageindex_retriever.retrieve.assert_not_awaited()
    missing_agent._ont_vector_store.similarity_search.assert_not_awaited()
    await missing_agent.shutdown()

    # 2. Ambiguous alias (two employees sharing the same user_id) -> terminal ValueError / tool_failed
    _module, ambig_agent, ambig_client = await _configured_agent(
        tmp_path / "ambig", monkeypatch, demo_principals={"35": "dup-user"}
    )
    ambig_agent._pageindex_retriever = AsyncMock()
    ambig_agent._ont_vector_store = AsyncMock()
    await ambig_agent._ont_graph_store.upsert_nodes(
        ambig_agent._ontology_tenant_ctx,
        "employees",
        [
            {"_key": "E901", "user_id": "dup-user", "name": "Dup One", "department": "Ops", "roles": ["employee"]},
            {"_key": "E902", "user_id": "dup-user", "name": "Dup Two", "department": "Ops", "roles": ["employee"]},
        ],
        "_key",
    )

    with pytest.raises(ValueError, match="multiple employees"):
        await _resolve_demo_principal(
            ambig_agent._company_config,
            ambig_agent._principal_resolver,
            ambig_agent._ont_graph_store,
            ambig_agent._ontology_tenant_ctx,
            {"user_id": "35", "tenant_id": "demo-company", "roles": [], "channel": "http"},
        )

    with _bound_context(http_35):
        ambig_env = await ambig_agent.ontology_process("finance", {}, "demo-company")
    assert ambig_env.state == "tool_failed"

    await ambig_agent.ask(
        "Show finance",
        permission_context=http_35,
        use_conversation_history=False,
    )
    assert len(ambig_client.ask_calls) == 1
    assert ambig_client.ask_calls[0]["use_tools"] is False
    assert ambig_client.ask_calls[0]["tools"] == []
    ambig_agent._pageindex_retriever.retrieve.assert_not_awaited()
    ambig_agent._ont_vector_store.similarity_search.assert_not_awaited()
    await ambig_agent.shutdown()


@pytest.mark.asyncio
async def test_policy_revision_changes_authorized_plane(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Disabling policies in SQLite updates the ontology plane and authorized tools without code changes."""
    _module, agent, _client = await _configured_agent(tmp_path, monkeypatch)

    with _bound_context(_principal("finance-user", "finance_reader")):
        first = await agent.ontology_process("Explain the finance chapter", {}, "demo-company")
    assert first.state == "ok" and first.context is not None
    assert "policy-finance-overview" in first.context.metadata["policy_ids"]
    assert first.context.metadata["revisions"]["policy-finance-overview"] == 2

    policy = await agent._ont_graph_store.get_document(
        agent._ontology_tenant_ctx,
        "policies",
        "policy-finance-overview",
    )
    assert policy is not None
    policy.update({"revision": 3, "enabled": False})
    await agent._ont_graph_store.upsert_nodes(
        agent._ontology_tenant_ctx,
        "policies",
        [policy],
        "policy_id",
    )
    with _bound_context(_principal("finance-user", "finance_reader")):
        second = await agent.ontology_process("Explain the finance chapter", {}, "demo-company")
    assert second.state == "ok" and second.context is not None
    assert "policy-finance-overview" not in second.context.metadata["policy_ids"]
    await agent.shutdown()


@pytest.mark.asyncio
async def test_company_graph_is_layered_over_shared_and_tenant_planes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The seed lives in the read-only shared plane; writes land in the tenant overlay and shadow it."""
    from parrot.knowledge.ontology.contracts import create_ontology_graph_store
    from parrot.knowledge.ontology.federated_store import FederatedGraphStore

    _module, agent, _client = await _configured_agent(tmp_path, monkeypatch)
    ctx = agent._ontology_tenant_ctx
    assert isinstance(agent._ont_graph_store, FederatedGraphStore)

    shared = create_ontology_graph_store("sqlite", root=tmp_path / "graph" / "shared")
    tenant = create_ontology_graph_store("sqlite", root=tmp_path / "graph" / "tenants")
    shared_ctx = ctx.model_copy(update={"tenant_id": "shared"})
    assert await shared.get_document(shared_ctx, "policies", "policy-finance-overview") is not None
    assert await tenant.get_all_nodes(ctx, "policies") == []

    policy = await agent._ont_graph_store.get_document(ctx, "policies", "policy-finance-overview")
    assert policy is not None
    policy.update({"revision": 3})
    await agent._ont_graph_store.upsert_nodes(ctx, "policies", [policy], "policy_id")

    assert [doc["revision"] for doc in await tenant.get_all_nodes(ctx, "policies")] == [3]
    seeded = await shared.get_document(shared_ctx, "policies", "policy-finance-overview")
    assert seeded is not None and seeded["revision"] == 2
    merged = await agent._ont_graph_store.get_document(ctx, "policies", "policy-finance-overview")
    assert merged is not None and merged["revision"] == 3
    await agent.shutdown()


@pytest.mark.asyncio
async def test_terminal_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Graph failures terminate without PageIndex, vector fallback, or leaking driver secrets."""
    _module, agent, _client = await _configured_agent(tmp_path, monkeypatch)

    agent._pageindex_retriever = AsyncMock()
    agent._ont_vector_store = AsyncMock()
    agent._ont_graph_store.get_all_nodes = AsyncMock(side_effect=RuntimeError("driver secret"))

    with _bound_context(_principal("finance-user", "finance_reader")):
        result = await agent.ontology_process("Explain finance", {}, "demo-company")

    assert result.state == "tool_failed"
    assert result.error == "Ontology information is unavailable."
    agent._pageindex_retriever.retrieve.assert_not_awaited()
    agent._ont_vector_store.similarity_search.assert_not_awaited()
    assert "secret" not in (result.error or "")
    await agent.shutdown()


@pytest.mark.asyncio
async def test_concurrent_turns_isolate_tools_and_cleanup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Concurrent ask() turns keep per-principal tools isolated and release context on exit or cancellation."""
    _module, agent, client = await _configured_agent(tmp_path, monkeypatch, mode="demo")

    seen: dict[str, list[str]] = {}
    entered = asyncio.Event()
    release = asyncio.Event()

    async def _record(call: dict[str, Any]) -> None:
        prompt = call["prompt"]
        seen[prompt] = [tool.name for tool in call["tools"]]
        if prompt == "cancel-me":
            entered.set()
            await release.wait()
        await asyncio.sleep(0)

    client.on_ask = _record

    await asyncio.gather(
        agent.ask(
            "finance-turn",
            permission_context=_principal("finance-user", "finance_reader"),
            use_conversation_history=False,
        ),
        agent.ask(
            "employee-turn",
            permission_context=_principal("user-e001", "employee"),
            use_conversation_history=False,
        ),
    )

    assert set(seen["finance-turn"]) == {"dataset_get_metadata", "dataset_fetch_dataset"}
    assert set(seen["employee-turn"]) == {"employee_profile", "employees_by_department", "labor_records"}
    assert agent._current_turn_state() is None

    cancelled = asyncio.create_task(
        agent.ask(
            "cancel-me",
            permission_context=_principal("finance-user", "finance_reader"),
            use_conversation_history=False,
        )
    )
    await entered.wait()
    cancelled.cancel()
    with pytest.raises(asyncio.CancelledError):
        await cancelled
    release.set()
    assert agent._current_turn_state() is None
    await agent.shutdown()


def test_seed_allows_nav_and_not_finance_for_jira() -> None:
    """The real Jira project NAV is allowed on every Jira policy scope and on the source; FINANCE is not."""
    seed = json.loads((_assets_dir() / "company.seed.json").read_text(encoding="utf-8"))
    assert seed["revision"] == 2
    jira_policies = [p for p in seed["policies"] if p["operation_id"].startswith("jira_")]
    assert len(jira_policies) == 3
    for policy in jira_policies:
        projects = policy["scope"]["projects"]
        assert "NAV" in projects and "FINANCE" not in projects
        assert "projects" not in policy
        assert "skill_names" not in policy
        assert "steps" not in policy
    source = next(src for src in seed["sources"] if src["_key"] == "jira")
    assert "NAV" in source["projects"]


@pytest.mark.asyncio
async def test_bootstrap_recreate_stale_database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """bootstrap_company_graph raises StaleSeedError by default and recreates the SQLite file when recreate_stale=True."""
    _load_agent_module(monkeypatch)
    from ontology_agent_support.bootstrap import bootstrap_company_graph
    from parrot.knowledge.ontology.contracts import create_ontology_graph_store
    from parrot.knowledge.ontology.seed import StaleSeedError
    from parrot.knowledge.ontology.tenant import TenantOntologyManager

    assets_dir = tmp_path / "assets"
    shutil.copytree(_assets_dir(), assets_dir)
    manager = TenantOntologyManager(
        ontology_dir=assets_dir,
        base_file="company.ontology.yaml",
        domains_dir="__no_domains__",
        clients_dir="__no_clients__",
    )
    ctx = manager.resolve("demo-company")
    store = create_ontology_graph_store("sqlite", root=tmp_path / "graph")

    await bootstrap_company_graph(store, ctx, assets_dir)
    marker = await store.get_document(ctx, "bootstrap_state", "seed")
    assert marker is not None and marker["ready"] is True and marker["revision"] == 2

    # Mutate seed body -> StaleSeedError when recreate_stale=False
    mutated = json.loads((assets_dir / "company.seed.json").read_text(encoding="utf-8"))
    mutated["knowledge"][0]["body"] += " Contenido revisado."
    (assets_dir / "company.seed.json").write_text(json.dumps(mutated), encoding="utf-8")
    with pytest.raises(StaleSeedError):
        await bootstrap_company_graph(store, ctx, assets_dir, recreate_stale=False)

    # With recreate_stale=True -> recreates database and publishes new checksum
    await bootstrap_company_graph(store, ctx, assets_dir, recreate_stale=True)
    recreated = await store.get_document(ctx, "bootstrap_state", "seed")
    assert recreated is not None and recreated["ready"] is True and recreated["checksum"] != marker["checksum"]
    knowledge = {node["_key"]: node for node in await store.get_all_nodes(ctx, "knowledge")}
    assert knowledge["finance-guide"]["body"].endswith(" Contenido revisado.")


@pytest.mark.asyncio
async def test_finance_modes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Demo uses two DataFrames; connected registers pg with tenant filter, columns and no_cache; missing DSN fails."""
    _load_agent_module(monkeypatch)
    from ontology_agent_support import bootstrap, models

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
    sources: dict[str, SimpleNamespace] = {}
    monkeypatch.setattr(
        connected_manager,
        "get_dataset_entry",
        lambda name: SimpleNamespace(source=sources.setdefault(name, SimpleNamespace(catalog_confined=False))),
    )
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
    assert {name: source.catalog_confined for name, source in sources.items()} == {
        "finance_actuals": True,
        "finance_budget": True,
    }

    monkeypatch.delenv("COMPANY_FINANCE_DSN")
    before = len(registrations)
    with pytest.raises(ValueError, match="COMPANY_FINANCE_DSN"):
        await bootstrap.configure_finance_datasets(connected_manager, connected_config, _assets_dir())
    assert len(registrations) == before


@pytest.mark.asyncio
async def test_company_toolkit_factories(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Demo: datasets and workforce build request-owned toolkits; Jira raises SourceUnavailable without side effects."""
    _load_agent_module(monkeypatch)
    from ontology_agent_support.models import CompanyAgentConfig
    from ontology_agent_support.tools import company_toolkit_factories
    import parrot_tools.jiratoolkit as jira_module

    from parrot.knowledge.ontology.guarded_tools import SourceUnavailable, ToolBuildRequest
    from parrot.knowledge.ontology.principal import Principal
    from parrot.tools.manager import ToolManager
    from parrot.tools.toolkit import AbstractToolkit
    from parrot_tools.demo_workforce import DemoWorkforceToolkit

    assets_dir = _assets_dir()
    principal = Principal(user_id="user-e001", tenant_id="demo-company", roles=["finance_reader"])

    demo_config = CompanyAgentConfig(
        graph_root=tmp_path / "graph",
        tenant_id="demo-company",
        mode="demo",
        llm="stub",
    )
    demo_factories = company_toolkit_factories(demo_config, assets_dir)
    assert set(demo_factories) == {"DatasetManager", "DemoWorkforceToolkit", "JiraToolkit"}

    demo_request = ToolBuildRequest(principal=principal, policies={}, local_managers=[])
    datasets_a = await demo_factories["DatasetManager"](demo_request)
    datasets_b = await demo_factories["DatasetManager"](demo_request)
    assert isinstance(datasets_a, DatasetManager)
    assert isinstance(datasets_b, DatasetManager)
    assert datasets_a is not datasets_b
    assert {"finance_actuals", "finance_budget"} <= set(datasets_a._datasets)

    workforce_a = await demo_factories["DemoWorkforceToolkit"](demo_request)
    workforce_b = await demo_factories["DemoWorkforceToolkit"](demo_request)
    assert isinstance(workforce_a, DemoWorkforceToolkit)
    assert isinstance(workforce_b, DemoWorkforceToolkit)
    assert workforce_a is not workforce_b

    with pytest.raises(SourceUnavailable) as exc_info:
        await demo_factories["JiraToolkit"](demo_request)
    assert str(exc_info.value) == "Jira is not connected in demo mode."
    assert demo_request.local_managers == []

    connected_config = CompanyAgentConfig(
        graph_root=tmp_path / "connected-graph",
        tenant_id="demo-company",
        mode="connected",
        llm="stub",
    )
    connected_factories = company_toolkit_factories(connected_config, assets_dir)
    connected_request = ToolBuildRequest(principal=principal, policies={}, local_managers=[])
    managers_seen_during_init: list[int] = []

    class _JiraDouble(AbstractToolkit):
        def __init__(self, *, verify_credentials: bool = True) -> None:
            super().__init__()
            self.verify_credentials = verify_credentials
            self.attached_manager: ToolManager | None = None
            managers_seen_during_init.append(len(connected_request.local_managers))

        def set_tool_manager(self, manager: ToolManager) -> None:
            self.attached_manager = manager

    monkeypatch.setattr(jira_module, "JiraToolkit", _JiraDouble)
    jira_a = await connected_factories["JiraToolkit"](connected_request)
    assert isinstance(jira_a, _JiraDouble)
    assert jira_a.verify_credentials is False
    assert managers_seen_during_init == [1]
    assert len(connected_request.local_managers) == 1
    assert isinstance(connected_request.local_managers[0], ToolManager)
    assert jira_a.attached_manager is connected_request.local_managers[0]

    second_request = ToolBuildRequest(principal=principal, policies={}, local_managers=[])
    jira_b = await connected_factories["JiraToolkit"](second_request)
    assert jira_b is not jira_a
    assert jira_b.attached_manager is second_request.local_managers[0]
    assert jira_b.attached_manager is not jira_a.attached_manager


def test_company_named_guards(monkeypatch: pytest.MonkeyPatch) -> None:
    """Company guards deny unsafe finance SQL and negated or unauthorized Jira projects."""
    _load_agent_module(monkeypatch)
    from ontology_agent_support.tools import company_guard_factories

    from parrot.knowledge.ontology.policy import GraphPolicy
    from parrot.knowledge.ontology.principal import Principal
    from parrot.knowledge.ontology.schema import AuthorizationRule, AuthorizationSpec, ToolGrant

    factories = company_guard_factories()
    assert set(factories) == {"readonly_sql", "jql_projects", "workforce_scope"}

    principal = Principal(user_id="user-e001", tenant_id="demo-company", roles=["finance_reader", "operations_reader"])
    auth = AuthorizationSpec(rules=[AuthorizationRule(rule="always")], default_deny=True)

    finance_policy = GraphPolicy(
        policy_id="policy-finance",
        operation_id="finance_monthly_summary",
        revision=1,
        enabled=True,
        knowledge_ids=["finance-guide"],
        authorization=auth,
        scope={"datasets": ["finance_actuals"]},
        max_rows=100,
    )
    sql_grant = ToolGrant(toolkit="DatasetManager", method="fetch_dataset", guards=["readonly_sql"])
    readonly_sql = factories["readonly_sql"](sql_grant, [finance_policy], principal).arguments
    assert readonly_sql is not None

    # Allowed SQL shapes (including absent/None)
    readonly_sql({})
    readonly_sql({"sql": None})
    readonly_sql({"sql": "SELECT period_start, amount FROM finance_actuals LIMIT 5"})
    readonly_sql({"sql": "WITH totals AS (SELECT 1 AS n) SELECT * FROM totals;"})

    # The policy row cap (100) is written into the statement; a lower LIMIT is kept.
    for sql, limit in (
        ("SELECT amount FROM finance_actuals", "LIMIT 100"),
        ("SELECT amount FROM finance_actuals LIMIT 5000;", "LIMIT 100"),
        ("SELECT amount FROM finance_actuals LIMIT 5", "LIMIT 5"),
        ("SELECT amount FROM finance_actuals UNION SELECT amount FROM finance_budget", "LIMIT 100"),
        ("SELECT amount FROM finance_actuals FETCH FIRST 5000 ROWS ONLY", "LIMIT 100"),
    ):
        capped = {"sql": sql}
        readonly_sql(capped)
        assert capped["sql"].endswith(limit), capped["sql"]

    # Malformed / empty SQL -> ValueError
    for bad_value in (123, "", "   ", " ; "):
        with pytest.raises(ValueError):
            readonly_sql({"sql": bad_value})

    # Mutating SQL, multiple statements, and non-SELECT -> PermissionError
    for denied_sql in (
        "DELETE FROM finance_actuals",
        "WITH x AS (SELECT 1) UPDATE finance_actuals SET amount = 0",
        "DROP TABLE finance_actuals",
        "SELECT 1; SELECT 2",
        "EXPLAIN SELECT * FROM finance_actuals",
        "SHOW TABLES",
    ):
        with pytest.raises(PermissionError, match="Access denied"):
            readonly_sql({"sql": denied_sql})

    nav_policy = GraphPolicy(
        policy_id="policy-jira-nav",
        operation_id="jira_search",
        revision=1,
        enabled=True,
        knowledge_ids=["jira-guide"],
        authorization=auth,
        scope={"projects": ["nav"]},
        max_rows=50,
    )
    demo_policy = GraphPolicy(
        policy_id="policy-jira-demo",
        operation_id="jira_count",
        revision=1,
        enabled=True,
        knowledge_ids=["jira-guide"],
        authorization=auth,
        scope={"projects": ["DEMO"]},
        max_rows=100,
    )
    jira_grant = ToolGrant(toolkit="JiraToolkit", method="jira_search_issues", guards=["jql_projects"])
    jql_projects = factories["jql_projects"](jira_grant, [nav_policy, demo_policy], principal)

    # Allowed JQL (case-insensitive project keys, union across policies; max_results not enforced here)
    jql_projects({"jql": "project = NAV AND updated >= -7d"})
    jql_projects({"jql": "project = 'demo' AND updated >= -4w ORDER BY updated DESC"})
    jql_projects(
        {"jql": 'project in (NAV, DEMO) AND created >= "2026-01-01" AND created <= "2026-02-01"', "max_results": 99999}
    )

    # No period, a period over 31 days, or one that does not restrict every result -> PermissionError
    for unbounded_jql in (
        "project = NAV",
        "project = NAV AND updated >= -32d",
        "project = NAV AND updated <= -7d",
        'project = NAV AND updated >= "2026-01-01"',
        'project = NAV AND updated >= "2026-01-01" AND updated <= "2026-02-02"',
        'project = NAV AND updated >= "2026-01-01" AND created <= "2026-01-31"',
        "project = NAV AND (updated >= -7d OR status = Open)",
        'project = NAV AND summary ~ "updated >= -7d"',
    ):
        with pytest.raises(PermissionError, match="limit the period to 31 days"):
            jql_projects({"jql": unbounded_jql})

    # Missing, non-string, or blank JQL -> ValueError
    for bad_kwargs in ({}, {"jql": None}, {"jql": 42}, {"jql": ""}, {"jql": "   "}):
        with pytest.raises(ValueError, match="jql must be a non-empty string"):
            jql_projects(bad_kwargs)

    # Negated project filter -> PermissionError
    for negated_jql in ("project != NAV", "project NOT IN (FINANCE)"):
        with pytest.raises(PermissionError, match=r"negated Jira project filters.*DEMO, NAV"):
            jql_projects({"jql": negated_jql})

    # Project outside scope or missing project filter -> PermissionError
    for unauthorized_jql in ("project = FINANCE", "project in (NAV, FINANCE)", "status = Open"):
        with pytest.raises(PermissionError, match=r"strictly to authorized projects \(DEMO, NAV\)"):
            jql_projects({"jql": unauthorized_jql})

    # A project clause that does not restrict every result -> PermissionError
    for widened_jql in (
        "project = NAV OR project is not EMPTY",
        "project = NAV OR assignee is not EMPTY",
        "project = NAV || assignee is not EMPTY",
        "key = SECRET-1 OR project = NAV",
        'text ~ "project = NAV"',
        "(project = NAV) OR (status = Open)",
        "status = Open) OR (assignee is not EMPTY AND project = NAV",
        'project = NAV AND summary ~ "x" ) OR ( key = SECRET-1',
        # An operator glued to a quoted string is still an operator.
        'project = NAV AND summary ~ "x"or project is not EMPTY',
        'project = NAV AND summary ~ "x"or assignee is not EMPTY',
        "project = NAV AND summary ~ 'x'or key = SECRET-1",
        'project = NAV AND summary ~ x OR"summary" is not EMPTY',
    ):
        with pytest.raises(PermissionError, match="authorized projects"):
            jql_projects({"jql": widened_jql})

    # Alternatives nested under a top-level project restriction stay allowed.
    request = {"jql": 'project = NAV AND updated >= -7d AND (status = Open OR summary ~ "a or b") ORDER BY created'}
    jql_projects(request)
    # What reaches Jira is additionally wrapped under the authorized projects.
    assert request["jql"] == (
        'project in ("DEMO", "NAV") AND (project = NAV AND updated >= -7d AND (status = Open OR summary ~ "a or b")) ORDER BY created'
    )

    # `conditions` would replace the checked statement inside fetch_dataset.
    with pytest.raises(PermissionError, match="conditions"):
        readonly_sql({"sql": "SELECT amount FROM finance_actuals", "conditions": {"sql": "DELETE FROM x"}})


def test_finance_sql_function_allowlist(monkeypatch: pytest.MonkeyPatch) -> None:
    """Plain aggregates pass; row-packing aggregates, file/remote readers and unmodelled functions are refused."""
    _load_agent_module(monkeypatch)
    from ontology_agent_support.tools import company_guard_factories

    from parrot.knowledge.ontology.policy import GraphPolicy
    from parrot.knowledge.ontology.principal import Principal
    from parrot.knowledge.ontology.schema import AuthorizationRule, AuthorizationSpec, ToolGrant

    principal = Principal(user_id="user-e001", tenant_id="demo-company", roles=["finance_reader"])
    finance_policy = GraphPolicy(
        policy_id="policy-finance",
        operation_id="finance_monthly_summary",
        revision=1,
        enabled=True,
        knowledge_ids=["finance-guide"],
        authorization=AuthorizationSpec(rules=[AuthorizationRule(rule="always")], default_deny=True),
        scope={"datasets": ["finance_actuals"]},
        max_rows=100,
    )
    sql_grant = ToolGrant(toolkit="DatasetManager", method="fetch_dataset", guards=["readonly_sql"])
    readonly_sql = company_guard_factories()["readonly_sql"](sql_grant, [finance_policy], principal).arguments
    assert readonly_sql is not None

    for sql in (
        "SELECT ROUND(SUM(amount), 2), COUNT(*), AVG(amount), MIN(amount), MAX(amount) FROM finance_actuals",
        "SELECT DATE_TRUNC('month', period_start), COALESCE(SUM(amount), 0) FROM finance_actuals GROUP BY 1",
        "SELECT EXTRACT(YEAR FROM period_start), TO_CHAR(period_start, 'YYYY-MM'), "
        "CAST(amount AS numeric) FROM finance_actuals",
        "SELECT CASE WHEN category = 'revenue' THEN amount ELSE 0 END "
        "FROM finance_actuals WHERE amount > 0 AND currency = 'EUR'",
        "SELECT SUM(amount) FILTER (WHERE category = 'revenue') FROM finance_actuals",
    ):
        readonly_sql({"sql": sql})
    for sql, name in (
        ("SELECT json_agg(f) FROM finance_actuals f", "JSON_AGG"),
        ("SELECT jsonb_agg(f) FROM finance_actuals f", "JSONB_AGG"),
        ("SELECT array_agg(amount) FROM finance_actuals", "ARRAY_AGG"),
        ("SELECT string_agg(account, ',') FROM finance_actuals", "STRING_AGG"),
        ("SELECT xmlagg(account) FROM finance_actuals", "XMLAGG"),
        ("SELECT json_object_agg(account, amount) FROM finance_actuals", "JSON_OBJECT_AGG"),
        ("SELECT ARRAY(SELECT amount FROM finance_actuals)", "ARRAY"),
        ("SELECT query_to_xml('select * from finance_actuals', true, true, '')", "QUERY_TO_XML"),
        ("SELECT pg_read_file('/etc/passwd')", "PG_READ_FILE"),
        ("SELECT * FROM dblink('host=x', 'select 1') AS t(a int)", "DBLINK"),
        ("SELECT row_to_json(f) FROM finance_actuals f", "ROW_TO_JSON"),
    ):
        with pytest.raises(PermissionError, match=f"Access denied: SQL function {name} "):
            readonly_sql({"sql": sql})


def test_finance_result_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    """Foreign tenant rows, rows above the cap and packed cells are refused; error envelopes and clean rows pass."""
    _load_agent_module(monkeypatch)
    from ontology_agent_support.tools import company_guard_factories

    from parrot.knowledge.ontology.policy import GraphPolicy
    from parrot.knowledge.ontology.principal import Principal
    from parrot.knowledge.ontology.schema import AuthorizationRule, AuthorizationSpec, ToolGrant

    principal = Principal(user_id="user-e001", tenant_id="demo-company", roles=["finance_reader"])
    finance_policy = GraphPolicy(
        policy_id="policy-finance",
        operation_id="finance_monthly_summary",
        revision=1,
        enabled=True,
        knowledge_ids=["finance-guide"],
        authorization=AuthorizationSpec(rules=[AuthorizationRule(rule="always")], default_deny=True),
        scope={"datasets": ["finance_actuals"]},
        max_rows=3,
    )
    sql_grant = ToolGrant(toolkit="DatasetManager", method="fetch_dataset", guards=["readonly_sql"])
    check = company_guard_factories()["readonly_sql"](sql_grant, [finance_policy], principal).result
    assert check is not None

    check({}, {"error": "dataset unavailable"})
    check(
        {},
        {
            "shape": {"rows": 2, "columns": 2},
            "complete": True,
            "data": [
                {"tenant_id": "demo-company", "amount": "1.00"},
                {"period_start": "2026-01-01", "total": "2.00"},
            ],
        },
    )
    for bad in (
        "not a dict",
        {"shape": {"rows": 4, "columns": 1}, "complete": True, "data": []},
        {
            "shape": {"rows": 1, "columns": 2},
            "complete": True,
            "data": [{"tenant_id": "other-company", "amount": "1.00"}],
        },
        {"shape": {"rows": 1, "columns": 1}, "complete": True, "data": [{"packed": [{"amount": "1.00"}]}]},
        {
            "shape": {"rows": 1, "columns": 1},
            "complete": False,
            "sample_rows": [{"packed": {"amount": "1.00"}}],
        },
        {"shape": {"rows": 1, "columns": 1}, "complete": True, "data": ["row"]},
    ):
        with pytest.raises(PermissionError, match="Access denied"):
            check({}, bad)


def test_workforce_result_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    """Missing provenance, crossed employees (top level or nested) and over-cap results are refused."""
    _load_agent_module(monkeypatch)
    from ontology_agent_support.tools import company_guard_factories

    from parrot.knowledge.ontology.policy import GraphPolicy
    from parrot.knowledge.ontology.principal import Principal
    from parrot.knowledge.ontology.schema import AuthorizationRule, AuthorizationSpec, ToolGrant

    principal = Principal(user_id="user-e001", tenant_id="demo-company", roles=["employee"])
    hr_policy = GraphPolicy(
        policy_id="policy-workforce",
        operation_id="labor_records",
        revision=1,
        enabled=True,
        knowledge_ids=["labor-guide"],
        authorization=AuthorizationSpec(rules=[AuthorizationRule(rule="always")], default_deny=True),
        scope={},
        max_rows=2,
    )
    grant = ToolGrant(
        toolkit="DemoWorkforceToolkit",
        method="labor_records",
        principal_argument="employee_id",
        guards=["workforce_scope"],
    )
    named = company_guard_factories()["workforce_scope"](grant, [hr_policy], principal)
    assert named.arguments is None
    check = named.result
    assert check is not None
    meta = {"synthetic": True, "source": "demo_workforce"}
    check({"employee_id": "E001"}, {"employee_id": "E001", "status": "ok", **meta})
    check({"department": "Finance"}, [{"employee_id": "E001", **meta}, {"employee_id": "E002", **meta}])
    check(
        {"employee_id": "E001"},
        {"employee_id": "E001", "records": [{"employee_id": "E001", **meta}], **meta},
    )
    for kwargs, bad in (
        ({"employee_id": "E001"}, {"employee_id": "E001", "status": "ok"}),
        ({"employee_id": "E001"}, {"employee_id": "E002", **meta}),
        ({"employee_id": "E001"}, {"employee_id": "E001", "records": [{"employee_id": "E002", **meta}], **meta}),
        ({"department": "Finance"}, [{"employee_id": f"E00{i}", **meta} for i in range(3)]),
        (
            {"employee_id": "E001"},
            {"employee_id": "E001", "records": [{"employee_id": "E001", **meta}] * 3, **meta},
        ),
        ({}, "not a record"),
    ):
        with pytest.raises(PermissionError, match="Access denied"):
            check(kwargs, bad)


@pytest.mark.asyncio
async def test_connected_finance_sql_is_confined_to_table_and_tenant(monkeypatch: pytest.MonkeyPatch) -> None:
    """A catalog-confined finance source cannot be steered to other tables or other tenants' rows."""
    from parrot.datacatalog.models import CatalogAccessDenied
    from parrot.tools.dataset_manager.sources.table import TableSource

    table = "company_demo.finance_actuals"
    source = TableSource(table=table, driver="pg", dsn="postgresql://unused", permanent_filter={"tenant_id": "mine"})
    source.catalog_confined = True
    run_query = AsyncMock(return_value=pd.DataFrame())
    monkeypatch.setattr(source, "_run_query", run_query)

    await source.fetch(sql=f"SELECT amount FROM {table} WHERE amount = amount OR 1=1")
    # The whole model-written clause is parenthesised, so its OR cannot escape the tenant filter.
    executed = run_query.await_args.args[0]
    assert " WHERE (amount = amount OR 1 = 1" in executed
    assert executed.endswith(") AND tenant_id = 'mine'")

    run_query.reset_mock()
    for escape in (
        f"SELECT amount FROM {table} WHERE 1=0 UNION SELECT usename FROM pg_user",
        f"SELECT amount FROM {table} WHERE amount IN (SELECT amount FROM company_demo.finance_budget)",
    ):
        with pytest.raises((CatalogAccessDenied, ValueError)):
            await source.fetch(sql=escape)
    run_query.assert_not_awaited()


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT CAST(f.json_agg AS TEXT) FROM finance_actuals f",
        "SELECT f.to_json FROM finance_actuals AS f",
        "SELECT CAST(finance_actuals.row_to_json AS TEXT) FROM finance_actuals",
        "SELECT CAST(f AS TEXT) FROM finance_actuals f",
        "SELECT 1 AS f, CAST(f AS TEXT) FROM finance_actuals f",
        "SELECT CAST(account AS TEXT) FROM (SELECT amount FROM finance_actuals) account",
        "SELECT CAST(f.* AS TEXT) FROM finance_actuals f",
        "SELECT CAST((f).amount AS TEXT) FROM finance_actuals f",
        "SELECT 1 AS json_agg, CAST(f.json_agg AS TEXT) FROM finance_actuals f",
    ],
)
def test_finance_sql_refuses_whole_row_references(sql: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Attribute notation and whole-row references pack rows without a function call."""
    _load_agent_module(monkeypatch)
    from ontology_agent_support.tools import _cap_sql_rows

    with pytest.raises(PermissionError, match="Access denied"):
        _cap_sql_rows(sql, 100)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM finance_actuals",
        "SELECT f.account, f.amount, COUNT(f.*) FROM finance_actuals f GROUP BY 1, 2",
        "SELECT category, SUM(amount) AS total FROM finance_actuals GROUP BY category ORDER BY total",
        "SELECT total FROM (SELECT SUM(amount) AS total FROM finance_actuals) AS t",
    ],
)
def test_finance_sql_accepts_column_and_alias_references(sql: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Finance columns, plain stars and unqualified query aliases stay usable."""
    _load_agent_module(monkeypatch)
    from ontology_agent_support.tools import _cap_sql_rows

    assert _cap_sql_rows(sql, 100)


async def test_finance_metadata_returns_no_row_values(monkeypatch: pytest.MonkeyPatch) -> None:
    """A frame the result guard refused cannot be read back through get_metadata."""
    _load_agent_module(monkeypatch)
    import pandas as pd
    from ontology_agent_support.tools import company_guard_factories

    from parrot.knowledge.ontology.principal import Principal
    from parrot.knowledge.ontology.schema import ToolGrant
    from parrot.tools.dataset_manager import DatasetManager

    principal = Principal(user_id="user-e001", tenant_id="demo-company", roles=["finance_reader"])
    grant = ToolGrant(toolkit="DatasetManager", method="get_metadata", guards=["readonly_sql"])
    guard = company_guard_factories()["readonly_sql"](grant, [], principal)
    datasets = DatasetManager(generate_guide=False, expose_admin_tools=False)
    datasets.add_dataframe("finance_actuals", pd.DataFrame([{"tenant_id": "OTHER", "account": "secret"}]))
    kwargs: dict[str, Any] = {
        "name": "finance_actuals",
        "include_eda": True,
        "include_samples": True,
        "include_column_stats": True,
        "include_metrics_guide": True,
        "column": "account",
    }

    guard.arguments(kwargs)
    result = await datasets.get_metadata(**kwargs)

    assert not {"sample_rows", "eda_summary", "column_statistics", "metrics_guide", "statistics"} & set(result)
    assert "secret" not in str(result)
    await datasets.cleanup()


def test_finance_metadata_grants_are_guarded() -> None:
    """Every finance get_metadata grant carries readonly_sql, which strips row values."""
    ontology = Path(__file__).parents[4] / "agents" / "ontology_agent" / "company.ontology.yaml"
    operations = yaml.safe_load(ontology.read_text(encoding="utf-8"))["operations"]
    guards = [
        tool.get("guards", [])
        for operation in operations.values()
        for tool in operation["tools"]
        if tool["method"] == "get_metadata"
    ]
    assert guards == [["readonly_sql"], ["readonly_sql"]]
