"""PermissionContext survives the Roost JSON codec (FEAT-1009 M2)."""

from __future__ import annotations

import json

from parrot.auth.permission import PermissionContext, UserSession
from parrot.roost.codec import JsonEnvelopeCodec
from parrot.roost.messages import AgentAddress, LocalEnvelope, RoostMessage
from parrot.roost.performatives import InteractionProtocol, Performative


def _msg(pctx: object) -> RoostMessage:
    return RoostMessage(
        performative=Performative.QUERY,
        protocol=InteractionProtocol.QUERY,
        conversation_id="conversation-1",
        envelope=LocalEnvelope(correlation_id="conversation-1", caller="agent-a"),
        sender=AgentAddress(name="agent-a"),
        receivers=[AgentAddress(name="agent-b")],
        content="who earns the most?",
        permission_context=pctx,
    )


def test_codec_roundtrips_permission_context() -> None:
    session = UserSession(
        user_id="u-1",
        tenant_id="t-1",
        roles=frozenset({"hr_admin", "a"}),
        metadata={"groups": ["hr"], "programs": ["p1"]},
    )
    codec = JsonEnvelopeCodec()
    decoded = codec.decode(codec.encode(_msg(PermissionContext(session=session, channel="api"))))

    assert isinstance(decoded.permission_context, PermissionContext)
    assert decoded.permission_context.user_id == "u-1"
    assert decoded.permission_context.tenant_id == "t-1"
    assert decoded.permission_context.roles == frozenset({"hr_admin", "a"})
    assert decoded.permission_context.session.metadata == {"groups": ["hr"], "programs": ["p1"]}
    assert decoded.permission_context.channel == "api"


def test_codec_malformed_identity_decodes_to_none() -> None:
    codec = JsonEnvelopeCodec()
    payload = json.loads(codec.encode(_msg(None)))
    payload["message"]["permission_context"] = {"__pctx__": 1, "tenant_id": "t-1", "roles": []}

    decoded = codec.decode(json.dumps(payload).encode())

    assert decoded.permission_context is None
