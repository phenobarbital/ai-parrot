"""A failed HITL audit write must stop a Nova Sonic turn (FEAT-951)."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

import pytest

from parrot.clients.amazon.nova.audio import NovaAudio, _raise_audit_failure
from parrot.human.journal import HitlAuditUnavailable
from parrot.models.voice import LiveCompletionUsage, LiveToolCall


def _client() -> NovaAudio:
    """Build a Nova audio mixin whose tool execution cannot write evidence."""
    client = NovaAudio.__new__(NovaAudio)
    client._execute_tool_full = AsyncMock(side_effect=HitlAuditUnavailable("down"))
    client._send_tool_result = AsyncMock()
    return client


@pytest.mark.asyncio
async def test_admitted_call_raises_and_sends_no_result() -> None:
    """The per-call coordinator path raises instead of replying to the model."""
    client = _client()

    with pytest.raises(HitlAuditUnavailable):
        await client._execute_and_deliver_tool(
            LiveToolCall(id="call-1", name="ask_human", arguments={}),
            "{}",
            stream=object(),
            prompt_name="prompt",
            write_lock=asyncio.Lock(),
            session_id="session",
            turn_id="turn",
            user_id="user",
            permission_context=None,
        )

    client._send_tool_result.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("parallel", [False, True])
async def test_queued_calls_raise_the_audit_error_itself(parallel: bool) -> None:
    """Sequential and parallel flushes surface the same exception type."""
    client = _client()
    pending = [(LiveToolCall(id=f"call-{index}", name="ask_human", arguments={}), "{}") for index in (1, 2)]

    with pytest.raises(HitlAuditUnavailable):
        await client._flush_pending_tools(
            object(), "prompt", pending, [], LiveCompletionUsage(), "session", "turn", "user", parallel
        )

    client._send_tool_result.assert_not_awaited()


def test_reaped_tasks_cannot_hide_an_audit_failure() -> None:
    """Results collected during teardown re-raise only the audit failure."""
    _raise_audit_failure([None, asyncio.CancelledError(), RuntimeError("unrelated")])

    with pytest.raises(HitlAuditUnavailable):
        _raise_audit_failure([None, HitlAuditUnavailable("down")])
