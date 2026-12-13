"""A failed HITL audit write must stop a Gemini Live turn (FEAT-951)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from parrot.clients.google.live import LiveToolAdapter
from parrot.human.journal import HitlAuditUnavailable


@pytest.mark.asyncio
async def test_live_adapter_does_not_report_audit_failure_to_the_model() -> None:
    """The adapter raises instead of building an error FunctionResponse."""
    adapter = LiveToolAdapter.__new__(LiveToolAdapter)
    adapter.logger = None
    adapter.tool_map = {"ask_human": AsyncMock(side_effect=HitlAuditUnavailable("down"))}
    call = SimpleNamespace(name="ask_human", id="call-1", args={})

    with pytest.raises(HitlAuditUnavailable):
        await adapter.execute_tool(call)
