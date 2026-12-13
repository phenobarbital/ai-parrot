"""Roost bot hosting: endpoint assembly, serving guard and caller-identity wake (FEAT-1009 M4)."""

from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from parrot.auth.context import _pctx_var
from parrot.auth.permission import PermissionContext, build_principal_context
from parrot.bots.mixins.roost import RoostPeerMixin
from parrot.roost.carriers.inprocess import InProcessCarrier
from parrot.roost.directory import InterAgentGrant, RoostAgentConfig
from parrot.roost.endpoint import RoostEndpoint
from parrot.roost.hosting import build_bot_endpoint, current_roost_hops, make_bot_wake, make_serve_guard
from parrot.roost.messages import AgentAddress, LocalEnvelope, RoostMessage
from parrot.roost.performatives import CarrierKind, FailureCode, InteractionProtocol, Performative


def _query(pctx: object = None, hops: int = 2) -> RoostMessage:
    return RoostMessage(
        performative=Performative.QUERY,
        protocol=InteractionProtocol.QUERY,
        conversation_id="c-1",
        envelope=LocalEnvelope(correlation_id="c-1", caller="caller"),
        sender=AgentAddress(name="caller"),
        receivers=[AgentAddress(name="hr")],
        content="who?",
        permission_context=pctx,
        hops=hops,
    )


def _agent(ask: AsyncMock) -> SimpleNamespace:
    return SimpleNamespace(name="hr", tool_manager=MagicMock(), ask=ask)


def test_build_endpoint_none_without_advert() -> None:
    """No registry metadata, or metadata without a Roost advert, yields no endpoint."""
    registry = MagicMock()
    registry.get_metadata.return_value = None
    assert build_bot_endpoint(_agent(AsyncMock()), registry=registry, carriers={}) is None

    registry.get_metadata.return_value = SimpleNamespace(roost=None)
    assert build_bot_endpoint(_agent(AsyncMock()), registry=registry, carriers={}) is None


def test_build_endpoint_shares_one_config() -> None:
    """Endpoint and dispatcher share the same advert, engine and grant; permission_context stays None."""
    config = RoostAgentConfig(capabilities=["hr.people"], grant=InterAgentGrant(scopes=["*"]))
    registry = MagicMock()
    registry.get_metadata.return_value = SimpleNamespace(roost=config)
    agent = _agent(AsyncMock())

    endpoint = build_bot_endpoint(agent, registry=registry, carriers={})

    assert endpoint is not None
    assert endpoint.config is config
    assert endpoint.dispatcher.config is config
    assert endpoint.engine is endpoint.dispatcher.engine
    assert endpoint.grant is endpoint.dispatcher.grant
    assert endpoint.registry is registry
    assert endpoint.tool_manager is agent.tool_manager
    assert endpoint.wake is not None
    assert endpoint.serve_guard is not None
    assert endpoint._permission_context is None


@pytest.mark.asyncio
async def test_wake_runs_as_caller() -> None:
    """The woken turn calls agent.ask as the caller, replies INFORM with text/tokens, seeds hops (AC 7)."""
    pctx = build_principal_context("caller-user", channel="roost")
    hops_seen: list[int] = []
    ambient_seen: list[object] = []

    async def ask(prompt: str, permission_context: object = None, user_id: object = None) -> object:
        hops_seen.append(current_roost_hops.get())
        ambient_seen.append(_pctx_var.get())
        return SimpleNamespace(to_text=lambda: "answer", usage=SimpleNamespace(total_tokens=7))

    agent = _agent(AsyncMock(wraps=ask))
    wake = make_bot_wake(agent)

    booter = build_principal_context("who-started-the-endpoint", channel="roost")
    token = _pctx_var.set(booter)
    try:
        reply = await wake(_query(pctx=pctx, hops=2), MagicMock())
        assert _pctx_var.get() is booter
    finally:
        _pctx_var.reset(token)
    assert ambient_seen == [pctx]

    assert reply is not None
    assert reply.performative is Performative.INFORM
    assert reply.content == "answer"
    assert reply.tokens == 7
    agent.ask.assert_awaited_once()
    _, kwargs = agent.ask.await_args
    assert kwargs["permission_context"] is pctx
    assert kwargs["user_id"] == "caller-user"
    assert kwargs["user_id"] == pctx.session.user_id
    assert "persist_turn" not in kwargs
    assert "caller" in agent.ask.await_args.args[0]
    assert hops_seen == [2]
    assert current_roost_hops.get() == 0


@pytest.mark.asyncio
async def test_wake_never_attributes_boot_or_sender_identity() -> None:
    """The endpoint boot user and the sender agent name are never used as the user ID (AC 2)."""
    pctx = build_principal_context("caller-user", channel="roost")
    agent = _agent(AsyncMock(return_value=SimpleNamespace(to_text=lambda: "ok", usage=None)))
    wake = make_bot_wake(agent)

    booter = build_principal_context("who-started-the-endpoint", channel="roost")
    token = _pctx_var.set(booter)
    try:
        reply = await wake(_query(pctx=pctx), MagicMock())
    finally:
        _pctx_var.reset(token)

    assert reply is not None
    _, kwargs = agent.ask.await_args
    assert kwargs["user_id"] == "caller-user"
    assert kwargs["user_id"] != "who-started-the-endpoint"
    assert kwargs["user_id"] != "caller"  # sender agent name, not a user id
    assert kwargs["permission_context"] is pctx


@pytest.mark.asyncio
async def test_wake_opaque_authority_omits_user_id() -> None:
    """Missing/opaque authority keeps the legacy unguarded callback behavior: no user_id kwarg (AC 3)."""
    for opaque in (None, object(), "a-plain-string"):
        agent = _agent(AsyncMock(return_value=SimpleNamespace(to_text=lambda: "ok", usage=None)))
        wake = make_bot_wake(agent)
        reply = await wake(_query(pctx=opaque), MagicMock())
        assert reply is not None
        assert reply.performative is Performative.INFORM
        _, kwargs = agent.ask.await_args
        assert kwargs["permission_context"] is opaque
        assert "user_id" not in kwargs
        assert "persist_turn" not in kwargs
        assert current_roost_hops.get() == 0


@pytest.mark.asyncio
async def test_wake_typed_failures() -> None:
    """Exceptions become typed INTERNAL failures, timeouts TIMEOUT failures, non-QUERY is ignored."""
    failing = _agent(AsyncMock(side_effect=RuntimeError("boom")))
    wake = make_bot_wake(failing)
    reply = await wake(_query(), MagicMock())
    assert reply is not None
    assert reply.performative is Performative.FAILURE
    assert reply.failure is not None
    assert reply.failure.code is FailureCode.INTERNAL
    assert reply.failure.detail == "RuntimeError"

    async def slow(prompt: str, permission_context: object = None, user_id: object = None) -> object:
        await asyncio.sleep(1)
        return SimpleNamespace(to_text=lambda: "late", usage=SimpleNamespace(total_tokens=1))

    slow_agent = _agent(AsyncMock(wraps=slow))
    slow_wake = make_bot_wake(slow_agent, timeout=0.01)
    reply = await slow_wake(_query(), MagicMock())
    assert reply is not None
    assert reply.performative is Performative.FAILURE
    assert reply.failure is not None
    assert reply.failure.code is FailureCode.TIMEOUT
    assert current_roost_hops.get() == 0

    inform = RoostMessage(
        performative=Performative.INFORM,
        protocol=InteractionProtocol.QUERY,
        conversation_id="c-1",
        envelope=LocalEnvelope(correlation_id="c-1", caller="caller"),
        sender=AgentAddress(name="caller"),
        receivers=[AgentAddress(name="hr")],
        content="fyi",
    )
    assert await make_bot_wake(_agent(AsyncMock()))(inform, MagicMock()) is None


@pytest.mark.asyncio
async def test_wake_restores_contextvars_on_success_error_and_timeout() -> None:
    """_pctx_var and current_roost_hops are restored after success, error and timeout turns (AC 4)."""
    pctx = build_principal_context("caller-user", channel="roost")
    booter = build_principal_context("who-started-the-endpoint", channel="roost")

    ok_agent = _agent(AsyncMock(return_value=SimpleNamespace(to_text=lambda: "ok", usage=None)))
    failing_agent = _agent(AsyncMock(side_effect=RuntimeError("boom")))

    async def slow(prompt: str, permission_context: object = None, user_id: object = None) -> object:
        await asyncio.sleep(1)
        return SimpleNamespace(to_text=lambda: "late", usage=None)

    slow_agent = _agent(AsyncMock(wraps=slow))

    token = _pctx_var.set(booter)
    hops_token = current_roost_hops.set(5)
    try:
        await make_bot_wake(ok_agent)(_query(pctx=pctx, hops=2), MagicMock())
        assert _pctx_var.get() is booter
        assert current_roost_hops.get() == 5

        await make_bot_wake(failing_agent)(_query(pctx=pctx, hops=3), MagicMock())
        assert _pctx_var.get() is booter
        assert current_roost_hops.get() == 5

        await make_bot_wake(slow_agent, timeout=0.01)(_query(pctx=pctx, hops=4), MagicMock())
        assert _pctx_var.get() is booter
        assert current_roost_hops.get() == 5
    finally:
        current_roost_hops.reset(hops_token)
        _pctx_var.reset(token)


@pytest.mark.asyncio
async def test_wake_restores_contextvars_on_cancellation() -> None:
    """Cancelling the turn task still restores _pctx_var and current_roost_hops (AC 4)."""
    pctx = build_principal_context("caller-user", channel="roost")
    booter = build_principal_context("who-started-the-endpoint", channel="roost")
    entered = asyncio.Event()

    async def hanging(prompt: str, permission_context: object = None, user_id: object = None) -> object:
        entered.set()
        await asyncio.Event().wait()
        return SimpleNamespace(to_text=lambda: "never", usage=None)

    agent = _agent(AsyncMock(wraps=hanging))
    wake = make_bot_wake(agent)

    token = _pctx_var.set(booter)
    hops_token = current_roost_hops.set(5)
    try:
        task = asyncio.create_task(wake(_query(pctx=pctx, hops=2), MagicMock()))
        await asyncio.wait_for(entered.wait(), timeout=1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert _pctx_var.get() is booter
        assert current_roost_hops.get() == 5
    finally:
        current_roost_hops.reset(hops_token)
        _pctx_var.reset(token)


def test_serve_guard_requires_identity() -> None:
    """No identity or a policy denial refuses with the fixed 'not available' detail (AC 5/AC 6)."""
    pctx = build_principal_context("caller-user", channel="roost")

    registry = MagicMock()
    registry.has_agent_policy.return_value = False
    registry.agent_policy_ready.return_value = True
    registry.evaluator = None  # no declaration and no evaluator -> public agent
    guard = make_serve_guard("hr", registry)
    assert guard(_query(pctx=None)) == "not available"
    assert guard(_query(pctx=object())) == "not available"
    assert guard(_query(pctx=pctx)) is None

    denying = MagicMock()
    denying.has_agent_policy.return_value = True
    denying.agent_policy_ready.return_value = True
    denying.evaluator = None  # policy registered but no evaluator -> fail closed
    denying_guard = make_serve_guard("hr", denying)
    assert denying_guard(_query(pctx=pctx)) == "not available"


def test_serve_guard_refuses_unready_declaration(tmp_path) -> None:
    """An unready declared policy refuses serving even when the evaluator would allow (AC 2)."""
    from parrot.registry import AgentRegistry
    from parrot.roost.directory import RoostAgentConfig
    from parrot.roost.hosting import make_bot_wake

    pctx = build_principal_context("caller-user", channel="roost")
    registry = AgentRegistry(agents_dir=tmp_path / "agents")

    from parrot.bots.abstract import AbstractBot

    class _HrBot(AbstractBot):
        """Registration-only bot."""

    registry.register("hr", _HrBot, roost=RoostAgentConfig(capabilities=["hr.people"]))

    # Pre-setup declaration: no evaluator, so the DB source stays unready.
    assert registry.register_db_bot_policies("hr", {"permissions": [{"action": "agent:chat"}]}) == 0
    assert registry.agent_policy_ready("hr") is False

    # Even a permissive evaluator default cannot override the unready declaration.
    from navigator_auth.abac.policies.evaluator import PolicyEvaluator

    evaluator = PolicyEvaluator()
    evaluator._default_effect = "allow"
    registry._evaluator = evaluator

    guard = make_serve_guard("hr", registry)
    assert guard(_query(pctx=pctx)) == "not available"

    # The refusal happens before the PDP guard and never wakes the agent.
    agent = _agent(AsyncMock())
    wake = make_bot_wake(agent)
    assert guard(_query(pctx=pctx)) is not None
    agent.ask.assert_not_awaited()
    del wake

    # Another source loading successfully cannot clear the DB failure.
    class _PolicyBot(_HrBot):
        policy_rules = [{"action": "agent:chat"}]

    registry._collect_and_register_policies("hr", _PolicyBot, None)
    assert registry.has_agent_policy("hr") is True
    assert registry.agent_policy_ready("hr") is False
    assert guard(_query(pctx=pctx)) == "not available"

    # A successful retry of the failed DB source restores serving.
    assert registry.register_db_bot_policies("hr", {"permissions": [{"action": "agent:chat"}]}) == 1
    assert registry.agent_policy_ready("hr") is True
    assert guard(_query(pctx=pctx)) is None


class _BaseBot:
    """Stands in for AbstractBot: configure/shutdown counters plus the attributes hosting reads."""

    def __init__(self, name: str) -> None:
        self.name, self.tool_manager, self.logger = name, MagicMock(), logging.getLogger("test.roost")
        self.ask = AsyncMock()
        self.configured = self.shut_down = 0

    async def configure(self, app=None) -> None:
        self.configured += 1

    async def shutdown(self, **kwargs) -> None:
        self.shut_down += 1


@pytest.mark.asyncio
async def test_mixin_starts_and_stops_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    """configure() builds/starts/publishes the endpoint, shutdown() stops/clears it (AC 1)."""

    class _Bot(RoostPeerMixin, _BaseBot):
        def roost_carriers(self):
            return {CarrierKind.IN_PROCESS: InProcessCarrier()}

    advert = SimpleNamespace(roost=RoostAgentConfig(capabilities=["hr.people"], grant=InterAgentGrant(scopes=["*"])))
    registry = MagicMock()
    registry.get_metadata.side_effect = lambda name: advert if name == "hr" else None
    monkeypatch.setattr("parrot.registry.agent_registry", registry)
    start = AsyncMock()
    stop = AsyncMock()
    monkeypatch.setattr(RoostEndpoint, "start", start)
    monkeypatch.setattr(RoostEndpoint, "stop", stop)

    bot = _Bot("hr")
    await bot.configure()
    assert bot.configured == 1
    assert isinstance(bot.roost_endpoint, RoostEndpoint)
    start.assert_awaited_once()

    await bot.configure()  # idempotent: same endpoint, no second start
    assert bot.configured == 2
    assert isinstance(bot.roost_endpoint, RoostEndpoint)
    start.assert_awaited_once()

    await bot.shutdown()
    stop.assert_awaited_once()
    assert bot.roost_endpoint is None
    assert bot.shut_down == 1

    nobody = _Bot("nobody")  # no advert -> stays None, never raises (AC 1)
    await nobody.configure()
    assert nobody.roost_endpoint is None
    start.assert_awaited_once()
    await nobody.shutdown()
    stop.assert_awaited_once()
    assert nobody.shut_down == 1
