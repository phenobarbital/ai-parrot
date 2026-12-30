"""FEAT-975 M3 — a client cannot set persist_turn through AgentTalk or ChatHandler."""
from __future__ import annotations

import logging
from unittest.mock import AsyncMock

import pytest

from parrot.handlers.chat import ChatHandler

from .test_agenttalk_sse_stream import _post_handler
from .test_dataset_context_profiles import _pandas_agent, _post_talk
from .test_request_tenant_binding import _authorized_handler, _unwrap

VALUES = pytest.mark.parametrize("value", [False, None], ids=["false", "null"])


@pytest.mark.parametrize("path", ["sync", "stream", "custom"])
@VALUES
async def test_chat_handler_drops_client_persist_turn(path, value, monkeypatch, caplog):
    """Key presence, not value: ``false`` and ``null`` are both dropped and logged."""
    handler, bot, request = _authorized_handler(method_name="custom" if path == "custom" else None)
    body = {"query": "hello", "persist_turn": value}
    if path == "stream":
        body["stream"] = True

        class _StreamResponse:
            status = 200

            def __init__(self, **kwargs) -> None:
                self.kwargs = kwargs

            async def prepare(self, request) -> None:
                return None

            async def write(self, data: bytes) -> None:
                return None

            async def write_eof(self) -> None:
                return None

        monkeypatch.setattr("parrot.handlers.chat.web.StreamResponse", _StreamResponse)
    request.json = AsyncMock(return_value=body)
    with caplog.at_level(logging.WARNING):
        response = await _unwrap(ChatHandler.post)(handler)
    assert response.status == 200
    recorded = {"sync": bot.ask_calls, "stream": bot.stream_calls, "custom": bot.custom_calls}[path]
    assert recorded, "the bot was reached"
    assert "persist_turn" not in recorded[-1]
    assert "Ignoring client-supplied 'persist_turn'" in caplog.text


@VALUES
async def test_agenttalk_drops_client_persist_turn(monkeypatch, value):
    agent = _pandas_agent()
    talk = _post_talk(monkeypatch)
    talk._user_objects_handler.configure_dataset_manager = AsyncMock(return_value=None)

    await talk._post_with_agent(
        agent,
        data={"query": "q", "persist_turn": value},
        attachments={},
        qs={},
        method_name=None,
        user_id="user-1",
        user_session="session-1",
        request_session={},
        is_user_bot=True,
    )

    assert "persist_turn" not in agent.ask.await_args.kwargs
    messages = [call.args[0] for call in talk.logger.warning.call_args_list]
    assert any("Ignoring client-supplied 'persist_turn'" in m for m in messages)


@VALUES
async def test_agenttalk_stream_drops_client_persist_turn(monkeypatch, value):
    handler, bot = _post_handler(
        monkeypatch, {"query": "q", "stream": True, "persist_turn": value}, accept="text/event-stream"
    )
    await handler.post()
    assert len(bot.calls) == 1
    assert "persist_turn" not in bot.calls[-1]
    messages = [call.args[0] for call in handler.logger.warning.call_args_list]
    assert any("Ignoring client-supplied 'persist_turn'" in m for m in messages)
