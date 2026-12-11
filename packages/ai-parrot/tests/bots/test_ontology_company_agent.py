"""Company ontology agent identity, ontology-scoped tool exposure, policy guardrails, and isolation tests."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import sys
from contextvars import ContextVar
from datetime import date
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest

from parrot.clients.base import AbstractClient
from parrot.knowledge.ontology.schema import ContextEnvelope
from parrot.models import AIMessage
from parrot.models.responses import CompletionUsage


def _repo_root() -> Path:
    """Return the repository root derived from this test module."""
    return Path(__file__).resolve().parents[4]


def _load_agent_module(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Import the example from its declared repository path without relying on cwd."""
    root = _repo_root()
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


def _principal(user_id: str = "employee-1", *roles: str, tenant_id: str = "demo-company") -> dict[str, Any]:
    """Build the trusted ambient projection accepted by the example agent."""
    return {
        "user_id": user_id,
        "tenant_id": tenant_id,
        "roles": list(roles),
        "channel": "test",
    }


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
async def test_identity_files_loaded_and_rendered(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """IdentityMixin loads role, goal, capabilities, backstory, and rationale from identity/*.md."""
    module, agent, _client = await _configured_agent(tmp_path, monkeypatch)

    assert agent.enable_identity is True
    assert agent.agent_id == "ontology_agent"
    assert agent.assets_dir == agent.agents_dir / "ontology_agent"
    assert agent.identity_dir is None
    assert agent._identity_dir_resolved == agent.assets_dir / "identity"
    assert not hasattr(module, "_ASSETS_DIR")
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
    module, agent, _client = await _configured_agent(tmp_path, monkeypatch)

    assert agent.enable_tools is True
    assert agent.auto_tool_detection is True
    # Only the framework's compaction recovery tool may be registered globally; zero business tools.
    assert set(agent.tool_manager.list_tools()) <= {"read_omitted_content"}
    assert agent._discover_strategies("anything") == [module.RoutingType.GRAPH_PAGEINDEX]

    monkeypatch.setattr(module, "ambient_permission_context", lambda: _principal("finance-user", "finance_reader"))
    result = await agent.ontology_process("Explain the finance chapter", {}, "demo-company")

    assert isinstance(result, ContextEnvelope)
    assert result.state == "ok"
    assert result.context is not None
    assert result.context.source == "ontology"
    assert result.context.metadata["chapters"] == ["finance"]
    assert result.context.metadata["authorized_tools"] == ["dataset_get_metadata", "dataset_fetch_dataset"]
    assert "dataset_fetch_dataset" in (result.context.tool_hint or "")
    assert agent._turn_tool_scope.get() is None
    await agent.shutdown()
    assert agent._company_configured is False


@pytest.mark.asyncio
async def test_four_chapters_ontology_plane_by_role(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Each role receives only its authorized ontology chapters, skills, and tools."""
    module, demo_agent, _ = await _configured_agent(tmp_path / "demo", monkeypatch, mode="demo")

    current_principal: dict[str, Any] = {}
    monkeypatch.setattr(module, "ambient_permission_context", lambda: current_principal)

    # 1. Finance reader -> finance only
    current_principal.clear()
    current_principal.update(_principal("finance-user", "finance_reader"))
    fin = await demo_agent.ontology_process("finance summary", {}, "demo-company")
    assert fin.state == "ok" and fin.context is not None
    assert fin.context.metadata["chapters"] == ["finance"]
    assert fin.context.metadata["skills"] == ["finance-analysis"]
    assert fin.context.metadata["authorized_tools"] == ["dataset_get_metadata", "dataset_fetch_dataset"]

    # 2. Seed employee (Ana Demo) -> hr + labor (self-service) + finance (her roles include finance_reader)
    current_principal.clear()
    current_principal.update(_principal("user-e001", "employee"))
    emp = await demo_agent.ontology_process("my contracts", {}, "demo-company")
    assert emp.state == "ok" and emp.context is not None
    assert emp.context.metadata["chapters"] == ["hr", "labor"]
    assert set(emp.context.metadata["skills"]) == {"employee-directory", "labor-management"}
    assert set(emp.context.metadata["authorized_tools"]) == {
        "employee_profile",
        "employees_by_department",
        "labor_records",
    }

    # 3. Operations reader in demo mode -> operations chapter present, Jira marked unavailable, zero Jira tools
    current_principal.clear()
    current_principal.update(_principal("ops-user", "operations_reader"))
    ops_demo = await demo_agent.ontology_process("list Jira incidents in NAV", {}, "demo-company")
    assert ops_demo.state == "ok" and ops_demo.context is not None
    assert ops_demo.context.metadata["chapters"] == ["operations"]
    assert ops_demo.context.metadata["skills"] == ["jira-operations"]
    assert ops_demo.context.metadata["authorized_tools"] == []
    assert ops_demo.context.metadata["source_status"]["operations"].startswith("unavailable:")
    await demo_agent.shutdown()

    # 4. Operations reader in connected mode -> read-only Jira tools authorized
    _, connected_agent, _ = await _configured_agent(tmp_path / "connected", monkeypatch, mode="connected")
    ops_live = await connected_agent.ontology_process("list Jira incidents in NAV", {}, "demo-company")
    assert ops_live.state == "ok" and ops_live.context is not None
    assert ops_live.context.metadata["chapters"] == ["operations"]
    assert ops_live.context.metadata["source_status"]["operations"] == "available"
    assert ops_live.context.metadata["authorized_tools"] == [
        "jira_aggregate_data",
        "jira_count_issues",
        "jira_search_issues",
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
    assert [tool.name for tool in call["tools"]] == ["dataset_get_metadata", "dataset_fetch_dataset"]
    governed_context = call["system_prompt"].split("<knowledge_context>\n", 1)[1].split("\n</knowledge_context>", 1)[0]
    assert "[Source: ontology]" in governed_context
    assert "finance-analysis" in governed_context
    assert "Tool hint:" in governed_context
    assert agent._turn_tool_scope.get() is None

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
    assert agent._turn_tool_scope.get() is None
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
    """Materialized tools enforce dataset, self-service labor, and Jira project/row policy boundaries."""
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
    assert "Access denied" in (finance_outcomes["bad_dataset"].error or "")
    assert finance_outcomes["bad_sql"].status == "error"
    assert "Access denied" in (finance_outcomes["bad_sql"].error or "")

    # 2. Labor guardrail (target_is_self): E001 can read E001, denied on E002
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
    assert "Access denied" in (labor_outcomes["other"].error or "")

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
    for key in ("bad_project", "no_project", "negated", "too_many"):
        assert jira_outcomes[key].status == "error"
        assert "Access denied" in (jira_outcomes[key].error or "")
    await connected_agent.shutdown()


@pytest.mark.asyncio
async def test_demo_principal_maps_http_identity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Map an authenticated HTTP caller to the seed employee; leave every other caller untouched."""
    from pydantic import ValidationError

    from parrot.auth.permission import PermissionContext, UserSession

    module, agent, _client = await _configured_agent(
        tmp_path, monkeypatch, demo_principals={"35": "E001", "42": "user-e002"}
    )
    from ontology_agent_support.models import CompanyAgentConfig

    current: Any = PermissionContext(
        session=UserSession(user_id="35", tenant_id="navigator", roles=frozenset({"superuser"})),
        channel="http",
    )
    monkeypatch.setattr(module, "ambient_permission_context", lambda: current)
    assert agent._get_permission_context() == {
        "user_id": "user-e001",
        "tenant_id": "demo-company",
        "roles": ["employee", "finance_reader"],
        "channel": "http",
    }

    principal = agent._get_permission_context()
    assert agent._caller_identity(principal) == {
        "tenant": "demo-company",
        "roles": ["employee", "finance_reader"],
        "employee_id": "E001",
        "name": "Ana Demo",
        "department": "Finance",
        "login": {"user_id": "35"},
    }

    current = PermissionContext(
        session=UserSession(
            user_id="35",
            tenant_id="navigator",
            roles=frozenset(),
            metadata={"username": "jdoe", "email": "jdoe@example.com", "groups": []},
        ),
        channel="http",
    )
    envelope = await agent.ontology_process("Who am I?", {}, "demo-company")
    assert envelope.state == "ok" and envelope.context is not None
    caller_block = envelope.context.graph_context[0]["caller"]
    assert caller_block["name"] == "Ana Demo" and caller_block["employee_id"] == "E001"
    assert caller_block["login"] == {"user_id": "35", "username": "jdoe", "email": "jdoe@example.com"}
    assert "finance" in envelope.context.metadata["chapters"]

    current = PermissionContext(session=UserSession(user_id="42", tenant_id="42", roles=frozenset()), channel="http")
    assert agent._get_permission_context()["user_id"] == "user-e002"
    assert agent._get_permission_context()["roles"] == ["employee", "hr_reader"]

    current = PermissionContext(
        session=UserSession(user_id="99", tenant_id="navigator", roles=frozenset()), channel="http"
    )
    assert agent._get_permission_context()["tenant_id"] == "navigator"
    assert (await agent.ontology_process("finance", {}, "demo-company")).state == "denied"

    current = {"user_id": "35", "tenant_id": "other", "roles": [], "channel": "test"}
    assert agent._get_permission_context()["tenant_id"] == "other"
    assert (await agent.ontology_process("finance", {}, "demo-company")).state == "denied"

    current = None
    assert agent._get_permission_context() == {}
    assert (await agent.ontology_process("finance", {}, "demo-company")).state == "denied"
    await agent.shutdown()

    with pytest.raises(ValidationError, match="demo mode"):
        CompanyAgentConfig(
            graph_root=tmp_path / "x", tenant_id="demo-company", mode="connected", llm="stub", demo_principals="35:E001"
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
                graph_root=tmp_path / "x", tenant_id="demo-company", mode="demo", llm="stub", demo_principals=malformed
            )
    unknown = module.CompanyOntologyAgent(
        company_config=CompanyAgentConfig(
            graph_root=tmp_path / "unknown",
            tenant_id="demo-company",
            mode="demo",
            llm="stub",
            demo_principals={"35": "E999"},
        ),
        llm=_StubOntologyClient(),
        injection_detection=False,
    )
    with pytest.raises(ValueError, match="COMPANY_DEMO_PRINCIPALS"):
        await unknown.configure()


@pytest.mark.asyncio
async def test_policy_revision_changes_authorized_plane(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Disabling policies in SQLite updates the ontology plane and authorized tools without code changes."""
    module, agent, _client = await _configured_agent(tmp_path, monkeypatch)

    monkeypatch.setattr(module, "ambient_permission_context", lambda: _principal("finance-user", "finance_reader"))
    first = await agent.ontology_process("Explain the finance chapter", {}, "demo-company")
    assert first.state == "ok" and first.context is not None
    assert "policy-finance-overview" in first.context.metadata["policy_ids"]
    assert first.context.metadata["revisions"]["policy-finance-overview"] == 1

    policy = await agent._ont_graph_store.get_document(
        agent._company_tenant_context,
        "policies",
        "policy-finance-overview",
    )
    assert policy is not None
    policy.update({"revision": 2, "enabled": False})
    await agent._ont_graph_store.upsert_nodes(
        agent._company_tenant_context,
        "policies",
        [policy],
        "policy_id",
    )
    second = await agent.ontology_process("Explain the finance chapter", {}, "demo-company")
    assert second.state == "ok" and second.context is not None
    assert "policy-finance-overview" not in second.context.metadata["policy_ids"]
    await agent.shutdown()


@pytest.mark.asyncio
async def test_terminal_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Graph failures terminate without PageIndex, vector fallback, or leaking driver secrets."""
    module, agent, _client = await _configured_agent(tmp_path, monkeypatch)

    monkeypatch.setattr(module, "ambient_permission_context", lambda: _principal("finance-user", "finance_reader"))
    agent._pageindex_retriever = AsyncMock()
    agent._ont_vector_store = AsyncMock()
    agent._ont_graph_store.get_all_nodes = AsyncMock(side_effect=RuntimeError("driver secret"))

    result = await agent.ontology_process("Explain finance", {}, "demo-company")

    assert result.state == "tool_failed"
    assert result.error == "Company operation catalog is unavailable."
    agent._pageindex_retriever.retrieve.assert_not_awaited()
    agent._ont_vector_store.similarity_search.assert_not_awaited()
    assert "secret" not in result.error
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

    assert seen["finance-turn"] == ["dataset_get_metadata", "dataset_fetch_dataset"]
    assert set(seen["employee-turn"]) == {"employee_profile", "employees_by_department", "labor_records"}
    assert agent._turn_tool_scope.get() is None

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
    assert agent._turn_tool_scope.get() is None
    await agent.shutdown()


def test_selection_maps_literal_null_words_to_none(monkeypatch: pytest.MonkeyPatch) -> None:
    """LLMs emit the string 'null'/'None' for unset values; CompanySelection still validates them as None."""
    _load_agent_module(monkeypatch)
    from ontology_agent_support.models import CompanySelection

    selection = CompanySelection.model_validate(
        {
            "decision": "operation",
            "operation_id": "jira_search_aggregate",
            "arguments": {"employee_id": "null", "start_date": "None", "end_date": ""},
            "clarification": "null",
        }
    )
    assert selection.arguments.employee_id is None
    assert selection.arguments.start_date is None
    assert selection.arguments.end_date is None
    assert selection.clarification is None


def test_seed_allows_nav_and_not_finance_for_jira() -> None:
    """The real Jira project NAV is allowed on every Jira policy and on the source; FINANCE is not."""
    seed = json.loads((_repo_root() / "agents/ontology_agent/company.seed.json").read_text(encoding="utf-8"))
    jira_policies = [p for p in seed["policies"] if p["operation_id"].startswith("jira_")]
    assert len(jira_policies) == 3
    for policy in jira_policies:
        assert "NAV" in policy["projects"] and "FINANCE" not in policy["projects"]
    source = next(src for src in seed["sources"] if src["_key"] == "jira")
    assert "NAV" in source["projects"]


@pytest.mark.asyncio
async def test_company_toolkit_factories(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Demo: datasets and workforce build request-owned toolkits; Jira raises SourceUnavailable without side effects."""
    _load_agent_module(monkeypatch)
    from ontology_agent_support.models import CompanyAgentConfig
    from ontology_agent_support.tools import company_toolkit_factories
    import parrot_tools.jiratoolkit as jira_module

    from parrot.knowledge.ontology.guarded_tools import SourceUnavailable, ToolBuildRequest
    from parrot.knowledge.ontology.principal import Principal
    from parrot.tools.dataset_manager import DatasetManager
    from parrot.tools.manager import ToolManager
    from parrot.tools.toolkit import AbstractToolkit
    from parrot_tools.demo_workforce import DemoWorkforceToolkit

    assets_dir = _repo_root() / "agents" / "ontology_agent"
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
    """readonly_sql and jql_projects deny mutating SQL, multi-statements, negated/unauthorized projects."""
    _load_agent_module(monkeypatch)
    from ontology_agent_support.tools import company_guard_factories

    from parrot.knowledge.ontology.policy import GraphPolicy
    from parrot.knowledge.ontology.principal import Principal
    from parrot.knowledge.ontology.schema import AuthorizationRule, AuthorizationSpec, ToolGrant

    factories = company_guard_factories()
    assert set(factories) == {"readonly_sql", "jql_projects"}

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
    readonly_sql = factories["readonly_sql"](sql_grant, [finance_policy], principal)

    # Allowed SQL shapes (including absent/None)
    readonly_sql({})
    readonly_sql({"sql": None})
    readonly_sql({"sql": "SELECT period_start, amount FROM finance_actuals LIMIT 5"})
    readonly_sql({"sql": "WITH totals AS (SELECT 1 AS n) SELECT * FROM totals;"})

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
    jql_projects({"jql": "project = 'demo' ORDER BY updated DESC"})
    jql_projects({"jql": "project in (NAV, DEMO)", "max_results": 99999})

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
