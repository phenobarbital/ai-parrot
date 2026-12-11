"""Serving guard and capability-based query grant on RoostEndpoint (FEAT-1009 M3)."""

from __future__ import annotations

import logging
from typing import Callable, Optional
from unittest.mock import AsyncMock, MagicMock

import pytest

from parrot.roost.carriers.inprocess import InProcessCarrier
from parrot.roost.directory import InterAgentGrant, RoostAgentConfig
from parrot.roost.endpoint import RoostEndpoint, RoostFailure
from parrot.roost.gating import GatingDispatcher, HandlerRegistry
from parrot.roost.grant import GrantDenied, GrantPolicy
from parrot.roost.messages import AgentAddress
from parrot.roost.performatives import CarrierKind, FailureCode, Performative
from parrot.roost.protocols import ProtocolEngine


def _endpoint(
    name: str,
    carrier: InProcessCarrier,
    *,
    scopes: list[str],
    capabilities: list[str] | None = None,
    wake: Optional[Callable] = None,
    serve_guard: Optional[Callable] = None,
    registry: object = None,
    backing: str = "llm_backed",
    tool_manager: object = None,
) -> RoostEndpoint:
    """Same wiring as tests/roost/test_endpoint_background_turns.py::_endpoint, plus guard/registry."""
    cfg = RoostAgentConfig(
        capabilities=capabilities or [f"{name}.answer"], grant=InterAgentGrant(scopes=scopes), backing=backing
    )
    engine = ProtocolEngine()
    dispatcher = GatingDispatcher(
        self_name=name, config=cfg, engine=engine, handlers=HandlerRegistry(), grant=GrantPolicy()
    )
    return RoostEndpoint(
        agent_name=name,
        config=cfg,
        engine=engine,
        dispatcher=dispatcher,
        carriers={CarrierKind.IN_PROCESS: carrier},
        tool_manager=tool_manager or MagicMock(),
        wake=wake,
        serve_guard=serve_guard,
        registry=registry,
        permission_context=object(),
        sweep_interval=0,
    )


async def _start(*endpoints: RoostEndpoint) -> None:
    """Start every endpoint in order."""
    for endpoint in endpoints:
        await endpoint.start()


async def _stop(carrier: InProcessCarrier, *endpoints: RoostEndpoint) -> None:
    """Stop every endpoint and close the shared carrier."""
    for endpoint in endpoints:
        await endpoint.stop()
    await carrier.close()


@pytest.mark.asyncio
async def test_serve_guard_refuses_without_waking() -> None:
    """A guard returning a detail refuses with failure(POLICY) and never calls wake (AC 6)."""
    carrier = InProcessCarrier()
    wake = AsyncMock()
    a = _endpoint("a", carrier, scopes=["*"])
    b = _endpoint("b", carrier, scopes=[], wake=wake, serve_guard=lambda msg: "not available")
    await _start(a, b)
    try:
        with pytest.raises(RoostFailure) as exc_info:
            await a.query("secret question", receiver=b.address(), timeout=2.0)
        assert exc_info.value.failure.code is FailureCode.POLICY
        assert exc_info.value.failure.detail == "not available"
        wake.assert_not_awaited()
    finally:
        await _stop(carrier, a, b)


@pytest.mark.asyncio
async def test_serve_guard_absent_keeps_behaviour() -> None:
    """With no guard configured, wake runs and answers normally (AC 13)."""
    carrier = InProcessCarrier()

    async def wake(msg, dispatch):
        return msg.reply(Performative.INFORM, content="ok", tokens=1)

    a = _endpoint("a", carrier, scopes=["*"])
    b = _endpoint("b", carrier, scopes=[], wake=wake)
    await _start(a, b)
    try:
        answer = await a.query("ping", receiver=b.address(), timeout=2.0)
        assert answer == "ok"
    finally:
        await _stop(carrier, a, b)


@pytest.mark.asyncio
async def test_serve_guard_none_allows_wake() -> None:
    """A guard returning None allows the wake callback to run."""
    carrier = InProcessCarrier()

    async def wake(msg, dispatch):
        return msg.reply(Performative.INFORM, content="allowed", tokens=1)

    a = _endpoint("a", carrier, scopes=["*"])
    b = _endpoint("b", carrier, scopes=[], wake=wake, serve_guard=lambda msg: None)
    await _start(a, b)
    try:
        answer = await a.query("ping", receiver=b.address(), timeout=2.0)
        assert answer == "allowed"
    finally:
        await _stop(carrier, a, b)


@pytest.mark.asyncio
async def test_serve_guard_exception_fails_closed(caplog: pytest.LogCaptureFixture) -> None:
    """A raising serve_guard fails closed with fixed detail 'not available' and logs exception class."""
    carrier = InProcessCarrier()
    wake = AsyncMock()

    def broken_guard(msg):
        raise RuntimeError("sensitive internal detail")

    a = _endpoint("a", carrier, scopes=["*"])
    b = _endpoint("b", carrier, scopes=[], wake=wake, serve_guard=broken_guard)
    await _start(a, b)
    try:
        with caplog.at_level(logging.ERROR):
            with pytest.raises(RoostFailure) as exc_info:
                await a.query("ping", receiver=b.address(), timeout=2.0)
        assert exc_info.value.failure.code is FailureCode.POLICY
        assert exc_info.value.failure.detail == "not available"
        wake.assert_not_awaited()
        assert any("RuntimeError" in record.getMessage() for record in caplog.records)
        assert not any("sensitive internal detail" in record.getMessage() for record in caplog.records)
    finally:
        await _stop(carrier, a, b)


@pytest.mark.asyncio
async def test_query_grant_by_capability() -> None:
    """Grant scope hr.* reaches an agent advertising hr.people via capability, without sending it on the wire."""
    carrier = InProcessCarrier()
    seen_messages = []

    async def wake(msg, dispatch):
        seen_messages.append(msg)
        return msg.reply(Performative.INFORM, content="headcount: 42", tokens=1)

    receiver = _endpoint("workday-agent", carrier, scopes=[], capabilities=["hr.people"], wake=wake)
    metadata = MagicMock(roost=receiver.config)
    registry = MagicMock()
    registry.get_metadata.side_effect = lambda name: metadata if name == "workday-agent" else None

    caller = _endpoint("caller", carrier, scopes=["hr.*"], registry=registry)
    await _start(caller, receiver)
    try:
        answer = await caller.query(
            "How many people?",
            receiver=AgentAddress(name="workday-agent"),
            capability="hr.people",
            timeout=2.0,
        )
        assert answer == "headcount: 42"
        assert len(seen_messages) == 1
        assert seen_messages[0].capability_filter is None

        with pytest.raises(GrantDenied):
            await caller.query(
                "How many people?",
                receiver=AgentAddress(name="workday-agent"),
                timeout=2.0,
            )
    finally:
        await _stop(carrier, caller, receiver)


@pytest.mark.asyncio
async def test_query_capability_not_advertised_denied() -> None:
    """Unadvertised capability, missing advert, or missing registry raises GrantDenied (AC 10)."""
    carrier = InProcessCarrier()
    receiver = _endpoint("workday-agent", carrier, scopes=[], capabilities=["hr.people"])
    metadata = MagicMock(roost=receiver.config)
    registry = MagicMock()
    registry.get_metadata.side_effect = lambda name: metadata if name == "workday-agent" else None

    caller_with_registry = _endpoint("caller-reg", carrier, scopes=["hr.*"], registry=registry)
    caller_no_registry = _endpoint("caller-noreg", carrier, scopes=["hr.*"], registry=None)
    await _start(caller_with_registry, caller_no_registry, receiver)
    try:
        # Granted by "hr.*" but not advertised by receiver.
        with pytest.raises(GrantDenied):
            await caller_with_registry.query(
                "Payroll?",
                receiver=AgentAddress(name="workday-agent"),
                capability="hr.payroll",
                timeout=2.0,
            )

        # Advertised capability, but caller has no registry -> cannot verify advertisement.
        with pytest.raises(GrantDenied):
            await caller_no_registry.query(
                "People?",
                receiver=AgentAddress(name="workday-agent"),
                capability="hr.people",
                timeout=2.0,
            )

        # Receiver not in registry -> None metadata -> denied.
        with pytest.raises(GrantDenied):
            await caller_with_registry.query(
                "People?",
                receiver=AgentAddress(name="unknown-agent"),
                capability="hr.people",
                timeout=2.0,
            )
    finally:
        await _stop(carrier, caller_with_registry, caller_no_registry, receiver)


@pytest.mark.asyncio
async def test_serve_guard_refuses_deterministic_tool_call() -> None:
    """The guard also covers a deterministic peer: a refused request never runs the tool (AC 6)."""
    carrier = InProcessCarrier()
    tool_manager = MagicMock()
    tool_manager.execute_tool = AsyncMock(return_value="secret")
    a = _endpoint("a", carrier, scopes=["*"])
    b = _endpoint(
        "b",
        carrier,
        scopes=[],
        capabilities=["hr.people"],
        backing="deterministic",
        tool_manager=tool_manager,
        serve_guard=lambda msg: "not available",
    )
    await _start(a, b)
    try:
        with pytest.raises(RoostFailure) as exc_info:
            await a.request("hr.people", {}, receiver=b.address(), timeout=2.0)
        assert exc_info.value.failure.code is FailureCode.POLICY
        assert exc_info.value.failure.detail == "not available"
        tool_manager.execute_tool.assert_not_awaited()
    finally:
        await _stop(carrier, a, b)
