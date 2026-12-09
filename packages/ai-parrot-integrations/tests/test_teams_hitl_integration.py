"""
Integration tests for the Teams HITL channel (TASK-006 / FEAT-205).

Tests the end-to-end wiring: setup_teams_hitl, dispatch-loop over target_humans,
escalation routing, and late-reply acks.

All external dependencies (adapter, Graph, Redis) are mocked to avoid network calls.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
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
from parrot.human.manager import HumanInteractionManager
from parrot.human.models import (
    ChoiceOption,
    ConsensusMode,
    HumanInteraction,
    HumanResponse,
    InteractionResult,
    InteractionStatus,
    InteractionType,
    PromptState,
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
    redis._store = store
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
    consensus_mode: ConsensusMode = ConsensusMode.FIRST_RESPONSE,
) -> HumanInteraction:
    kwargs: dict = {
        "interaction_id": interaction_id,
        "question": "¿Aprobar?",
        "interaction_type": itype,
        "target_humans": target_humans or ["manager@contoso.com"],
        "consensus_mode": consensus_mode,
    }
    return HumanInteraction(**kwargs)


def _seed_canonical_result(
    channel: TeamsHumanChannel,
    interaction_id: str,
    *,
    state: PromptState,
    respondent: str | None,
    decided_at: datetime | None,
) -> None:
    """Seed Redis with a terminal result carrying the manager's ``_prompt`` snapshot."""
    prompt: dict[str, Any] = {
        "state": state.value,
        "respondent": respondent,
        "decided_at": decided_at.isoformat() if decided_at is not None else None,
    }
    result = InteractionResult(
        interaction_id=interaction_id,
        status=InteractionStatus.COMPLETED,
        action_metadata={"_prompt": prompt},
    )
    channel._redis._store[f"hitl:result:{interaction_id}"] = result.model_dump_json()


async def _seed_delivery(
    channel: TeamsHumanChannel,
    interaction_id: str,
    delivery_id: str,
    *,
    recipient: str,
    activity_id: str,
    question: str = "¿Aprobar?",
) -> None:
    """Seed one sent-delivery record plus the recipient's conversation reference."""
    from botbuilder.schema import ConversationReference

    ref = ConversationReference(
        channel_id="msteams",
        service_url="https://smba.trafficmanager.net/",
        user=ChannelAccount(id=f"user-{recipient}"),
        bot=ChannelAccount(id="bot-id"),
        conversation=ConversationAccount(id=f"conv-{recipient}", is_group=False),
    )
    await channel._sent_store.set(
        interaction_id,
        ref,
        activity_id,
        recipient,
        delivery_id=delivery_id,
        question=question,
    )
    await channel._convref_store.set(recipient, ref)


def _card_texts(turn_ctx: MagicMock) -> list[str]:
    """Return the TextBlock texts of the card passed to ``update_activity``."""
    update = turn_ctx.update_activity.await_args.args[0]
    body = update.attachments[0].content["body"]
    return [element["text"] for element in body if element.get("type") == "TextBlock"]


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


# ── FEAT-995 M2: canonical context across clicked and proactive writes ────────


@pytest.mark.asyncio
async def test_first_response_clicked_and_proactive_cards_share_canonical_context() -> None:
    """FIRST_RESPONSE: the clicked card and the other recipient's proactive card show the same decider."""
    redis = _make_redis()
    channel = _make_channel(redis=redis)
    await _seed_delivery(channel, "itr-fr", "del-a", recipient="a@contoso.com", activity_id="act-a")
    await _seed_delivery(channel, "itr-fr", "del-b", recipient="b@contoso.com", activity_id="act-b")
    _seed_canonical_result(
        channel,
        "itr-fr",
        state=PromptState.APPROVED,
        respondent="Ada Approver",
        decided_at=datetime(2026, 12, 8, 13, 30, tzinfo=timezone.utc),
    )

    async def _callback(response: HumanResponse) -> PromptState:
        return PromptState.APPROVED

    await channel.register_response_handler(_callback)

    proactive_texts: list[str] = []

    async def _fake_send(recipient, build_fn):
        turn_ctx = MagicMock()

        async def _update(activity):
            body = activity.attachments[0].content["body"]
            proactive_texts.extend(
                element["text"] for element in body if element.get("type") == "TextBlock"
            )

        turn_ctx.update_activity = AsyncMock(side_effect=_update)
        await build_fn(turn_ctx)
        return ""

    turn_ctx = _make_click_turn_context(
        interaction_id="itr-fr",
        delivery_id="del-a",
        value="approve",
        aad_object_id="aad-a",
        from_name="Ada Approver",
        reply_to_id="act-a",
    )

    with (
        patch.object(channel._messenger, "capture_reference", new=AsyncMock()),
        patch.object(channel._messenger, "send", side_effect=_fake_send),
    ):
        await channel.on_turn(turn_ctx)
        updated = await channel.update_interaction(
            "itr-fr",
            "b@contoso.com",
            delivery_id="del-b",
            state=PromptState.APPROVED,
            respondent="Ada Approver",
            decided_at=datetime(2026, 12, 8, 13, 30, tzinfo=timezone.utc),
        )

    assert updated is True
    clicked_texts = _card_texts(turn_ctx)
    # Both cards carry the identical canonical context.
    assert "Decided by Ada Approver" in clicked_texts
    assert "Decided by Ada Approver" in proactive_texts
    assert "Decided at 2026-12-08T13:30:00+00:00" in clicked_texts
    assert "Decided at 2026-12-08T13:30:00+00:00" in proactive_texts
    # No actions remain on the resolved cards.
    assert turn_ctx.update_activity.await_args.args[0].attachments[0].content["actions"] == []


@pytest.mark.asyncio
async def test_quorum_collective_cards_omit_opposing_last_clicker() -> None:
    """QUORUM: every recipient's final card omits individual attribution, including the opposing last clicker's."""
    redis = _make_redis()
    channel = _make_channel(redis=redis)
    recipients = ["a@contoso.com", "b@contoso.com", "c@contoso.com"]
    for index, recipient in enumerate(recipients):
        await _seed_delivery(
            channel,
            "itr-quorum",
            f"del-{index}",
            recipient=recipient,
            activity_id=f"act-{index}",
        )
    # The manager's collective snapshot: no individual decider.
    _seed_canonical_result(
        channel,
        "itr-quorum",
        state=PromptState.APPROVED,
        respondent=None,
        decided_at=datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc),
    )

    async def _callback(response: HumanResponse) -> PromptState:
        return PromptState.APPROVED

    await channel.register_response_handler(_callback)

    proactive_cards: dict[str, list[str]] = {}

    async def _fake_send(recipient, build_fn):
        turn_ctx = MagicMock()

        async def _update(activity):
            body = activity.attachments[0].content["body"]
            proactive_cards[activity.id] = [
                element["text"] for element in body if element.get("type") == "TextBlock"
            ]

        turn_ctx.update_activity = AsyncMock(side_effect=_update)
        await build_fn(turn_ctx)
        return ""

    # The last clicker voted AGAINST the winning value; the card must not name them.
    turn_ctx = _make_click_turn_context(
        interaction_id="itr-quorum",
        delivery_id="del-2",
        value="reject",
        aad_object_id="aad-c",
        from_name="Carla Contrarian",
        reply_to_id="act-2",
    )

    with (
        patch.object(channel._messenger, "capture_reference", new=AsyncMock()),
        patch.object(channel._messenger, "send", side_effect=_fake_send),
    ):
        await channel.on_turn(turn_ctx)
        for index, recipient in enumerate(recipients[:2]):
            updated = await channel.update_interaction(
                "itr-quorum",
                recipient,
                delivery_id=f"del-{index}",
                state=PromptState.APPROVED,
                respondent=None,
                decided_at=datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc),
            )
            assert updated is True

    final_cards = {
        "act-0": proactive_cards["act-0"],
        "act-1": proactive_cards["act-1"],
        "act-2": _card_texts(turn_ctx),
    }
    for activity_id, texts in final_cards.items():
        assert not any(text.startswith("Decided by") for text in texts), (
            f"{activity_id} names an individual decider for a collective outcome: {texts!r}"
        )
        assert not any("Carla Contrarian" in text for text in texts)
        assert "Decided at 2026-12-08T15:00:00+00:00" in texts
    # No actions remain on the clicked resolved card.
    assert turn_ctx.update_activity.await_args.args[0].attachments[0].content["actions"] == []


@pytest.mark.asyncio
async def test_concurrent_clicked_and_proactive_writes_terminal_wins() -> None:
    """A clicked RECORDED and a proactive terminal write racing one interaction end in the terminal display."""
    redis = _make_redis()
    channel = _make_channel(redis=redis)
    await _seed_delivery(channel, "itr-conc", "del-a", recipient="a@contoso.com", activity_id="act-a")

    gate = asyncio.Event()
    clicked_inside = asyncio.Event()
    call_order: list[str] = []

    async def _callback(response: HumanResponse) -> PromptState:
        return PromptState.RECORDED

    await channel.register_response_handler(_callback)

    turn_ctx = _make_click_turn_context(
        interaction_id="itr-conc",
        delivery_id="del-a",
        value="approve",
        aad_object_id="aad-a",
        from_name="Voter One",
        reply_to_id="act-a",
    )

    async def _gated_update(activity):
        clicked_inside.set()
        await gate.wait()
        call_order.append("recorded")

    turn_ctx.update_activity = AsyncMock(side_effect=_gated_update)

    proactive_texts: list[str] = []

    async def _fake_send(recipient, build_fn):
        proactive_ctx = MagicMock()

        async def _update(activity):
            call_order.append("terminal")
            body = activity.attachments[0].content["body"]
            proactive_texts.extend(
                element["text"] for element in body if element.get("type") == "TextBlock"
            )

        proactive_ctx.update_activity = AsyncMock(side_effect=_update)
        await build_fn(proactive_ctx)
        return ""

    with (
        patch.object(channel._messenger, "capture_reference", new=AsyncMock()),
        patch.object(channel._messenger, "send", side_effect=_fake_send),
    ):
        clicked = asyncio.create_task(channel.on_turn(turn_ctx))
        await clicked_inside.wait()
        # The clicked RECORDED write holds the shared lock, blocked on transport.
        terminal = asyncio.create_task(
            channel.update_interaction(
                "itr-conc",
                "a@contoso.com",
                delivery_id="del-a",
                state=PromptState.APPROVED,
                respondent="Ada Approver",
                decided_at=datetime(2026, 12, 8, 13, 30, tzinfo=timezone.utc),
            )
        )
        await asyncio.sleep(0)
        # The terminal write has NOT happened while the gate is closed.
        assert call_order == []
        gate.set()
        await asyncio.gather(clicked, terminal)

    # Serialized: the clicked write finished first, the terminal write won the display.
    assert call_order == ["recorded", "terminal"]
    assert "Decided by Ada Approver" in proactive_texts
    assert "hitl:teams:sent:itr-conc:del-a" not in redis._store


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


# ── FEAT-993: end-to-end verdict wiring with the real manager ─────────────────


class _LocalHitlJournal:
    """Minimal in-memory journal double implementing the interface the manager uses.

    Defined locally so these integration tests stay free of cross-package fixtures.
    """

    def __init__(self, redis: Any) -> None:
        self.redis = redis
        self.stream = "test:hitl:events"
        self.events: list = []
        self.interactions: dict = {}
        self.results: dict = {}
        self.responses: dict = {}
        self._event_by_id: dict = {}
        self._sequences: dict = {}

    async def get(self, event_id: str):
        """Return previously recorded evidence."""
        return self._event_by_id.get(event_id)

    async def deliveries(self, interaction_id: str) -> list[dict]:
        """Return recorded delivery attempts, oldest first."""
        return [
            {
                "attempt": event.delivery_id,
                "channel": event.channel,
                "interaction_id": event.interaction_id,
                "recipient": event.recipient,
                "tier_level": event.tier_level,
            }
            for event in self.events
            if event.event_name == "hitl.dispatch.before" and event.interaction_id == interaction_id
        ]

    async def append(self, event):
        """Record immutable evidence once and assign an aggregate-local sequence."""
        existing = self._event_by_id.get(event.event_id)
        if existing is not None:
            return existing
        aggregate = event.interaction_id or f"correlation:{event.correlation_id}"
        sequence = self._sequences.get(aggregate, 0) + 1
        self._sequences[aggregate] = sequence
        stored = event.model_copy(update={"sequence": sequence})
        self.events.append(stored)
        self._event_by_id[stored.event_id] = stored
        return stored

    async def commit_progress(self, *, before, after, responses, events, ttl: int) -> None:
        """Record one deterministic progress transition."""
        for event in events:
            await self.append(event)
        after.revision = (before.revision + 1) if before is not None else after.revision
        snapshot = after.model_copy(deep=True)
        self.interactions[after.interaction_id] = snapshot
        self.redis._store[f"hitl:interaction:{after.interaction_id}"] = snapshot.model_dump_json()
        if responses is not None:
            self.responses[after.interaction_id] = [r.model_copy(deep=True) for r in responses]
            import json as _json

            self.redis._store[f"hitl:responses:{after.interaction_id}"] = _json.dumps(
                [r.model_dump(mode="json") for r in responses]
            )

    async def commit_terminal(self, *, interaction, result, events) -> bool:
        """Record exactly one terminal result; False when one already exists."""
        if interaction.interaction_id in self.results:
            return False
        for event in events:
            await self.append(event)
        self.results[interaction.interaction_id] = result.model_copy(deep=True)
        self.redis._store[f"hitl:result:{interaction.interaction_id}"] = result.model_dump_json()
        return True


def _make_manager_redis() -> Any:
    """AsyncMock redis with a real backing dict for the manager integration tests."""
    redis = AsyncMock()
    redis._store = {}
    redis.get = AsyncMock(side_effect=lambda key: redis._store.get(key))
    redis.setex = AsyncMock(side_effect=lambda key, ttl, value: redis._store.update({key: value}))
    redis.publish = AsyncMock()
    redis.close = AsyncMock()
    return redis


def _make_manager(channel: TeamsHumanChannel, redis: Any) -> HumanInteractionManager:
    """Build a real manager wired to the Teams channel and the local journal."""
    mgr = HumanInteractionManager(
        channels={"teams": channel},
        event_journal=_LocalHitlJournal(redis),
    )
    mgr._redis = redis
    return mgr


async def _seed_manager_interaction(
    mgr: HumanInteractionManager,
    interaction: HumanInteraction,
    deliveries: list[tuple[str, str]],
) -> None:
    """Seed the interaction snapshot and one dispatch record per (recipient, delivery_id)."""
    interaction.correlation_id = interaction.correlation_id or interaction.interaction_id
    mgr._event_journal.interactions[interaction.interaction_id] = interaction.model_copy(deep=True)
    mgr._redis._store[f"hitl:interaction:{interaction.interaction_id}"] = interaction.model_dump_json()
    for recipient, delivery_id in deliveries:
        event = mgr._dispatch_event(
            event_name="hitl.dispatch.before",
            interaction=interaction,
            channel="teams",
            recipient=recipient,
            delivery_id=delivery_id,
        )
        await mgr._event_journal.append(event)


def _make_click_turn_context(
    *,
    aad_object_id: str,
    interaction_id: str,
    delivery_id: str,
    value: Any,
    reply_to_id: str,
    from_name: str | None = None,
) -> MagicMock:
    """Build a TurnContext mock for one card click."""
    activity = Activity(
        type=ActivityTypes.message,
        channel_id="msteams",
        service_url="https://smba.trafficmanager.net/",
        from_property=ChannelAccount(id=aad_object_id, aad_object_id=aad_object_id, name=from_name),
        conversation=ConversationAccount(id="conv-1", is_group=False),
        value={
            "hitl": True,
            "interaction_id": interaction_id,
            "delivery_id": delivery_id,
            "value": value,
        },
        reply_to_id=reply_to_id,
    )
    turn_ctx = MagicMock()
    turn_ctx.activity = activity
    turn_ctx.send_activity = AsyncMock()
    turn_ctx.update_activity = AsyncMock()
    return turn_ctx


@pytest.mark.asyncio
async def test_first_response_closes_all_cards() -> None:
    """manager with a Teams channel (mocked messenger) and two targets: one approves; both cards end with the approved card and no actions."""
    redis = _make_redis()
    channel = _make_channel(redis=redis)
    mgr_redis = _make_manager_redis()
    mgr = _make_manager(channel, mgr_redis)
    await channel.register_response_handler(mgr.receive_response)

    interaction = HumanInteraction(
        interaction_id="itr-e2e-1",
        question="¿Aprobar el gasto?",
        interaction_type=InteractionType.APPROVAL,
        target_humans=["alice@contoso.com", "bob@contoso.com"],
        channel="teams",
    )
    await _seed_manager_interaction(
        mgr,
        interaction,
        [("alice@contoso.com", "del-alice"), ("bob@contoso.com", "del-bob")],
    )

    # Seed the channel-side sent records (one per delivery) and convrefs.
    from botbuilder.schema import ConversationReference

    for recipient, delivery_id in (("alice@contoso.com", "del-alice"), ("bob@contoso.com", "del-bob")):
        ref = ConversationReference(
            channel_id="msteams",
            service_url="https://smba.trafficmanager.net/",
            user=ChannelAccount(id=f"aad-{recipient}"),
            bot=ChannelAccount(id="bot-id"),
            conversation=ConversationAccount(id=f"conv-{recipient}", is_group=False),
        )
        await channel._sent_store.set(
            interaction.interaction_id,
            ref,
            f"activity-{delivery_id}",
            recipient,
            delivery_id=delivery_id,
            question=interaction.question,
        )
        await channel._convref_store.set(recipient, ref)

    # Mock the proactive transport used by the manager's update_interaction pass.
    updated_activities: list[Any] = []

    async def _fake_send(recipient, build_fn):
        turn_ctx = MagicMock()

        async def _update(activity):
            updated_activities.append(activity)

        turn_ctx.update_activity = AsyncMock(side_effect=_update)
        await build_fn(turn_ctx)
        return ""

    # Alice clicks Approve on her card. Graph resolves each recipient email to
    # the AAD id the corresponding click carries, so the manager's recipient
    # identity check passes.
    turn_ctx = _make_click_turn_context(
        aad_object_id="aad-alice",
        interaction_id=interaction.interaction_id,
        delivery_id="del-alice",
        value="approve",
        reply_to_id="activity-del-alice",
        from_name="Alice Approver",
    )

    def _resolve(email: str) -> ResolvedTeamsUser:
        user = _make_resolved_user(email)
        user.aad_object_id = f"aad-{email.split('@')[0]}"
        return user

    channel._graph_client.get_user_by_email = AsyncMock(side_effect=_resolve)

    with (
        patch.object(channel._messenger, "capture_reference", new=AsyncMock()),
        patch.object(channel._messenger, "send", side_effect=_fake_send),
    ):
        await channel.on_turn(turn_ctx)
        await mgr._drain_detached_tasks(1.0)

    # The clicked card was replaced in the same turn; no text ack was sent.
    turn_ctx.update_activity.assert_awaited_once()
    in_turn_update = turn_ctx.update_activity.await_args.args[0]
    assert in_turn_update.id == "activity-del-alice"
    turn_ctx.send_activity.assert_not_called()

    # The manager's terminal pass replaced the other delivery's card with the
    # approved card (no actions). The clicked card was already replaced in the
    # turn and its per-delivery record deleted, so the terminal pass skips it.
    assert {activity.id for activity in updated_activities} == {"activity-del-bob"}
    for activity in updated_activities:
        card = activity.attachments[0].content
        assert card.get("actions") == []
        rendered = str(card)
        assert "Approved" in rendered
        assert "Alice Approver" in rendered

    # The in-turn replacement of the clicked card also rendered the approved
    # state with no actions. The channel reads the canonical snapshot from its
    # own result store: without it (this test wires the manager to a separate
    # Redis) no individual decider is invented.
    clicked_card = in_turn_update.attachments[0].content
    assert clicked_card.get("actions") == []
    rendered_clicked = str(clicked_card)
    assert "Approved" in rendered_clicked
    assert "Decided by" not in rendered_clicked
    assert "Decided at" in rendered_clicked

    # Both per-delivery records are gone after the terminal state. Assert on the
    # raw per-delivery keys: SentActivityStore.get falls back to the legacy
    # latest-send key, which is intentionally kept for other lifecycle calls.
    assert f"hitl:teams:sent:{interaction.interaction_id}:del-alice" not in redis._store
    assert f"hitl:teams:sent:{interaction.interaction_id}:del-bob" not in redis._store


@pytest.mark.asyncio
async def test_second_click_after_decision_is_not_recorded() -> None:
    """a click on the other approver's card after the decision gets the "not recorded" text and no card update."""
    redis = _make_redis()
    channel = _make_channel(redis=redis)
    mgr_redis = _make_manager_redis()
    mgr = _make_manager(channel, mgr_redis)
    await channel.register_response_handler(mgr.receive_response)

    interaction = HumanInteraction(
        interaction_id="itr-e2e-2",
        question="¿Aprobar el gasto?",
        interaction_type=InteractionType.APPROVAL,
        target_humans=["alice@contoso.com", "bob@contoso.com"],
        channel="teams",
    )
    await _seed_manager_interaction(
        mgr,
        interaction,
        [("alice@contoso.com", "del-alice"), ("bob@contoso.com", "del-bob")],
    )

    from botbuilder.schema import ConversationReference

    for recipient, delivery_id in (("alice@contoso.com", "del-alice"), ("bob@contoso.com", "del-bob")):
        ref = ConversationReference(
            channel_id="msteams",
            service_url="https://smba.trafficmanager.net/",
            user=ChannelAccount(id=f"aad-{recipient}"),
            bot=ChannelAccount(id="bot-id"),
            conversation=ConversationAccount(id=f"conv-{recipient}", is_group=False),
        )
        await channel._sent_store.set(
            interaction.interaction_id,
            ref,
            f"activity-{delivery_id}",
            recipient,
            delivery_id=delivery_id,
            question=interaction.question,
        )
        await channel._convref_store.set(recipient, ref)

    async def _fake_send(recipient, build_fn):
        turn_ctx = MagicMock()
        turn_ctx.update_activity = AsyncMock()
        await build_fn(turn_ctx)
        return ""

    def _resolve(email: str) -> ResolvedTeamsUser:
        user = _make_resolved_user(email)
        user.aad_object_id = f"aad-{email.split('@')[0]}"
        return user

    channel._graph_client.get_user_by_email = AsyncMock(side_effect=_resolve)

    # Alice decides first.
    first_click = _make_click_turn_context(
        aad_object_id="aad-alice",
        interaction_id=interaction.interaction_id,
        delivery_id="del-alice",
        value="approve",
        reply_to_id="activity-del-alice",
        from_name="Alice Approver",
    )
    with (
        patch.object(channel._messenger, "capture_reference", new=AsyncMock()),
        patch.object(channel._messenger, "send", side_effect=_fake_send),
    ):
        await channel.on_turn(first_click)
        await mgr._drain_detached_tasks(1.0)

    # Bob clicks his (now stale) card after the decision.
    second_click = _make_click_turn_context(
        aad_object_id="aad-bob",
        interaction_id=interaction.interaction_id,
        delivery_id="del-bob",
        value="reject",
        reply_to_id="activity-del-bob",
        from_name="Bob Reviewer",
    )
    with (
        patch.object(channel._messenger, "capture_reference", new=AsyncMock()),
        patch.object(channel._messenger, "send", side_effect=_fake_send),
    ):
        await channel.on_turn(second_click)
        await mgr._drain_detached_tasks(1.0)

    # The late click is ignored: no card update, "not recorded" text.
    second_click.update_activity.assert_not_called()
    second_click.send_activity.assert_awaited_once_with(channel._renderer.text("reply_not_recorded"))
