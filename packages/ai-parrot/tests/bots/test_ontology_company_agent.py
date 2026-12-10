"""Company ontology agent routing, policy, and isolation integration tests."""

from __future__ import annotations

import asyncio
import importlib.util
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


class _SelectionClient(AbstractClient):
    """Offline client whose structured selection is controlled by each test."""

    client_type = "company-test"
    supported_models = ["stub"]

    def __init__(self) -> None:
        """Initialize an offline client and an inspectable structured invocation mock."""
        super().__init__(model="stub")
        self.selection: Any = None
        self.selector: Any = None
        self.invoke = AsyncMock(side_effect=self._invoke_selection)

    async def get_client(self) -> "_SelectionClient":
        """Return this in-process client."""
        return self

    async def ask(self, prompt: str, **kwargs: Any) -> Any:
        """Return a deterministic synthesis value; agent tests exercise the graph envelope directly."""
        return "ok"

    async def ask_stream(self, prompt: str, **kwargs: Any) -> Any:
        """Yield one deterministic synthesis chunk."""
        yield "ok"

    async def resume(self, session_id: str, user_input: str, state: Any) -> Any:
        """Return a deterministic resumed synthesis value."""
        return "ok"

    async def invoke(self, prompt: str, **kwargs: Any) -> Any:
        """Satisfy the abstract structured-invocation contract."""
        return await self._invoke_selection(prompt, **kwargs)

    async def _invoke_selection(self, prompt: str, **kwargs: Any) -> Any:
        """Wrap the selected model in the minimal ``InvokeResult.output`` contract."""
        output = self.selector(prompt) if self.selector is not None else self.selection

        class _Result:
            """Minimal structured invocation result."""

            def __init__(self, value: Any) -> None:
                self.output = value

        return _Result(output)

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
) -> tuple[Any, Any, _SelectionClient]:
    """Load and configure one agent with an isolated real SQLite graph."""
    module = _load_agent_module(monkeypatch)
    from ontology_agent_support.models import CompanyAgentConfig

    client = _SelectionClient()
    config = CompanyAgentConfig(
        graph_root=tmp_path / "graph",
        tenant_id="demo-company",
        mode=mode,
        llm="stub",
        demo_principals=demo_principals,
    )
    agent = module.CompanyOntologyAgent(company_config=config, llm=client, injection_detection=False)
    await agent.configure()
    return module, agent, client


@pytest.mark.asyncio
async def test_import_and_lifecycle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Import without credentials or network, then configure, query, and shut down with a simulated client."""
    module, agent, client = await _configured_agent(tmp_path, monkeypatch)
    from ontology_agent_support.models import CompanyArguments, CompanySelection

    monkeypatch.setattr(module, "ambient_permission_context", lambda: _principal("finance-user", "finance_reader"))
    client.selection = CompanySelection(
        decision="operation",
        operation_id="finance_overview",
        arguments=CompanyArguments(),
        clarification=None,
    )

    result = await agent.ontology_process("Explain the finance chapter", {}, "demo-company")

    assert isinstance(result, ContextEnvelope)
    assert result.state == "ok"
    assert result.context is not None
    assert result.context.metadata["policy_id"] == "policy-finance-overview"
    assert result.tool_result is not None and result.tool_result["steps"] == {}
    assert agent._discover_strategies("anything") == [module.RoutingType.GRAPH_PAGEINDEX]
    assert not getattr(agent, "tools", [])
    assert agent._company_context.get() is None
    await agent.shutdown()
    assert agent._company_configured is False


@pytest.mark.asyncio
async def test_four_chapters_end_to_end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Route real SQLite policy and skills through finance, HR, labor, and terminal demo Jira handling."""
    module, agent, client = await _configured_agent(tmp_path, monkeypatch)
    from ontology_agent_support.models import CompanyArguments, CompanySelection

    cases = [
        (
            _principal("finance-user", "finance_reader"),
            CompanySelection(
                decision="operation",
                operation_id="finance_overview",
                arguments=CompanyArguments(),
                clarification=None,
            ),
            "ok",
            "finance",
        ),
        (
            _principal("user-e001", "employee"),
            CompanySelection(
                decision="operation",
                operation_id="employee_profile",
                arguments=CompanyArguments(employee_id="E001"),
                clarification=None,
            ),
            "ok",
            "hr",
        ),
        (
            _principal("user-e001", "employee"),
            CompanySelection(
                decision="operation",
                operation_id="labor_records",
                arguments=CompanyArguments(employee_id="E001", record_kind="contracts"),
                clarification=None,
            ),
            "ok",
            "labor",
        ),
        (
            _principal("operations-user", "operations_reader"),
            CompanySelection(
                decision="operation",
                operation_id="jira_search",
                arguments=CompanyArguments(project="DEMO", start_date="2026-01-01", end_date="2026-01-31"),
                clarification=None,
            ),
            "tool_failed",
            None,
        ),
    ]
    current_principal: dict[str, Any] = {}
    monkeypatch.setattr(module, "ambient_permission_context", lambda: current_principal)

    for principal, selection, expected_state, chapter in cases:
        current_principal.clear()
        current_principal.update(principal)
        client.selection = selection
        result = await agent.ontology_process("Run the selected bounded operation", {}, "demo-company")
        assert result.state == expected_state
        if chapter is not None:
            assert result.context is not None and result.context.metadata["chapter"] == chapter
            assert result.context.metadata["skills"]

    assert client.invoke.await_count == 4
    assert all(call.kwargs["use_tools"] is False for call in client.invoke.await_args_list)
    await agent.shutdown()


@pytest.mark.asyncio
async def test_demo_principal_maps_http_identity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Map an authenticated HTTP caller to the seed employee; leave every other caller untouched."""
    from pydantic import ValidationError

    from parrot.auth.permission import PermissionContext, UserSession

    module, agent, _client = await _configured_agent(
        tmp_path, monkeypatch, demo_principals={"35": "E001", "42": "user-e002"}
    )
    from ontology_agent_support.models import CompanyAgentConfig, CompanyArguments, CompanySelection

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
    _client.selection = CompanySelection(decision="identity", arguments=CompanyArguments())
    identity = await agent.ontology_process("Who am I?", {}, "demo-company")
    assert identity.state == "ok" and identity.context.source == "company-identity"
    who = identity.context.graph_context[0]
    assert who["name"] == "Ana Demo" and who["employee_id"] == "E001" and "finance" in who["chapters"]
    assert who["login"] == {"user_id": "35", "username": "jdoe", "email": "jdoe@example.com"}
    selector_prompt = _client.invoke.await_args.args[0]
    assert "employee E001 (Ana Demo, Finance)" in selector_prompt
    assert "use E001 as employee_id" in selector_prompt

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
        llm=_SelectionClient(),
        injection_detection=False,
    )
    with pytest.raises(ValueError, match="COMPANY_DEMO_PRINCIPALS"):
        await unknown.configure()


@pytest.mark.asyncio
async def test_selection_and_identity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Reject absent/mismatched identity and invented or incomplete selections before source execution."""
    module, agent, client = await _configured_agent(tmp_path, monkeypatch)
    from ontology_agent_support.models import CompanyArguments, CompanySelection

    current_principal: dict[str, Any] | None = None
    monkeypatch.setattr(module, "ambient_permission_context", lambda: current_principal)
    assert (await agent.ontology_process("finance", {}, "demo-company")).state == "denied"
    assert client.invoke.await_count == 0

    current_principal = _principal("finance-user", "finance_reader", tenant_id="other")
    assert (await agent.ontology_process("finance", {}, "demo-company")).state == "denied"
    assert client.invoke.await_count == 0

    current_principal = _principal("finance-user", "finance_reader")
    client.selection = CompanySelection(
        decision="operation",
        operation_id="invented_operation",
        arguments=CompanyArguments(),
        clarification=None,
    )
    invented = await agent.ontology_process("invent something", {}, "demo-company")
    assert invented.state == "ambiguous"

    client.selection = CompanySelection(
        decision="operation",
        operation_id="finance_monthly_summary",
        arguments=CompanyArguments(),
        clarification=None,
    )
    incomplete = await agent.ontology_process("monthly finance", {}, "demo-company")
    assert incomplete.state == "ambiguous"
    assert incomplete.clarification["operation"] == "finance_monthly_summary"
    assert incomplete.clarification["missing"] == ["end_date", "start_date"]
    rendered = agent._format_non_ok_envelope(incomplete)
    assert rendered.startswith("Ambiguous reference 'monthly finance'. No operation ran.")
    assert "It still needs: end_date (the last day of the period); start_date" in rendered
    assert "labor_records (" in rendered
    assert "_format_non_ok_envelope" not in vars(module.CompanyOntologyAgent)
    assert 'Example question for it: "Summarize the finances of January 2026."' in rendered
    assert 'example: "Show the contracts of E001 for 2026."' in rendered
    assert set(module._OPERATION_EXAMPLES) == set(module._ARGUMENT_CONTRACTS) == set(module._OPERATION_DESCRIPTIONS)

    current_principal = _principal("finance-user", "finance_reader", "employee")
    client.selection = CompanySelection(
        decision="operation",
        operation_id="employee_profile",
        arguments=CompanyArguments(employee_id="E001", start_date="2026-01-01", end_date="2026-12-31"),
    )
    period = await agent.ontology_process("employee current year E001", {}, "demo-company")
    assert period.state == "ambiguous" and period.clarification["missing"] == []
    assert "It does not accept: end_date, start_date." in agent._format_non_ok_envelope(period)

    client.selection = CompanySelection(
        decision="operation", operation_id="labor_records", arguments=CompanyArguments(employee_id="E001")
    )
    labor = agent._format_non_ok_envelope(await agent.ontology_process("E001 this year", {}, "demo-company"))
    assert "It still needs: record_kind (one of contracts, time_entries, leave_balances, absences)." in labor

    client.selection = CompanySelection(
        decision="clarification", arguments=CompanyArguments(), clarification="Which chapter?"
    )
    unlinked = await agent._select_operation("my contracts", {}, agent._caller_identity(current_principal))
    assert unlinked is not None and "without an employee record" in client.invoke.await_args.args[0]
    noted = await agent.ontology_process("numbers", {}, "demo-company")
    assert "Selector note: Which chapter?" in agent._format_non_ok_envelope(noted)
    denied = module.ContextEnvelope(state="denied", denial_reason="nope")
    assert agent._format_non_ok_envelope(denied) == "Access denied: nope"

    client.selection = CompanySelection(decision="capabilities", arguments=CompanyArguments())
    capabilities = await agent.ontology_process("what are you able to do?", {}, "demo-company")
    assert capabilities.state == "ok" and capabilities.tool_result is None
    assert capabilities.context.source == "company-capabilities"
    listed = {item["operation"]: item for item in capabilities.context.graph_context}
    assert {"finance_overview", "finance_monthly_summary", "finance_budget_variance"} <= set(listed)
    assert not any(operation.startswith("jira_") for operation in listed)
    assert listed["finance_monthly_summary"]["needs"] == ["end_date", "start_date"]
    assert listed["finance_overview"]["example"] == "What does the finance chapter cover?"
    assert "Source: company-capabilities" in agent._format_envelope_context(capabilities)
    assert agent._company_context.get() is None
    await agent.shutdown()


@pytest.mark.asyncio
async def test_policy_revision_changes_decision(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Changing a policy revision in another graph changes the same prompt's decision without code changes."""
    module, agent, client = await _configured_agent(tmp_path, monkeypatch)
    from ontology_agent_support.models import CompanyArguments, CompanySelection

    monkeypatch.setattr(module, "ambient_permission_context", lambda: _principal("finance-user", "finance_reader"))
    client.selection = CompanySelection(
        decision="operation",
        operation_id="finance_overview",
        arguments=CompanyArguments(),
        clarification=None,
    )
    prompt = "Explain the finance chapter"
    first = await agent.ontology_process(prompt, {}, "demo-company")
    assert first.state == "ok" and first.context is not None
    assert first.context.metadata["revision"] == 1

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
    second = await agent.ontology_process(prompt, {}, "demo-company")
    assert second.state == "ambiguous"
    assert second.context is None and second.tool_result is None
    await agent.shutdown()


@pytest.mark.asyncio
async def test_terminal_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Graph and selection failures terminate without PageIndex, vector, or business-source fallback."""
    module, agent, client = await _configured_agent(tmp_path, monkeypatch)
    from ontology_agent_support.models import CompanyArguments, CompanySelection

    monkeypatch.setattr(module, "ambient_permission_context", lambda: _principal("finance-user", "finance_reader"))
    client.selection = CompanySelection(
        decision="operation",
        operation_id="finance_overview",
        arguments=CompanyArguments(),
        clarification=None,
    )
    agent._pageindex_retriever = AsyncMock()
    agent._ont_vector_store = AsyncMock()
    agent._ont_graph_store.execute_pattern = AsyncMock(side_effect=RuntimeError("driver secret"))

    result = await agent.ontology_process("Explain finance", {}, "demo-company")

    assert result.state == "tool_failed"
    assert result.error == "Company graph returned no governed result."
    agent._pageindex_retriever.retrieve.assert_not_awaited()
    agent._ont_vector_store.similarity_search.assert_not_awaited()
    assert "secret" not in result.error
    await agent.shutdown()


@pytest.mark.asyncio
async def test_concurrent_context(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Interleaved requests retain their own principal and selection and restore context after cancellation."""
    module, agent, client = await _configured_agent(tmp_path, monkeypatch)
    from ontology_agent_support.models import CompanyArguments, CompanySelection

    ambient: ContextVar[dict[str, Any] | None] = ContextVar("test_company_principal", default=None)
    monkeypatch.setattr(module, "ambient_permission_context", ambient.get)

    def choose(prompt: str) -> CompanySelection:
        if "profile E001" in prompt:
            return CompanySelection(
                decision="operation",
                operation_id="employee_profile",
                arguments=CompanyArguments(employee_id="E001"),
                clarification=None,
            )
        return CompanySelection(
            decision="operation",
            operation_id="labor_records",
            arguments=CompanyArguments(employee_id="E002", record_kind="leave_balances"),
            clarification=None,
        )

    client.selector = choose

    async def run(query: str, principal: dict[str, Any]) -> ContextEnvelope:
        token = ambient.set(principal)
        try:
            await asyncio.sleep(0)
            return await agent.ontology_process(query, {}, "demo-company")
        finally:
            ambient.reset(token)

    profile, labor = await asyncio.gather(
        run("profile E001", _principal("employee-1", "employee")),
        run("labor E002", _principal("hr-user", "hr_reader")),
    )
    assert profile.state == "ok" and labor.state == "ok"
    assert profile.context is not None and profile.context.metadata["operation_id"] == "employee_profile"
    assert labor.context is not None and labor.context.metadata["operation_id"] == "labor_records"
    assert profile.tool_result != labor.tool_result
    assert agent._company_context.get() is None

    entered = asyncio.Event()
    release = asyncio.Event()
    original_execute = agent._ont_graph_store.execute_pattern

    async def blocked_execute(*args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        entered.set()
        await release.wait()
        return await original_execute(*args, **kwargs)

    agent._ont_graph_store.execute_pattern = blocked_execute
    cancelled = asyncio.create_task(run("profile E001", _principal("employee-1", "employee")))
    await entered.wait()
    cancelled.cancel()
    with pytest.raises(asyncio.CancelledError):
        await cancelled
    release.set()
    assert agent._company_context.get() is None
    await agent.shutdown()


RECORDED_JIRA_SELECTION = {
    "decision": "operation",
    "operation_id": "jira_count_by_status",
    "arguments": {
        "project": "DEMO",
        "start_date": "2026-01-01",
        "end_date": "2026-01-31",
        "employee_id": "",
        "department": "",
        "record_kind": None,
    },
    "clarification": "Contaré las incidencias por estado del proyecto DEMO en enero de 2026.",
}


@pytest.mark.asyncio
async def test_selection_prompt_has_today(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The recorded invoke() prompt carries today's ISO date and the relative-period rule (AC13)."""
    module, agent, client = await _configured_agent(tmp_path, monkeypatch)
    from ontology_agent_support.models import CompanyArguments, CompanySelection

    monkeypatch.setattr(module, "ambient_permission_context", lambda: _principal("finance-user", "finance_reader"))
    client.selection = CompanySelection(
        decision="operation",
        operation_id="finance_overview",
        arguments=CompanyArguments(),
        clarification=None,
    )

    result = await agent.ontology_process("Show me finance last month", {}, "demo-company")

    assert result.state == "ok"
    assert client.invoke.await_args is not None
    prompt = client.invoke.await_args.args[0]
    assert f"Today's date: {date.today().isoformat()}." in prompt
    assert "Resolve relative periods (this month, last month, yesterday) against today's date;" in prompt
    assert "never assume a year the query neither states nor implies relative to today." in prompt
    assert "Set decision to 'operation' or 'clarification'." in prompt
    await agent.shutdown()


def test_recorded_jira_payload_parses(monkeypatch: pytest.MonkeyPatch) -> None:
    """The recorded Gemini Jira payload validates and _selection_arguments_complete is True (AC16)."""
    module = _load_agent_module(monkeypatch)
    from ontology_agent_support.models import CompanySelection

    selection = CompanySelection.model_validate(RECORDED_JIRA_SELECTION)

    assert selection.decision == "operation"
    assert selection.operation_id == "jira_count_by_status"
    assert selection.clarification is None
    assert selection.arguments.project == "DEMO"
    assert selection.arguments.start_date == date(2026, 1, 1)
    assert selection.arguments.end_date == date(2026, 1, 31)
    assert selection.arguments.employee_id is None
    assert selection.arguments.department is None
    assert selection.arguments.record_kind is None
    assert module.CompanyOntologyAgent._selection_arguments_complete(selection) is True


@pytest.mark.asyncio
async def test_agent_uses_rag_prompt_builder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The configured agent has a rag PromptBuilder, its name, the four chapters and the outcome rules (AC11)."""
    module, agent, _client = await _configured_agent(tmp_path, monkeypatch)

    assert agent.prompt_builder is not None
    assert agent._system_prompt_base == ""
    system_prompt = await agent.create_system_prompt(vector_context="probe")
    knowledge_scope = system_prompt.split("<knowledge_scope>", 1)[1].split("</knowledge_scope>", 1)[0]
    rag_policy = system_prompt.split("<rag_policy>", 1)[1].split("</rag_policy>", 1)[0]

    assert "Company Ontology Agent" in system_prompt
    for description in module._CHAPTER_DESCRIPTIONS.values():
        assert description in knowledge_scope
    assert module._GOVERNED_OUTCOME_RULES in rag_policy
    await agent.shutdown()


@pytest.mark.asyncio
async def test_agent_ask_reaches_governed_context(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Offline ask() with a bound identity puts the governed result inside <knowledge_context> (AC12)."""
    _module, agent, client = await _configured_agent(tmp_path, monkeypatch)
    from ontology_agent_support.models import CompanyArguments, CompanySelection

    question = "Explain the finance chapter"
    client.selection = CompanySelection(
        decision="operation",
        operation_id="finance_overview",
        arguments=CompanyArguments(),
        clarification=None,
    )
    client.ask = AsyncMock(
        return_value=AIMessage(
            input=question,
            output="ok",
            response="ok",
            model="stub",
            provider="stub",
            usage=CompletionUsage(),
        )
    )

    await agent.ask(
        question,
        permission_context=_principal("finance-user", "finance_reader"),
        use_conversation_history=False,
    )

    assert client.ask.await_args is not None
    system_prompt = client.ask.await_args.kwargs["system_prompt"]
    governed_context = system_prompt.rsplit("<knowledge_context>", 1)[1].split("</knowledge_context>", 1)[0]
    assert "[Source:" in governed_context
    assert "Tool result:" in governed_context
    assert "'steps': {}" in governed_context

    client.ask.reset_mock()
    await agent.ask(question, permission_context=None, use_conversation_history=False)

    assert client.ask.await_args is not None
    denied_prompt = client.ask.await_args.kwargs["system_prompt"]
    denied_context = denied_prompt.rsplit("<knowledge_context>", 1)[1].split("</knowledge_context>", 1)[0]
    assert "Access denied" in denied_context
    assert "Tool result:" not in denied_context
    assert "1000.00" not in denied_context
    assert "policy-finance-overview" not in denied_context
    await agent.shutdown()


def test_selection_maps_literal_null_words_to_none() -> None:
    """LLMs emit the string "null"/"None" for unset values; they must validate as None."""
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


def test_selection_sentinel_strings_become_none() -> None:
    """Sentinel strings such as "__NULL__" and ":null" are treated as not supplied; near misses are not."""
    import pytest
    from pydantic import ValidationError

    from ontology_agent_support.models import CompanyArguments

    args = CompanyArguments.model_validate(
        {"employee_id": "__null__", "start_date": "None", "end_date": ":null", "project": "NULL"}
    )
    assert args.employee_id is None and args.start_date is None
    assert args.end_date is None and args.project is None
    assert CompanyArguments.model_validate({"department": "NA", "project": "nullable"}).department == "NA"
    with pytest.raises(ValidationError):
        CompanyArguments.model_validate({"employee_id": "employee-1"})


def _prune(agent_cls: Any, selection: Any) -> Any:
    """Run the instance-level pruning on a minimal stand-in carrying only a logger."""
    import logging
    from types import SimpleNamespace

    return agent_cls._prune_undeclared_arguments(SimpleNamespace(logger=logging.getLogger("t")), selection)


def test_prune_drops_filler_and_keeps_declared_values(monkeypatch: pytest.MonkeyPatch) -> None:
    """Force-filled filler (record_kind, department) is dropped; declared arguments keep their values."""
    agent_cls = _load_agent_module(monkeypatch).CompanyOntologyAgent
    from ontology_agent_support.models import CompanySelection

    selection = CompanySelection.model_validate(
        {
            "decision": "operation",
            "operation_id": "jira_search",
            "arguments": {
                "project": "OPS",
                "start_date": "2026-01-01",
                "end_date": "2026-01-15",
                "department": "hr",
                "record_kind": "leave_balances",
            },
        }
    )
    pruned = _prune(agent_cls, selection)
    assert pruned.arguments.record_kind is None and pruned.arguments.department is None
    assert pruned.arguments.project == "OPS"
    assert pruned.arguments.start_date.isoformat() == "2026-01-01"
    assert pruned.arguments.end_date.isoformat() == "2026-01-15"
    assert agent_cls._selection_arguments_complete(pruned)


def test_prune_keeps_a_period_the_operation_cannot_honour(monkeypatch: pytest.MonkeyPatch) -> None:
    """A stated period on an operation without period arguments must end in a clarification, not a wrong answer."""
    agent_cls = _load_agent_module(monkeypatch).CompanyOntologyAgent
    from ontology_agent_support.models import CompanySelection

    selection = CompanySelection.model_validate(
        {
            "decision": "operation",
            "operation_id": "finance_overview",
            "arguments": {"start_date": "2026-01-01", "end_date": "2026-01-31"},
        }
    )
    assert not agent_cls._selection_arguments_complete(_prune(agent_cls, selection))


def test_prune_leaves_a_missing_required_argument_incomplete(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pruning never fills anything: a Jira selection without dates stays incomplete."""
    agent_cls = _load_agent_module(monkeypatch).CompanyOntologyAgent
    from ontology_agent_support.models import CompanySelection

    selection = CompanySelection.model_validate(
        {
            "decision": "operation",
            "operation_id": "jira_search",
            "arguments": {"project": "OPS", "record_kind": "contracts"},
        }
    )
    assert not agent_cls._selection_arguments_complete(_prune(agent_cls, selection))


def test_seed_allows_nav_and_not_finance_for_jira() -> None:
    """The real Jira project NAV is allowed on every Jira policy and on the source; FINANCE is not."""
    import json
    from pathlib import Path

    seed = json.loads((Path(__file__).resolve().parents[4] / "agents/ontology_agent/company.seed.json").read_text())
    jira_policies = [p for p in seed["policies"] if p["operation_id"].startswith("jira_")]
    assert len(jira_policies) == 3
    for policy in jira_policies:
        assert "NAV" in policy["projects"] and "FINANCE" not in policy["projects"]
    source = next(src for src in seed["sources"] if src["_key"] == "jira")
    assert "NAV" in source["projects"]
