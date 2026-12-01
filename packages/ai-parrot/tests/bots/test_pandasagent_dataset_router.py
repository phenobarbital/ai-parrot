"""PandasAgent dataset router — core behaviour (FEAT-931). Provider calls are mocked."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pandas as pd
import pytest

from parrot.bots.data import DataRouteDecision, DataToolRoute, PandasAgent
from parrot.models.outputs import OutputMode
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
