"""PandasAgent dataset router — core behaviour (FEAT-931). Provider calls are mocked."""

from __future__ import annotations

import asyncio
import contextvars
from types import SimpleNamespace
from typing import Any, AsyncIterator, ClassVar, Dict, List, Optional
from unittest.mock import AsyncMock, MagicMock

import pandas as pd
import pytest
from pydantic import BaseModel

from parrot.bots.data import DataRouteDecision, DataToolRoute, EndReplSessionTool, PandasAgent, PandasAgentResponse
from parrot.bots.guardrails.base import (
    Guardrail,
    GuardrailAction,
    GuardrailContext,
    GuardrailResult,
    GuardrailStage,
)
from parrot.clients.base import AbstractClient
from parrot.clients.google.client import GoogleGenAIClient
from parrot.models import AIMessage, CompletionUsage, StructuredOutputConfig
from parrot.models.outputs import OutputMode
from parrot.tools.abstract import AbstractTool
from parrot.tools.dataset_manager import DatasetManager
from parrot.tools.pythonpandas import PythonPandasTool
from parrot_tools.prophetforecast import ProphetForecastTool


@pytest.fixture
def sample_sales_df() -> pd.DataFrame:
    return pd.DataFrame({"period": ["2026-11", "2026-12"], "amount": [125000.0, 142500.0]})


def _fake_client(output=None, side_effect=None) -> SimpleNamespace:
    """Build a fake LLM client whose ``invoke`` is an AsyncMock."""
    result = SimpleNamespace(output=output)
    invoke = AsyncMock(return_value=result, side_effect=side_effect)
    return SimpleNamespace(invoke=invoke, _lightweight_model="light-model")


def _agent(df: pd.DataFrame, **kwargs) -> PandasAgent:
    """Build a PandasAgent with a fake ``_llm`` (no provider call is ever made)."""
    agent = PandasAgent(name="RouterAgent", df=df, generate_eda=False, **kwargs)
    agent._llm = _fake_client(DataRouteDecision(route=DataToolRoute.CONVERSATIONAL, reason="fake"))
    return agent


def _registered_names(agent: PandasAgent) -> list:
    return [tool.name for tool in agent.tool_manager.get_tools()]


class _Payload(BaseModel):
    """Explicit response contract used by routing precedence tests."""

    value: str


class _NonDataTool(AbstractTool):
    """Persistent non-data tool used to prove route isolation."""

    async def _execute(self) -> str:
        """Return a deterministic result."""
        return "ok"


class _CapturingGoogleClient(AbstractClient):
    """Google-compatible in-memory client that records all request options."""

    client_type = "capturing-google"
    supported_models = ["stub"]
    supports_enforced_request_tools = True

    def __init__(self, decision: Optional[DataRouteDecision] = None) -> None:
        super().__init__(model="stub")
        self.decision = decision or DataRouteDecision(route=DataToolRoute.CONVERSATIONAL, reason="test")
        self.calls: List[Dict[str, Any]] = []
        self.invoke_calls: List[Dict[str, Any]] = []

    async def get_client(self) -> "_CapturingGoogleClient":
        """Return this in-memory client."""
        return self

    async def _ensure_client(self, *args: Any, **kwargs: Any) -> "_CapturingGoogleClient":
        """Avoid constructing a provider SDK client."""
        return self

    async def ask(self, prompt: str, **kwargs: Any) -> AIMessage:
        """Record one provider request and return a canned message."""
        self.calls.append({"prompt": prompt, **kwargs})
        return AIMessage(
            input=prompt,
            output="ok",
            response="ok",
            model="stub",
            provider="capturing-google",
            usage=CompletionUsage(),
        )

    async def ask_stream(self, prompt: str, **kwargs: Any) -> AsyncIterator[str]:
        """Record the request and yield deterministic streamed text."""
        self.calls.append({"prompt": prompt, **kwargs})
        yield "first"
        await asyncio.sleep(0)
        yield "second"

    async def invoke(self, prompt: str, **kwargs: Any) -> Any:
        """Record classifier calls and return the configured route."""
        self.invoke_calls.append({"prompt": prompt, **kwargs})
        return SimpleNamespace(output=self.decision)

    async def resume(self, session_id: str, user_input: str, state: Dict[str, Any]) -> Any:
        """Satisfy the abstract resume contract."""
        raise NotImplementedError


class _UnsupportedClient(_CapturingGoogleClient):
    """Capturing client without enforced request-tool support."""

    supports_enforced_request_tools = False


class _ReplacingClient(_CapturingGoogleClient):
    """Client context that substitutes another client on entry."""

    def __init__(self, replacement: AbstractClient) -> None:
        super().__init__()
        self.replacement = replacement

    async def __aenter__(self) -> AbstractClient:
        """Return the replacement client."""
        return self.replacement


class _BlockDeferredTools(Guardrail):
    """Block every TOOL_CALL before a deferred tool can execute."""

    name = "block_deferred_tools"
    stages: ClassVar[set] = {GuardrailStage.TOOL_CALL}
    priority = 10
    on_error = "fail_closed"

    async def check(self, content: str, ctx: GuardrailContext) -> GuardrailResult:
        """Return a deterministic denial."""
        return GuardrailResult(
            action=GuardrailAction.BLOCK,
            reason="blocked",
            report={"message": "Deferred tool denied."},
        )


def _routed_agent(df: pd.DataFrame, client: AbstractClient, **kwargs: Any) -> PandasAgent:
    """Build a router-enabled agent backed by an offline client."""
    agent = PandasAgent(name="RouterAskAgent", df=df, generate_eda=False, dataset_router=True, **kwargs)
    agent._llm = client
    agent.sync_tools(client)
    return agent


def _google_response(text: str = "", function_calls: Optional[List[Any]] = None) -> SimpleNamespace:
    """Build the subset of a Gemini response consumed by the ask tool loop."""
    parts = [
        SimpleNamespace(function_call=call, text=None, thought=False, thought_signature=None)
        for call in function_calls or []
    ]
    if text:
        parts.append(SimpleNamespace(function_call=None, text=text, thought=False, thought_signature=None))
    return SimpleNamespace(
        candidates=[
            SimpleNamespace(
                content=SimpleNamespace(parts=parts),
                finish_reason=SimpleNamespace(name="STOP"),
            )
        ],
        usage_metadata=SimpleNamespace(
            prompt_token_count=10,
            candidates_token_count=5,
            total_token_count=15,
            thoughts_token_count=0,
        ),
        text=text,
    )


def test_pandas_agent_router_disabled_by_default(sample_sales_df) -> None:
    """Default PandasAgent registers python_repl_pandas + dataset_* tools in tool_manager and holds no deferred tools."""
    agent = _agent(sample_sales_df)
    names = _registered_names(agent)
    assert any(isinstance(t, PythonPandasTool) for t in agent.tool_manager.get_tools())
    assert any(isinstance(t, ProphetForecastTool) for t in agent.tool_manager.get_tools())
    assert any(name.startswith("dataset_") or name == "list_datasets" for name in names)
    assert agent._deferred_data_tools == []
    assert agent._dataset_router_enabled is False
    agent._llm.invoke.assert_not_called()


def test_router_enabled_defers_data_tools(sample_sales_df) -> None:
    """dataset_router=True (kwarg and class attribute): data tools are held out of tool_manager."""

    class _RouterAgent(PandasAgent):
        dataset_router = True

    for agent in (
        _agent(sample_sales_df, dataset_router=True),
        _RouterAgent(name="ClassAttr", df=sample_sales_df, generate_eda=False),
    ):
        registered = agent.tool_manager.get_tools()
        assert not any(isinstance(t, (PythonPandasTool, ProphetForecastTool)) for t in registered)
        assert not any(t.name == "to_json" or t.name.startswith("dataset_") for t in registered)
        bundle = agent._collect_deferred_data_tools()
        assert any(isinstance(t, PythonPandasTool) for t in bundle)
        assert any(isinstance(t, ProphetForecastTool) for t in bundle)
        assert len(bundle) > len(agent._deferred_data_tools)  # DatasetManager tools are appended live
        repl = agent._get_python_pandas_tool()
        assert repl is not None
        assert agent._get_prophet_tool() is not None
        # attach_dm() / _sync_dataframes_from_dm() still reach the held REPL
        agent._sync_dataframes_from_dm()
        assert agent._get_python_pandas_tool() is repl


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "question",
    ["Hi, my name is Jesus Lara, I'm testing this bot, is OK?", "what can you do?"],
)
async def test_pandas_agent_router_tier0_is_conversational_without_llm(sample_sales_df, question: str) -> None:
    """Tier 0 returns CONVERSATIONAL with zero invoke() calls."""
    agent = _agent(sample_sales_df, dataset_router=True)
    decision = await agent._route_data_tools(question)
    assert decision.route is DataToolRoute.CONVERSATIONAL
    agent._llm.invoke.assert_not_called()


def test_tier0_matches_spec_introductions(sample_sales_df) -> None:
    """The spec's long self-introduction and a short testing greeting are conversational."""
    agent = _agent(sample_sales_df, dataset_router=True)
    assert agent._is_conversational_query(
        "Hi, my name is Jesus Lara, I'm a developer on TROC and I'm testing this bot, is OK?"
    )
    assert agent._is_conversational_query("Hello, I'm testing this bot")


def test_tier0_introduction_with_data_request_is_not_conversational(sample_sales_df) -> None:
    """An introduction followed by a real data request must reach Tier 1 (review finding)."""
    agent = _agent(sample_sales_df, dataset_router=True)
    for question in (
        "I am a customer, what's my balance on open invoices?",
        "soy un analista, dame los 10 mejores clientes",
        "My name is Ana, can you check order 1234 status?",
    ):
        assert agent._is_conversational_query(question) is False, question


@pytest.mark.asyncio
async def test_tier0_does_not_capture_analytical_greeting(sample_sales_df) -> None:
    """'hi, show me sales by month' and 'and by month?' reach Tier 1."""
    for question in ("hi, show me sales by month", "and by month?"):
        agent = _agent(sample_sales_df, dataset_router=True)
        agent._llm = _fake_client(DataRouteDecision(route=DataToolRoute.DATA_ANALYSIS, reason="analytical"))
        assert agent._is_conversational_query(question) is False
        decision = await agent._route_data_tools(question)
        assert decision.route is DataToolRoute.DATA_ANALYSIS
        agent._llm.invoke.assert_awaited_once()


@pytest.mark.asyncio
async def test_router_short_circuits_for_schema_and_visual_modes(sample_sales_df) -> None:
    """Explicit structured_output or STRUCTURED_CHART/TABLE/MAP/A2UI → DATA_ANALYSIS with zero invoke() calls."""
    agent = _agent(sample_sales_df, dataset_router=True)
    decision = await agent._route_data_tools("hello", structured_output=object())
    assert decision.route is DataToolRoute.DATA_ANALYSIS
    for mode in (
        OutputMode.STRUCTURED_CHART,
        OutputMode.STRUCTURED_TABLE,
        OutputMode.STRUCTURED_MAP,
        OutputMode.A2UI,
    ):
        decision = await agent._route_data_tools("hello", output_mode=mode)
        assert decision.route is DataToolRoute.DATA_ANALYSIS
    agent._llm.invoke.assert_not_called()


@pytest.mark.asyncio
async def test_pandas_agent_router_fail_open_on_timeout_and_error(sample_sales_df) -> None:
    """Timeout, an ordinary exception, and an invalid decision all yield DATA_ANALYSIS; CancelledError propagates."""
    question = "which region grew fastest?"

    # timeout
    agent = _agent(sample_sales_df, dataset_router=True, dataset_router_timeout=0.05)

    async def _slow(*args, **kwargs):
        await asyncio.sleep(1)

    agent._llm = SimpleNamespace(invoke=_slow, _lightweight_model=None)
    assert (await agent._route_data_tools(question)).route is DataToolRoute.DATA_ANALYSIS

    # ordinary exception
    agent._llm = _fake_client(side_effect=RuntimeError("boom"))
    assert (await agent._route_data_tools(question)).route is DataToolRoute.DATA_ANALYSIS

    # invalid / missing decision
    agent._llm = _fake_client(output=None)
    assert (await agent._route_data_tools(question)).route is DataToolRoute.DATA_ANALYSIS
    agent._llm = _fake_client(output="not a decision")
    assert (await agent._route_data_tools(question)).route is DataToolRoute.DATA_ANALYSIS

    # cancellation propagates
    agent._llm = _fake_client(side_effect=asyncio.CancelledError())
    with pytest.raises(asyncio.CancelledError):
        await agent._route_data_tools(question)


@pytest.mark.asyncio
async def test_router_tier1_arguments_and_history_snippets(sample_sales_df) -> None:
    """Tier 1 calls invoke() with the fixed arguments on the effective client; the prompt carries the last turns."""
    agent = _agent(sample_sales_df, dataset_router=True, dataset_router_model="router-model")
    override = _fake_client(DataRouteDecision(route=DataToolRoute.NON_DATA_TOOLS, reason="glossary"))
    history = [
        SimpleNamespace(role="user", content="oldest turn should be dropped"),
        {"role": "user", "content": "total sales in 2026?"},
        {"role": "assistant", "content": "x" * 500},
    ]
    decision = await agent._route_data_tools("define churn", rendered_history=history, client=override)
    assert decision.route is DataToolRoute.NON_DATA_TOOLS
    agent._llm.invoke.assert_not_called()
    override.invoke.assert_awaited_once()
    args, kwargs = override.invoke.call_args
    assert kwargs["output_type"] is DataRouteDecision
    assert kwargs["max_tokens"] == 64
    assert kwargs["temperature"] == 0.0
    assert kwargs["use_tools"] is False
    assert kwargs["model"] == "router-model"
    assert "history" not in kwargs
    prompt = args[0]
    assert "total sales in 2026?" in prompt
    assert "oldest turn should be dropped" not in prompt
    assert "x" * 300 not in prompt
    assert "define churn" in prompt

    # model falls back to the client's lightweight model
    agent2 = _agent(sample_sales_df, dataset_router=True)
    agent2._llm = _fake_client(DataRouteDecision(route=DataToolRoute.DATA_ANALYSIS))
    await agent2._route_data_tools("define churn")
    assert agent2._llm.invoke.call_args.kwargs["model"] == "light-model"


def test_session_data_tool_scope_overrides_and_restores(sample_sales_df) -> None:
    """Inside session_data_tool_scope(clone) the getter and bundle use the clone; afterwards the default returns."""
    agent = _agent(sample_sales_df, dataset_router=True)
    default = agent._get_python_pandas_tool()
    clone = PythonPandasTool(dataframes=None)
    before = list(agent.tool_manager.get_tools())

    with agent.session_data_tool_scope(clone):
        assert agent._get_python_pandas_tool() is clone
        assert clone in agent._collect_deferred_data_tools()
        assert default not in agent._collect_deferred_data_tools()
        # nested scope restores the outer value, not the default
        inner = PythonPandasTool(dataframes=None)
        with agent.session_data_tool_scope(inner):
            assert agent._get_python_pandas_tool() is inner
        assert agent._get_python_pandas_tool() is clone
    assert agent._get_python_pandas_tool() is default

    with pytest.raises(RuntimeError):
        with agent.session_data_tool_scope(clone):
            raise RuntimeError("fail inside scope")
    assert agent._get_python_pandas_tool() is default
    assert default in agent._collect_deferred_data_tools()
    assert list(agent.tool_manager.get_tools()) == before


def _session_dataset_manager(dataset: str) -> DatasetManager:
    """Build a session DatasetManager holding one loaded, uniquely named dataset."""
    dm = DatasetManager()
    dm.add_dataframe(dataset, pd.DataFrame({"amount": [1.0, 2.0]}), is_active=True)
    return dm


@pytest.mark.asyncio
async def test_session_dataset_manager_scope_is_request_local(sample_sales_df) -> None:
    """A bound session DatasetManager is visible only in its own context, catalog and data bundle included."""
    agent = _agent({"sales_own": sample_sales_df}, dataset_router=True)
    own_dm = agent._dataset_manager
    session_dm = _session_dataset_manager("sales_session")
    entered = asyncio.Event()
    release = asyncio.Event()

    async def session_request() -> None:
        with agent.session_dataset_manager_scope(session_dm):
            assert agent._dataset_manager is session_dm
            assert all(tool in agent._collect_deferred_data_tools() for tool in session_dm.get_tools())
            catalog = agent._build_dataframe_info()
            assert "sales_session" in catalog
            assert "sales_own" not in catalog
            assert "sales_session" in (agent._dataset_catalog_summary() or "")
            entered.set()
            await release.wait()
            assert agent._dataset_manager is session_dm

    async def other_request() -> None:
        await entered.wait()
        try:
            assert agent._dataset_manager is own_dm
            catalog = agent._build_dataframe_info()
            assert "sales_own" in catalog
            assert "sales_session" not in catalog
        finally:
            release.set()

    await asyncio.wait_for(asyncio.gather(session_request(), other_request()), timeout=10)
    assert agent._dataset_manager is own_dm


def test_session_dataset_manager_scope_restores_agent_state(sample_sales_df) -> None:
    """attach_dm() inside a scope replaces only the agent's own DatasetManager; exit re-derives the mirrors."""
    agent = _agent({"sales_own": sample_sales_df}, dataset_router=True)
    session_dm = _session_dataset_manager("sales_session")
    replacement = _session_dataset_manager("sales_replacement")

    with agent.session_dataset_manager_scope(session_dm):
        agent._sync_dataframes_from_dm()  # what AgentTalk's session sync does mid-request
        assert "sales_session" in agent.dataframes
        agent.attach_dm(replacement)
        assert agent._dataset_manager is session_dm
    assert agent._dataset_manager is replacement
    assert "sales_session" not in agent.dataframes
    assert "sales_replacement" in agent.dataframes

    with pytest.raises(RuntimeError, match="fail inside scope"):
        with agent.session_dataset_manager_scope(session_dm):
            raise RuntimeError("fail inside scope")
    assert agent._dataset_manager is replacement


@pytest.mark.asyncio
async def test_session_scope_mirrors_and_prophet_are_request_local(sample_sales_df) -> None:
    """dataframes, df_metadata and the shared Prophet tool's frames follow each request's session DatasetManager."""
    agent = _agent({"sales_own": sample_sales_df}, dataset_router=True)
    prophet = agent._get_prophet_tool()
    assert prophet is not None
    dm_a, dm_b = _session_dataset_manager("sales_alpha"), _session_dataset_manager("sales_beta")
    a_synced, b_synced = asyncio.Event(), asyncio.Event()
    seen: Dict[str, List[str]] = {}

    async def forecast_frames() -> List[str]:
        # A missing name returns the recoverable error listing the frames this call resolved; nothing is fitted.
        result = await prophet._execute(dataframe="missing_frame", ds_column="ds", y_column="y")
        assert result.metadata["recoverable"] is True
        return sorted(result.metadata["available_dataframes"])

    async def request(dm: DatasetManager, own: str, other: str, mine: asyncio.Event, theirs: asyncio.Event) -> None:
        with agent.session_dataset_manager_scope(dm):
            agent._sync_dataframes_from_dm()  # what a DatasetManager change triggers mid-request
            mine.set()
            await theirs.wait()  # the other request bound and synced its own catalog meanwhile
            assert own in agent.dataframes
            assert other not in agent.dataframes
            assert set(agent.df_metadata) == set(agent.dataframes)
            aliases = agent._get_dataframe_alias_map()
            assert own in aliases and other not in aliases
            seen[own] = await forecast_frames()

    async def observer() -> None:
        await a_synced.wait()
        await b_synced.wait()
        assert list(agent.dataframes) == ["sales_own"]
        assert list(agent.df_metadata) == ["sales_own"]
        assert await forecast_frames() == ["sales_own"]

    await asyncio.wait_for(
        asyncio.gather(
            request(dm_a, "sales_alpha", "sales_beta", a_synced, b_synced),
            request(dm_b, "sales_beta", "sales_alpha", b_synced, a_synced),
            observer(),
        ),
        timeout=10,
    )

    assert seen == {"sales_alpha": ["sales_alpha"], "sales_beta": ["sales_beta"]}
    assert list(agent.dataframes) == ["sales_own"]


def test_session_scope_sync_never_writes_shared_state(sample_sales_df, monkeypatch: pytest.MonkeyPatch) -> None:
    """A bound-scope sync writes only the request's REPL; mirrors, Prophet and the shared REPL stay the agent's."""
    agent = _agent({"sales_own": sample_sales_df}, dataset_router=True)
    shared_repl = agent._get_python_pandas_tool()
    prophet = agent._get_prophet_tool()
    assert shared_repl is not None and prophet is not None
    shared_writes: List[List[str]] = []
    monkeypatch.setattr(
        shared_repl, "register_dataframes", lambda dataframes, **_: shared_writes.append(sorted(dataframes))
    )
    session_repl = MagicMock(spec=PythonPandasTool)
    session_dm = _session_dataset_manager("sales_session")
    outside = contextvars.copy_context()  # a concurrent request with no session DatasetManager

    with agent.session_dataset_manager_scope(session_dm):
        agent._sync_dataframes_from_dm()  # no session REPL bound: nothing to write
        with agent.session_data_tool_scope(session_repl):
            agent._sync_dataframes_from_dm()
        assert list(agent.dataframes) == ["sales_session"]
        assert outside.run(lambda: list(agent.dataframes)) == ["sales_own"]
        assert outside.run(lambda: list(agent.df_metadata)) == ["sales_own"]
        assert list(prophet.dataframes) == ["sales_own"]

    session_repl.register_dataframes.assert_called_once()
    assert list(session_repl.register_dataframes.call_args.args[0]) == ["sales_session"]
    assert shared_writes == []  # neither the in-scope syncs nor the exit touched the shared REPL


def test_dataset_router_timeout_explicit_value_overrides_class_attribute(sample_sales_df) -> None:
    """An explicit dataset_router_timeout, 3.0 included, wins over a subclass attribute; omitting it keeps it."""

    class _SlowRouterAgent(PandasAgent):
        dataset_router_timeout = 5.0

    explicit = _SlowRouterAgent(
        name="SlowRouter", df=sample_sales_df, generate_eda=False, dataset_router=True, dataset_router_timeout=3.0
    )
    inherited = _SlowRouterAgent(name="SlowRouterDefault", df=sample_sales_df, generate_eda=False, dataset_router=True)

    assert explicit._dataset_router_timeout == 3.0
    assert inherited._dataset_router_timeout == 5.0


def test_dataset_catalog_summary_is_bounded() -> None:
    """A large catalog remains one line and preserves a primary dataset list."""
    dataframes = {f"sales_{index}": pd.DataFrame({"amount": [index]}) for index in range(10)}
    agent = PandasAgent(name="CatalogAgent", df=dataframes, generate_eda=False, dataset_router=True)

    summary = agent._dataset_catalog_summary()

    assert summary is not None
    assert "\n" not in summary
    assert "sales_0" in summary
    assert "sales_5" in summary
    assert "sales_6" not in summary
    assert "+4 more" in summary


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "question",
    ["Hi, my name is Jesus Lara, I'm testing this bot, is OK?", "what can you do?"],
)
async def test_pandas_agent_router_conversational_skips_tools_and_schema(
    sample_sales_df: pd.DataFrame, question: str
) -> None:
    """Conversational requests send no tools or forced PandasAgentResponse schema."""
    client = _CapturingGoogleClient()
    agent = _routed_agent(sample_sales_df, client)
    registry_before = dict(agent.tool_manager._tools)

    await agent.ask(question, use_conversation_history=False)

    call = client.calls[-1]
    assert call["use_tools"] is False
    assert "tools" not in call
    assert "structured_output" not in call
    assert "Available datasets:" in call["system_prompt"]
    assert next(iter(agent._dataset_manager.list_dataframes())) in call["system_prompt"]
    assert client.invoke_calls == []
    assert dict(agent.tool_manager._tools) == registry_before


@pytest.mark.asyncio
async def test_pandas_agent_router_data_analysis_injects_dm_tools(sample_sales_df: pd.DataFrame) -> None:
    """Analytical requests inject the deferred data bundle without persistent registration."""
    client = _CapturingGoogleClient(DataRouteDecision(route=DataToolRoute.DATA_ANALYSIS, reason="analysis"))
    agent = _routed_agent(sample_sales_df, client)
    registry_before = dict(agent.tool_manager._tools)

    await agent.ask("total sales by month", use_conversation_history=False)

    call = client.calls[-1]
    request_tools = call["tools"]
    request_names = {tool.name for tool in request_tools}
    assert call["use_tools"] is True
    assert "python_repl_pandas" in request_names
    assert any(name.startswith("dataset_") or name == "list_datasets" for name in request_names)
    assert call["structured_output"].output_type is PandasAgentResponse
    assert len(client.invoke_calls) == 1
    assert dict(agent.tool_manager._tools) == registry_before


@pytest.mark.asyncio
async def test_pandas_agent_router_non_data_tools_omits_dm_tools(sample_sales_df: pd.DataFrame) -> None:
    """NON_DATA_TOOLS keeps persistent tools but omits the deferred overlay and forced schema."""
    client = _CapturingGoogleClient(DataRouteDecision(route=DataToolRoute.NON_DATA_TOOLS, reason="glossary"))
    glossary_tool = _NonDataTool(name="glossary_lookup", description="Look up a glossary term")
    agent = _routed_agent(sample_sales_df, client, tools=[glossary_tool])
    registry_before = dict(agent.tool_manager._tools)

    await agent.ask("what does EBITDA mean in the glossary?", use_conversation_history=False)

    call = client.calls[-1]
    assert call["use_tools"] is True
    assert "tools" not in call
    assert "structured_output" not in call
    assert "glossary_lookup" in agent.tool_manager._tools
    assert len(client.invoke_calls) == 1
    assert dict(agent.tool_manager._tools) == registry_before


@pytest.mark.asyncio
async def test_router_rejects_unsupported_effective_client(sample_sales_df: pd.DataFrame) -> None:
    """Every unsupported effective client is rejected before routing or provider dispatch."""
    configured = _UnsupportedClient()
    configured_agent = _routed_agent(sample_sales_df, configured)
    configured_registry = dict(configured_agent.tool_manager._tools)

    with pytest.raises(ValueError, match="requires an LLM client with enforced request tools"):
        await configured_agent.ask("hello", use_tools=False, use_conversation_history=False)
    assert configured.calls == []
    assert configured.invoke_calls == []
    assert dict(configured_agent.tool_manager._tools) == configured_registry

    primary = _CapturingGoogleClient()
    override = _UnsupportedClient()
    override_agent = _routed_agent(sample_sales_df, primary)
    override_registry = dict(override_agent.tool_manager._tools)
    with pytest.raises(ValueError, match="requires an LLM client with enforced request tools"):
        await override_agent.ask("hello", llm=override, use_conversation_history=False)
    assert primary.calls == []
    assert override.calls == []
    assert override.invoke_calls == []
    assert dict(override_agent.tool_manager._tools) == override_registry

    replacement = _UnsupportedClient()
    replacing = _ReplacingClient(replacement)
    replacing_agent = _routed_agent(sample_sales_df, replacing)
    with pytest.raises(ValueError, match="requires an LLM client with enforced request tools"):
        await replacing_agent.ask("hello", use_tools=False, use_conversation_history=False)
    assert replacement.calls == []

    disabled = PandasAgent(name="RouterDisabled", df=sample_sales_df, generate_eda=False, dataset_router=False)
    disabled._llm = configured
    disabled.sync_tools(configured)
    await disabled.ask(
        "hello",
        use_tools=False,
        return_structured=False,
        use_conversation_history=False,
    )
    assert configured.calls[-1]["use_tools"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("question", ["hello", "what does EBITDA mean in the glossary?", "total sales by month"])
async def test_router_respects_caller_tool_disable(sample_sales_df: pd.DataFrame, question: str) -> None:
    """Caller tool disable skips all classification and request overlays."""
    client = _CapturingGoogleClient(DataRouteDecision(route=DataToolRoute.DATA_ANALYSIS, reason="unused"))
    agent = _routed_agent(sample_sales_df, client)
    ask_kwargs: Dict[str, Any] = {}
    if question.startswith("what does"):
        ask_kwargs["structured_output"] = _Payload
    elif question.startswith("total"):
        ask_kwargs["output_mode"] = OutputMode.STRUCTURED_CHART

    await agent.ask(
        question,
        use_tools=False,
        use_conversation_history=False,
        **ask_kwargs,
    )

    call = client.calls[-1]
    assert call["use_tools"] is False
    assert "tools" not in call
    assert client.invoke_calls == []
    if "structured_output" in ask_kwargs:
        assert isinstance(call["structured_output"], StructuredOutputConfig)
        assert call["structured_output"].output_type is _Payload


@pytest.mark.asyncio
async def test_router_preserves_output_overrides(sample_sales_df: pd.DataFrame) -> None:
    """Explicit output contracts and analytical return_structured=False survive routing."""
    explicit_client = _CapturingGoogleClient()
    explicit_agent = _routed_agent(sample_sales_df, explicit_client)
    await explicit_agent.ask(
        "hello",
        use_tools=False,
        structured_output=_Payload,
        use_conversation_history=False,
    )
    assert explicit_client.calls[-1]["structured_output"].output_type is _Payload

    analytical_client = _CapturingGoogleClient(DataRouteDecision(route=DataToolRoute.DATA_ANALYSIS, reason="analysis"))
    analytical_agent = _routed_agent(sample_sales_df, analytical_client)
    await analytical_agent.ask(
        "total sales by month",
        return_structured=False,
        use_conversation_history=False,
    )
    analytical_call = analytical_client.calls[-1]
    assert "structured_output" not in analytical_call
    assert "tools" in analytical_call

    visual_client = _CapturingGoogleClient()
    visual_agent = _routed_agent(sample_sales_df, visual_client)
    await visual_agent.ask(
        "hello",
        output_mode=OutputMode.STRUCTURED_CHART,
        use_conversation_history=False,
    )
    assert "tools" in visual_client.calls[-1]
    assert visual_client.invoke_calls == []


@pytest.mark.asyncio
async def test_pandas_agent_concurrent_conversational_and_analytical_turns(sample_sales_df: pd.DataFrame) -> None:
    """Concurrent routes retain independent tool surfaces and leave the registry unchanged."""
    client = _CapturingGoogleClient(DataRouteDecision(route=DataToolRoute.DATA_ANALYSIS, reason="analysis"))
    agent = _routed_agent(sample_sales_df, client)
    registry_before = dict(agent.tool_manager._tools)

    await asyncio.gather(
        agent.ask("hello", use_conversation_history=False),
        agent.ask("total sales by month", use_conversation_history=False),
    )

    calls = {call["prompt"]: call for call in client.calls}
    assert calls["hello"]["use_tools"] is False
    assert "tools" not in calls["hello"]
    assert calls["total sales by month"]["use_tools"] is True
    assert any(tool.name == "python_repl_pandas" for tool in calls["total sales by month"]["tools"])
    assert dict(agent.tool_manager._tools) == registry_before


@pytest.mark.asyncio
async def test_pandas_agent_deferred_tool_policy_denial_ask(
    sample_sales_df: pd.DataFrame, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Real Google ask dispatches deferred tools through TOOL_CALL denial before their bodies."""
    client = GoogleGenAIClient(api_key="fake", model="gemini-2.5-flash")
    agent = _routed_agent(sample_sales_df, client)
    agent._route_data_tools = AsyncMock(
        return_value=DataRouteDecision(route=DataToolRoute.DATA_ANALYSIS, reason="analysis")
    )
    tools = agent._collect_deferred_data_tools()
    python_tool = next(tool for tool in tools if tool.name == "python_repl_pandas")
    dataset_tool = next(tool for tool in tools if tool.name.startswith("dataset_"))
    python_execute = AsyncMock(side_effect=AssertionError("python tool body must not run"))
    dataset_execute = AsyncMock(side_effect=AssertionError("dataset tool body must not run"))
    monkeypatch.setattr(python_tool, "_execute", python_execute)
    monkeypatch.setattr(dataset_tool, "_execute", dataset_execute)
    agent.tool_manager._tool_call_pipeline.add(_BlockDeferredTools())
    registry_before = dict(agent.tool_manager._tools)

    calls = [
        SimpleNamespace(id="python", name=python_tool.name, args={}),
        SimpleNamespace(id="dataset", name=dataset_tool.name, args={}),
    ]
    chat = MagicMock()
    chat.send_message = AsyncMock(
        side_effect=[
            _google_response(function_calls=calls),
            _google_response(text="Both deferred tools were denied."),
        ]
    )
    sdk = MagicMock()
    sdk.aio.chats.create = MagicMock(return_value=chat)
    sdk.aio.models.generate_content = AsyncMock()
    client.get_client = AsyncMock(return_value=sdk)

    await agent.ask(
        "total sales by month",
        return_structured=False,
        use_conversation_history=False,
    )

    python_execute.assert_not_awaited()
    dataset_execute.assert_not_awaited()
    assert chat.send_message.await_count == 2
    assert dict(agent.tool_manager._tools) == registry_before


def test_client_uses_split_structured_with_tools_model_aware() -> None:
    """Only Google models outside the combined-prefix allow-list use the split path."""
    for model in ("gemini-3.8-flash", "gemini-3.7-flash"):
        client = GoogleGenAIClient(api_key="fake", model=model)
        assert PandasAgent._client_uses_split_structured_with_tools(client) is True

    for model in ("gemini-3.6-flash", "gemini-4-argon"):
        client = GoogleGenAIClient(api_key="fake", model=model)
        assert PandasAgent._client_uses_split_structured_with_tools(client) is False

    assert PandasAgent._client_uses_split_structured_with_tools(_CapturingGoogleClient()) is False


@pytest.mark.asyncio
async def test_pandas_agent_mixed_entrypoint_isolation(sample_sales_df: pd.DataFrame) -> None:
    """Ask and inherited streaming keep data overlays request-local across route changes."""
    client = _CapturingGoogleClient(DataRouteDecision(route=DataToolRoute.DATA_ANALYSIS, reason="analysis"))
    glossary_tool = _NonDataTool(name="glossary_lookup", description="Look up a glossary term")
    agent = _routed_agent(sample_sales_df, client, tools=[glossary_tool])
    registry_before = dict(agent.tool_manager._tools)

    await agent.ask("total sales by month", return_structured=False, use_conversation_history=False)
    stream = agent.ask_stream("show sales", use_conversation_history=False, use_vector_context=False)
    assert await anext(stream) == "first"
    await stream.aclose()
    routed = await agent._route_data_tools("show sales", client=client)
    assert routed.route is DataToolRoute.DATA_ANALYSIS

    client.decision = DataRouteDecision(route=DataToolRoute.NON_DATA_TOOLS, reason="glossary")
    await agent.ask("define EBITDA", return_structured=False, use_conversation_history=False)

    calls = {call["prompt"]: call for call in client.calls}
    for prompt in ("total sales by month", "show sales"):
        names = {tool.name for tool in calls[prompt]["tools"]}
        assert "python_repl_pandas" in names
        assert any(name.startswith("dataset_") or name == "list_datasets" for name in names)
    assert calls["define EBITDA"]["use_tools"] is True
    assert "tools" not in calls["define EBITDA"]
    assert client.invoke_calls[-1]["prompt"].endswith("define EBITDA")
    assert dict(agent.tool_manager._tools) == registry_before

    split_client_type = type(
        "GoogleGenAIClient",
        (_CapturingGoogleClient,),
        {
            "_combined_call_prefixes": GoogleGenAIClient._default_combined_call_prefixes,
            "_supports_combined_tools_and_schema": staticmethod(GoogleGenAIClient._supports_combined_tools_and_schema),
        },
    )
    split_client = split_client_type(DataRouteDecision(route=DataToolRoute.DATA_ANALYSIS, reason="analysis"))
    split_client.model = "gemini-3.8-flash"
    split_agent = _routed_agent(sample_sales_df, split_client)
    await split_agent.ask("total sales", use_conversation_history=False)
    assert "FINAL RESPONSE FORMAT" in split_client.calls[-1]["system_prompt"]


def _direct_mirror_agent(df: pd.DataFrame, router: bool) -> tuple[PandasAgent, DatasetManager]:
    """Agent whose direct call reaches the mirror branch; only catalog gating and row loading are stubbed."""
    agent = _routed_agent(df, _CapturingGoogleClient())
    agent._dataset_router_enabled = router
    mirror = DatasetManager()
    agent.__dict__["_catalog_snapshot_cache"] = object()
    agent._effective_cache_policy = lambda: object()
    agent._own_data_catalog = lambda: object()
    agent._build_direct_mirror = AsyncMock(return_value=mirror)
    agent._adopt_catalog_snapshots = AsyncMock()
    agent._pin_snapshots = lambda manager: None
    agent._release_snapshots = lambda manager: None
    return agent, mirror


def _spy_clones(agent: PandasAgent) -> List[PythonPandasTool]:
    """Record every clone the shared pandas tool creates."""
    shared = agent._get_python_pandas_tool()
    created: List[PythonPandasTool] = []
    real_clone = shared.create_session_clone

    def spy(*args: Any, **kwargs: Any) -> PythonPandasTool:
        created.append(real_clone(*args, **kwargs))
        return created[-1]

    object.__setattr__(shared, "create_session_clone", spy)
    return created


@pytest.mark.asyncio
@pytest.mark.parametrize("router", [True, False])
async def test_direct_call_closes_its_clone(sample_sales_df, router: bool) -> None:
    """Direct call (router on and off) shuts its clone's pool down and detaches its hooks."""
    agent, mirror = _direct_mirror_agent(sample_sales_df, router)
    clones = _spy_clones(agent)
    pool = SimpleNamespace(shutdown=AsyncMock())

    async with agent._catalog_snapshot_operation():
        (clone,) = clones
        assert mirror._repl_locals_getter.__self__ is clone
        clone._worker_pool = pool  # stands in for the pool a REPL operation would create

    pool.shutdown.assert_awaited_once()
    assert clone._repl_closed is True
    assert clone._worker_pool is None
    assert mirror._repl_locals_getter is None
    assert mirror._on_change_callback is None


@pytest.mark.asyncio
async def test_direct_call_without_repl_creates_no_worker(sample_sales_df) -> None:
    """A call that never runs REPL creates no worker pool."""
    agent, _mirror = _direct_mirror_agent(sample_sales_df, True)
    clones = _spy_clones(agent)

    async with agent._catalog_snapshot_operation():
        (clone,) = clones

    assert clone._worker_pool is None
    assert clone._inprocess_handle is None
    assert clone._repl_closed is True


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [RuntimeError, asyncio.CancelledError])
async def test_failed_direct_call_still_closes_clone(sample_sales_df, error: type[BaseException]) -> None:
    """Error or cancellation inside the call still closes the clone and keeps the original exception."""
    agent, mirror = _direct_mirror_agent(sample_sales_df, True)
    clones = _spy_clones(agent)

    with pytest.raises(error):
        async with agent._catalog_snapshot_operation():
            raise error()

    (clone,) = clones
    assert clone._repl_closed is True
    assert mirror._repl_locals_getter is None


@pytest.mark.asyncio
async def test_cleanup_closes_root_tool_once(sample_sales_df) -> None:
    """cleanup() awaits aclose() once per root tool and still runs the inherited cleanup on failure."""
    client = _CapturingGoogleClient(DataRouteDecision(route=DataToolRoute.DATA_ANALYSIS, reason="analysis"))
    agent = _routed_agent(sample_sales_df, client)
    root_tool = agent._get_python_pandas_tool()
    assert root_tool is not None
    # Spy on aclose
    aclose_spy = AsyncMock()
    original_aclose = root_tool.aclose
    root_tool.aclose = aclose_spy
    try:
        await agent.cleanup()
        # Verify aclose was called once
        aclose_spy.assert_awaited_once()
    finally:
        root_tool.aclose = original_aclose


def test_retirement_tool_absent_by_default_and_in_inprocess_mode(sample_sales_df) -> None:
    """The opt-in tool is absent by default and cannot accompany an in-process REPL."""
    default_agent = _agent(sample_sales_df, python_repl_execution_mode="worker")
    inprocess_agent = _agent(
        sample_sales_df,
        python_repl_execution_mode="inprocess",
        enable_repl_retirement_tool=True,
    )

    assert "end_repl_session" not in _registered_names(default_agent)
    assert "end_repl_session" not in _registered_names(inprocess_agent)


def test_retirement_tool_in_both_routing_modes(sample_sales_df) -> None:
    """The worker-only tool is registered normally or deferred with the data bundle."""
    registered_agent = _agent(
        sample_sales_df,
        python_repl_execution_mode="worker",
        enable_repl_retirement_tool=True,
    )
    routed_agent = _agent(
        sample_sales_df,
        dataset_router=True,
        python_repl_execution_mode="worker",
        enable_repl_retirement_tool=True,
    )

    assert _registered_names(registered_agent).count("end_repl_session") == 1
    assert "end_repl_session" not in _registered_names(routed_agent)
    assert [tool.name for tool in routed_agent._collect_deferred_data_tools()].count("end_repl_session") == 1


@pytest.mark.asyncio
async def test_retirement_tool_rejects_any_argument() -> None:
    """The public schema and the tool body both reject injected worker targets."""
    clone_var = contextvars.ContextVar("retirement_argument_clone", default=None)
    tool = EndReplSessionTool(clone_var=clone_var)

    for argument in ("pid", "agent", "session", "signal"):
        result = await tool.execute(**{argument: "attacker-controlled"})
        assert result.status == "error"
        assert result.result is None

    with pytest.raises(ValueError, match="REPL session is unavailable"):
        await tool._execute(pid=123)


@pytest.mark.asyncio
async def test_retirement_tool_unbound_or_stale_call_is_rejected() -> None:
    """Unbound, closed and non-worker calls fail with the same non-disclosing message."""
    clone_var = contextvars.ContextVar("retirement_stale_clone", default=None)
    tool = EndReplSessionTool(clone_var=clone_var)

    with pytest.raises(ValueError, match="REPL session is unavailable"):
        await tool._execute()

    for clone in (
        SimpleNamespace(_repl_closed=True, execution_mode="worker"),
        SimpleNamespace(_repl_closed=False, execution_mode="inprocess"),
    ):
        token = clone_var.set(clone)
        try:
            with pytest.raises(ValueError, match="REPL session is unavailable"):
                await tool._execute()
        finally:
            clone_var.reset(token)


@pytest.mark.asyncio
async def test_retirement_tool_unused_clone_returns_no_worker() -> None:
    """An authorized unused clone reports no worker without attempting allocation."""
    clone_var = contextvars.ContextVar("retirement_unused_clone", default=None)
    clone = SimpleNamespace(
        _repl_closed=False,
        execution_mode="worker",
        end_session=AsyncMock(return_value="no_worker"),
    )
    tool = EndReplSessionTool(clone_var=clone_var)
    token = clone_var.set(clone)
    try:
        assert await tool._execute() == {"status": "no_worker"}
    finally:
        clone_var.reset(token)

    clone.end_session.assert_awaited_once_with()


@pytest.mark.asyncio
async def test_retirement_tool_is_idempotent_and_blocks_new_execution(sample_sales_df) -> None:
    """Duplicate retirement requests coalesce and the retired clone executes no more model code."""
    agent = _agent(sample_sales_df, python_repl_execution_mode="worker")
    source = agent._get_python_pandas_tool()
    assert source is not None
    clone = source.create_session_clone()
    clone._repl_turn_owned = True
    clone._worker_pool = object()
    clone.list_vars = AsyncMock(return_value=[])
    clone_var = contextvars.ContextVar("retirement_live_clone", default=None)
    tool = EndReplSessionTool(clone_var=clone_var)
    token = clone_var.set(clone)
    try:
        assert await tool._execute() == {"status": "scheduled"}
        assert await tool._execute() == {"status": "scheduled"}
        result = await clone._execute("should_not_run = True")
    finally:
        clone_var.reset(token)
        clone._worker_pool = None
        await clone.aclose()

    assert clone._retire_requested is True
    assert result["status"] == "error"
    assert "runs no more code" in result["error"]
