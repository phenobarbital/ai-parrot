"""PeerToolkit: filtering, uniform unavailability, query arguments, failure mapping (FEAT-1009 M5)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from parrot.auth.context import _pctx_var
from parrot.auth.permission import build_principal_context
from parrot.roost.carriers.base import Undeliverable
from parrot.roost.directory import CapabilityMatch, Locality, RoostAgentConfig
from parrot.roost.endpoint import RoostFailure
from parrot.roost.grant import GrantDenied
from parrot.roost.messages import FailureInfo
from parrot.roost.peers import PeerToolkit
from parrot.roost.performatives import CarrierKind, FailureCode


def _match(
    agent_name: str,
    cap_id: str,
    *,
    locality: Locality = Locality.IN_PROCESS,
    backing: str = "llm_backed",
) -> CapabilityMatch:
    """Build a capability match with deterministic defaults."""
    return CapabilityMatch(
        agent_name=agent_name,
        cap_id=cap_id,
        locality=locality,
        cost=1.0,
        backing=backing,
    )


def _endpoint(matches: list[CapabilityMatch], adverts: dict[str, RoostAgentConfig]) -> SimpleNamespace:
    """Build a stand-in endpoint with a registry, in-process carrier and mocked query."""
    registry = MagicMock()
    registry.find_capability.return_value = matches
    registry.get_metadata.side_effect = (
        lambda name: SimpleNamespace(roost=adverts.get(name)) if name in adverts else None
    )
    return SimpleNamespace(
        agent_name="caller",
        registry=registry,
        carriers={CarrierKind.IN_PROCESS: object()},
        query=AsyncMock(return_value="42"),
    )


def test_only_find_and_ask_are_tools() -> None:
    toolkit = PeerToolkit(_endpoint([], {}))

    assert sorted(tool.name for tool in toolkit.get_tools()) == ["ask_peer", "find_peers"]


@pytest.mark.asyncio
async def test_find_peers_filters() -> None:
    matches = [
        _match("deterministic", "hr.deterministic", backing="deterministic"),
        _match("networked", "hr.networked", locality=Locality.SAME_NETWORK),
        _match("caller", "hr.self"),
        _match("out-of-pattern", "finance.reports"),
        _match("hr", "hr.people"),
    ]
    adverts = {
        "deterministic": RoostAgentConfig(capabilities=["hr.deterministic"]),
        "networked": RoostAgentConfig(capabilities=["hr.networked"], carrier=CarrierKind.NETWORK),
        "caller": RoostAgentConfig(capabilities=["hr.self"]),
        "out-of-pattern": RoostAgentConfig(capabilities=["finance.reports"]),
        "hr": RoostAgentConfig(capabilities=["hr.people"]),
    }
    endpoint = _endpoint(matches, adverts)
    toolkit = PeerToolkit(endpoint, allowed_peers=["hr"])
    permission_context = build_principal_context("user", channel="test")
    token = _pctx_var.set(permission_context)
    try:
        result = await toolkit.find_peers("hr")
    finally:
        _pctx_var.reset(token)

    assert result == [{"peer": "hr", "capability": "hr.people", "locality": "in_process"}]
    call = endpoint.registry.find_capability.call_args
    assert call.args == ("hr",)
    assert call.kwargs["caller"] == "caller"
    assert call.kwargs["limit"] > 5
    assert call.kwargs["include_remote"] is False
    assert call.kwargs["viewer"] is permission_context
    assert call.kwargs["enforce_agent_policy"] is True


@pytest.mark.asyncio
async def test_ask_peer_unavailable_is_uniform() -> None:
    unknown_endpoint = _endpoint([], {})
    unknown = PeerToolkit(unknown_endpoint)

    match = _match("hr", "hr.people")
    advert = RoostAgentConfig(capabilities=["hr.people"])
    out_of_scope_endpoint = _endpoint([match], {"hr": advert})
    out_of_scope = PeerToolkit(out_of_scope_endpoint, allowed_peers=["finance.*"])

    denied_endpoint = _endpoint([], {"hr": advert})
    denied = PeerToolkit(denied_endpoint, allowed_peers=["hr.*"])

    assert await unknown.ask_peer("missing", "q") == {"status": "unavailable"}
    assert await out_of_scope.ask_peer("hr", "q") == {"status": "unavailable"}
    assert await denied.ask_peer("hr", "q") == {"status": "unavailable"}
    unknown_endpoint.query.assert_not_awaited()
    out_of_scope_endpoint.query.assert_not_awaited()
    denied_endpoint.query.assert_not_awaited()


@pytest.mark.asyncio
async def test_ask_peer_passes_hops_timeout_conversation() -> None:
    match = _match("hr", "hr.people")
    endpoint = _endpoint([match], {"hr": RoostAgentConfig(capabilities=["hr.people"])})
    toolkit = PeerToolkit(endpoint, allowed_peers=["hr.*"], timeout=5.0)

    result = await toolkit.ask_peer("hr", "q")

    assert result["status"] == "ok"
    assert result["peer"] == "hr"
    assert result["answer"] == "42"
    assert len(result["conversation_id"]) == 32
    assert int(result["conversation_id"], 16) >= 0
    call = endpoint.query.await_args
    assert call.args == ("q",)
    assert call.kwargs["receiver"].name == "hr"
    assert call.kwargs["receiver"].carrier == CarrierKind.IN_PROCESS
    assert call.kwargs["capability"] == "hr.people"
    assert call.kwargs["timeout"] == 5.0
    assert call.kwargs["hops"] == 0
    assert call.kwargs["trace_id"] is None
    assert call.kwargs["conversation_id"] == result["conversation_id"]


@pytest.mark.asyncio
async def test_ask_peer_maps_failures() -> None:
    match = _match("hr", "hr.people")
    endpoint = _endpoint([match], {"hr": RoostAgentConfig(capabilities=["hr.people"])})
    toolkit = PeerToolkit(endpoint)
    cases = [
        (GrantDenied("hr"), {"status": "unavailable"}),
        (Undeliverable(), {"status": "unavailable"}),
        (
            RoostFailure(FailureInfo(code=FailureCode.POLICY, detail="not available")),
            {"status": "unavailable"},
        ),
        (
            RoostFailure(FailureInfo(code=FailureCode.TIMEOUT, detail="query timed out")),
            {"status": "failed", "code": "TIMEOUT"},
        ),
    ]

    for failure, expected in cases:
        endpoint.query.side_effect = failure
        assert await toolkit.ask_peer("hr", "q") == expected


@pytest.mark.asyncio
async def test_empty_allowed_peers_allows_nothing() -> None:
    match = _match("hr", "hr.people")
    endpoint = _endpoint([match], {"hr": RoostAgentConfig(capabilities=["hr.people"])})
    toolkit = PeerToolkit(endpoint, allowed_peers=[])

    assert await toolkit.find_peers("hr") == []
    assert await toolkit.ask_peer("hr", "q") == {"status": "unavailable"}
    endpoint.registry.find_capability.assert_not_called()
    endpoint.query.assert_not_awaited()
