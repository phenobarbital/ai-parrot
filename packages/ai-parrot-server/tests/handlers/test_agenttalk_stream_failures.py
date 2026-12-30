"""FEAT-973 — AgentTalk stream failure contract (public errors, terminal shapes, disconnects)."""

from __future__ import annotations

import asyncio
import json
from typing import Any, AsyncIterator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from parrot.exceptions import PublicAgentError
from parrot.memory.hydration import SessionDeletedError
from parrot.models.responses import AIMessage

from ..test_agenttalk_resume_unit import _FakeAgentTalk, _authorized_request, _make_suspended, _mock_interaction
from ..conftest import host_method
from .test_agenttalk_sse_stream import (
    _Bot,
    _Recorder,
    _frames,
    _GatedTool,
    _message,
    _post_handler,
    _stream,
    agent_module,
)

_public_error = agent_module._public_error
AgentTalk = agent_module.AgentTalk


class _RaisingBot:
    """Streaming fake: one chunk, then raises ``self.error``."""

    def __init__(self, error: BaseException) -> None:
        self.error = error

    async def ask_stream(self, **kwargs: Any) -> AsyncIterator[str]:
        yield "partial"
        raise self.error


def _wrapped(outer: BaseException, inner: BaseException) -> BaseException:
    """Return ``outer`` with ``inner`` as its ``__cause__`` (as `raise outer from inner`)."""
    try:
        raise outer from inner
    except BaseException as exc:  # noqa: BLE001
        return exc


def _public(status: int = 409) -> PublicAgentError:
    return PublicAgentError("Document changed", code="doc_conflict", details={"rev": 3}, status=status)


def test_public_error_unserializable_details():
    err = PublicAgentError("m", code="c", details={"obj": object()})
    assert _public_error(err)["details"] == {}


def test_public_error_skips_typed_reply_errors():
    assert _public_error(_wrapped(SessionDeletedError("gone"), _public())) is None


async def test_sse_public_error_frame(monkeypatch):
    recorder = await _stream(monkeypatch, _RaisingBot(_public()), sse=True, client_message_id="t1")
    frames = _frames(recorder)
    assert frames[-1] == (
        "error",
        {"error": "Document changed", "code": "doc_conflict", "details": {"rev": 3}, "turn_id": "t1"},
    )
    assert "done" not in [event for event, _ in frames]


async def test_raw_public_error_trailer(monkeypatch):
    recorder = await _stream(monkeypatch, _RaisingBot(_public()))
    tail = recorder.body.rsplit(b"\n\x00", maxsplit=1)[1]
    assert json.loads(tail) == {"error": "Document changed", "code": "doc_conflict", "details": {"rev": 3}}


async def test_sse_wrapped_public_error_delivered(monkeypatch):
    err = _wrapped(RuntimeError("outer"), _public())
    recorder = await _stream(monkeypatch, _RaisingBot(err), sse=True, client_message_id="t1")
    assert _frames(recorder)[-1][1]["code"] == "doc_conflict"


async def test_sse_unexpected_error_unchanged(monkeypatch):
    recorder = await _stream(monkeypatch, _RaisingBot(ValueError("secret")), sse=True, client_message_id="t1")
    assert _frames(recorder)[-1] == ("error", {"error": "Internal streaming error", "turn_id": "t1"})
    assert b"secret" not in recorder.body


async def test_sse_typed_reply_error_wrapping_public_unchanged(monkeypatch):
    err = _wrapped(SessionDeletedError("gone"), _public())
    recorder = await _stream(monkeypatch, _RaisingBot(err), sse=True, client_message_id="t1")
    assert _frames(recorder)[-1] == ("error", {"error": "Internal streaming error", "turn_id": "t1"})
    assert b"Document changed" not in recorder.body


async def test_raw_success_terminal_shape(monkeypatch):
    recorder = await _stream(monkeypatch, _Bot(_message()))
    head, envelope = recorder.body.rsplit(b"\n\x00", maxsplit=1)
    assert json.loads(envelope)["output"] == "world"
    assert b"event:" not in recorder.body
    assert b'"done"' not in recorder.body
    assert recorder.eof is True


async def test_sse_success_terminal_shape(monkeypatch):
    recorder = await _stream(monkeypatch, _Bot(_message()), sse=True)
    events = [event for event, _ in _frames(recorder)]
    assert events.count("done") == 1 and "error" not in events and events[-1] == "done"


class _FallbackBot:
    """Yields partial text and the fallback AIMessage BaseBot builds for an ordinary model error."""

    async def ask_stream(self, **kwargs: Any) -> AsyncIterator[str | AIMessage]:
        yield "par"
        yield "tial"
        message = _message()
        message.finish_reason = "error"
        message.stop_reason = "error"
        yield message


async def test_sse_ordinary_model_error_keeps_fallback(monkeypatch):
    recorder = await _stream(monkeypatch, _FallbackBot(), sse=True)
    events = [event for event, _ in _frames(recorder)]
    assert events[-2:] == ["message", "done"]
    assert "error" not in events


# ── M3: non-streaming paths ────────────────────────────────────────────────


def _nonstream_handler(monkeypatch, error: BaseException):
    handler, bot = _post_handler(monkeypatch, {"query": "hello"})
    del handler.error  # use navigator's real BaseHandler — AC8
    bot.ask.side_effect = error
    return handler, bot


async def test_nonstream_public_error(monkeypatch):
    handler, _ = _nonstream_handler(monkeypatch, _public(409))
    response = await handler.post()
    assert response.status == 409
    assert json.loads(response.body) == {
        "message": "Document changed",
        "code": "doc_conflict",
        "details": {"rev": 3},
    }


@pytest.mark.parametrize("status", [422, 503])
async def test_nonstream_public_error_statuses(monkeypatch, status):
    handler, _ = _nonstream_handler(monkeypatch, _public(status))
    assert (await handler.post()).status == status


async def test_nonstream_public_error_wrapped(monkeypatch):
    handler, _ = _nonstream_handler(monkeypatch, _wrapped(RuntimeError("x"), _public(409)))
    assert (await handler.post()).status == 409


async def test_nonstream_unexpected_error_propagates(monkeypatch):
    err = ValueError("secret")
    handler, _ = _nonstream_handler(monkeypatch, err)
    with pytest.raises(ValueError) as excinfo:
        await handler.post()
    assert excinfo.value is err


async def test_nonstream_typed_reply_error_wins(monkeypatch):
    handler, _ = _nonstream_handler(monkeypatch, _wrapped(SessionDeletedError("gone"), _public(409)))
    try:
        response = await handler.post()
    except Exception as exc:  # navigator raises HTTPBadRequest for the SessionDeletedError branch
        assert b"Document changed" not in str(getattr(exc, "text", "")).encode()
        assert getattr(exc, "status", None) != 409
    else:
        assert response.status != 409
        assert b"Document changed" not in response.body


def _method_handler(monkeypatch, method):
    handler, bot = _post_handler(monkeypatch, {"query": "hello"})
    del handler.error
    host_method(bot, "run_job", method)
    return handler, bot


async def test_method_public_error(monkeypatch):
    async def run_job():
        raise _public(409)

    handler, bot = _method_handler(monkeypatch, run_job)
    response = await handler._execute_agent_method(bot, "run_job", {}, {}, False)
    assert response.status == 409
    assert json.loads(response.body)["code"] == "doc_conflict"


async def test_method_private_error_unchanged(monkeypatch):
    async def run_job():
        raise ValueError("x")

    handler, bot = _method_handler(monkeypatch, run_job)
    response = await handler._execute_agent_method(bot, "run_job", {}, {}, False)
    assert response.status == 500
    assert json.loads(response.body) == {"error": "Error calling method run_job: x"}


async def test_method_background_public_error_keeps_ack(monkeypatch):
    async def run_job():
        raise _public(409)

    handler, bot = _method_handler(monkeypatch, run_job)
    handler._background_ready = asyncio.get_running_loop().create_future()
    later = await handler._execute_agent_method(bot, "run_job", {}, {}, True)
    ack = handler._background_ready.result()
    assert ack.status == 200
    assert json.loads(ack.body) == {"message": "Request is being processed in the background."}
    assert later.status == 409  # only logged by _finish_background_request


class _PublicFakeAgentTalk(_FakeAgentTalk):
    json_response = AgentTalk.json_response
    _public_error_response = AgentTalk._public_error_response


async def _hitl(error: BaseException) -> Any:
    from parrot.human.models import InteractionResult, InteractionStatus, PromptState

    view = _PublicFakeAgentTalk()
    view.request = _authorized_request("test-agent")
    view.logger = MagicMock()
    agent = MagicMock()
    agent.name = "test-agent"
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=MagicMock(resume=AsyncMock(side_effect=error)))
    ctx.__aexit__ = AsyncMock(return_value=False)
    agent.session = MagicMock(return_value=ctx)
    manager = MagicMock()
    winner = InteractionResult(interaction_id="iid-1", status=InteractionStatus.COMPLETED)
    manager.get_result = AsyncMock(side_effect=[None, winner])
    manager._load_interaction = AsyncMock(return_value=_mock_interaction())
    manager.is_valid_respondent = AsyncMock(return_value=True)
    manager.receive_response = AsyncMock(return_value=PromptState.COMPLETED)
    manager._get_redis = AsyncMock(return_value=MagicMock())
    with patch("parrot.human.get_default_human_manager", return_value=manager), patch(
        "parrot.human.suspended_store.SuspendedExecutionStore"
    ) as store_cls:
        store = MagicMock()
        store.load = AsyncMock(return_value=_make_suspended())
        store.delete = AsyncMock(return_value=None)
        store_cls.return_value = store
        return await view._handle_hitl_resume(
            hitl_response={"turn_id": "iid-1", "value": "approved"},
            agent=agent,
            session_id="sess-1",
            user_id="user-1",
            request_session={"user_id": "user-1"},
        )


async def test_hitl_resume_public_error():
    response = await _hitl(_public(409))
    assert response.status == 409
    assert json.loads(response.body)["code"] == "doc_conflict"


async def test_hitl_resume_typed_branches_unchanged():
    from parrot.core.exceptions import HumanInteractionInterrupt
    from parrot.human.journal import HitlAuditUnavailable

    response = await _hitl(HitlAuditUnavailable("audit down"))
    assert response.status == 503
    with pytest.raises(HumanInteractionInterrupt):
        await _hitl(HumanInteractionInterrupt("again"))


async def test_hitl_resume_private_error_unchanged():
    response = await _hitl(ValueError("x"))
    assert response.status == 500
    assert json.loads(response.body) == {"status": "error", "message": "resume failed: x"}


async def test_voice_rest_public_error_passthrough():
    agent_voice = pytest.importorskip("parrot.handlers.agent_voice")
    handler = _PublicFakeAgentTalk()
    handler.logger = MagicMock()
    response = handler._public_error_response(_public(409))
    assert response.status == 409
    result = await agent_voice.AgentVoiceTalk._augment_with_audio(MagicMock(), response)
    assert result is response


# ── M4: finish the turn when the client disconnects ───────────────────────


class _GoneRecorder(_Recorder):
    """Response whose writes fail with ConnectionResetError from the second chunk write onward."""

    last: "_GoneRecorder | None" = None

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.attempts = 0  # every write/drain/write_eof attempt AFTER the failure
        self.failed = False
        self.chunk_writes = 0
        _GoneRecorder.last = self

    async def write(self, data: bytes) -> None:
        if self.failed:
            self.attempts += 1
            raise ConnectionResetError("client gone")
        if data.startswith(b"event: chunk\n"):
            self.chunk_writes += 1
            if self.chunk_writes == 2:
                self.failed = True
                raise ConnectionResetError("client gone")
        await super().write(data)

    async def drain(self) -> None:
        if self.failed:
            self.attempts += 1

    async def write_eof(self) -> None:
        if self.failed:
            self.attempts += 1
        await super().write_eof()


class _CountingBot(_Bot):
    """_Bot that records whether its stream was read to the end."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.finished = False

    async def ask_stream(self, **kwargs):
        async for item in super().ask_stream(**kwargs):
            yield item
        self.finished = True


def _opted_in(bot):
    bot.finish_turn_on_disconnect = True
    return bot


async def test_disconnect_default_abandons_turn(monkeypatch):
    bot = _CountingBot(_message())
    await _stream(monkeypatch, bot, response_factory=_GoneRecorder, sse=True)
    assert bot.finished is False


async def test_disconnect_opt_in_finishes_turn(monkeypatch):
    bot = _opted_in(_CountingBot(_message()))
    await _stream(monkeypatch, bot, response_factory=_GoneRecorder, sse=True)
    assert bot.finished is True


async def test_disconnect_opt_in_writes_nothing_more(monkeypatch):
    bot = _opted_in(_CountingBot(_message()))
    recorder = await _stream(monkeypatch, bot, response_factory=_GoneRecorder, sse=True)
    assert recorder.attempts == 0
    assert recorder.eof is False
    events = [event for event, _ in _frames(recorder)]
    assert not {"message", "done", "error"} & set(events)


class _GoneToolBot:
    """Two chunks (the second write fails), then a tool call, then an idle gap, then the final message."""

    def __init__(self, gate: asyncio.Event) -> None:
        self.gate = gate
        self.finished = False
        self.finish_turn_on_disconnect = True

    async def ask_stream(self, **kwargs: Any):
        yield "one"
        yield "two"
        tool = _GatedTool(name="gated")
        tool.gate = self.gate
        await tool.execute()
        await asyncio.sleep(0.1)
        yield _message()
        self.finished = True


async def test_disconnect_opt_in_tool_events_detached(monkeypatch):
    monkeypatch.setattr(agent_module, "KEEPALIVE_SECONDS", 0.01)
    gate = asyncio.Event()
    gate.set()
    bot = _GoneToolBot(gate)
    recorder = await _stream(monkeypatch, bot, response_factory=_GoneRecorder, sse=True)
    assert bot.finished is True
    assert recorder.attempts == 0
    assert b": keep-alive" not in recorder.body
    assert not [event for event, _ in _frames(recorder) if event == "tool_event"]


class _FailingAfterGoneBot:
    finish_turn_on_disconnect = True

    async def ask_stream(self, **kwargs: Any):
        yield "one"
        yield "two"
        raise RuntimeError("agent died after the client left")


async def test_disconnect_opt_in_agent_failure_is_logged(monkeypatch):
    logger = MagicMock()
    recorder = await _stream(
        monkeypatch, _FailingAfterGoneBot(), response_factory=_GoneRecorder, logger=logger, sse=True
    )
    assert recorder.attempts == 0
    logger.error.assert_called()
    assert "error" not in [event for event, _ in _frames(recorder)]


async def test_disconnect_opt_in_cancels_deferred_suggestions(monkeypatch):
    bot = _opted_in(_CountingBot(_message(), suggestions=True))
    recorder = await _stream(
        monkeypatch, bot, response_factory=_GoneRecorder, sse=True, suggestions_trailer=True
    )
    assert bot.message._suggestions_task.done() is True
    assert "suggestions" not in [event for event, _ in _frames(recorder)]


class _BrokenRecorder(_Recorder):
    """Second chunk write raises RuntimeError (not a connection error)."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.chunk_writes = 0

    async def write(self, data: bytes) -> None:
        if data.startswith(b"event: chunk\n"):
            self.chunk_writes += 1
            if self.chunk_writes == 2:
                raise RuntimeError("not a disconnect")
        await super().write(data)


async def test_disconnect_non_connection_error_propagates(monkeypatch):
    bot = _opted_in(_CountingBot(_message()))
    recorder = await _stream(monkeypatch, bot, response_factory=_BrokenRecorder, sse=True, client_message_id="t1")
    assert bot.finished is False
    assert _frames(recorder)[-1] == ("error", {"error": "Internal streaming error", "turn_id": "t1"})
