"""Artifact toolkits must file artifacts under the request's user and session (issue:a515a5fcdc50)."""

from __future__ import annotations

from typing import Any, Optional
from unittest.mock import MagicMock

import pytest

from parrot.bots.base import BaseBot
from parrot.memory import InMemoryConversation
from parrot.observability.context import current_session_id, current_user_id
from parrot.tools.infographic_toolkit import InfographicToolkit
from parrot.tools.interactive_toolkit import InteractiveToolkit

from tests.unit.bots.test_bind_after_defaulting import _StubClient

TOOLKITS = (InfographicToolkit, InteractiveToolkit)


class _ScopeClient(_StubClient):
    """Record the scope each toolkit resolves while the bot's turn is running."""

    bot: Any = None
    seen: Optional[list] = None

    async def ask(self, prompt: str, model: Optional[str] = None, **kwargs: Any):
        self.seen = [toolkit._resolve_scope(MagicMock(), self.bot) for toolkit in TOOLKITS]
        return await super().ask(prompt, model=model, **kwargs)


async def test_scope_is_the_asking_user_and_session():
    client = _ScopeClient()
    bot = BaseBot(name="scope-probe", agent_id="scope_probe", llm=client, conversation_memory=InMemoryConversation())
    await bot.configure()
    client.bot = bot

    await bot.ask("chart it", user_id="user-7", session_id="sess-9", use_vector_context=False)

    assert client.seen == [("user-7", "scope_probe", "sess-9")] * len(TOOLKITS)


@pytest.mark.parametrize("toolkit", TOOLKITS)
def test_scope_without_a_request_keeps_the_fallbacks(toolkit):
    assert current_user_id.get() is None and current_session_id.get() is None
    bot = MagicMock(spec=["agent_id"])
    bot.agent_id = "analyst"
    assert toolkit._resolve_scope(MagicMock(), bot) == ("_anon", "analyst", "_anon")
