"""Governed peer consultation end to end: the Workday double key (FEAT-1009 integration)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from navigator_auth.abac.policies.evaluator import PolicyEvaluator
from navigator_eventbus import EventBus

from parrot.auth.context import _pctx_var
from parrot.auth.permission import build_principal_context
from parrot.bots.abstract import AbstractBot
from parrot.registry import AgentRegistry
from parrot.roost.carriers.bus import EventBusCarrier
from parrot.roost.carriers.inprocess import InProcessCarrier
from parrot.roost.directory import InterAgentGrant, RoostAgentConfig
from parrot.roost.endpoint import RoostFailure
from parrot.roost.hosting import build_bot_endpoint
from parrot.roost.messages import AgentAddress
from parrot.roost.peers import PeerToolkit
from parrot.roost.performatives import CarrierKind, FailureCode

WORKDAY_RULES = {"permissions": [{"action": "agent:chat", "roles": ["hr_admin"]}]}

WORKDAY_FILE_POLICY = """version: "1.0"
defaults:
  effect: deny
policies:
  - name: deny_eve
    effect: deny
    resources:
      - "agent:workday-agent"
    actions:
      - "agent:chat"
    subjects:
      users:
        - workday-denied-user
    priority: 20
  - name: workday_hr_admin
    effect: allow
    resources:
      - "agent:workday-agent"
    actions:
      - "agent:chat"
    subjects:
      roles:
        - hr_admin
    priority: 10
  - name: wildcard_agents
    effect: allow
    resources:
      - "agent:hr-*"
    actions:
      - "agent:chat"
    subjects:
      roles:
        - hr_admin
    priority: 5
"""


class _DummyBot(AbstractBot):
    """Registration-only bot class."""


def _registry(tmp_path: Path, carrier: CarrierKind) -> AgentRegistry:
    """Build the two-agent registry and protect Workday with its real PBAC rule."""
    registry = AgentRegistry(agents_dir=tmp_path / "agents")
    registry.register(
        "assistant",
        _DummyBot,
        roost=RoostAgentConfig(
            capabilities=["assistant.chat"],
            carrier=carrier,
            grant=InterAgentGrant(scopes=["hr.*"]),
        ),
    )
    registry.register(
        "workday-agent",
        _DummyBot,
        roost=RoostAgentConfig(
            capabilities=["hr.people"],
            keywords=["employee"],
            carrier=carrier,
        ),
    )
    registry._evaluator = PolicyEvaluator()
    assert registry.register_db_bot_policies("workday-agent", WORKDAY_RULES) == 1
    return registry


def _file_policy_registry(tmp_path: Path, carrier: CarrierKind) -> AgentRegistry:
    """Build the two-agent registry with Workday protected by a file-only policy.

    No registry policy declaration exists for either agent: the evaluator is loaded
    exclusively from a YAML policy file, so ``has_agent_policy`` stays ``False`` and
    enforcement depends on the guard's resource-policy lookup.
    """
    registry = AgentRegistry(agents_dir=tmp_path / "agents")
    registry.register(
        "assistant",
        _DummyBot,
        roost=RoostAgentConfig(
            capabilities=["assistant.chat"],
            carrier=carrier,
            grant=InterAgentGrant(scopes=["hr.*"]),
        ),
    )
    registry.register(
        "workday-agent",
        _DummyBot,
        roost=RoostAgentConfig(
            capabilities=["hr.people"],
            keywords=["employee"],
            carrier=carrier,
        ),
    )
    evaluator = PolicyEvaluator()
    policy_file = tmp_path / "policies.yaml"
    policy_file.write_text(WORKDAY_FILE_POLICY)
    evaluator.load_from_file(policy_file)
    registry._evaluator = evaluator
    assert registry.has_agent_policy("workday-agent") is False
    assert registry.has_agent_policy("assistant") is False
    return registry


def _bots() -> tuple[SimpleNamespace, SimpleNamespace, list[Any]]:
    """Build caller and peer stubs while retaining every identity seen by the peer."""
    seen: list[Any] = []

    async def peer_ask(prompt: str, permission_context: Any = None, **kwargs: Any) -> SimpleNamespace:
        """Record the served identity and return a deterministic bot response."""
        seen.append(permission_context)
        return SimpleNamespace(to_text=lambda: "Ana earns 10", usage=SimpleNamespace(total_tokens=3))

    caller = SimpleNamespace(name="assistant", tool_manager=MagicMock(), ask=AsyncMock())
    peer = SimpleNamespace(name="workday-agent", tool_manager=MagicMock(), ask=AsyncMock(side_effect=peer_ask))
    return caller, peer, seen


async def _endpoints(
    registry: AgentRegistry,
    carrier_kind: CarrierKind,
    carrier: InProcessCarrier | EventBusCarrier,
) -> tuple[Any, Any, SimpleNamespace, list[Any]]:
    """Build and start both real endpoints over one shared carrier."""
    caller, peer, seen = _bots()
    carriers = {carrier_kind: carrier}
    caller_endpoint = build_bot_endpoint(caller, registry=registry, carriers=carriers)
    peer_endpoint = build_bot_endpoint(peer, registry=registry, carriers=carriers)
    assert caller_endpoint is not None
    assert peer_endpoint is not None
    await caller_endpoint.start()
    try:
        await peer_endpoint.start()
    except Exception:
        await peer_endpoint.stop()
        await caller_endpoint.stop()
        raise
    return caller_endpoint, peer_endpoint, peer, seen


@pytest.mark.asyncio
async def test_workday_agent_hidden_and_refused_without_role(tmp_path: Path) -> None:
    """A role-less caller cannot discover or wake the restricted Workday peer."""
    carrier = InProcessCarrier()
    registry = _registry(tmp_path, CarrierKind.IN_PROCESS)
    caller_endpoint = peer_endpoint = None
    try:
        caller_endpoint, peer_endpoint, peer, _seen = await _endpoints(
            registry,
            CarrierKind.IN_PROCESS,
            carrier,
        )
        pctx = build_principal_context(
            "workday-denied-user",
            channel="test",
            tenant_id="tenant-denied",
        )
        token = _pctx_var.set(pctx)
        try:
            toolkit = PeerToolkit(caller_endpoint, allowed_peers=["hr.*"])
            assert await toolkit.find_peers("hr.people") == []
            assert await toolkit.ask_peer("workday-agent", "q") == {"status": "unavailable"}

            with pytest.raises(RoostFailure) as failure_info:
                await caller_endpoint.query(
                    "q",
                    receiver=AgentAddress(name="workday-agent"),
                    capability="hr.people",
                    timeout=2.0,
                )
            assert failure_info.value.failure.code is FailureCode.POLICY
            assert failure_info.value.failure.detail == "not available"
            peer.ask.assert_not_awaited()
        finally:
            _pctx_var.reset(token)
    finally:
        if caller_endpoint is not None:
            await caller_endpoint.stop()
        if peer_endpoint is not None:
            await peer_endpoint.stop()
        await carrier.close()


@pytest.mark.asyncio
async def test_workday_agent_answers_with_role(tmp_path: Path) -> None:
    """An HR administrator discovers Workday and the peer runs as that caller."""
    carrier = InProcessCarrier()
    registry = _registry(tmp_path, CarrierKind.IN_PROCESS)
    caller_endpoint = peer_endpoint = None
    try:
        caller_endpoint, peer_endpoint, _peer, seen = await _endpoints(
            registry,
            CarrierKind.IN_PROCESS,
            carrier,
        )
        pctx = build_principal_context(
            "workday-admin-user",
            channel="test",
            tenant_id="tenant-admin",
            roles=frozenset({"hr_admin"}),
        )
        token = _pctx_var.set(pctx)
        try:
            toolkit = PeerToolkit(caller_endpoint, allowed_peers=["hr.*"])
            assert await toolkit.find_peers("hr.people") == [
                {
                    "peer": "workday-agent",
                    "capability": "hr.people",
                    "locality": "in_process",
                }
            ]
            result = await toolkit.ask_peer("workday-agent", "q")
            assert result["status"] == "ok"
            assert result["peer"] == "workday-agent"
            assert result["answer"] == "Ana earns 10"
            assert seen == [pctx]
            assert seen[0].session.user_id == "workday-admin-user"
        finally:
            _pctx_var.reset(token)
    finally:
        if caller_endpoint is not None:
            await caller_endpoint.stop()
        if peer_endpoint is not None:
            await peer_endpoint.stop()
        await carrier.close()


@pytest.mark.asyncio
async def test_peer_over_bus_carrier_keeps_identity(tmp_path: Path) -> None:
    """The network carrier rebuilds the caller identity before waking Workday."""
    bus = EventBus(transport="memory")
    carrier = EventBusCarrier(bus)
    registry = _registry(tmp_path, CarrierKind.NETWORK)
    caller_endpoint = peer_endpoint = None
    try:
        caller_endpoint, peer_endpoint, _peer, seen = await _endpoints(
            registry,
            CarrierKind.NETWORK,
            carrier,
        )
        pctx = build_principal_context(
            "workday-bus-user",
            channel="test",
            tenant_id="tenant-bus",
            roles=frozenset({"hr_admin"}),
        )
        token = _pctx_var.set(pctx)
        try:
            toolkit = PeerToolkit(caller_endpoint, allowed_peers=["hr.*"])
            result = await toolkit.ask_peer("workday-agent", "q", capability="hr.people")
            assert result["status"] == "ok"
            assert result["answer"] == "Ana earns 10"
            assert len(seen) == 1
            assert seen[0] is not pctx
            assert isinstance(seen[0], type(pctx))
            assert seen[0].session.user_id == "workday-bus-user"
            assert seen[0].session.tenant_id == "tenant-bus"
            assert seen[0].session.roles == frozenset({"hr_admin"})
        finally:
            _pctx_var.reset(token)
    finally:
        if caller_endpoint is not None:
            await caller_endpoint.stop()
        if peer_endpoint is not None:
            await peer_endpoint.stop()
        await carrier.close()
        await bus.close()


@pytest.mark.asyncio
async def test_file_only_policy_gates_discovery_and_serving(tmp_path: Path) -> None:
    """File-loaded policies gate find_peers, ask_peer and direct query without a declaration."""
    carrier = InProcessCarrier()
    registry = _file_policy_registry(tmp_path, CarrierKind.IN_PROCESS)
    caller_endpoint = peer_endpoint = None
    try:
        caller_endpoint, peer_endpoint, peer, seen = await _endpoints(
            registry,
            CarrierKind.IN_PROCESS,
            carrier,
        )
        denied = build_principal_context(
            "workday-denied-user",
            channel="test",
            tenant_id="tenant-denied",
        )
        token = _pctx_var.set(denied)
        try:
            toolkit = PeerToolkit(caller_endpoint, allowed_peers=["hr.*"])
            # The explicit deny overrides the role allow: no discovery, no wake.
            assert await toolkit.find_peers("hr.people") == []
            assert await toolkit.ask_peer("workday-agent", "q") == {"status": "unavailable"}
            with pytest.raises(RoostFailure) as failure_info:
                await caller_endpoint.query(
                    "q",
                    receiver=AgentAddress(name="workday-agent"),
                    capability="hr.people",
                    timeout=2.0,
                )
            # Denied and unknown peers stay indistinguishable: the toolkit maps
            # both the policy refusal and the grant denial to the same payload.
            assert failure_info.value.failure.code is FailureCode.POLICY
            assert failure_info.value.failure.detail == "not available"
            assert await toolkit.ask_peer("unknown-agent", "q") == {"status": "unavailable"}
            peer.ask.assert_not_awaited()
            assert seen == []
        finally:
            _pctx_var.reset(token)

        admin = build_principal_context(
            "workday-admin-user",
            channel="test",
            tenant_id="tenant-admin",
            roles=frozenset({"hr_admin"}),
        )
        token = _pctx_var.set(admin)
        try:
            toolkit = PeerToolkit(caller_endpoint, allowed_peers=["hr.*"])
            # The authorized user discovers the file-protected peer and wakes it.
            assert await toolkit.find_peers("hr.people") == [
                {
                    "peer": "workday-agent",
                    "capability": "hr.people",
                    "locality": "in_process",
                }
            ]
            result = await toolkit.ask_peer("workday-agent", "q")
            assert result["status"] == "ok"
            assert result["answer"] == "Ana earns 10"
            answer = await caller_endpoint.query(
                "q",
                receiver=AgentAddress(name="workday-agent"),
                capability="hr.people",
                timeout=2.0,
            )
            assert answer == "Ana earns 10"
            assert [ctx.session.user_id for ctx in seen] == ["workday-admin-user"] * 2
        finally:
            _pctx_var.reset(token)
    finally:
        if caller_endpoint is not None:
            await caller_endpoint.stop()
        if peer_endpoint is not None:
            await peer_endpoint.stop()
        await carrier.close()
