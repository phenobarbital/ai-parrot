"""peer_toolkit_factory — the OntologyAgent "Roost" factory (FEAT-1009 M6)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from parrot.knowledge.ontology.guarded_tools import PolicyGuardedTool, SourceUnavailable, ToolBuildRequest
from parrot.knowledge.ontology.peer_tools import peer_toolkit_factory
from parrot.knowledge.ontology.policy import GraphPolicy
from parrot.knowledge.ontology.principal import Principal
from parrot.knowledge.ontology.schema import AuthorizationRule, AuthorizationSpec
from parrot.roost.peers import PeerToolkit


def _policy(operation_id: str, scope: dict[str, list[str]] | None = None) -> GraphPolicy:
    """Build one valid graph policy for factory tests."""
    return GraphPolicy(
        policy_id=f"policy-{operation_id}",
        operation_id=operation_id,
        revision=1,
        enabled=True,
        knowledge_ids=[],
        authorization=AuthorizationSpec(rules=[AuthorizationRule(rule="target_is_self", role=None)]),
        scope=scope or {},
        max_rows=10,
    )


def _request(*policies: GraphPolicy) -> ToolBuildRequest:
    """Build a ToolBuildRequest containing the given policies."""
    principal = Principal(user_id="reader", tenant_id="tenant", roles=[], entity_key=None)
    return ToolBuildRequest(principal=principal, policies={p.operation_id: p for p in policies}, local_managers=[])


@pytest.mark.asyncio
async def test_factory_scope_union() -> None:
    """Factory unions scope['peers'] across granting policies and yields empty tuple without peers scope."""
    endpoint = SimpleNamespace(registry=object())
    factory = peer_toolkit_factory(lambda: endpoint, timeout=15.0)

    req_union = _request(
        _policy("op_hr", {"peers": ["hr.*"]}),
        _policy("op_workday", {"peers": ["workday-agent", "hr.*"]}),
        _policy("op_no_peers", {"departments": ["engineering"]}),
    )
    toolkit = await factory(req_union)
    assert isinstance(toolkit, PeerToolkit)
    assert toolkit._endpoint is endpoint
    assert toolkit._allowed_peers == ("hr.*", "workday-agent")
    assert toolkit._timeout == 15.0

    toolkit_second = await factory(req_union)
    assert toolkit_second is not toolkit
    assert toolkit_second._endpoint is endpoint

    req_empty = _request(_policy("op_no_peers_only", {"departments": ["engineering"]}))
    empty_toolkit = await factory(req_empty)
    assert isinstance(empty_toolkit, PeerToolkit)
    assert empty_toolkit._allowed_peers == ()


@pytest.mark.asyncio
async def test_factory_source_unavailable() -> None:
    """Missing endpoint or missing registry raises SourceUnavailable, re-checked on every turn."""
    holder: dict[str, object | None] = {"endpoint": None}
    factory = peer_toolkit_factory(lambda: holder["endpoint"])
    req = _request(_policy("op_hr", {"peers": ["hr.*"]}))

    with pytest.raises(SourceUnavailable, match="peer consultation is not available"):
        await factory(req)

    holder["endpoint"] = SimpleNamespace(registry=None)
    with pytest.raises(SourceUnavailable, match="peer consultation is not available"):
        await factory(req)

    holder["endpoint"] = SimpleNamespace(registry=object())
    toolkit = await factory(req)
    assert isinstance(toolkit, PeerToolkit)
    assert toolkit._allowed_peers == ("hr.*",)


@pytest.mark.asyncio
async def test_factory_tools_pass_the_guarded_tool_gate() -> None:
    """Every tool exposed by the produced PeerToolkit passes PolicyGuardedTool's read-only/local gate."""
    endpoint = SimpleNamespace(registry=object())
    factory = peer_toolkit_factory(lambda: endpoint)
    toolkit = await factory(_request(_policy("op_hr", {"peers": ["hr.*"]})))

    tools = toolkit.get_tools()
    assert tools
    wrapped = [PolicyGuardedTool(tool) for tool in tools]
    wrapped_methods = {getattr(tool, "_method_name", tool.name) for tool in wrapped}
    assert wrapped_methods == {"find_peers", "ask_peer"}
