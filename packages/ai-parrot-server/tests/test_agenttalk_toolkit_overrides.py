"""Unit tests for AgentTalk's session-scoped toolkit overrides (FEAT-593)."""

import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import parrot.handlers.agent as agent_module
from parrot.handlers.agent import AgentTalk
from parrot.handlers.toolkit_persistence import UserToolkitOverride
from parrot.tools.abstract import ToolResult
from parrot.tools.executors.abstract import AbstractToolExecutor
from parrot.tools.manager import ToolManager, get_toolkit_owner
from parrot.tools.spec import ToolkitSpec
from parrot.tools.toolkit import AbstractToolkit


class _Kit(AbstractToolkit):
    """Small configurable toolkit used to assert session replacement behavior."""

    def __init__(self, prefix: str = "", **kwargs):
        super().__init__(**kwargs)
        self.prefix = prefix

    async def echo(self, text: str) -> str:
        """Echo text with the configured prefix."""
        return self.prefix + text


class _Session(dict):
    """Mapping session that exposes the AgentTalk user identity attribute."""

    user_id = "7"


@pytest.fixture
def agent():
    """Build an agent-shaped object with one configured toolkit default."""
    tool_manager = ToolManager()
    tool_manager.register_toolkit(_Kit(prefix="agent"))
    return SimpleNamespace(
        name="a1",
        tool_manager=tool_manager,
        _tooling_revision="r1",
        _pending_toolkit_specs=[ToolkitSpec(slug="kit", params={"prefix": "agent"}, user_overridable=["prefix"])],
        _resolve_spec_class=lambda slug: _Kit,
    )


@pytest.fixture
def talk():
    """Create the handler without its HTTP view initialization."""
    handler = AgentTalk.__new__(AgentTalk)
    handler.logger = logging.getLogger("test.agenttalk.toolkit_overrides")
    return handler


def _service(overrides, revision="t1"):
    """Return a controllable configuration-service double."""
    return SimpleNamespace(
        load=AsyncMock(return_value=overrides),
        revision=AsyncMock(return_value=revision),
    )


def _kit_owner(tool_manager):
    """Return the owner of the test toolkit's only tool."""
    return get_toolkit_owner(tool_manager.get_tool("echo"))


@pytest.mark.asyncio
async def test_replace_not_duplicate(agent, talk, monkeypatch):
    """An override replaces the cloned toolkit instance without changing the agent's manager."""
    service = _service([UserToolkitOverride(user_id="7", agent_id="a1", slug="kit", params={"prefix": "user"})])
    monkeypatch.setattr(agent_module, "ToolkitConfigService", lambda: service)

    tool_manager = await talk._apply_user_toolkit_overrides(agent, _Session(), None)

    assert tool_manager is not agent.tool_manager
    assert tool_manager.list_tools() == ["echo"]
    assert _kit_owner(tool_manager).prefix == "user"
    assert _kit_owner(agent.tool_manager).prefix == "agent"


@pytest.mark.asyncio
async def test_file_backed_agent_skips_dataset_manager_override(agent, talk, monkeypatch):
    """FEAT-1033: a file-backed build never hydrates a generic DatasetManager override."""
    from parrot.tools.dataset_manager.tool import DatasetManager

    agent._agent_datasets_contributed = True
    agent._pending_toolkit_specs.append(ToolkitSpec(slug="dataset_manager", params={}, user_overridable=["df_prefix"]))
    agent._resolve_spec_class = lambda slug: DatasetManager if slug == "dataset_manager" else _Kit
    agent._dataset_manager = DatasetManager()
    service = _service(
        [
            UserToolkitOverride(user_id="7", agent_id="a1", slug="dataset_manager", params={"df_prefix": "user"}),
            UserToolkitOverride(user_id="7", agent_id="a1", slug="kit", params={"prefix": "user"}),
        ]
    )
    monkeypatch.setattr(agent_module, "ToolkitConfigService", lambda: service)

    tool_manager = await talk._apply_user_toolkit_overrides(agent, _Session(), None)

    assert tool_manager is not agent.tool_manager
    assert _kit_owner(tool_manager).prefix == "user"
    # The DatasetManager override was skipped: the authorized manager's tools are restored, not replaced.
    owners = {get_toolkit_owner(tool_manager.get_tool(name)) for name in tool_manager.list_tools()}
    assert agent._dataset_manager in owners
    assert sum(isinstance(owner, DatasetManager) for owner in owners) == 1


@pytest.mark.asyncio
async def test_file_backed_agent_removes_stale_dataset_override_and_restores_session(agent, talk, monkeypatch):
    """FEAT-1033: a changed revision drops the stale generic owner and restores the session manager."""
    from parrot.tools.dataset_manager.tool import DatasetManager

    agent._agent_datasets_contributed = True
    agent._pending_toolkit_specs.append(ToolkitSpec(slug="dataset_manager", params={}, user_overridable=["df_prefix"]))
    agent._resolve_spec_class = lambda slug: DatasetManager if slug == "dataset_manager" else _Kit
    session_dm = DatasetManager()
    agent._dataset_manager = session_dm
    stale_dm = DatasetManager()
    existing = agent.tool_manager.clone()
    existing.register_toolkit(stale_dm)
    session = _Session({"a1_toolkit_overrides_rev": "r1:old"})
    service = _service(
        [
            UserToolkitOverride(user_id="7", agent_id="a1", slug="dataset_manager", params={"df_prefix": "user"}),
        ],
        revision="t2",
    )
    monkeypatch.setattr(agent_module, "ToolkitConfigService", lambda: service)

    tool_manager = await talk._apply_user_toolkit_overrides(agent, session, existing)

    assert tool_manager is existing
    owners = {get_toolkit_owner(tool_manager.get_tool(name)) for name in tool_manager.list_tools()}
    assert stale_dm not in owners
    assert session_dm in owners
    assert session["a1_toolkit_overrides_rev"] == "r1:t2"


@pytest.mark.asyncio
async def test_file_backed_agent_without_session_manager_restores_bot_manager(agent, talk, monkeypatch):
    """FEAT-1033: without a session catalog the bot's own DatasetManager is restored."""
    from parrot.tools.dataset_manager.tool import DatasetManager

    agent._agent_datasets_contributed = True
    agent._pending_toolkit_specs.append(ToolkitSpec(slug="dataset_manager", params={}, user_overridable=["df_prefix"]))
    agent._resolve_spec_class = lambda slug: DatasetManager if slug == "dataset_manager" else _Kit
    bot_dm = DatasetManager()
    agent.tool_manager._dataset_manager = bot_dm
    agent._dataset_manager = None
    stale_dm = DatasetManager()
    existing = agent.tool_manager.clone()
    existing.register_toolkit(stale_dm)
    session = _Session({"a1_toolkit_overrides_rev": "r1:old"})
    service = _service(
        [
            UserToolkitOverride(user_id="7", agent_id="a1", slug="dataset_manager", params={"df_prefix": "user"}),
        ],
        revision="t2",
    )
    monkeypatch.setattr(agent_module, "ToolkitConfigService", lambda: service)

    tool_manager = await talk._apply_user_toolkit_overrides(agent, session, existing)

    assert tool_manager is existing
    owners = {get_toolkit_owner(tool_manager.get_tool(name)) for name in tool_manager.list_tools()}
    assert stale_dm not in owners
    assert bot_dm in owners


@pytest.mark.asyncio
async def test_file_backed_agent_keeps_unrelated_overrides(agent, talk, monkeypatch):
    """FEAT-1033: unrelated toolkit overrides still apply on a file-backed build."""
    from parrot.tools.dataset_manager.tool import DatasetManager

    agent._agent_datasets_contributed = True
    agent._pending_toolkit_specs.append(ToolkitSpec(slug="dataset_manager", params={}, user_overridable=["df_prefix"]))
    agent._resolve_spec_class = lambda slug: DatasetManager if slug == "dataset_manager" else _Kit
    agent._dataset_manager = DatasetManager()
    service = _service(
        [
            UserToolkitOverride(user_id="7", agent_id="a1", slug="kit", params={"prefix": "user"}),
        ]
    )
    monkeypatch.setattr(agent_module, "ToolkitConfigService", lambda: service)

    tool_manager = await talk._apply_user_toolkit_overrides(agent, _Session(), None)

    assert _kit_owner(tool_manager).prefix == "user"


@pytest.mark.asyncio
async def test_no_file_contribution_leaves_dataset_override_path_unchanged(agent, talk, monkeypatch):
    """FEAT-1033: without a file contribution the existing override behavior is preserved."""
    from parrot.tools.dataset_manager.tool import DatasetManager

    agent._agent_datasets_contributed = False
    agent._pending_toolkit_specs.append(ToolkitSpec(slug="dataset_manager", params={}, user_overridable=["df_prefix"]))
    agent._resolve_spec_class = lambda slug: DatasetManager if slug == "dataset_manager" else _Kit
    agent._dataset_manager = DatasetManager()
    service = _service(
        [
            UserToolkitOverride(user_id="7", agent_id="a1", slug="dataset_manager", params={"df_prefix": "user"}),
        ]
    )
    monkeypatch.setattr(agent_module, "ToolkitConfigService", lambda: service)

    tool_manager = await talk._apply_user_toolkit_overrides(agent, _Session(), None)

    # The generic override path still runs: a new DatasetManager is built and registered.
    owners = {get_toolkit_owner(tool_manager.get_tool(name)) for name in tool_manager.list_tools()}
    assert any(isinstance(owner, DatasetManager) for owner in owners)


@pytest.mark.asyncio
async def test_stale_override_key_is_ignored(agent, talk, monkeypatch):
    """A saved override key revoked from user_overridable does not affect the toolkit."""
    service = _service([UserToolkitOverride(user_id="7", agent_id="a1", slug="kit", params={"unknown": "user"})])
    monkeypatch.setattr(agent_module, "ToolkitConfigService", lambda: service)

    tool_manager = await talk._apply_user_toolkit_overrides(agent, _Session(), None)

    assert _kit_owner(tool_manager).prefix == "agent"


@pytest.mark.asyncio
async def test_current_marker_short_circuits_rebuild(agent, talk, monkeypatch):
    """A session manager with a current marker is reused without construction work."""
    service = _service([UserToolkitOverride(user_id="7", agent_id="a1", slug="kit", params={"prefix": "user"})])
    monkeypatch.setattr(agent_module, "ToolkitConfigService", lambda: service)
    session = _Session()
    existing = agent.tool_manager.clone()
    session["a1_toolkit_overrides_rev"] = "r1:t1"

    tool_manager = await talk._apply_user_toolkit_overrides(agent, session, existing)

    assert tool_manager is existing
    assert _kit_owner(tool_manager).prefix == "agent"


@pytest.mark.asyncio
async def test_changed_revision_rebuilds_session_manager(agent, talk, monkeypatch):
    """A stale marker causes the existing session manager to be rebuilt in place."""
    service = _service([UserToolkitOverride(user_id="7", agent_id="a1", slug="kit", params={"prefix": "user"})])
    monkeypatch.setattr(agent_module, "ToolkitConfigService", lambda: service)
    session = _Session({"a1_toolkit_overrides_rev": "r1:old"})
    existing = agent.tool_manager.clone()

    tool_manager = await talk._apply_user_toolkit_overrides(agent, session, existing)

    assert tool_manager is existing
    assert _kit_owner(tool_manager).prefix == "user"
    assert session["a1_toolkit_overrides_rev"] == "r1:t1"


@pytest.mark.asyncio
async def test_no_overrides_returns_existing_manager_unchanged(agent, talk, monkeypatch):
    """No persisted overrides leaves the caller's session manager untouched."""
    service = _service([])
    monkeypatch.setattr(agent_module, "ToolkitConfigService", lambda: service)
    existing = agent.tool_manager.clone()

    tool_manager = await talk._apply_user_toolkit_overrides(agent, _Session(), existing)

    assert tool_manager is existing
    service.revision.assert_not_awaited()


@pytest.mark.asyncio
async def test_secret_refs_do_not_rebind_the_tooling_ref(agent, talk, monkeypatch):
    """The session ToolManager key stays ``<tooling ref>_tool_manager`` when an override carries secret refs."""
    override = UserToolkitOverride(
        user_id="7", agent_id="a1", slug="kit", params={}, secret_refs={"prefix": "vault-name"}
    )
    monkeypatch.setattr(agent_module, "ToolkitConfigService", lambda: _service([override]))
    monkeypatch.setattr(agent_module, "retrieve_vault_credential", AsyncMock(return_value={"prefix": "secret"}))
    session = _Session()

    tool_manager = await talk._apply_user_toolkit_overrides(agent, session, None)

    assert session["a1_tool_manager"] is tool_manager
    assert "vault-name_tool_manager" not in session
    assert _kit_owner(tool_manager).prefix == "secret"


class _Recorder(AbstractToolExecutor):
    """Executor double that records envelopes and answers ``routed`` (FEAT-933)."""

    def __init__(self) -> None:
        self.envelopes: list = []

    async def execute(self, envelope) -> ToolResult:
        self.envelopes.append(envelope)
        return ToolResult(status="success", result="routed")

    async def close(self) -> None:
        return None


@pytest.mark.asyncio
async def test_override_in_existing_session_manager_follows_bot_policy(agent, talk, monkeypatch):
    """FEAT-933: an override registered into a policy-less session manager (PATCH/OAuth) keeps the bot's routing."""
    recorder = _Recorder()
    agent.tool_manager.set_execution_policy({"rules": {"_Kit": recorder}})
    service = _service([UserToolkitOverride(user_id="7", agent_id="a1", slug="kit", params={"prefix": "user"})])
    monkeypatch.setattr(agent_module, "ToolkitConfigService", lambda: service)
    existing = ToolManager()

    tool_manager = await talk._apply_user_toolkit_overrides(agent, _Session(), existing)

    assert tool_manager is existing
    assert tool_manager.execution_policy is None
    assert _kit_owner(tool_manager).prefix == "user"
    assert await tool_manager.execute_tool("echo", {"text": "hello"}) == "routed"
    assert recorder.envelopes[0].method_name == "echo"


@pytest.mark.asyncio
async def test_override_in_existing_session_manager_without_bot_policy_runs_in_process(agent, talk, monkeypatch):
    """Without a bot policy the override in an existing session manager stays in-process."""
    service = _service([UserToolkitOverride(user_id="7", agent_id="a1", slug="kit", params={"prefix": "user"})])
    monkeypatch.setattr(agent_module, "ToolkitConfigService", lambda: service)
    existing = ToolManager()

    tool_manager = await talk._apply_user_toolkit_overrides(agent, _Session(), existing)

    assert tool_manager is existing
    assert await tool_manager.execute_tool("echo", {"text": "hello"}) == "userhello"
