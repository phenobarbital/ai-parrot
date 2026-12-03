"""
Integration tests for the Teams HITL channel (TASK-006 / FEAT-205).

Tests the end-to-end wiring: setup_teams_hitl, dispatch-loop over target_humans,
escalation routing, and late-reply acks.

All external dependencies (adapter, Graph, Redis) are mocked to avoid network calls.
"""
from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from botbuilder.schema import (
    Activity,
    ActivityTypes,
    ChannelAccount,
    ConversationAccount,
)

from parrot.human.channels.teams import TeamsHitlConfig, TeamsHumanChannel
from parrot.human.channels.base import ESCALATE_OPTION_KEY
from parrot.human.models import (
    ChoiceOption,
    HumanInteraction,
    HumanResponse,
    InteractionType,
)
from parrot.integrations.msteams.graph import GraphClient, ResolvedTeamsUser
from parrot.integrations.msteams.proactive import (
    ConversationReferenceStore,
    ProactiveDeliveryError,
)


# ── Helpers ───────────────────────────────────────────────────────────────────

class _FakeConfig:
    app_id = "hitl-app-id"
    app_password = "hitl-secret"
    tenant_id = "test-tenant"
    graph_client_id = "graph-id"
    graph_client_secret = "graph-secret"
    graph_tenant_id = "test-tenant"
    redis_url = "redis://localhost/0"
    route = "/api/teams-hitl/messages"
    convref_ttl = 2_592_000
    app_type = "MultiTenant"


def _make_redis() -> MagicMock:
    store: dict = {}
    redis = MagicMock()
    redis.get = AsyncMock(side_effect=lambda key: store.get(key))
    redis.setex = AsyncMock(side_effect=lambda key, ttl, value: store.update({key: value}))
    redis.delete = AsyncMock(side_effect=lambda key: store.pop(key, None))
    return redis


def _make_resolved_user(email: str = "manager@contoso.com") -> ResolvedTeamsUser:
    return ResolvedTeamsUser(
        aad_object_id="aad-001",
        upn=email,
        email=email,
        service_url="https://smba.trafficmanager.net/",
    )


def _make_channel(
    resolved_user: ResolvedTeamsUser | None = None,
    redis: MagicMock | None = None,
) -> TeamsHumanChannel:
    if redis is None:
        redis = _make_redis()
    gc = MagicMock(spec=GraphClient)
    gc.get_user_by_email = AsyncMock(return_value=resolved_user)
    adapter = MagicMock()
    adapter.continue_conversation = AsyncMock()
    adapter.create_conversation = AsyncMock()
    return TeamsHumanChannel(
        adapter=adapter,
        graph_client=gc,
        redis=redis,
        config=_FakeConfig(),
    )


def _make_interaction(
    interaction_id: str = "itr-001",
    itype: InteractionType = InteractionType.APPROVAL,
    target_humans: list[str] | None = None,
) -> HumanInteraction:
    kwargs: dict = {
        "interaction_id": interaction_id,
        "question": "¿Aprobar?",
        "interaction_type": itype,
        "target_humans": target_humans or ["manager@contoso.com"],
    }
    return HumanInteraction(**kwargs)


# ── Tests ─────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_setup_registers_teams_channel(clean_hitl_env) -> None:
    """setup_teams_hitl registers the channel on the manager."""
    from parrot.human.channels.teams import setup_teams_hitl

    manager = MagicMock()
    manager.register_channel = MagicMock()

    # Patch the heavy dependencies so we don't need real services.
    # HitlCloudAdapter and GraphClient are imported lazily inside setup_teams_hitl,
    # so we patch them at their canonical module paths.
    fake_redis = MagicMock()
    fake_adapter = MagicMock()
    fake_gc = MagicMock()

    with (
        patch("parrot.integrations.msteams.hitl_adapter.HitlCloudAdapter", return_value=fake_adapter),
        patch("parrot.integrations.msteams.graph.GraphClient", return_value=fake_gc),
        patch("redis.asyncio.from_url", return_value=fake_redis),
    ):
        config = TeamsHitlConfig(
            app_id="app",
            app_password="pw",
            tenant_id="tenant",
            graph_client_id="gid",
            graph_client_secret="gs",
            graph_tenant_id="gtenant",
            redis_url="redis://localhost/0",
        )
        app = MagicMock()
        app.router = MagicMock()
        app.router.add_post = MagicMock()

        channel = await setup_teams_hitl(app, manager, config)

    manager.register_channel.assert_called_once_with("teams", channel)
    assert isinstance(channel, TeamsHumanChannel)
    app.get.assert_called_with("auth")
    app.get.return_value.add_exclude_list.assert_called_once_with("/api/teams-hitl/messages")


@pytest.mark.asyncio
async def test_setup_without_auth_handler_still_registers(caplog, clean_hitl_env) -> None:
    """An application without an auth handler gets the channel and a warning."""
    from parrot.human.channels.teams import setup_teams_hitl

    manager = MagicMock()
    app = MagicMock()
    app.get = MagicMock(return_value=None)
    with (
        patch("parrot.integrations.msteams.hitl_adapter.HitlCloudAdapter", return_value=MagicMock()),
        patch("parrot.integrations.msteams.graph.GraphClient", return_value=MagicMock()),
        patch("redis.asyncio.from_url", return_value=MagicMock()),
        caplog.at_level("WARNING"),
    ):
        channel = await setup_teams_hitl(app, manager, TeamsHitlConfig(app_id="app", app_password="pw"))

    manager.register_channel.assert_called_once_with("teams", channel)
    assert "not excluded from authentication" in caplog.text


@pytest.mark.asyncio
async def test_setup_passes_tenant_only_for_single_tenant(clean_hitl_env) -> None:
    """The adapter receives the tenant for a single-tenant bot and none for a multi-tenant one."""
    from parrot.human.channels.teams import setup_teams_hitl

    for app_type, expected_tenant in (("SingleTenant", "tenant"), ("MultiTenant", None)):
        with (
            patch("parrot.integrations.msteams.hitl_adapter.HitlCloudAdapter") as adapter_cls,
            patch("parrot.integrations.msteams.graph.GraphClient", return_value=MagicMock()),
            patch("redis.asyncio.from_url", return_value=MagicMock()),
        ):
            config = TeamsHitlConfig(app_id="app", app_password="pw", tenant_id="tenant", app_type=app_type)
            await setup_teams_hitl(MagicMock(), MagicMock(), config)

        assert adapter_cls.call_args.kwargs["app_type"] == app_type
        assert adapter_cls.call_args.kwargs["tenant_id"] == expected_tenant


@pytest.mark.asyncio
async def test_dispatch_loop_over_target_humans() -> None:
    """Sending to multiple target_humans calls send_interaction once per email."""
    channel = _make_channel(resolved_user=_make_resolved_user())
    interaction = _make_interaction(
        target_humans=["a@contoso.com", "b@contoso.com"]
    )

    # Patch the graph client to return a resolved user for any email.
    channel._graph_client.get_user_by_email = AsyncMock(
        side_effect=lambda email: _make_resolved_user(email)
    )

    send_results: list[bool] = []
    send_call_count = [0]

    async def _fake_send(recipient, build_fn):
        send_call_count[0] += 1
        turn_ctx = MagicMock()
        resp = MagicMock()
        resp.id = "act-id"
        turn_ctx.send_activity = AsyncMock(return_value=resp)
        await build_fn(turn_ctx)
        return "act-id"

    with patch.object(channel._messenger, "send", side_effect=_fake_send):
        for human in interaction.target_humans:
            result = await channel.send_interaction(interaction, human)
            send_results.append(result)

    assert send_results == [True, True]
    assert send_call_count[0] == 2


@pytest.mark.asyncio
async def test_escalate_button_routes_to_response_callback() -> None:
    """Submitting ESCALATE_OPTION_KEY → response_callback gets value=ESCALATE_OPTION_KEY."""
    redis = _make_redis()
    channel = _make_channel(redis=redis)

    received: list[HumanResponse] = []

    async def _callback(resp: HumanResponse) -> None:
        received.append(resp)

    await channel.register_response_handler(_callback)

    # Build inbound activity simulating escalate button press.
    value = {
        "hitl": True,
        "interaction_id": "itr-escalate",
        "value": ESCALATE_OPTION_KEY,
    }
    activity = Activity(
        type=ActivityTypes.message,
        channel_id="msteams",
        service_url="https://smba.trafficmanager.net/",
        from_property=ChannelAccount(id="sender-aad", aad_object_id="sender-aad"),
        conversation=ConversationAccount(id="conv-1", is_group=False),
        value=value,
    )
    turn_ctx = MagicMock()
    turn_ctx.activity = activity
    turn_ctx.send_activity = AsyncMock()

    with patch.object(channel._messenger, "capture_reference", new=AsyncMock()):
        await channel.on_turn(turn_ctx)

    assert len(received) == 1
    assert received[0].value == ESCALATE_OPTION_KEY
    assert received[0].interaction_id == "itr-escalate"
    assert received[0].respondent == "sender-aad"


@pytest.mark.asyncio
async def test_late_reply_after_expiry_acks() -> None:
    """Late reply after tombstone → in-thread ack sent, callback NOT invoked."""
    redis = _make_redis()
    channel = _make_channel(redis=redis)

    # Pre-populate tombstone.
    redis.get = AsyncMock(
        side_effect=lambda k: b"1" if k == "hitl:result:late-id" else None
    )

    invoked: list[HumanResponse] = []

    async def _callback(resp: HumanResponse) -> None:
        invoked.append(resp)

    await channel.register_response_handler(_callback)

    activity = Activity(
        type=ActivityTypes.message,
        channel_id="msteams",
        service_url="https://smba.trafficmanager.net/",
        from_property=ChannelAccount(id="user-aad", aad_object_id="user-aad"),
        conversation=ConversationAccount(id="conv-1"),
        value={"hitl": True, "interaction_id": "late-id", "value": "approve"},
    )
    turn_ctx = MagicMock()
    turn_ctx.activity = activity
    turn_ctx.send_activity = AsyncMock()

    with patch.object(channel._messenger, "capture_reference", new=AsyncMock()):
        await channel.on_turn(turn_ctx)

    assert invoked == []
    turn_ctx.send_activity.assert_called_once()


@pytest.mark.asyncio
async def test_send_interaction_false_on_graph_failure() -> None:
    """If Graph resolution fails, send_interaction returns False without crashing."""
    channel = _make_channel(resolved_user=None)  # Graph returns None
    interaction = _make_interaction()
    result = await channel.send_interaction(interaction, "unknown@contoso.com")
    assert result is False


def test_teams_hitl_config_reads_from_env(clean_hitl_env) -> None:
    """TeamsHitlConfig defaults populate from environment variables."""
    clean_hitl_env.setenv("MSTEAMS_HITL_APP_ID", "env-app-id")
    clean_hitl_env.setenv("MSTEAMS_HITL_APP_PASSWORD", "env-pw")
    clean_hitl_env.setenv("MSTEAMS_TENANT_ID", "env-tenant")

    config = TeamsHitlConfig()
    assert config.app_id == "env-app-id"
    assert config.app_password == "env-pw"
    assert config.tenant_id == "env-tenant"


class _FakeNavconfig:
    """In-memory stand-in for navconfig, so a developer's env files never reach these tests."""

    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    def get(self, name: str, default: Any = None) -> Any:
        """Return the stored value or ``default``."""
        return self.values.get(name, default)

    def setenv(self, name: str, value: str) -> None:
        """Declare one variable."""
        self.values[name] = value


@pytest.fixture
def clean_hitl_env(monkeypatch) -> _FakeNavconfig:
    """Give TeamsHitlConfig an empty configuration source; each test declares only its own variables."""
    fake = _FakeNavconfig()
    monkeypatch.setattr("parrot.human.channels.teams.navconfig", fake)
    return fake


def test_config_module_specific_names_win(clean_hitl_env) -> None:
    """MSTEAMS_HITL_* variables take precedence over the shared names."""
    env = clean_hitl_env
    env.setenv("MSTEAMS_TENANT_ID", "shared-tenant")
    env.setenv("MSTEAMS_HITL_TENANT_ID", "hitl-tenant")
    env.setenv("MSTEAMS_GRAPH_CLIENT_ID", "shared-gid")
    env.setenv("MSTEAMS_HITL_GRAPH_CLIENT_ID", "hitl-gid")
    env.setenv("MSTEAMS_HITL_GRAPH_CLIENT_SECRET", "hitl-gs")
    env.setenv("MSTEAMS_HITL_GRAPH_TENANT_ID", "hitl-gtenant")
    env.setenv("REDIS_URL", "redis://shared/0")
    env.setenv("MSTEAMS_HITL_REDIS_URL", "redis://hitl/1")

    config = TeamsHitlConfig()

    assert config.tenant_id == "hitl-tenant"
    assert config.graph_client_id == "hitl-gid"
    assert config.graph_client_secret == "hitl-gs"
    assert config.graph_tenant_id == "hitl-gtenant"
    assert config.redis_url == "redis://hitl/1"


def test_config_falls_back_to_shared_names(clean_hitl_env) -> None:
    """Deployments that only declare the shared names keep working."""
    env = clean_hitl_env
    env.setenv("MSTEAMS_TENANT_ID", "shared-tenant")
    env.setenv("MSTEAMS_GRAPH_CLIENT_ID", "shared-gid")
    env.setenv("MSTEAMS_GRAPH_CLIENT_SECRET", "shared-gs")
    env.setenv("MSTEAMS_GRAPH_TENANT_ID", "shared-gtenant")
    env.setenv("REDIS_URL", "redis://shared/0")

    config = TeamsHitlConfig()

    assert config.app_type == "MultiTenant"
    assert config.tenant_id == "shared-tenant"
    assert (config.graph_client_id, config.graph_client_secret) == ("shared-gid", "shared-gs")
    assert config.graph_tenant_id == "shared-gtenant"
    assert config.redis_url == "redis://shared/0"


def test_config_single_tenant_from_env(clean_hitl_env) -> None:
    """A single-tenant bot is selected by env, case-insensitively, and Graph defaults to the bot identity."""
    env = clean_hitl_env
    env.setenv("MSTEAMS_HITL_APP_ID", "bot-id")
    env.setenv("MSTEAMS_HITL_APP_PASSWORD", "bot-pw")
    env.setenv("MSTEAMS_HITL_APP_TYPE", "singletenant")
    env.setenv("MSTEAMS_HITL_TENANT_ID", "hitl-tenant")

    config = TeamsHitlConfig()

    assert config.app_type == "SingleTenant"
    assert (config.graph_client_id, config.graph_client_secret) == ("bot-id", "bot-pw")
    assert config.graph_tenant_id == "hitl-tenant"
    assert config.redis_url == "redis://localhost:6379/0"


def test_config_rejects_bad_app_type_and_missing_tenant(clean_hitl_env) -> None:
    """An unknown app type, or a single-tenant bot without a tenant, is a configuration error."""
    with pytest.raises(ValueError, match="app_type must be"):
        TeamsHitlConfig(app_id="a", app_password="p", app_type="Managed")
    with pytest.raises(ValueError, match="needs a tenant id"):
        TeamsHitlConfig(app_id="a", app_password="p", app_type="SingleTenant")


def test_config_keeps_partial_graph_credentials(clean_hitl_env) -> None:
    """A Graph client id without a secret is not silently paired with the bot's secret."""
    config = TeamsHitlConfig(app_id="bot-id", app_password="bot-pw", graph_client_id="gid")

    assert config.graph_client_id == "gid"
    assert config.graph_client_secret == ""


def _webhook_request(body: Any = None, *, json_error: bool = False) -> MagicMock:
    """Build a JSON POST request for ``messages_handler``."""
    request = MagicMock()
    request.content_type = "application/json"
    request.headers = {"Authorization": "Bearer x"}
    request.json = AsyncMock(side_effect=ValueError("bad json") if json_error else None, return_value=body or {})
    return request


@pytest.mark.asyncio
async def test_webhook_rejected_request_is_401_without_traceback(caplog) -> None:
    """A request the adapter rejects before the turn starts logs one warning line and answers 401."""
    channel = _make_channel()
    channel._adapter.process_activity = AsyncMock(side_effect=PermissionError("Not enough segments"))

    with caplog.at_level("WARNING"):
        response = await channel.messages_handler(_webhook_request({"type": "message"}))

    assert response.status == 401
    records = [r for r in caplog.records if "rejected before the turn started" in r.getMessage()]
    assert len(records) == 1
    assert records[0].levelname == "WARNING"
    assert records[0].exc_info is None
    assert "PermissionError: Not enough segments" in records[0].getMessage()


@pytest.mark.asyncio
async def test_webhook_turn_failure_is_500_with_traceback(caplog) -> None:
    """A failure inside the turn handler keeps its traceback and answers 500."""
    channel = _make_channel()
    channel.on_turn = AsyncMock(side_effect=RuntimeError("boom"))

    async def _process(_auth: str, _activity: Any, on_turn: Any) -> None:
        await on_turn(MagicMock())

    channel._adapter.process_activity = _process

    with caplog.at_level("WARNING"):
        response = await channel.messages_handler(_webhook_request({"type": "message"}))

    assert response.status == 500
    records = [r for r in caplog.records if "Error processing Teams HITL activity" in r.getMessage()]
    assert len(records) == 1
    assert records[0].exc_info is not None


@pytest.mark.asyncio
async def test_webhook_success_and_invalid_json() -> None:
    """An accepted activity answers 200; a body that is not JSON answers 400 without reaching the adapter."""
    channel = _make_channel()
    channel._adapter.process_activity = AsyncMock(return_value=None)

    assert (await channel.messages_handler(_webhook_request({"type": "message"}))).status == 200
    channel._adapter.process_activity.assert_awaited_once()

    channel._adapter.process_activity.reset_mock()
    assert (await channel.messages_handler(_webhook_request(json_error=True))).status == 400
    channel._adapter.process_activity.assert_not_called()
