"""FEAT-949 dataset-context session DatasetManager tests."""

from __future__ import annotations

import json
import asyncio
import contextlib
import logging
import re
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any, AsyncIterator
from unittest.mock import AsyncMock, MagicMock

import pandas as pd
import pytest
from aiohttp import web
from navigator_session.data import SessionData

import parrot.handlers.agent as agent_module
from parrot.auth.permission import PermissionContext, UserSession
from parrot.bots.data import PandasAgent
from parrot.core.exceptions import HumanInteractionInterrupt
from parrot.handlers import dataset_policy
from parrot.tools.dataset_manager.sources.composite import find_composite
from parrot.handlers.agent import AgentTalk
from parrot.handlers.datasets import DatasetManagerHandler
from parrot.handlers.user_objects import UnknownDatasetContextError, UserObjectsHandler
from parrot.human.suspended_store import SuspendedExecution, SuspendedExecutionStore
from parrot.models.datasets import ExtraQuerySlug
from parrot.tools.dataset_manager import DatasetManager
from parrot.tools.dataset_manager.filtering.contracts import FilterDefinition
from parrot.tools.pythonpandas import PythonPandasTool
from parrot.tools.repl_worker.registry import ReplSessionKey

CONTEXTS = {
    "verizon": [{"kind": "query_slug", "name": "vz_sales", "slug": "vz_sales_daily"}],
    "pokemon": [{"kind": "query_slug", "name": "pk_sales", "slug": "pk_sales_daily"}],
}


class _Session(dict[str, Any]):
    """Session mapping that remains truthy before its first stored value."""

    def __bool__(self) -> bool:
        return True


class _TrustedSession(_Session):
    """Test session carrying the server-side Navigator login identity."""

    def __init__(self, session_id: str, **values: Any) -> None:
        super().__init__(values)
        self._session_id = session_id

    @property
    def session_id(self) -> str:
        """Return the trusted login identity exposed by ``SessionData``."""
        return self._session_id


def _agent(name: str = "sales_agent", contexts: dict | None = None) -> SimpleNamespace:
    """Build an agent stand-in with a base dataset and declarative context profiles."""
    dataset_manager = DatasetManager(generate_guide=False, contexts=contexts or CONTEXTS)
    dataset_manager.add_query("base_orders", "orders_daily")
    return SimpleNamespace(name=name, _dataset_manager=dataset_manager)


@pytest.mark.asyncio
async def test_context_dm_built_from_profile_only() -> None:
    """A context manager has only its profile entries, retained for lazy loading."""
    handler = UserObjectsHandler()

    dataset_manager = await handler.configure_dataset_manager({}, _agent(), context="verizon")

    assert set(dataset_manager._datasets) == {"vz_sales"}
    assert "base_orders" not in dataset_manager._datasets
    assert not dataset_manager.get_dataset_entry("vz_sales").loaded


@pytest.mark.asyncio
async def test_context_dm_reused_from_session(monkeypatch: pytest.MonkeyPatch) -> None:
    """A stored context manager is returned without replaying its profile."""
    handler = UserObjectsHandler()
    agent = _agent()
    session = {}
    original_add_query = DatasetManager.add_query
    calls = 0

    def count_add_query(instance: DatasetManager, *args: object, **kwargs: object) -> str:
        nonlocal calls
        calls += 1
        return original_add_query(instance, *args, **kwargs)

    monkeypatch.setattr(DatasetManager, "add_query", count_add_query)

    first = await handler.configure_dataset_manager(session, agent, context="verizon")
    second = await handler.configure_dataset_manager(session, agent, context="verizon")

    assert second is first
    assert calls == 1


@pytest.mark.asyncio
async def test_contexts_isolated_per_key() -> None:
    """Context catalogs are independently stored without touching the default catalog."""
    handler = UserObjectsHandler()
    agent = _agent()
    session = {}

    verizon = await handler.configure_dataset_manager(session, agent, context="verizon")
    pokemon = await handler.configure_dataset_manager(session, agent, context="pokemon")

    assert verizon is not pokemon
    assert session["sales_agent_dataset_manager:verizon"] is verizon
    assert session["sales_agent_dataset_manager:pokemon"] is pokemon
    assert "sales_agent_dataset_manager" not in session


@pytest.mark.asyncio
async def test_unknown_context_raises() -> None:
    """An undeclared profile is rejected instead of constructing a mixed catalog."""
    handler = UserObjectsHandler()

    with pytest.raises(UnknownDatasetContextError):
        await handler.configure_dataset_manager({}, _agent(), context="nope")


@pytest.mark.asyncio
async def test_non_slug_descriptor_goes_through_replay(monkeypatch: pytest.MonkeyPatch) -> None:
    """Non-query-slug descriptors retain DatasetManager's standard replay behavior."""
    replay_datasources = AsyncMock(return_value=["orders"])
    monkeypatch.setattr(DatasetManager, "replay_datasources", replay_datasources)
    handler = UserObjectsHandler()
    agent = _agent(
        contexts={
            "verizon": [
                {"kind": "table", "name": "orders", "table": "orders", "driver": "postgres"},
            ]
        }
    )

    await handler.configure_dataset_manager({}, agent, context="verizon")

    replay_datasources.assert_awaited_once()
    descriptor = replay_datasources.await_args.args[0][0]
    assert descriptor.kind == "table"
    assert descriptor.name == "orders"


@pytest.mark.asyncio
async def test_invalid_dict_descriptor_is_skipped_and_logged_by_name(monkeypatch: pytest.MonkeyPatch) -> None:
    """A dict descriptor that fails validation is named in the warning and does not block the rest."""
    handler = UserObjectsHandler()
    warning = MagicMock()
    monkeypatch.setattr(handler.logger, "warning", warning)
    agent = _agent(contexts={"verizon": [{"kind": "query_slug", "name": "broken"}, CONTEXTS["verizon"][0]]})

    dataset_manager = await handler.configure_dataset_manager({}, agent, context="verizon")

    assert set(dataset_manager._datasets) == {"vz_sales"}
    warning.assert_called_once()
    assert warning.call_args.args[1:3] == ("verizon", "broken")


def test_add_query_slugs_skips_existing() -> None:
    """Replayed client slugs do not replace an already registered dataset name."""
    handler = UserObjectsHandler()
    dataset_manager = DatasetManager(generate_guide=False)
    dataset_manager.add_query("vz_sales", "vz_sales")

    added, skipped = handler.add_query_slugs(
        dataset_manager,
        [ExtraQuerySlug(slug="vz_sales"), ExtraQuerySlug(slug="vz.extra")],
    )

    assert added == ["vz_extra"]
    assert skipped == ["vz_sales"]


def test_active_context_pointer_roundtrip() -> None:
    """The active context pointer is safely stored, read, and cleared per agent."""
    handler = UserObjectsHandler()
    session = {}

    handler.set_active_dataset_context(session, "sales_agent", "verizon")
    assert handler.get_active_dataset_context(session, "sales_agent") == "verizon"

    handler.set_active_dataset_context(session, "sales_agent", None)
    assert "sales_agent_dataset_context" not in session
    assert handler.get_active_dataset_context(session, "sales_agent") is None
    assert handler.get_active_dataset_context(None, "sales_agent") is None


def _pandas_agent() -> PandasAgent:
    """Build an offline PandasAgent carrying the test context profiles."""
    agent = PandasAgent(name="sales_agent", df=pd.DataFrame({"value": [1, 2]}), generate_eda=False)
    agent._dataset_manager.contexts = dict(CONTEXTS)

    @asynccontextmanager
    async def session(**_: Any) -> AsyncIterator[PandasAgent]:
        yield agent

    agent.session = session
    agent.ask = AsyncMock(return_value=SimpleNamespace(response="done"))
    return agent


def _patch_talk(agent: PandasAgent, body: object, session: dict[str, Any], *, pbac: object = None) -> AgentTalk:
    """Build the narrow AgentTalk PATCH surface used by context tests."""
    handler = AgentTalk.__new__(AgentTalk)
    handler.logger = MagicMock(spec=logging.Logger)
    handler._request = SimpleNamespace(
        headers={},
        match_info={"agent_id": agent.name},
        json=AsyncMock(return_value=body),
        app={"bot_manager": SimpleNamespace(get_bot=AsyncMock(return_value=agent))},
        session=session,
    )
    handler._check_pbac_agent_access = AsyncMock(return_value=pbac)
    handler._user_objects_handler = UserObjectsHandler()
    return handler


def _post_talk(monkeypatch: pytest.MonkeyPatch) -> AgentTalk:
    """Build the narrow AgentTalk POST surface used by context resolution tests."""
    handler = AgentTalk.__new__(AgentTalk)
    handler.logger = MagicMock(spec=logging.Logger)
    handler._request = SimpleNamespace(headers={}, app={})
    handler._get_output_format = lambda *_: "json"
    handler._filter_datasets_for_user = AsyncMock()
    handler._speak_text_to_avatar = AsyncMock()
    handler._turn_auth_requirement = MagicMock(return_value=None)
    handler._format_response = MagicMock(return_value=SimpleNamespace(status=200))
    handler._user_objects_handler = UserObjectsHandler()
    handler._turn_context = _permission_context("acme", "reader")
    monkeypatch.setattr(agent_module, "authorize_protected_action", AsyncMock(return_value=handler._turn_context))
    return handler


def _response_body(response: object) -> dict[str, Any]:
    """Decode an aiohttp JSON response produced by the handler."""
    return json.loads(response.text)


async def _run_patch(talk: AgentTalk) -> object:
    """Call PATCH logic without the HTTP authentication decorators."""
    return await AgentTalk.patch.__wrapped__.__wrapped__(talk)


@pytest.mark.asyncio
async def test_patch_activates_context() -> None:
    """PATCH activates the requested catalog and stores its session pointer."""
    agent = _pandas_agent()
    session: dict[str, Any] = _Session()
    talk = _patch_talk(agent, {"dataset_context": "verizon"}, session)

    response = await _run_patch(talk)

    assert response.status == 200
    assert _response_body(response)["datasets"] == ["vz_sales"]
    assert session["sales_agent_dataset_context"] == "verizon"
    assert "sales_agent_dataset_manager:verizon" in session


@pytest.mark.asyncio
async def test_patch_context_with_extra_slugs() -> None:
    """PATCH adds a slug once and reports it as skipped on a repeated request."""
    agent = _pandas_agent()
    session: dict[str, Any] = _Session()

    first = _patch_talk(
        agent,
        {"dataset_context": "verizon", "query_slugs": [{"slug": "vz.extra"}]},
        session,
    )
    first = await _run_patch(first)
    repeated = await _run_patch(_patch_talk(agent, {"query_slugs": [{"slug": "vz.extra"}]}, session))

    assert _response_body(first)["added_query_slugs"] == ["vz_extra"]
    assert _response_body(repeated)["skipped_query_slugs"] == ["vz_extra"]


@pytest.mark.asyncio
async def test_patch_switch_context_keeps_each_catalog() -> None:
    """Extra slugs persist only in the context catalog where they were added."""
    agent = _pandas_agent()
    session: dict[str, Any] = _Session()

    talk = _patch_talk(
        agent,
        {"dataset_context": "verizon", "query_slugs": [{"slug": "vz.extra"}]},
        session,
    )
    await _run_patch(talk)
    pokemon = await _run_patch(_patch_talk(agent, {"dataset_context": "pokemon"}, session))
    verizon = await _run_patch(_patch_talk(agent, {"dataset_context": "verizon"}, session))

    assert _response_body(pokemon)["datasets"] == ["pk_sales"]
    assert set(_response_body(verizon)["datasets"]) == {"vz_sales", "vz_extra"}


@pytest.mark.asyncio
async def test_patch_clear_context() -> None:
    """An explicit null dataset context clears the active session pointer."""
    agent = _pandas_agent()
    session: dict[str, Any] = _Session(sales_agent_dataset_context="verizon")

    response = await _run_patch(_patch_talk(agent, {"dataset_context": None}, session))

    assert response.status == 200
    assert _response_body(response)["dataset_context"] is None
    assert "sales_agent_dataset_context" not in session


@pytest.mark.asyncio
async def test_patch_unknown_context_404() -> None:
    """An undeclared PATCH context maps to HTTP 404."""
    with pytest.raises(web.HTTPNotFound) as raised:
        await _run_patch(_patch_talk(_pandas_agent(), {"dataset_context": "unknown"}, _Session()))

    assert raised.value.status == 404


@pytest.mark.asyncio
async def test_patch_non_pandas_agent_400() -> None:
    """Dataset-context PATCH rejects agents without a DatasetManager."""
    agent = SimpleNamespace(name="plain_agent")
    handler = AgentTalk.__new__(AgentTalk)
    handler.logger = MagicMock(spec=logging.Logger)
    handler._request = SimpleNamespace(
        headers={},
        match_info={"agent_id": agent.name},
        json=AsyncMock(return_value={"dataset_context": "verizon"}),
        app={"bot_manager": SimpleNamespace(get_bot=AsyncMock(return_value=agent))},
        session=_Session(),
    )
    handler._check_pbac_agent_access = AsyncMock(return_value=None)
    handler._user_objects_handler = UserObjectsHandler()

    with pytest.raises(web.HTTPBadRequest) as raised:
        await _run_patch(handler)

    assert raised.value.status == 400


@pytest.mark.asyncio
async def test_patch_invalid_payload_400() -> None:
    """Invalid context payloads return validation errors without echoing input."""
    response = await _run_patch(_patch_talk(_pandas_agent(), {"query_slugs": [{"slug": "bad slug"}]}, {}))

    assert response.status == 400
    assert "bad slug" not in response.text


@pytest.mark.asyncio
async def test_patch_tools_only_unchanged() -> None:
    """A tools-only PATCH never invokes the dataset branch."""
    talk = _patch_talk(_pandas_agent(), {"tools": []}, {})
    talk._setup_dataset_context = AsyncMock()
    talk._setup_agent_tools = AsyncMock(return_value=None)

    response = await _run_patch(talk)

    assert response.status == 200
    talk._setup_dataset_context.assert_not_awaited()
    talk._setup_agent_tools.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("body", "action"),
    [
        ({"dataset_context": "verizon"}, "agent:chat"),
        ({"query_slugs": []}, "agent:chat"),
        ({"tools": []}, "agent:configure"),
        ({"dataset_context": "verizon", "tools": []}, "agent:configure"),
        ({}, "agent:configure"),
    ],
)
async def test_patch_pbac_action_by_body(body: dict[str, Any], action: str) -> None:
    """PBAC uses chat only for dataset-only PATCH bodies before session mutation."""
    session: dict[str, Any] = _Session()
    denied = MagicMock()
    talk = _patch_talk(_pandas_agent(), body, session, pbac=denied)

    response = await _run_patch(talk)

    assert response is denied
    assert talk._check_pbac_agent_access.await_args.kwargs["action"] == action
    assert session == {}


@pytest.mark.asyncio
async def test_post_uses_active_context(monkeypatch: pytest.MonkeyPatch) -> None:
    """POST binds the session's active context when no explicit key is supplied."""
    agent = _pandas_agent()
    talk = _post_talk(monkeypatch)
    configure = AsyncMock(return_value=None)
    talk._user_objects_handler.configure_dataset_manager = configure
    session = {"sales_agent_dataset_context": "verizon"}

    await talk._post_with_agent(
        agent,
        data={"query": "total"},
        attachments={},
        qs={},
        method_name=None,
        user_id="user-1",
        user_session="session-1",
        request_session=session,
        is_user_bot=True,
    )

    assert configure.await_args.kwargs["context"] == "verizon"


@pytest.mark.asyncio
async def test_post_explicit_context_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    """POST's explicit context overrides the pointer and is not forwarded to ask()."""
    agent = _pandas_agent()
    talk = _post_talk(monkeypatch)
    configure = AsyncMock(return_value=None)
    talk._user_objects_handler.configure_dataset_manager = configure
    session = {"sales_agent_dataset_context": "pokemon"}

    await talk._post_with_agent(
        agent,
        data={"query": "total", "dataset_context": "verizon"},
        attachments={},
        qs={},
        method_name=None,
        user_id="user-1",
        user_session="session-1",
        request_session=session,
        is_user_bot=True,
    )

    assert configure.await_args.kwargs["context"] == "verizon"
    assert "dataset_context" not in agent.ask.await_args.kwargs


@pytest.mark.asyncio
async def test_post_stale_pointer_falls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    """POST clears a stale active pointer and binds the default catalog."""
    agent = _pandas_agent()
    talk = _post_talk(monkeypatch)
    configure = AsyncMock(return_value=None)
    talk._user_objects_handler.configure_dataset_manager = configure
    session = {"sales_agent_dataset_context": "removed"}

    await talk._post_with_agent(
        agent,
        data={"query": "total"},
        attachments={},
        qs={},
        method_name=None,
        user_id="user-1",
        user_session="session-1",
        request_session=session,
        is_user_bot=True,
    )

    assert configure.await_args.kwargs["context"] is None
    assert "sales_agent_dataset_context" not in session


@pytest.mark.asyncio
async def test_datasets_handler_honours_context(monkeypatch: pytest.MonkeyPatch) -> None:
    """Dataset endpoints resolve requested, active, and default context catalogs."""
    agent = _pandas_agent()
    session: dict[str, Any] = _Session()
    handler = DatasetManagerHandler.__new__(DatasetManagerHandler)
    handler.logger = MagicMock(spec=logging.Logger)
    handler._request = SimpleNamespace(
        headers={},
        query={"dataset_context": "verizon"},
        app={"bot_manager": SimpleNamespace(_bots={"sales_agent": agent})},
    )
    handler._user_objects_handler = UserObjectsHandler()
    handler.json_response = lambda body, status=200: web.json_response(body, status=status)
    monkeypatch.setattr("parrot.handlers.datasets.get_session", AsyncMock(return_value=session))

    requested = await handler._get_dataset_manager("sales_agent")

    assert set(requested._datasets) == {"vz_sales"}

    handler._request.query = {}
    handler.user_objects_handler.set_active_dataset_context(session, agent.name, "verizon")
    active = await handler._get_dataset_manager("sales_agent")

    assert active is requested

    handler.user_objects_handler.set_active_dataset_context(session, agent.name, "stale")
    default = await handler._get_dataset_manager("sales_agent")

    assert default is session["sales_agent_dataset_manager"]
    assert "sales_agent_dataset_context" not in session
    assert "vz_sales" not in default._datasets

    handler._request.query = {"dataset_context": "Bad.Name"}
    invalid = await handler._dataset_manager_or_error("sales_agent")
    handler._request.query = {"dataset_context": "nope"}
    unknown = await handler._dataset_manager_or_error("sales_agent")

    assert invalid.status == 400
    assert unknown.status == 404


_DOCS_PAGE = Path(__file__).resolve().parents[4] / "wiki" / "tools" / "dataset-context-profiles.md"


def test_dataset_context_profiles_docs_page() -> None:
    """The FEAT-949 wiki page exists, has a hyphen-free title and names the public contract."""
    assert _DOCS_PAGE.is_file()
    text = _DOCS_PAGE.read_text(encoding="utf-8")
    title = re.search(r'^title:\s*"?([^"\n]+)"?', text, re.M)
    assert title is not None
    assert "-" not in title.group(1)
    for symbol in (
        "DatasetManagerConfig",
        "UserObjectsHandler",
        "UnknownDatasetContextError",
        "DatasetContextRequest",
        "ExtraQuerySlug",
        "dataset_context",
        "query_slugs",
        "session_id",
    ):
        assert symbol in text


# ── Review fixes: isolation, PBAC, persistence ────────────────────────────


async def _context_manager(agent: PandasAgent, context: str = "verizon") -> DatasetManager:
    """Build a context catalog for ``agent`` outside any HTTP session."""
    return await UserObjectsHandler().configure_dataset_manager({}, agent, context=context)


async def _list_through_agent_tools(agent: PandasAgent) -> str:
    """Run the registered ``dataset_list_datasets`` tool the way an LLM tool call does."""
    result = await agent.tool_manager.get_tool("dataset_list_datasets").execute()
    return str(result.result)


@pytest.mark.asyncio
async def test_registered_dataset_tools_read_the_bound_context() -> None:
    """Tools registered from the agent's own manager serve the session catalog while it is bound."""
    agent = _pandas_agent()
    base = await _list_through_agent_tools(agent)
    session_dm = await _context_manager(agent)

    with agent.session_dataset_manager_scope(session_dm):
        bound = await _list_through_agent_tools(agent)
        metadata = await agent.tool_manager.get_tool("dataset_get_metadata").execute(name="vz_sales")

    after = await _list_through_agent_tools(agent)

    assert "'name': 'df1'" in base and "vz_sales" not in base
    assert "vz_sales" in bound and "'name': 'df1'" not in bound
    assert "not found" not in str(metadata.result)
    assert after == base


@pytest.mark.asyncio
async def test_post_turn_serves_dataset_tools_from_context(monkeypatch: pytest.MonkeyPatch) -> None:
    """A real POST binding lets the turn's tool calls see only the context catalog."""
    agent = _pandas_agent()
    seen: list[str] = []

    async def ask(**_: Any) -> SimpleNamespace:
        seen.append(await _list_through_agent_tools(agent))
        return SimpleNamespace(response="done")

    agent.ask = AsyncMock(side_effect=ask)
    talk = _post_talk(monkeypatch)

    await talk._post_with_agent(
        agent,
        data={"query": "total", "dataset_context": "verizon"},
        attachments={},
        qs={},
        method_name=None,
        user_id="user-1",
        user_session="session-1",
        request_session=_Session(),
        is_user_bot=True,
    )

    assert seen and "vz_sales" in seen[0] and "'name': 'df1'" not in seen[0]


@pytest.mark.asyncio
async def test_hitl_resume_binds_the_context(monkeypatch: pytest.MonkeyPatch) -> None:
    """A resumed turn reads the same context catalog as a normal turn."""
    agent = _pandas_agent()
    seen: list[set[str]] = []

    async def resume(**_: Any) -> str:
        seen.append(set(agent._dataset_manager._datasets))
        return "resumed"

    talk = _post_talk(monkeypatch)
    talk._handle_hitl_resume = AsyncMock(side_effect=resume)

    response = await talk._post_with_agent(
        agent,
        data={"hitl_response": {"turn_id": "t1", "value": "yes"}, "dataset_context": "verizon"},
        attachments={},
        qs={},
        method_name=None,
        user_id="user-1",
        user_session="session-1",
        request_session=_Session(),
        is_user_bot=True,
    )

    assert response == "resumed"
    assert seen == [{"vz_sales"}]
    assert "vz_sales" not in agent._dataset_manager._datasets


@pytest.mark.asyncio
async def test_inprocess_repl_clone_drops_base_frames() -> None:
    """The session REPL of a context holds none of the agent's base DataFrames."""
    agent = PandasAgent(
        name="sales_agent",
        df=pd.DataFrame({"value": [1, 2]}),
        generate_eda=False,
        python_repl_execution_mode="inprocess",
    )
    agent._dataset_manager.contexts = dict(CONTEXTS)
    source = agent._get_python_pandas_tool()
    agent._sync_dataframes_from_dm()  # what configure() and every dataset change do
    base_frames = {key for key, value in source.locals.items() if isinstance(value, pd.DataFrame)}

    clone = source.create_session_clone(dataset_manager=await _context_manager(agent))

    assert base_frames
    assert not base_frames & set(clone.locals)
    assert not base_frames & set(clone.globals)


def _enable_dataset_pbac(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the DATASET resource type available whatever navigator-auth is installed."""
    monkeypatch.setattr(dataset_policy, "ResourceType", SimpleNamespace(__members__={"DATASET": object()}))


def _guardian(*denied: str) -> SimpleNamespace:
    """A security guardian that denies the given dataset names."""

    async def filter_resources(resources: list[str], **_: Any) -> SimpleNamespace:
        return SimpleNamespace(denied=[name for name in resources if name in denied])

    return SimpleNamespace(filter_resources=AsyncMock(side_effect=filter_resources))


def _composite_agent() -> PandasAgent:
    """A pandas agent with two frames and a composite joining them."""
    agent = PandasAgent(name="sales_agent", generate_eda=False, python_repl_execution_mode="inprocess")
    dm = agent._dataset_manager
    dm.add_dataframe("orders", pd.DataFrame({"key": [1, 2], "amount": [10, 20]}))
    dm.add_dataframe("salaries", pd.DataFrame({"key": [1, 2], "salary": [100, 200]}))
    dm.add_composite_dataset("joined", joins=[{"left": "orders", "right": "salaries", "on": "key"}])
    return agent


@pytest.mark.asyncio
async def test_composite_reads_components_from_the_session_catalog() -> None:
    """A session's composite cannot reach a component its catalog no longer holds."""
    agent = _composite_agent()
    await agent._dataset_manager.materialize("joined")  # the agent's own cached rows must not be shared

    session_dm = await UserObjectsHandler().configure_dataset_manager(_Session(), agent)
    entry = session_dm.get_dataset_entry("joined")

    assert entry is not agent._dataset_manager.get_dataset_entry("joined")
    assert not entry.loaded
    session_dm.remove("salaries")
    with pytest.raises(ValueError, match="salaries"):
        await session_dm.materialize("joined")


@pytest.mark.asyncio
async def test_pbac_removes_composites_of_denied_datasets(monkeypatch: pytest.MonkeyPatch) -> None:
    """Denying a component also removes the composite joining it, even if the component is already gone."""
    _enable_dataset_pbac(monkeypatch)
    request = SimpleNamespace(app={"security": _guardian("salaries")})
    session = _Session()
    agent = _composite_agent()
    session_dm = await UserObjectsHandler().configure_dataset_manager(session, agent)

    removed = await dataset_policy.filter_datasets_for_request(session_dm, request, logging.getLogger(__name__))

    assert set(removed) == {"salaries", "joined"}
    assert set(session_dm._datasets) == {"orders"}
    # A denial is not a deletion: once the policy allows them, they come back.
    request.app["security"] = _guardian()
    assert await dataset_policy.filter_datasets_for_request(session_dm, request, logging.getLogger(__name__)) == []
    assert set(session_dm._datasets) == {"orders", "salaries", "joined"}
    session_dm.remove("salaries")
    request.app["security"] = _guardian("salaries")
    removed = await dataset_policy.filter_datasets_for_request(session_dm, request, logging.getLogger(__name__))
    assert removed == ["joined"]


@pytest.mark.asyncio
async def test_context_catalog_survives_a_deny_all_evaluation(monkeypatch: pytest.MonkeyPatch) -> None:
    """An evaluator that denies everything on its own failure must not empty the catalog for good."""
    _enable_dataset_pbac(monkeypatch)
    dataset_manager = await _context_manager(_pandas_agent())
    log = logging.getLogger(__name__)

    request = SimpleNamespace(app={"security": _guardian("vz_sales")})
    await dataset_policy.filter_datasets_for_request(dataset_manager, request, log)
    assert not dataset_manager._datasets
    request.app["security"] = _guardian()
    await dataset_policy.filter_datasets_for_request(dataset_manager, request, log)

    assert set(dataset_manager._datasets) == {"vz_sales"}


@pytest.mark.asyncio
async def test_removing_a_component_drops_joined_rows() -> None:
    """Cached composite rows do not outlive a component the catalog no longer holds."""
    session_dm = await UserObjectsHandler().configure_dataset_manager(_Session(), _composite_agent())
    await session_dm.materialize("joined")

    session_dm.remove("salaries")

    assert not session_dm.get_dataset_entry("joined").loaded
    with pytest.raises(ValueError, match="salaries"):
        await session_dm.materialize("joined")


@pytest.mark.asyncio
async def test_composites_are_rebound_behind_a_dataplane_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    """A data-plane guard wraps composite sources; the session copy and the policy still see through it."""
    _enable_dataset_pbac(monkeypatch)
    agent = PandasAgent(name="sales_agent", generate_eda=False, python_repl_execution_mode="inprocess")
    dm = agent._dataset_manager
    dm._dataplane_guard = MagicMock()
    dm.add_dataframe("orders", pd.DataFrame({"key": [1], "amount": [10]}))
    dm.add_dataframe("salaries", pd.DataFrame({"key": [1], "salary": [100]}))
    dm.add_composite_dataset("joined", joins=[{"left": "orders", "right": "salaries", "on": "key"}])

    session_dm = await UserObjectsHandler().configure_dataset_manager(_Session(), agent)
    entry = session_dm.get_dataset_entry("joined")

    assert entry is not dm.get_dataset_entry("joined")
    assert find_composite(entry.source)._dm is session_dm
    request = SimpleNamespace(app={"security": _guardian("salaries")})
    removed = await dataset_policy.filter_datasets_for_request(session_dm, request, logging.getLogger(__name__))
    assert set(removed) == {"salaries", "joined"}


@pytest.mark.asyncio
async def test_refused_patch_leaves_the_session_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    """A PATCH the policy cannot evaluate answers 503 and keeps the active context."""
    _enable_dataset_pbac(monkeypatch)
    session: dict[str, Any] = _Session()
    UserObjectsHandler().set_active_dataset_context(session, "sales_agent", "verizon")
    talk = _patch_talk(_pandas_agent(), {"dataset_context": None}, session)
    talk.request.app["security"] = SimpleNamespace(filter_resources=AsyncMock(side_effect=RuntimeError("down")))

    response = await _run_patch(talk)

    assert response.status == 503
    assert session["sales_agent_dataset_context"] == "verizon"


@pytest.mark.asyncio
async def test_rest_list_applies_dataset_pbac(monkeypatch: pytest.MonkeyPatch) -> None:
    """The dataset endpoints hide what the caller may not query."""
    _enable_dataset_pbac(monkeypatch)
    manager = SimpleNamespace(_bots={"sales_agent": _agent()})
    handler = _datasets_handler(manager, monkeypatch, query={"dataset_context": "verizon"})
    handler.request.app["security"] = _guardian("vz_sales")

    filtered = await handler._dataset_manager_or_error("sales_agent")

    assert "vz_sales" not in filtered._datasets


@pytest.mark.asyncio
async def test_rest_refuses_when_policy_cannot_be_evaluated(monkeypatch: pytest.MonkeyPatch) -> None:
    """A failing policy backend refuses the request instead of serving the unfiltered catalog."""
    _enable_dataset_pbac(monkeypatch)
    handler = _datasets_handler(SimpleNamespace(_bots={"sales_agent": _agent()}), monkeypatch, query={})
    handler.request.app["security"] = SimpleNamespace(filter_resources=AsyncMock(side_effect=RuntimeError("down")))

    response = await handler._dataset_manager_or_error("sales_agent")

    assert response.status == 503


@pytest.mark.asyncio
async def test_chat_turn_refused_when_policy_cannot_be_evaluated(monkeypatch: pytest.MonkeyPatch) -> None:
    """A turn never runs on a catalog the policy could not filter."""
    _enable_dataset_pbac(monkeypatch)
    agent = _pandas_agent()
    agent.ask = AsyncMock()
    talk = _post_talk(monkeypatch)
    del talk._filter_datasets_for_user  # the real policy filter, not the helper's stand-in
    talk.request.app["security"] = SimpleNamespace(filter_resources=AsyncMock(side_effect=RuntimeError("down")))

    response = await talk._run_agent_request(
        agent,
        data={"query": "total", "dataset_context": "verizon"},
        attachments={},
        qs={},
        method_name=None,
        user_id="user-1",
        user_session="session-1",
        request_session=_Session(),
        is_user_bot=True,
    )

    assert response.status == 503
    agent.ask.assert_not_awaited()


@pytest.mark.asyncio
async def test_session_repl_is_invisible_to_other_callers() -> None:
    """While a request redirects the shared REPL, a caller outside it still gets the agent's own data."""
    agent = PandasAgent(
        name="sales_agent",
        df={"base": pd.DataFrame({"value": [1, 2]})},
        generate_eda=False,
        python_repl_execution_mode="inprocess",
    )
    shared = agent._get_python_pandas_tool()
    agent._sync_dataframes_from_dm()
    session_dm = DatasetManager()
    session_dm.add_dataframe("private", pd.DataFrame({"secret": [42]}))
    clone = shared.create_session_clone(dataset_manager=session_dm)
    bound, release = asyncio.Event(), asyncio.Event()
    registry = agent.tool_manager
    registry.pandas_tool_name = shared.name  # route share_dataframe() pushes into the REPL

    async def run(*snippets: str) -> list[str]:
        return [str(await registry.execute_tool(shared.name, {"code": snippet})) for snippet in snippets]

    async def request() -> list[str]:
        with agent.session_data_tool_scope(clone), shared.redirect_to(clone):
            registry.share_dataframe("pushed", pd.DataFrame({"value": [3]}))
            bound.set()
            await release.wait()
            assert "private" in shared.description
            return await run("print(private['secret'].sum())", "print(base['value'].sum())")

    async def outsider() -> list[str]:
        await bound.wait()
        try:
            assert "private" not in shared.description
            return await run("print(base['value'].sum())", "print(private['secret'].sum())")
        finally:
            release.set()

    inside, outside = await asyncio.gather(request(), outsider())

    assert "42" in inside[0] and "NameError" in inside[1]
    assert "3" in outside[0] and "NameError" in outside[1]
    assert registry.get_tool(shared.name) is shared
    assert "pushed" in clone.dataframes and "pushed" not in shared.dataframes


@pytest.mark.asyncio
async def test_model_retirement_before_final_dataframe_extraction_keeps_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A model retirement call preserves host reads, sibling state and a fresh next-turn namespace."""
    agent = PandasAgent(
        name="sales_agent",
        df=pd.DataFrame({"value": [1, 2]}),
        generate_eda=False,
        python_repl_execution_mode="worker",
        enable_repl_retirement_tool=True,
    )

    @asynccontextmanager
    async def session(**_: Any) -> AsyncIterator[PandasAgent]:
        yield agent

    agent.session = session
    talk = _post_talk(monkeypatch)
    shared = agent._get_python_pandas_tool()
    assert shared is not None
    sibling = shared.create_session_clone()
    sibling.locals["other_session_value"] = "untouched"
    retirement_tool = next(tool for tool in agent.tool_manager.get_tools() if tool.name == "end_repl_session")
    clones: list[PythonPandasTool] = []
    extracted: list[pd.DataFrame] = []

    async def ask(**_: Any) -> SimpleNamespace:
        clone = _bound_clone(agent)
        clones.append(clone)
        assert "final_result" not in clone.locals
        clone.locals["final_result"] = pd.DataFrame({"total": [3]})

        async def end_session() -> str:
            clone._retire_requested = True
            return "scheduled"

        clone.end_session = AsyncMock(side_effect=end_session)
        clone.get_var = AsyncMock(side_effect=lambda name: clone.locals[name])
        assert await retirement_tool._execute() == {"status": "scheduled"}
        extracted.append((await clone.get_var("final_result")).copy())
        return SimpleNamespace(response="done")

    agent.ask = AsyncMock(side_effect=ask)
    try:
        await talk._run_locked(agent, **_turn_kwargs({"query": "first total"}))
        await talk._run_locked(agent, **_turn_kwargs({"query": "second total"}))
    finally:
        await sibling.aclose()

    assert len(clones) == 2 and clones[0] is not clones[1]
    assert all(clone._retire_requested for clone in clones)
    assert sibling.locals["other_session_value"] == "untouched"
    assert [frame.to_dict(orient="list") for frame in extracted] == [{"total": [3]}, {"total": [3]}]


@pytest.mark.asyncio
async def test_pbac_removes_lazy_protected_datasets(monkeypatch: pytest.MonkeyPatch) -> None:
    """A denied dataset is removed even when it is a lazy, protected context entry."""
    _enable_dataset_pbac(monkeypatch)
    guardian = SimpleNamespace(filter_resources=AsyncMock(return_value=SimpleNamespace(denied=["vz_sales"])))
    talk = AgentTalk.__new__(AgentTalk)
    talk.logger = MagicMock(spec=logging.Logger)
    talk._request = SimpleNamespace(headers={}, app={"security": guardian})
    dataset_manager = await _context_manager(_pandas_agent())

    await talk._filter_datasets_for_user(dataset_manager)

    assert guardian.filter_resources.await_args.kwargs["resources"] == ["vz_sales"]
    assert "vz_sales" not in dataset_manager._datasets


@pytest.mark.asyncio
async def test_extra_slugs_survive_a_session_reload() -> None:
    """Only serializable session data persists; extra slugs are rebuilt from it."""
    agent = _pandas_agent()
    first = SessionData(new=True)
    first["user_id"] = "user-1"
    body = {"dataset_context": "verizon", "query_slugs": ["vz.extra"]}
    await _run_patch(_patch_talk(agent, body, first))

    reloaded = SessionData(data=dict(first.session_data()), new=False)
    rebuilt = await UserObjectsHandler().configure_dataset_manager(reloaded, agent, context="verizon")

    assert "sales_agent_dataset_manager:verizon" not in first.session_data()
    assert set(rebuilt._datasets) == {"vz_sales", "vz_extra"}


def test_forgotten_slug_is_not_restored() -> None:
    """A removed slug dataset stays removed when the catalog is rebuilt."""
    handler = UserObjectsHandler()
    session: dict[str, Any] = _Session()
    handler.remember_query_slug(session, "sales_agent", None, "extra", "extra_slug")
    handler.forget_query_slug(session, "sales_agent", None, "extra")
    dataset_manager = DatasetManager(generate_guide=False)

    handler.restore_query_slugs(dataset_manager, session, "sales_agent")

    assert not dataset_manager._datasets


@pytest.mark.asyncio
async def test_partial_context_catalog_keeps_user_changes_and_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    """A partial catalog keeps what the user added and retries only the descriptors that failed."""
    table = {"kind": "table", "name": "stores", "table": "stores", "driver": "postgres"}
    agent = _agent(contexts={"verizon": [table, {"kind": "query_slug", "name": "broken"}, CONTEXTS["verizon"][0]]})
    replay = AsyncMock(return_value=[])
    monkeypatch.setattr(DatasetManager, "replay_datasources", replay)
    session: dict[str, Any] = _Session()

    first = await UserObjectsHandler().configure_dataset_manager(session, agent, context="verizon")
    first.add_dataframe("upload", pd.DataFrame({"value": [1]}))
    second = await UserObjectsHandler().configure_dataset_manager(session, agent, context="verizon")

    assert second is first
    assert "upload" in second._datasets
    # The table is retried; the invalid descriptor is a permanent failure.
    assert replay.await_count == 2
    assert [descriptor.name for descriptor in second._pending_descriptors] == ["stores"]


@pytest.mark.asyncio
async def test_default_catalog_keeps_agent_filters_and_new_datasets() -> None:
    """The default session catalog serves the agent's filters and datasets added after it was built."""
    agent = _pandas_agent()
    agent._dataset_manager._filter_defs["value"] = FilterDefinition(
        name="value", columns=["value"], kind="categorical", ops=["eq"]
    )
    session: dict[str, Any] = _Session()
    handler = UserObjectsHandler()
    session_dm = await handler.configure_dataset_manager(session, agent)
    agent._dataset_manager.add_query("later", "later_slug")

    reused = await handler.configure_dataset_manager(session, agent)
    context_dm = await _context_manager(agent)

    assert reused is session_dm
    assert "value" in reused._filter_defs and "later" in reused._datasets
    assert not context_dm._filter_defs
    reused.remove("later")
    assert "later" not in (await handler.configure_dataset_manager(session, agent))._datasets


@pytest.mark.asyncio
async def test_rest_default_catalog_keeps_protection(monkeypatch: pytest.MonkeyPatch) -> None:
    """A default catalog first built by the dataset endpoints keeps entry protection and filters."""
    agent = _agent()
    entry = agent._dataset_manager._datasets["base_orders"]
    entry.protected, entry.description = True, "Core orders"
    agent._dataset_manager._filter_defs["region"] = FilterDefinition(
        name="region", columns=["region"], kind="categorical", ops=["eq"]
    )
    handler = _datasets_handler(SimpleNamespace(_bots={"sales_agent": agent}), monkeypatch, query={})

    dataset_manager = await handler._get_dataset_manager("sales_agent")

    cloned = dataset_manager._datasets["base_orders"]
    assert cloned is not entry
    assert cloned.protected and cloned.description == "Core orders"
    assert "region" in dataset_manager._filter_defs


@pytest.mark.asyncio
async def test_datasets_handler_denied_agent_403(monkeypatch: pytest.MonkeyPatch) -> None:
    """A denied caller gets 403, even though BotManager registered the agent while building it."""
    agent = _pandas_agent()
    bots: dict[str, Any] = {}

    async def get_bot(name: str, request: Any = None) -> Any:
        bots[name] = agent
        raise PermissionError("denied")

    handler = _datasets_handler(SimpleNamespace(_bots=bots, get_bot=get_bot), monkeypatch, query={})
    handler.json_response = lambda payload, status=200: web.json_response(payload, status=status)

    for _ in range(2):
        response = await handler._dataset_manager_or_error("sales_agent")
        assert response.status == 403


@pytest.mark.asyncio
@pytest.mark.parametrize("tenant", ["acme", "other", None])
async def test_hitl_resume_without_key_uses_suspended_context(
    monkeypatch: pytest.MonkeyPatch, tenant: str | None
) -> None:
    """A resume that does not repeat the context reads the catalog recorded with the suspended turn."""
    agent = _pandas_agent()
    seen: list[set[str]] = []

    async def resume(**_: Any) -> str:
        seen.append(set(agent._dataset_manager._datasets))
        return "resumed"

    suspended = SuspendedExecution(
        interaction_id="t1",
        session_id="session-1",
        user_id="user-1",
        tenant_id=tenant,
        agent_name="claude-sonnet-4-5",  # clients report the model here, not the bot
        tool_call_id="call-1",
        messages=[],
        dataset_context="verizon",
        bot_name="sales_agent",
    )
    manager = SimpleNamespace(_get_redis=AsyncMock(return_value=object()))
    monkeypatch.setattr("parrot.human.get_default_human_manager", lambda: manager)
    monkeypatch.setattr(SuspendedExecutionStore, "load", AsyncMock(return_value=suspended))
    talk = _post_talk(monkeypatch)
    talk._handle_hitl_resume = AsyncMock(side_effect=resume)
    session = _Session()
    UserObjectsHandler().set_active_dataset_context(session, "sales_agent", "pokemon")

    await talk._post_with_agent(
        agent,
        data={"hitl_response": {"turn_id": "t1", "value": "yes"}},
        attachments={},
        qs={},
        method_name=None,
        user_id="user-1",
        user_session="session-1",
        request_session=session,
        is_user_bot=True,
    )

    assert seen == [{"vz_sales"} if tenant == "acme" else {"pk_sales"}]


@pytest.mark.asyncio
async def test_second_question_during_resume_suspends_the_turn_again(monkeypatch: pytest.MonkeyPatch) -> None:
    """A second ask_human while resuming is persisted with the resume's context and answered with a paused envelope.

    issue:6347a0263f69 — the resume re-raised the interrupt past the suspend handler, so the request failed.
    """
    agent = _pandas_agent()
    interrupt = HumanInteractionInterrupt("Which region?", interaction_id="t2")
    interrupt.tool_call_id = "call-2"
    interrupt.messages = [{"role": "user", "content": "total"}]
    saved: list[SuspendedExecution] = []

    async def save(suspended: SuspendedExecution, ttl: int) -> None:
        saved.append(suspended)

    manager = SimpleNamespace(
        _get_redis=AsyncMock(return_value=object()),
        _load_interaction=AsyncMock(return_value=None),
        delivery_id_for=AsyncMock(return_value=None),
    )
    monkeypatch.setattr("parrot.human.get_default_human_manager", lambda: manager)
    monkeypatch.setattr(SuspendedExecutionStore, "save", AsyncMock(side_effect=save))
    talk = _post_talk(monkeypatch)
    talk._handle_hitl_resume = AsyncMock(side_effect=interrupt)

    response = await talk._post_with_agent(
        agent,
        data={"hitl_response": {"turn_id": "t1", "value": "yes"}, "dataset_context": "verizon"},
        attachments={},
        qs={},
        method_name=None,
        user_id="user-1",
        user_session="session-1",
        request_session=_Session(),
        is_user_bot=True,
    )

    assert response.status == 200
    body = _response_body(response)
    assert (body["status"], body["interaction_id"], body["question"]) == ("paused", "t2", "Which region?")
    [suspended] = saved
    assert (suspended.interaction_id, suspended.session_id, suspended.user_id) == ("t2", "session-1", "user-1")
    assert (suspended.tool_call_id, suspended.messages) == ("call-2", [{"role": "user", "content": "total"}])
    assert (suspended.dataset_context, suspended.bot_name) == ("verizon", "sales_agent")
    assert "vz_sales" not in agent._dataset_manager._datasets


@pytest.mark.asyncio
async def test_ordinary_turn_does_not_write_turn_records(monkeypatch: pytest.MonkeyPatch) -> None:
    """A plain turn must not dirty the session, which would overwrite changes made while it ran."""
    session = SessionData(data={"user_id": "user-1"}, new=False)
    before = dict(session.session_data())

    await _post_talk(monkeypatch)._post_with_agent(
        _pandas_agent(),
        data={"query": "total", "dataset_context": "verizon"},
        attachments={},
        qs={},
        method_name=None,
        user_id="user-1",
        user_session="session-1",
        request_session=session,
        is_user_bot=True,
    )

    assert dict(session.session_data()) == before


@pytest.mark.asyncio
async def test_rest_reused_catalog_gets_later_datasets_and_stays_emptied(monkeypatch: pytest.MonkeyPatch) -> None:
    """The dataset endpoints offer later agent datasets without restoring removed ones."""
    agent = _agent()
    handler = _datasets_handler(SimpleNamespace(_bots={"sales_agent": agent}), monkeypatch, query={})
    first = await handler._get_dataset_manager("sales_agent")
    agent._dataset_manager.add_query("later", "later_slug")

    second = await handler._get_dataset_manager("sales_agent")
    assert second is first and set(second._datasets) == {"base_orders", "later"}

    second.remove("base_orders")
    second.remove("later")
    third = await handler._get_dataset_manager("sales_agent")

    assert third is first and not third._datasets


@pytest.mark.asyncio
async def test_patch_mixed_body_accepts_tool_branch_keys() -> None:
    """A body that also configures tools may carry the session id the tool branch reads."""
    session: dict[str, Any] = _Session()
    talk = _patch_talk(_pandas_agent(), {"dataset_context": "verizon", "tools": [], "session_id": "s1"}, session)
    talk._setup_agent_tools = AsyncMock(return_value={"message": "ok"})

    response = await _run_patch(talk)

    assert response.status == 200


def _datasets_handler(bot_manager: Any, monkeypatch: pytest.MonkeyPatch, query: dict) -> DatasetManagerHandler:
    """Build a dataset endpoint handler around a bot manager and a fresh session."""
    handler = DatasetManagerHandler.__new__(DatasetManagerHandler)
    handler.logger = MagicMock(spec=logging.Logger)
    handler._request = SimpleNamespace(headers={}, query=query, app={"bot_manager": bot_manager})
    handler._user_objects_handler = UserObjectsHandler()
    monkeypatch.setattr("parrot.handlers.datasets.get_session", AsyncMock(return_value=_Session()))
    return handler


@pytest.mark.asyncio
async def test_session_manager_keeps_agent_guards() -> None:
    """Session catalogs enforce the same guards as the agent's own manager."""
    agent = _agent()
    policy_guard, dataplane_guard = MagicMock(), None
    agent._dataset_manager._policy_guard = policy_guard

    session_dm = await UserObjectsHandler().configure_dataset_manager({}, agent, context="verizon")

    assert session_dm._policy_guard is policy_guard
    assert session_dm._dataplane_guard is dataplane_guard


@pytest.mark.asyncio
async def test_patch_unknown_key_400() -> None:
    """An unknown top-level key rejects a dataset PATCH without changing the session."""
    session: dict[str, Any] = _Session()

    response = await _run_patch(_patch_talk(_pandas_agent(), {"dataset_context": "verizon", "foo": 1}, session))

    assert response.status == 400
    assert session == {}


@pytest.mark.asyncio
async def test_patch_mixed_tool_failure_leaves_no_dataset_state() -> None:
    """The dataset part of a mixed PATCH is committed only after the tool part succeeds."""
    session: dict[str, Any] = _Session()
    talk = _patch_talk(_pandas_agent(), {"dataset_context": "verizon", "tools": []}, session)
    failure = web.json_response({"error": "bad tools"}, status=400)
    talk._setup_agent_tools = AsyncMock(return_value=failure)

    response = await _run_patch(talk)

    assert response is failure
    assert session == {}


@pytest.mark.asyncio
async def test_datasets_handler_builds_uninstantiated_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    """A context request for an agent not built yet resolves it through get_bot."""
    agent = _pandas_agent()
    get_bot = AsyncMock(return_value=agent)
    handler = DatasetManagerHandler.__new__(DatasetManagerHandler)
    handler.logger = MagicMock(spec=logging.Logger)
    handler._request = SimpleNamespace(
        headers={},
        query={"dataset_context": "verizon"},
        app={"bot_manager": SimpleNamespace(_bots={}, get_bot=get_bot)},
    )
    handler._user_objects_handler = UserObjectsHandler()
    monkeypatch.setattr("parrot.handlers.datasets.get_session", AsyncMock(return_value=_Session()))

    dataset_manager = await handler._get_dataset_manager("sales_agent")

    assert set(dataset_manager._datasets) == {"vz_sales"}
    get_bot.assert_awaited_once()


# ── FEAT-1046: the HTTP turn owns and closes its REPL clone ───────────────


def _repl_agent() -> PandasAgent:
    """An offline pandas agent whose REPL runs in-process, so no worker is spawned."""
    agent = PandasAgent(
        name="sales_agent",
        df=pd.DataFrame({"value": [1, 2]}),
        generate_eda=False,
        python_repl_execution_mode="inprocess",
    )

    @asynccontextmanager
    async def session(**_: Any) -> AsyncIterator[PandasAgent]:
        yield agent

    agent.session = session
    agent.ask = AsyncMock(return_value=SimpleNamespace(response="done"))
    return agent


def _spy_clone_closes(monkeypatch: pytest.MonkeyPatch, agent: PandasAgent) -> list[tuple[PythonPandasTool, bool]]:
    """Record every ``aclose`` call with whether the agent's HTTP request lock was held."""
    closes: list[tuple[PythonPandasTool, bool]] = []
    original = PythonPandasTool.aclose

    async def aclose(tool: PythonPandasTool) -> None:
        lock = getattr(agent, "_http_request_lock", None)
        closes.append((tool, lock is not None and lock.locked()))
        await original(tool)

    monkeypatch.setattr(PythonPandasTool, "aclose", aclose)
    return closes


def _bound_clone(agent: PandasAgent) -> PythonPandasTool:
    """The turn-owned clone bound to the current context."""
    clone = agent._get_python_pandas_tool()
    assert clone._repl_turn_owned and not clone._repl_closed
    return clone


def _turn_kwargs(data: dict[str, Any]) -> dict[str, Any]:
    """Arguments of one ``_run_locked`` turn."""
    return {
        "data": data,
        "attachments": {},
        "qs": {},
        "method_name": None,
        "user_id": "user-1",
        "user_session": "session-1",
        "request_session": _Session(),
        "is_user_bot": True,
    }


def _assert_closed_once(
    closes: list[tuple[PythonPandasTool, bool]], clones: list[PythonPandasTool], agent: PandasAgent
) -> None:
    """Every turn clone was closed exactly once, under the lock, leaving no hooks or worker."""
    assert [tool for tool, _ in closes] == clones
    assert all(locked for _, locked in closes)
    for clone in clones:
        assert clone._repl_closed and clone._worker_pool is None
    shared = agent._get_python_pandas_tool()
    assert shared not in clones and not shared._repl_closed
    assert shared.active_instance() is shared


def _capture_session_managers(talk: AgentTalk) -> list[DatasetManager]:
    """Record the session DatasetManager each turn is bound to."""
    managers: list[DatasetManager] = []
    handler = talk._user_objects_handler
    original = handler.configure_dataset_manager

    async def configure(*args: Any, **kwargs: Any) -> DatasetManager:
        managers.append(await original(*args, **kwargs))
        return managers[-1]

    handler.configure_dataset_manager = configure
    return managers


@pytest.mark.asyncio
async def test_json_turn_closes_its_clone(monkeypatch: pytest.MonkeyPatch) -> None:
    """A JSON turn closes its clone once and unbinds the hooks it installed."""
    agent = _repl_agent()
    closes = _spy_clone_closes(monkeypatch, agent)
    talk = _post_talk(monkeypatch)
    managers = _capture_session_managers(talk)
    clones: list[PythonPandasTool] = []

    async def ask(**_: Any) -> SimpleNamespace:
        clones.append(_bound_clone(agent))
        assert managers[-1]._on_change_callback is not None
        return SimpleNamespace(response="done")

    agent.ask = AsyncMock(side_effect=ask)

    await talk._run_locked(agent, **_turn_kwargs({"query": "total"}))

    assert len(clones) == 1
    _assert_closed_once(closes, clones, agent)
    assert managers[0]._on_change_callback is None
    assert managers[0]._repl_locals_getter is None


@pytest.mark.asyncio
async def test_older_turn_exit_keeps_newer_hooks() -> None:
    """Closing an older turn's stack leaves the callbacks a newer turn installed."""
    agent = _repl_agent()
    talk = AgentTalk.__new__(AgentTalk)
    talk.logger = MagicMock(spec=logging.Logger)
    talk._filter_datasets_for_user = AsyncMock()
    talk._user_objects_handler = UserObjectsHandler()
    managers = _capture_session_managers(talk)
    session = _Session()
    older, newer = contextlib.AsyncExitStack(), contextlib.AsyncExitStack()

    async def turn(stack: contextlib.AsyncExitStack, bound: asyncio.Event, release: asyncio.Event) -> None:
        async with stack:
            await talk._bind_session_datasets(agent, session, None, stack)
            bound.set()
            await release.wait()

    events = [asyncio.Event() for _ in range(4)]
    first = asyncio.create_task(turn(older, events[0], events[1]))
    await events[0].wait()
    second = asyncio.create_task(turn(newer, events[2], events[3]))
    await events[2].wait()
    assert managers[0] is managers[1]
    newer_hooks = (managers[1]._on_change_callback, managers[1]._repl_locals_getter)

    events[1].set()
    await first

    assert (managers[1]._on_change_callback, managers[1]._repl_locals_getter) == newer_hooks
    events[3].set()
    await second
    assert managers[1]._on_change_callback is None


@pytest.mark.asyncio
async def test_hitl_resume_binds_and_closes_a_fresh_clone(monkeypatch: pytest.MonkeyPatch) -> None:
    """A resumed turn owns its own clone, closed when the resume returns."""
    agent = _repl_agent()
    closes = _spy_clone_closes(monkeypatch, agent)
    talk = _post_talk(monkeypatch)
    clones: list[PythonPandasTool] = []

    async def turn(**_: Any) -> SimpleNamespace:
        clones.append(_bound_clone(agent))
        return SimpleNamespace(response="done")

    agent.ask = AsyncMock(side_effect=turn)
    talk._handle_hitl_resume = AsyncMock(side_effect=turn)

    await talk._run_locked(agent, **_turn_kwargs({"query": "total"}))
    await talk._run_locked(agent, **_turn_kwargs({"hitl_response": {"turn_id": "t1", "value": "yes"}}))

    assert len(clones) == 2 and clones[0] is not clones[1]
    _assert_closed_once(closes, clones, agent)


class _StreamRecorder:
    """Fake ``web.StreamResponse`` whose chunk writes can fail like a gone client."""

    disconnected = False

    def __init__(self, **_: Any) -> None:
        self.writes: list[bytes] = []

    async def prepare(self, request: Any) -> None:
        """Satisfy the StreamResponse interface."""

    async def write(self, data: bytes) -> None:
        if self.disconnected:
            raise ConnectionResetError("client gone")
        self.writes.append(data)

    async def drain(self) -> None:
        """Satisfy the StreamResponse interface."""

    async def write_eof(self) -> None:
        """Satisfy the StreamResponse interface."""


@pytest.mark.parametrize(
    ("disconnected", "finish_on_disconnect", "stream_format"),
    [
        (False, False, "sse"),
        (True, False, "sse"),
        (True, True, "sse"),
        (True, False, "chunked"),
    ],
)
@pytest.mark.asyncio
async def test_sse_disconnect_and_early_close_close_the_clone(
    monkeypatch: pytest.MonkeyPatch, disconnected: bool, finish_on_disconnect: bool, stream_format: str
) -> None:
    """A completed, abandoned or finished-after-disconnect stream closes the clone after the generator stops."""
    agent = _repl_agent()
    agent.finish_turn_on_disconnect = finish_on_disconnect
    closes = _spy_clone_closes(monkeypatch, agent)
    monkeypatch.setattr(agent_module.web, "StreamResponse", _StreamRecorder)
    monkeypatch.setattr(_StreamRecorder, "disconnected", disconnected)
    talk = _post_talk(monkeypatch)
    talk._maybe_start_avatar_speaker = AsyncMock(return_value=None)
    clones: list[PythonPandasTool] = []
    produced: list[str] = []

    async def ask_stream(**_: Any) -> AsyncIterator[str]:
        clones.append(_bound_clone(agent))
        for chunk in ("one", "two"):
            assert not clones[-1]._repl_closed
            produced.append(chunk)
            yield chunk

    agent.ask_stream = ask_stream

    await talk._run_locked(agent, **_turn_kwargs({"query": "total", "stream": True, "stream_format": stream_format}))

    # An abandoned stream stops after the first chunk, leaving its generator unexhausted.
    assert produced == (["one"] if disconnected and not finish_on_disconnect else ["one", "two"])
    assert len(clones) == 1
    _assert_closed_once(closes, clones, agent)


@pytest.mark.asyncio
async def test_background_ack_leaves_ownership_with_continuation(monkeypatch: pytest.MonkeyPatch) -> None:
    """The acknowledgement returns while the continuation still holds the lock and an open clone."""
    agent = _repl_agent()
    closes = _spy_clone_closes(monkeypatch, agent)
    clones: list[PythonPandasTool] = []
    release = asyncio.Event()

    async def rebuild() -> str:
        clones.append(_bound_clone(agent))
        await release.wait()
        return "rebuilt"

    agent.rebuild = rebuild
    talk = _post_talk(monkeypatch)
    talk._request = SimpleNamespace(
        headers={},
        app={},
        match_info={"agent_id": agent.name, "method_name": "rebuild"},
        session=_Session(),
    )
    talk.query_parameters = lambda *_: {}
    talk._check_pbac_agent_access = AsyncMock(return_value=None)
    talk.handle_upload = AsyncMock(return_value=({}, {"background": True}))
    talk._get_user_session = AsyncMock(return_value=("user-1", "session-1"))
    talk._resolve_bot = AsyncMock(return_value=(agent, True))
    monkeypatch.setattr(agent_module, "enforce_agent_talk_rate_limit", AsyncMock())

    response = await AgentTalk.post.__wrapped__.__wrapped__(talk)
    pending = set(agent_module._BACKGROUND_AGENT_REQUESTS)

    assert "background" in _response_body(response)["message"]
    assert len(clones) == 1 and not clones[0]._repl_closed and not closes
    assert agent._http_request_lock.locked()

    release.set()
    await asyncio.gather(*pending)

    assert not agent._http_request_lock.locked()
    _assert_closed_once(closes, clones, agent)


def _permission_context(tenant: str, *roles: str) -> PermissionContext:
    """Build the effective server-side permission context used by REPL binding tests."""
    return PermissionContext(session=UserSession(user_id="user-1", tenant_id=tenant, roles=frozenset(roles)))


def _trusted_repl_talk(
    monkeypatch: pytest.MonkeyPatch,
    agent: PandasAgent,
    *,
    tenant: str | None,
    permission_context: PermissionContext | None,
    registered: bool = True,
    authenticated_user: str = "user-1",
) -> tuple[AgentTalk, SimpleNamespace]:
    """Configure an AgentTalk instance with trusted identity resolvers and a recording registry."""
    talk = _post_talk(monkeypatch)
    registry = SimpleNamespace(
        _accepts=MagicMock(return_value=registered),
        ticket=MagicMock(return_value=0),
        schedule_expiry=MagicMock(),
        lease=MagicMock(return_value=object()),
    )
    talk._request.app["repl_pool_registry"] = registry
    agent._repl_pool_scope = "agent"
    monkeypatch.setattr(agent_module, "resolve_request_tenant", AsyncMock(return_value=tenant))
    monkeypatch.setattr(agent_module, "resolve_user_id", lambda request, session=None: authenticated_user)
    monkeypatch.setattr(
        agent_module,
        "get_scope_resolver",
        lambda _app: SimpleNamespace(resolve=AsyncMock(return_value=SimpleNamespace())),
    )
    decision = AsyncMock(return_value=permission_context)
    if not tenant:
        decision.side_effect = web.HTTPForbidden()
    monkeypatch.setattr(agent_module, "authorize_protected_action", decision)
    return talk, registry


@pytest.mark.asyncio
async def test_agent_scope_turn_attaches_lease_with_trusted_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    """A registered worker turn receives a lazy lease built from trusted server identity."""
    agent = _pandas_agent()
    talk, registry = _trusted_repl_talk(
        monkeypatch, agent, tenant="tenant-1", permission_context=_permission_context("tenant-1", "analyst")
    )
    captured: list[tuple[ReplSessionKey, str]] = []

    async def ask(**_: Any) -> SimpleNamespace:
        provider = getattr(_bound_clone(agent), "_repl_lease_provider", None)
        assert provider is not None
        provider()
        captured.append(registry.lease.call_args.args[:2])
        return SimpleNamespace(response="done")

    agent.ask = AsyncMock(side_effect=ask)
    await talk._post_with_agent(
        agent,
        data={"query": "total"},
        attachments={},
        qs={},
        method_name=None,
        user_id="user-1",
        user_session="conversation-1",
        request_session=_TrustedSession("login-1"),
        is_user_bot=True,
    )

    key, revision = captured[0]
    assert key == ReplSessionKey(
        agent="sales_agent",
        tenant="tenant-1",
        principal="user-1",
        login="login-1",
        conversation="conversation-1",
    )
    assert len(revision) == 64


@pytest.mark.asyncio
async def test_spoofed_body_identity_never_reaches_the_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """Body identity fields cannot replace the server-resolved REPL key dimensions."""
    agent = _pandas_agent()
    talk, registry = _trusted_repl_talk(
        monkeypatch, agent, tenant="trusted-tenant", permission_context=_permission_context("trusted-tenant", "reader"),
        authenticated_user="trusted-user",
    )

    async def ask(**_: Any) -> SimpleNamespace:
        provider = _bound_clone(agent)._repl_lease_provider
        provider()
        return SimpleNamespace(response="done")

    agent.ask = AsyncMock(side_effect=ask)
    body = {
        "query": "total",
        "tenant": "body-tenant",
        "permission_context": {"tenant": "body-tenant"},
        "user_id": "body-user",
        "session_id": "body-conversation",
    }
    # ``post`` resolves these two fields before entering ``_post_with_agent``: the body user is rejected by
    # ``_get_user_session``, while the body session is the authorized conversation id, never the Navigator login.
    body.pop("user_id")
    conversation = body.pop("session_id")
    await talk._post_with_agent(
        agent,
        data=body,
        attachments={},
        qs={},
        method_name=None,
        user_id="trusted-user",
        user_session=conversation,
        request_session=_TrustedSession("trusted-login"),
        is_user_bot=True,
    )

    key = registry.lease.call_args.args[0]
    assert key.model_dump() == {
        "agent": "sales_agent",
        "tenant": "trusted-tenant",
        "principal": "trusted-user",
        "login": "trusted-login",
        "conversation": "body-conversation",
    }


@pytest.mark.parametrize("missing", ["tenant", "principal", "login", "conversation", "revision"])
@pytest.mark.asyncio
async def test_missing_identity_or_revision_keeps_turn_scope(monkeypatch: pytest.MonkeyPatch, missing: str) -> None:
    """Missing authorization rejects the turn. Other missing key dimensions prevent a shared lease."""
    agent = _pandas_agent()
    tenant = None if missing == "tenant" else "tenant-1"
    permission_context = None if missing == "revision" else _permission_context("tenant-1", "reader")
    talk, registry = _trusted_repl_talk(monkeypatch, agent, tenant=tenant, permission_context=permission_context)
    request_session: _Session = _Session() if missing == "login" else _TrustedSession("login-1")

    async def ask(**_: Any) -> SimpleNamespace:
        assert getattr(_bound_clone(agent), "_repl_lease_provider", None) is None
        return SimpleNamespace(response="done")

    agent.ask = AsyncMock(side_effect=ask)
    turn = talk._post_with_agent(
        agent,
        data={"query": "total"},
        attachments={},
        qs={},
        method_name=None,
        user_id=None if missing == "principal" else "user-1",
        user_session=None if missing == "conversation" else "conversation-1",
        request_session=request_session,
        is_user_bot=True,
    )

    if missing in {"tenant", "revision"}:
        with pytest.raises(web.HTTPForbidden if missing == "tenant" else web.HTTPServiceUnavailable):
            await turn
        agent.ask.assert_not_awaited()
    else:
        await turn
        agent.ask.assert_awaited_once()
    registry.lease.assert_not_called()


@pytest.mark.asyncio
async def test_changed_permissions_change_the_revision() -> None:
    """Roles, effective context and allowed dataset names each participate in the access revision."""
    datasets = SimpleNamespace(list_dataframes=lambda: {"orders": {}})
    extra_datasets = SimpleNamespace(list_dataframes=lambda: {"orders": {}, "salaries": {}})
    base = agent_module._repl_access_revision(_permission_context("tenant-1", "reader"), "sales", datasets)

    assert base is not None
    assert agent_module._repl_access_revision(_permission_context("tenant-1", "admin"), "sales", datasets) != base
    assert agent_module._repl_access_revision(_permission_context("tenant-1", "reader"), "finance", datasets) != base
    assert (
        agent_module._repl_access_revision(_permission_context("tenant-1", "reader"), "sales", extra_datasets) != base
    )


@pytest.mark.parametrize(("execution_mode", "registered"), [("worker", False), ("inprocess", True)])
@pytest.mark.asyncio
async def test_unregistered_or_inprocess_agent_stays_on_a(
    monkeypatch: pytest.MonkeyPatch, execution_mode: str, registered: bool
) -> None:
    """An unregistered worker or an in-process clone never receives the shared lease provider."""
    agent = PandasAgent(
        name="sales_agent",
        df=pd.DataFrame({"value": [1, 2]}),
        generate_eda=False,
        python_repl_execution_mode=execution_mode,
    )
    talk, registry = _trusted_repl_talk(
        monkeypatch,
        agent,
        tenant="tenant-1",
        permission_context=_permission_context("tenant-1", "reader"),
        registered=registered,
    )
    key = ReplSessionKey(
        agent="sales_agent",
        tenant="tenant-1",
        principal="user-1",
        login="login-1",
        conversation="conversation-1",
    )

    async with contextlib.AsyncExitStack() as stack:
        await talk._bind_session_datasets(
            agent,
            _TrustedSession("login-1"),
            None,
            stack,
            repl_key=key,
            permission_context=_permission_context("tenant-1", "reader"),
        )
        assert getattr(_bound_clone(agent), "_repl_lease_provider", None) is None

    registry.lease.assert_not_called()


@pytest.mark.asyncio
async def test_two_tenants_sharing_a_conversation_id_get_distinct_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    """The trusted tenant keeps identical conversation IDs in separate registry assignments."""
    keys: list[ReplSessionKey] = []

    async def capture(tenant: str) -> None:
        agent = _pandas_agent()
        talk, registry = _trusted_repl_talk(
            monkeypatch, agent, tenant=tenant, permission_context=_permission_context(tenant, "reader")
        )

        async def ask(**_: Any) -> SimpleNamespace:
            _bound_clone(agent)._repl_lease_provider()
            keys.append(registry.lease.call_args.args[0])
            return SimpleNamespace(response="done")

        agent.ask = AsyncMock(side_effect=ask)
        await talk._post_with_agent(
            agent,
            data={"query": "total"},
            attachments={},
            qs={},
            method_name=None,
            user_id="user-1",
            user_session="shared-conversation",
            request_session=_TrustedSession("login-1"),
            is_user_bot=True,
        )

    await capture("tenant-1")
    await capture("tenant-2")

    assert keys[0] != keys[1]
    assert {key.tenant for key in keys} == {"tenant-1", "tenant-2"}


@pytest.mark.asyncio
async def test_impersonated_turn_never_leases_a_shared_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    """A superuser acting as another user keeps a private REPL: logout could not invalidate a lease."""
    agent = _pandas_agent()
    talk, registry = _trusted_repl_talk(
        monkeypatch,
        agent,
        tenant="tenant-1",
        permission_context=_permission_context("tenant-1", "analyst"),
        authenticated_user="superuser",
    )
    providers: list[Any] = []

    async def ask(**_: Any) -> SimpleNamespace:
        providers.append(getattr(_bound_clone(agent), "_repl_lease_provider", None))
        return SimpleNamespace(response="done")

    agent.ask = AsyncMock(side_effect=ask)
    await talk._post_with_agent(
        agent,
        data={"query": "total"},
        attachments={},
        qs={},
        method_name=None,
        user_id="impersonated-user",
        user_session="conversation-1",
        request_session=_TrustedSession("login-1"),
        is_user_bot=True,
    )

    assert providers == [None]


def test_repl_access_revision_changes_with_groups_and_programs() -> None:
    """A narrowed membership must not keep the previous turn's worker."""

    def revision(**metadata: Any) -> str | None:
        session = SimpleNamespace(tenant_id="t", roles=frozenset({"analyst"}), metadata=metadata)
        return agent_module._repl_access_revision(SimpleNamespace(session=session), None, None)

    base = revision(groups=["a", "b"], programs=["p"])
    assert base == revision(groups=["b", "a"], programs=["p"])
    assert base != revision(groups=["a"], programs=["p"])
    assert base != revision(groups=["a", "b"], programs=[])
