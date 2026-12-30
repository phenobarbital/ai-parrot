"""AgentTalk session REPL isolation for router-enabled PandasAgents (FEAT-931). No provider calls."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any, AsyncIterator
from unittest.mock import AsyncMock, MagicMock

import pandas as pd
import pytest
from parrot.auth.permission import build_principal_context

import parrot.handlers.agent as agent_module
from parrot.bots.data import DataRouteDecision, DataToolRoute, PandasAgent
from parrot.handlers.agent import AgentTalk
from parrot.tools.dataset_manager import DatasetManager


@pytest.fixture
def talk(monkeypatch: pytest.MonkeyPatch) -> AgentTalk:
    """Build the narrow AgentTalk surface used by the session-tool tests."""
    return _new_talk(monkeypatch)


def _new_talk(monkeypatch: pytest.MonkeyPatch) -> AgentTalk:
    """Build one AgentTalk handler (aiohttp gives every request its own handler instance)."""
    handler = AgentTalk.__new__(AgentTalk)
    handler.logger = MagicMock(spec=logging.Logger)
    handler._request = SimpleNamespace(headers={}, app={})
    handler._get_output_format = lambda *_: "json"
    handler._filter_datasets_for_user = AsyncMock()
    handler._speak_text_to_avatar = AsyncMock()
    handler._turn_auth_requirement = MagicMock(return_value=None)
    handler._format_response = MagicMock(return_value=SimpleNamespace(status=200))
    handler._user_objects_handler = SimpleNamespace(configure_dataset_manager=AsyncMock(return_value=None))
    context = build_principal_context("user-1", channel="http", tenant_id="acme")
    monkeypatch.setattr(agent_module, "authorize_protected_action", AsyncMock(return_value=context))
    return handler


def _agent(*, router_enabled: bool, name: str = "AgentTalkRouter") -> PandasAgent:
    """Create an offline PandasAgent whose request session yields itself."""
    agent = PandasAgent(
        name=name,
        df=pd.DataFrame({"value": [1, 2]}),
        generate_eda=False,
        dataset_router=router_enabled,
    )

    @asynccontextmanager
    async def session(**_: Any) -> AsyncIterator[PandasAgent]:
        yield agent

    agent.session = session
    return agent


async def _run_request(talk: AgentTalk, agent: PandasAgent, query: str = "total value") -> Any:
    """Run the AgentTalk request section that owns the session REPL scope."""
    return await talk._post_with_agent(
        agent,
        data={"query": query},
        attachments={},
        qs={},
        method_name=None,
        user_id="user-1",
        user_session="session-1",
        request_session={},
        is_user_bot=True,
    )


async def _prepare_route(agent: PandasAgent, route: DataToolRoute) -> Any:
    """Prepare one routed request without invoking a provider."""
    agent._route_data_tools = AsyncMock(return_value=DataRouteDecision(route=route, reason="test"))
    return await agent._prepare_routed_request(
        "total value",
        client=SimpleNamespace(supports_enforced_request_tools=True),
        rendered_history=None,
        output_mode=None,
        use_tools=True,
        structured_output=None,
    )


@pytest.mark.asyncio
async def test_agenttalk_router_session_tools(talk: AgentTalk) -> None:
    """Router-enabled requests use a scoped clone and restore it after success and error."""
    agent = _agent(router_enabled=True)
    default_tool = agent._get_python_pandas_tool()
    assert default_tool is not None
    registry_before = dict(agent.tool_manager._tools)
    seen_clones = []
    fail = False

    async def ask(**_: Any) -> SimpleNamespace:
        active_tool = agent._get_python_pandas_tool()
        assert active_tool is not None
        assert active_tool is not default_tool
        assert active_tool.name not in agent.tool_manager._tools
        routed = await _prepare_route(agent, DataToolRoute.DATA_ANALYSIS)
        assert routed.request_tools is not None
        assert active_tool in routed.request_tools
        assert default_tool not in routed.request_tools
        seen_clones.append(active_tool)
        if fail:
            raise RuntimeError("request failed")
        return SimpleNamespace(response="done")

    agent.ask = ask

    response = await _run_request(talk, agent)
    assert response.status == 200
    assert agent._get_python_pandas_tool() is default_tool
    assert dict(agent.tool_manager._tools) == registry_before

    fail = True
    with pytest.raises(RuntimeError, match="request failed"):
        await _run_request(talk, agent)
    assert agent._get_python_pandas_tool() is default_tool
    assert dict(agent.tool_manager._tools) == registry_before
    assert len(seen_clones) == 2
    assert seen_clones[0] is not seen_clones[1]


@pytest.mark.asyncio
async def test_agenttalk_router_session_dataset_manager_attach(talk: AgentTalk) -> None:
    """The attached session DatasetManager supplies request tools and is always restored."""
    agent = _agent(router_enabled=True)
    session_owner = _agent(router_enabled=True, name="SessionDatasetOwner")
    original_dm = agent._dataset_manager
    session_dm = session_owner._dataset_manager
    default_tool = agent._get_python_pandas_tool()
    assert original_dm is not None
    assert session_dm is not None
    assert default_tool is not None
    talk._user_objects_handler.configure_dataset_manager = AsyncMock(return_value=session_dm)
    fail = False

    async def ask(**_: Any) -> SimpleNamespace:
        active_tool = agent._get_python_pandas_tool()
        assert active_tool is not None
        assert active_tool is not default_tool
        assert active_tool._dataset_manager is session_dm
        assert agent._dataset_manager is session_dm
        bundle = agent._collect_deferred_data_tools()
        assert active_tool in bundle
        assert default_tool not in bundle
        assert all(tool in bundle for tool in session_dm.get_tools())
        if fail:
            raise RuntimeError("dataset request failed")
        return SimpleNamespace(response="done")

    agent.ask = ask

    await _run_request(talk, agent)
    assert agent._dataset_manager is original_dm
    assert agent._get_python_pandas_tool() is default_tool

    fail = True
    with pytest.raises(RuntimeError, match="dataset request failed"):
        await _run_request(talk, agent)
    assert agent._dataset_manager is original_dm
    assert agent._get_python_pandas_tool() is default_tool


@pytest.mark.asyncio
async def test_agenttalk_non_data_turn_after_analytical_has_no_repl(talk: AgentTalk) -> None:
    """A later NON_DATA_TOOLS turn cannot recover the analytical request's scoped clone."""
    agent = _agent(router_enabled=True)
    default_tool = agent._get_python_pandas_tool()
    assert default_tool is not None
    registry_before = dict(agent.tool_manager._tools)
    analytical_clones = []

    async def ask(**_: Any) -> SimpleNamespace:
        active_tool = agent._get_python_pandas_tool()
        assert active_tool is not None
        routed = await _prepare_route(agent, DataToolRoute.DATA_ANALYSIS)
        assert routed.request_tools is not None
        assert active_tool in routed.request_tools
        analytical_clones.append(active_tool)
        return SimpleNamespace(response="done")

    agent.ask = ask
    await _run_request(talk, agent)

    non_data = await _prepare_route(agent, DataToolRoute.NON_DATA_TOOLS)
    assert non_data.use_tools is True
    assert non_data.request_tools is None
    assert agent._get_python_pandas_tool() is default_tool
    assert len(analytical_clones) == 1
    assert analytical_clones[0] is not default_tool
    assert dict(agent.tool_manager._tools) == registry_before


@pytest.mark.asyncio
async def test_agenttalk_router_disabled_redirects_registered_tool(talk: AgentTalk) -> None:
    """Router-disabled requests serve the registered REPL from the clone without writing the registry."""
    agent = _agent(router_enabled=False)
    original_tool = agent._get_python_pandas_tool()
    assert original_tool is not None
    registry_before = dict(agent.tool_manager._tools)
    seen_clones = []

    async def ask(**_: Any) -> SimpleNamespace:
        active_tool = agent._get_python_pandas_tool()
        assert active_tool is not None
        assert active_tool is not original_tool
        assert original_tool.active_instance() is active_tool
        assert dict(agent.tool_manager._tools) == registry_before
        seen_clones.append(active_tool)
        return SimpleNamespace(response="done")

    agent.ask = ask
    response = await _run_request(talk, agent)

    assert response.status == 200
    assert len(seen_clones) == 1
    assert agent._get_python_pandas_tool() is original_tool
    assert original_tool.active_instance() is original_tool
    assert dict(agent.tool_manager._tools) == registry_before


def _session_dm(dataset: str) -> DatasetManager:
    """Build a session DatasetManager holding one loaded, uniquely named dataset."""
    dm = DatasetManager()
    dm.add_dataframe(dataset, pd.DataFrame({"amount": [1, 2, 3]}), is_active=True)
    return dm


@pytest.mark.asyncio
@pytest.mark.parametrize("router_enabled", [True, False])
async def test_agenttalk_concurrent_sessions_keep_their_dataset_managers(
    monkeypatch: pytest.MonkeyPatch, router_enabled: bool
) -> None:
    """Overlapping requests each read their own session DatasetManager, even after the other one finishes."""
    agent = _agent(router_enabled=router_enabled)
    original_dm = agent._dataset_manager
    dm_a, dm_b = _session_dm("sales_alpha"), _session_dm("sales_beta")
    talk_a, talk_b = _new_talk(monkeypatch), _new_talk(monkeypatch)
    talk_a._user_objects_handler.configure_dataset_manager = AsyncMock(return_value=dm_a)

    async def configure_b(*_: Any, **__: Any) -> DatasetManager:
        # Request A is mid-turn: B still starts from the agent's own DatasetManager, never A's.
        assert agent._dataset_manager is original_dm
        return dm_b

    talk_b._user_objects_handler.configure_dataset_manager = configure_b
    a_in_turn = asyncio.Event()
    b_finished = asyncio.Event()
    seen: dict[str, DatasetManager] = {}

    async def ask(**_: Any) -> SimpleNamespace:
        dm = agent._dataset_manager
        assert dm is dm_a or dm is dm_b
        if dm is dm_a:
            a_in_turn.set()
            await b_finished.wait()  # B runs its whole request, restore included, inside A's turn
        assert agent._dataset_manager is dm
        own, other = ("sales_alpha", "sales_beta") if dm is dm_a else ("sales_beta", "sales_alpha")
        catalog = agent._build_dataframe_info()
        assert own in catalog
        assert other not in catalog
        # The mirrors and the shared Prophet tool's frames are this request's too, after the other one synced.
        assert own in agent.dataframes
        assert other not in agent.dataframes
        assert set(agent.df_metadata) == set(agent.dataframes)
        # A missing name makes Prophet list the frames this call resolved, without fitting anything.
        forecast = await agent._get_prophet_tool()._execute(dataframe="missing_frame", ds_column="ds", y_column="y")
        prophet_frames = forecast.metadata["available_dataframes"]
        assert own in prophet_frames
        assert other not in prophet_frames
        if router_enabled:
            bundle = agent._collect_deferred_data_tools()
            assert all(tool in bundle for tool in dm.get_tools())
        seen[own] = dm
        return SimpleNamespace(response="done")

    agent.ask = ask

    async def run_b() -> Any:
        try:
            await a_in_turn.wait()
            return await _run_request(talk_b, agent)
        finally:
            b_finished.set()

    async def run_a() -> Any:
        try:
            return await _run_request(talk_a, agent)
        finally:
            a_in_turn.set()

    response_a, response_b = await asyncio.wait_for(asyncio.gather(run_a(), run_b()), timeout=10)

    assert response_a.status == 200
    assert response_b.status == 200
    assert seen == {"sales_alpha": dm_a, "sales_beta": dm_b}
    assert agent._dataset_manager is original_dm
    shared_prophet = agent._get_prophet_tool()
    assert shared_prophet is not None
    assert not {"sales_alpha", "sales_beta"} & set(shared_prophet.dataframes)
    assert not {"sales_alpha", "sales_beta"} & set(agent.dataframes)


@pytest.mark.asyncio
async def test_agenttalk_session_dataset_manager_never_reaches_shared_repl(talk: AgentTalk) -> None:
    """The session catalog reaches only the request's clone; eviction never calls the previous turn's callback."""
    agent = _agent(router_enabled=True)
    default_tool = agent._get_python_pandas_tool()
    assert default_tool is not None
    session_dm = _session_dm("sales_alpha")
    stale_callback = MagicMock()
    session_dm.set_on_change(stale_callback)
    evict = session_dm.evict_table_sources

    def evict_and_notify() -> int:
        evict()
        session_dm._notify_change()  # what evicting a loaded table source does
        return 1

    session_dm.evict_table_sources = evict_and_notify
    talk._user_objects_handler.configure_dataset_manager = AsyncMock(return_value=session_dm)

    async def ask(**_: Any) -> SimpleNamespace:
        active_tool = agent._get_python_pandas_tool()
        assert active_tool is not default_tool
        assert "sales_alpha" in active_tool.dataframes
        assert "sales_alpha" not in default_tool.dataframes
        return SimpleNamespace(response="done")

    agent.ask = ask
    response = await _run_request(talk, agent)

    assert response.status == 200
    stale_callback.assert_not_called()
    assert "sales_alpha" not in default_tool.dataframes
    assert "sales_alpha" not in agent.dataframes
