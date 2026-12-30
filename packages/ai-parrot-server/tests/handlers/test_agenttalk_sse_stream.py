"""FEAT-952 — Server-Sent Events framing of the AgentTalk stream."""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import socket
import types
import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any, AsyncIterator
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiohttp import web
from aiohttp.base_protocol import BaseProtocol
from aiohttp.test_utils import make_mocked_request
from navigator_auth.conf import AUTH_MECHANISM_KEY, AUTH_SESSION_OBJECT
from navigator_session.conf import SESSION_OBJECT

from parrot.handlers.navigator_access import authorize_protected_action
from parrot.models.basic import CompletionUsage
from parrot.models.responses import AIMessage
from parrot.tools.abstract import AbstractTool, ToolResult

agent_module = pytest.importorskip("parrot.handlers.agent")
AgentTalk = agent_module.AgentTalk
_sse_frame = agent_module._sse_frame


class _Recorder:
    """Fake StreamResponse recording headers and every write."""

    def __init__(self, **kwargs: Any) -> None:
        self.headers = kwargs["headers"]
        self.writes: list[bytes] = []
        self.eof = False

    async def prepare(self, request: Any) -> None:
        """Record no state for stream preparation."""

    async def write(self, data: bytes) -> None:
        """Record one complete stream write."""
        self.writes.append(data)

    async def drain(self) -> None:
        """Satisfy the StreamResponse drain interface."""

    async def write_eof(self) -> None:
        """Record the response close."""
        self.eof = True

    def force_close(self) -> None:
        """Match response retirement on a failed or cancelled stream."""

    @property
    def body(self) -> bytes:
        """Return every recorded write in wire order."""
        return b"".join(self.writes)


def _frames(recorder: _Recorder) -> list[tuple[str, dict[str, Any]]]:
    """Parse SSE frames and assert the two-line framing grammar (AC7)."""
    frames = recorder.body.split(b"\n\n")
    assert frames.pop() == b""
    parsed: list[tuple[str, dict[str, Any]]] = []
    for frame in frames:
        if frame.startswith(b":"):
            continue
        lines = frame.split(b"\n")
        assert len(lines) == 2
        assert lines[0].startswith(b"event: ")
        assert lines[1].startswith(b"data: ")
        parsed.append((lines[0][7:].decode("utf-8"), json.loads(lines[1][6:])))
    return parsed


def _message(data: Any = None) -> AIMessage:
    """Build the final AI message used by the streaming fakes."""
    return AIMessage(
        data=data,
        input="hello",
        output="world",
        response="world",
        model="test-model",
        provider="test-provider",
        usage=CompletionUsage(prompt_tokens=1, completion_tokens=2),
        turn_id="turn-1",
    )


class _Suggestion:
    """Minimal suggestion exposing the response model serialization contract."""

    def model_dump(self, *, mode: str) -> dict[str, str]:
        """Return the JSON-ready follow-up chip payload."""
        assert mode == "json"
        return {"label": "Follow up", "prompt": "follow up"}


class _Bot:
    """Streaming fake yielding two chunks and an AIMessage."""

    def __init__(self, message: AIMessage, *, suggestions: bool = False) -> None:
        self.calls: list[dict[str, Any]] = []
        self.message = message
        self.suggestions = suggestions
        self.suggestion_timeout_s = 0.0

    async def ask_stream(self, **kwargs: Any) -> AsyncIterator[str | AIMessage]:
        """Record stream arguments and yield the configured stream."""
        self.calls.append(kwargs)
        yield "Hel"
        yield "lo\nworld"
        if self.suggestions:
            if kwargs["defer_suggestions"]:

                async def add_suggestions() -> AIMessage:
                    self.message.suggestions = [_Suggestion()]
                    return self.message

                self.message._suggestions_task = asyncio.create_task(add_suggestions())
            else:
                self.message.suggestions = [_Suggestion()]
        yield self.message


class _FailureBot:
    """Streaming fake that fails after emitting one text chunk."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def ask_stream(self, **kwargs: Any) -> AsyncIterator[str]:
        """Record stream arguments then fail with a private detail."""
        self.calls.append(kwargs)
        yield "partial"
        raise RuntimeError("secret detail")


async def _stream(
    monkeypatch: pytest.MonkeyPatch, bot: Any, *, response_factory: Any = _Recorder, logger: Any = None, **kwargs: Any
) -> _Recorder:
    """Drive AgentTalk._handle_stream_response on a minimal handler."""
    monkeypatch.setattr(agent_module.web, "StreamResponse", response_factory)
    handler = SimpleNamespace(
        request=SimpleNamespace(app={}),
        logger=logger if logger is not None else MagicMock(),
        _maybe_start_avatar_speaker=AsyncMock(return_value=None),
    )
    handler._write_suggestions_trailer = types.MethodType(AgentTalk._write_suggestions_trailer, handler)
    handler._cancel_suggestions_task = AgentTalk._cancel_suggestions_task
    for name in ("_write_auth_required_trailer", "_turn_auth_requirement", "_retry_safe"):
        setattr(handler, name, types.MethodType(getattr(AgentTalk, name), handler))
    params: dict[str, Any] = {
        "bot": bot,
        "query": "hello",
        "session_id": "s1",
        "user_id": "u1",
        "search_type": "similarity",
        "return_sources": True,
        "use_vector_context": True,
        "use_conversation_history": True,
        "output_mode": agent_module.OutputMode.DEFAULT,
        "format_kwargs": {},
        "llm": None,
        "agent_name": "agent-1",
    }
    params.update(kwargs)
    response = await AgentTalk._handle_stream_response(handler, **params)
    assert isinstance(response, _Recorder)
    return response


def test_sse_frame_shape() -> None:
    """A newline inside chunk text remains inside one JSON data line."""
    frame = _sse_frame("chunk", {"text": "a\nb"})
    lines = frame[:-2].split(b"\n")
    assert lines[0] == b"event: chunk"
    assert lines[1].startswith(b"data: ")
    assert json.loads(lines[1][6:]) == {"text": "a\nb"}
    assert frame.endswith(b"\n\n")


class _Grants:
    """PDP double: allows only the named resources, per action."""

    def __init__(self, grants: dict[str, set[str]]) -> None:
        self.grants = grants

    def check_access(self, ctx: Any, resource_type: Any, resource_name: str, action: str) -> SimpleNamespace:
        """Decide one resource; anything not granted is denied."""
        return SimpleNamespace(allowed=resource_name in self.grants.get(action, set()))


def _authorized_request(agent_name: str, tools: tuple[str, ...] = (), **kwargs: Any) -> Any:
    """A server request with a validated cookie session, tenant membership and per-resource grants."""
    app = web.Application()
    app["abac"] = SimpleNamespace(evaluator=_Grants({"agent:chat": {agent_name}, "tool:execute": set(tools)}))
    request = make_mocked_request(kwargs.pop("method", "POST"), "/api/v1/agents/chat", app=app, **kwargs)
    request["authenticated"] = True
    request[AUTH_MECHANISM_KEY] = "cookie"
    request[SESSION_OBJECT] = {
        "user_id": "user-1",
        AUTH_SESSION_OBJECT: {"user_id": "user-1", "username": "user-1", "programs": ["acme"]},
    }
    return request


def _post_handler(monkeypatch: pytest.MonkeyPatch, payload: dict[str, Any], accept: str = "") -> tuple[Any, Any]:
    """Use the real post/request/stream chain with offline session and identity seams."""
    bot = _Bot(_message())
    bot.name = "offline"
    bot.tool_manager = MagicMock()
    bot.enable_tools = False
    bot.ask = AsyncMock(return_value=bot.message)

    @asynccontextmanager
    async def session(**kwargs: Any) -> AsyncIterator[_Bot]:
        yield bot

    bot.session = session
    handler = AgentTalk.__new__(AgentTalk)
    handler._request = _authorized_request("offline", headers={"Accept": accept}, match_info={"agent_id": "offline"})
    handler.logger = MagicMock()
    handler.query_parameters = lambda request: {}

    async def check_access(agent_id: str, action: str = "agent:chat") -> None:
        """Authorize the resolved agent and bind the context to this request; denials propagate."""
        handler._request["permission_context"] = await authorize_protected_action(
            handler._request, action=action, resource_name=agent_id
        )

    handler._check_pbac_agent_access = check_access
    handler.handle_upload = AsyncMock(return_value=({}, dict(payload)))
    handler._get_user_session = AsyncMock(return_value=("u1", "s1"))
    handler._resolve_bot = AsyncMock(return_value=(bot, True))
    handler._get_output_format = lambda *args: "json"
    handler._persist_attachments = AsyncMock(return_value={})
    handler._maybe_start_avatar_speaker = AsyncMock(return_value=None)
    handler._speak_text_to_avatar = AsyncMock()
    handler._format_response = MagicMock(return_value=agent_module.web.json_response({"ok": True}))
    handler._handle_hitl_resume = AsyncMock(return_value=agent_module.web.json_response({"resumed": True}))
    handler.error = lambda message, status: agent_module.web.json_response({"error": message}, status=status)
    monkeypatch.setattr(agent_module, "resolve_request_tenant", AsyncMock(return_value=None))
    monkeypatch.setattr(agent_module.web, "StreamResponse", _Recorder)
    return handler, bot


@pytest.mark.parametrize(
    ("selector", "accept", "expected"),
    [
        ("sSe", "", "sse"),
        (None, "text/event-stream", "sse"),
        ("chunked", "text/event-stream", "chunked-aimessage"),
        (None, "application/json", "chunked-aimessage"),
    ],
)
async def test_post_wires_stream_framing_and_strips_internal_kwargs(monkeypatch, selector, accept, expected) -> None:
    """Removing the post selector/wiring/pop operations must break this test."""
    payload = {"query": "hello", "stream": True, "sse": "untrusted"}
    if selector is not None:
        payload["stream_format"] = selector
    handler, bot = _post_handler(monkeypatch, payload, accept)
    response = await handler.post()
    assert response.headers["X-Parrot-Stream"] == expected
    assert len(bot.calls) == 1
    assert not {"sse", "stream_format", "stream"}.intersection(bot.calls[0])
    bot.ask.assert_not_awaited()


@pytest.mark.parametrize(
    "extra",
    [
        {},
        {"stream": True},
        {"output_mode": "infographic", "stream": True},
        {"output_mode": "interactive", "stream": True},
        {"hitl_response": {"turn_id": "t"}},
    ],
)
async def test_post_rejects_invalid_selector_before_bot_execution(monkeypatch, extra) -> None:
    """Invalid framing is HTTP 400 even on branches that do not stream."""
    handler, bot = _post_handler(monkeypatch, {"query": "hello", "stream_format": "invalid", **extra})
    response = await handler.post()
    assert response.status == 400
    assert bot.calls == []
    bot.ask.assert_not_awaited()
    handler._handle_hitl_resume.assert_not_awaited()


@pytest.mark.parametrize(
    "extra",
    [
        {},
        {"stream": False},
        {"stream": True, "output_mode": "infographic"},
        {"stream": True, "output_mode": "interactive"},
    ],
)
async def test_post_nonstream_branches_strip_framing_kwargs(monkeypatch, extra) -> None:
    """Valid framing leaves JSON and forced-JSON branches on ask, with clean kwargs."""
    handler, bot = _post_handler(monkeypatch, {"query": "hello", "stream_format": "sse", "sse": True, **extra})
    response = await handler.post()
    assert response.status == 200
    assert bot.calls == []
    bot.ask.assert_awaited_once()
    assert not {"sse", "stream_format", "stream"}.intersection(bot.ask.call_args.kwargs)


async def test_post_denied_agent_never_reaches_the_bot(monkeypatch) -> None:
    """The fixture's access double denies an agent without a grant, and binds the context otherwise."""
    handler, bot = _post_handler(monkeypatch, {"query": "hello"})
    await handler.post()
    assert handler._request["permission_context"].tenant_id == "acme"

    handler, bot = _post_handler(monkeypatch, {"query": "hello"})
    handler._request.app["abac"].evaluator.grants.clear()
    with pytest.raises(web.HTTPForbidden):
        await handler.post()
    assert bot.calls == []
    bot.ask.assert_not_awaited()


async def test_post_valid_selector_preserves_hitl_resume(monkeypatch) -> None:
    """A valid SSE selection never converts HITL resume into a stream."""
    handler, bot = _post_handler(
        monkeypatch, {"query": "hello", "stream": True, "stream_format": "sse", "hitl_response": {"turn_id": "t"}}
    )
    response = await handler.post()
    assert response.status == 200
    handler._handle_hitl_resume.assert_awaited_once()
    bot.ask.assert_not_awaited()
    assert bot.calls == []


@pytest.mark.parametrize("sse", [False, True])
async def test_original_error_logged_before_failed_delivery(monkeypatch: pytest.MonkeyPatch, sse: bool) -> None:
    """Broken error and EOF writes cannot erase the original stream traceback."""
    logger = MagicMock()

    class BrokenResponse(_Recorder):
        """Fail only while delivering the terminal failure and EOF."""

        async def write(self, data: bytes) -> None:
            if b"Internal streaming error" in data:
                assert logger.error.call_count == 1
                raise ConnectionResetError("closed during error delivery")
            await super().write(data)

        async def write_eof(self) -> None:
            raise ConnectionResetError("closed during EOF")

    await _stream(monkeypatch, _FailureBot(), sse=sse, response_factory=BrokenResponse, logger=logger)
    assert str(logger.error.call_args.args[-1]) == "secret detail"
    assert logger.error.call_args.kwargs["exc_info"] is True
    assert logger.warning.call_count == 2


@pytest.mark.parametrize("suggestions_trailer", [False, True])
async def test_sse_headers(monkeypatch: pytest.MonkeyPatch, suggestions_trailer: bool) -> None:
    """SSE replaces the chunked headers regardless of trailer selection."""
    recorder = await _stream(monkeypatch, _Bot(_message()), sse=True, suggestions_trailer=suggestions_trailer)
    assert recorder.headers["Content-Type"] == "text/event-stream"
    assert recorder.headers["X-Parrot-Stream"] == "sse"
    assert "Transfer-Encoding" not in recorder.headers


async def test_sse_frame_order_and_parity(monkeypatch: pytest.MonkeyPatch) -> None:
    """SSE chunks and message preserve the existing stream's payloads and ordering."""
    sse_recorder = await _stream(monkeypatch, _Bot(_message()), sse=True)
    chunked_recorder = await _stream(monkeypatch, _Bot(_message()), sse=False)

    frames = _frames(sse_recorder)
    assert [event for event, _ in frames] == ["chunk", "chunk", "message", "done"]
    assert [data for event, data in frames if event == "chunk"] == [{"text": "Hel"}, {"text": "lo\nworld"}]

    sse_message = frames[2][1]
    chunked_message = json.loads(chunked_recorder.body.split(b"\n\x00", maxsplit=1)[1])
    sse_message["metadata"].pop("response_time")
    chunked_message["metadata"].pop("response_time")
    assert sse_message == chunked_message


async def test_sse_auth_required_frame() -> None:
    """The auth trailer keeps its payload when represented as an SSE frame."""
    handler = object.__new__(AgentTalk)
    handler.logger = MagicMock()
    payload = SimpleNamespace(model_dump=lambda *, mode: {"provider": "test"})
    handler._turn_auth_requirement = lambda message: (payload, True)
    message = SimpleNamespace(turn_id="turn-auth", tool_calls=[])
    chunked = _Recorder(headers={})
    sse = _Recorder(headers={})

    await handler._write_auth_required_trailer(chunked, message)
    await handler._write_auth_required_trailer(sse, message, sse=True)

    assert _frames(sse) == [("auth_required", json.loads(chunked.writes[0][2:]))]


async def test_sse_suggestions_frame(monkeypatch: pytest.MonkeyPatch) -> None:
    """Suggestions move from the message envelope into an opt-in trailer frame."""
    trailer_recorder = await _stream(
        monkeypatch, _Bot(_message(), suggestions=True), sse=True, suggestions_trailer=True
    )
    inline_recorder = await _stream(
        monkeypatch, _Bot(_message(), suggestions=True), sse=True, suggestions_trailer=False
    )

    trailer_frames = _frames(trailer_recorder)
    inline_frames = _frames(inline_recorder)
    assert [event for event, _ in trailer_frames] == ["chunk", "chunk", "message", "suggestions", "done"]
    assert trailer_frames[3][1]["suggestions"] == [{"label": "Follow up", "prompt": "follow up"}]
    assert "suggestions" not in trailer_frames[2][1]
    assert "suggestions" in inline_frames[2][1]
    assert "suggestions" not in [event for event, _ in inline_frames]


async def test_sse_error_frame_is_generic(monkeypatch: pytest.MonkeyPatch) -> None:
    """SSE errors hide the exception detail and terminate without a done frame."""
    recorder = await _stream(monkeypatch, _FailureBot(), sse=True, client_message_id="turn-error")
    frames = _frames(recorder)
    assert frames[-1] == ("error", {"error": "Internal streaming error", "turn_id": "turn-error"})
    assert "done" not in [event for event, _ in frames]
    assert b"secret detail" not in recorder.body


async def test_sse_turn_id_passthrough(monkeypatch: pytest.MonkeyPatch) -> None:
    """SSE forwards client IDs and mints one stable UUID when the client supplies none."""
    explicit_bot = _Bot(_message())
    await _stream(monkeypatch, explicit_bot, sse=True, client_message_id="m-1")
    assert explicit_bot.calls[0]["turn_id"] == "m-1"

    generated_bot = _FailureBot()
    recorder = await _stream(monkeypatch, generated_bot, sse=True)
    generated_turn_id = generated_bot.calls[0]["turn_id"]
    assert uuid.UUID(generated_turn_id)
    assert _frames(recorder)[-1][1]["turn_id"] == generated_turn_id


async def test_chunked_default_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    """The default retains the original header set and raw chunked body framing."""
    recorder = await _stream(monkeypatch, _Bot(_message()))
    assert recorder.headers == {
        "Content-Type": "text/plain; charset=utf-8",
        "Transfer-Encoding": "chunked",
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Parrot-Stream": "chunked-aimessage",
        "X-Accel-Buffering": "no",
    }
    assert recorder.body.startswith(b"Hello\nworld\n\x00")
    assert b"event:" not in recorder.body
    assert json.loads(recorder.body.split(b"\n\x00", maxsplit=1)[1])["output"] == "world"


def _selector(accept: str | None) -> Any:
    """Build a minimal handler for stream framing selection tests."""
    handler = object.__new__(AgentTalk)
    headers = {} if accept is None else {"Accept": accept}
    handler._request = SimpleNamespace(headers=headers)
    return handler


@pytest.mark.parametrize(
    ("value", "accept", "expected"),
    [
        ("sse", None, "sse"),
        ("SSE", None, "sse"),
        ("chunked", None, "chunked"),
        (None, "text/event-stream", "sse"),
        (None, "application/json", "chunked"),
        ("chunked", "text/event-stream", "chunked"),
        (None, "text/event-stream;q=0", "chunked"),
        (None, "text/event-stream; q=0.0", "chunked"),
        (None, "application/json, text/event-stream;q=0.5", "sse"),
        (None, "TEXT/EVENT-STREAM", "sse"),
        (None, "text/event-stream;q=abc", "chunked"),
        (None, "text/event-stream;q=nan", "chunked"),
        (None, "text/event-streamx", "chunked"),
        (None, "*/*", "chunked"),
        (None, "text/event-stream;q=0, text/event-stream;q=1", "sse"),
        (None, 'text/event-stream;note="a,b";q=0', "chunked"),
        (None, 'text/event-stream;note="a;q=1";q=0', "chunked"),
        (None, 'text/event-stream;note="x\\",y";q=0', "chunked"),
        (None, 'application/json;note="text/event-stream"', "chunked"),
        (None, 'text/event-stream;note="a,b";q=0.3', "sse"),
    ],
)
def test_resolve_stream_format(value: Any, accept: str | None, expected: str) -> None:
    """Body selection takes precedence over Accept-header negotiation, which honours ``q=0``."""
    assert _selector(accept)._resolve_stream_format(value) == expected


@pytest.mark.parametrize("value", ["ndjson", 1, "", "x" * 10_000])
def test_resolve_stream_format_rejects_unknown(value: Any) -> None:
    """Unknown request values are rejected before agent dispatch, without echoing the value."""
    with pytest.raises(ValueError) as excinfo:
        _selector("text/event-stream")._resolve_stream_format(value)
    assert str(excinfo.value) == "Invalid stream_format: expected 'chunked' or 'sse'"


def test_voice_endpoint_inherits_stream_path() -> None:
    """The voice endpoint delegates streaming dispatch to AgentTalk."""
    agent_voice = pytest.importorskip("parrot.handlers.agent_voice")
    assert agent_voice.AgentVoiceTalk._handle_stream_response is AgentTalk._handle_stream_response
    assert "_handle_stream_response" not in agent_voice.AgentVoiceTalk.__dict__
    assert "super().post()" in inspect.getsource(agent_voice.AgentVoiceTalk.post)


def test_transcribe_only_has_its_own_nonstreaming_post() -> None:
    """The transcription-only endpoint does not inherit AgentTalk streaming dispatch."""
    voice = pytest.importorskip("parrot.handlers.agent_voice")
    assert "post" in voice.AgentTranscribeOnly.__dict__
    source = inspect.getsource(inspect.unwrap(voice.AgentTranscribeOnly.post))
    assert "_handle_stream_response" not in source
    assert "super().post()" not in source


class _GatedTool(AbstractTool):
    """Tool whose execution blocks until the test opens ``gate``."""

    gate: asyncio.Event | None = None

    async def _execute(self, **kwargs: Any) -> ToolResult:
        """Wait for the test's gate before completing the tool call."""
        if self.gate is not None:
            await self.gate.wait()
        return ToolResult(status="success", result="ok")


class _ToolBot:
    """Streaming fake that executes a gated lifecycle-emitting tool."""

    def __init__(self, gate: asyncio.Event, *, raises_after_tool: bool = False) -> None:
        self.gate = gate
        self.raises_after_tool = raises_after_tool

    async def ask_stream(self, **kwargs: Any) -> AsyncIterator[str | AIMessage]:
        """Yield text around one tool execution and the final message."""
        yield "Hel"
        tool = _GatedTool(name="gated")
        tool.gate = self.gate
        await tool.execute()
        if self.raises_after_tool:
            raise RuntimeError("tool stream failure")
        await asyncio.sleep(0.01)
        yield "lo"
        yield AIMessage(
            input="hello",
            output="Hello",
            response="Hello",
            model="test-model",
            provider="test-provider",
            usage=CompletionUsage(prompt_tokens=1, completion_tokens=2),
            turn_id=kwargs["turn_id"],
        )


async def test_failed_tool_lifecycle_is_sanitized_on_agenttalk_wire(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real lifecycle registry reaches the SSE boundary without private error text."""

    class FailedTool(AbstractTool):
        """Offline failing tool with a private exception message."""

        async def _execute(self, **kwargs: Any) -> ToolResult:
            """Raise a failure that must be sanitized at the wire boundary."""
            raise RuntimeError("private-database-password")

    class FailedToolBot:
        """Exercise the normal AbstractTool lifecycle dispatch."""

        async def ask_stream(self, **kwargs: Any) -> AsyncIterator[str | AIMessage]:
            """Recover from the tool failure and finish the conversational turn."""
            try:
                await FailedTool(name="failed_tool").execute()
            except Exception:
                pass
            await asyncio.sleep(0.01)
            yield _message()

    recorder = await _stream(monkeypatch, FailedToolBot(), sse=True)
    failed = [data for event, data in _frames(recorder) if event == "tool_event" and data["event"] == "failed"]
    assert len(failed) == 1
    assert failed[0]["error_message"] == "Tool execution failed"
    assert b"private-database-password" not in recorder.body


async def _wait_until(predicate: Any) -> None:
    """Wait briefly for an asynchronous stream observation."""
    for _ in range(200):
        if predicate():
            return
        await asyncio.sleep(0.01)
    pytest.fail("Timed out waiting for stream observation")


def _has_tool_event(recorder: _Recorder, event_name: str, *, turn_id: str | None = None) -> bool:
    """Return whether the recorder has a tool lifecycle event of the requested kind."""
    if recorder.headers.get("Content-Type") != "text/event-stream":
        return False
    return any(
        event == "tool_event" and data["event"] == event_name and (turn_id is None or data["turn_id"] == turn_id)
        for event, data in _frames(recorder)
    )


async def test_tool_event_is_real_time(monkeypatch: pytest.MonkeyPatch) -> None:
    """The started frame arrives while the corresponding tool execution remains blocked."""
    gate = asyncio.Event()
    recorder = _Recorder(headers={})

    def factory(**kwargs: Any) -> _Recorder:
        recorder.headers = kwargs["headers"]
        return recorder

    task = asyncio.create_task(
        _stream(monkeypatch, _ToolBot(gate), response_factory=factory, sse=True, client_message_id="t-1")
    )

    await _wait_until(lambda: _has_tool_event(recorder, "started", turn_id="t-1"))
    assert not gate.is_set()
    assert not _has_tool_event(recorder, "finished")

    gate.set()
    await task


async def test_tool_events_precede_message(monkeypatch: pytest.MonkeyPatch) -> None:
    """The complete per-turn lifecycle sequence is flushed before the final message."""
    gate = asyncio.Event()
    gate.set()
    recorder = await _stream(monkeypatch, _ToolBot(gate), sse=True, client_message_id="turn-events")

    frames = _frames(recorder)
    event_indexes = [index for index, (event, _) in enumerate(frames) if event == "tool_event"]
    message_index = next(index for index, (event, _) in enumerate(frames) if event == "message")
    tool_events = [data for event, data in frames if event == "tool_event"]
    message = next(data for event, data in frames if event == "message")

    assert event_indexes and all(index < message_index for index in event_indexes)
    # A tool that never suspends must still be reported in lifecycle order.
    assert [data["event"] for data in tool_events] == ["started", "finished"]
    assert [data["seq"] for data in tool_events] == [1, 2]
    assert [data["turn_id"] for data in tool_events] == ["turn-events", "turn-events"]
    assert message["metadata"]["turn_id"] == "turn-events"


async def test_tool_events_precede_stream_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """An immediate provider failure still flushes the completed tool's lifecycle."""
    gate = asyncio.Event()
    gate.set()
    recorder = await _stream(monkeypatch, _ToolBot(gate, raises_after_tool=True), sse=True)

    frames = _frames(recorder)
    tool_events = [data for event, data in frames if event == "tool_event"]
    assert [data["event"] for data in tool_events] == ["started", "finished"]
    assert [data["seq"] for data in tool_events] == [1, 2]
    assert frames[-1][0] == "error"
    assert not _stream_helper_tasks()


def _share_global_registry() -> None:
    """Create the lifecycle registry in the test's own context, as a running server has it.

    It is a lazily built ``ContextVar``: without this, each stream task builds a private registry and
    an isolation test passes whatever the subscription filter is.
    """
    agent_module.get_global_registry()


async def test_tool_events_isolated_per_turn(monkeypatch: pytest.MonkeyPatch) -> None:
    """Concurrent SSE streams receive lifecycle frames from their own turn only."""
    recorders: list[_Recorder] = []

    def response_factory(**kwargs: Any) -> _Recorder:
        recorder = _Recorder(**kwargs)
        recorders.append(recorder)
        return recorder

    _share_global_registry()
    first_gate = asyncio.Event()
    second_gate = asyncio.Event()
    first_gate.set()
    second_gate.set()
    results = await asyncio.gather(
        _stream(
            monkeypatch,
            _ToolBot(first_gate),
            response_factory=response_factory,
            sse=True,
            client_message_id="first-turn",
        ),
        _stream(
            monkeypatch,
            _ToolBot(second_gate),
            response_factory=response_factory,
            sse=True,
            client_message_id="second-turn",
        ),
    )

    assert len(recorders) == 2
    assert results == recorders
    assert results[0] is not results[1]
    for recorder in recorders:
        frames = _frames(recorder)
        message = next(data for event, data in frames if event == "message")
        turn_id = message["metadata"]["turn_id"]
        tool_events = [data for event, data in frames if event == "tool_event"]
        assert turn_id in {"first-turn", "second-turn"}
        assert tool_events
        assert {data["turn_id"] for data in tool_events} == {turn_id}


async def test_sse_keepalive_when_idle(monkeypatch: pytest.MonkeyPatch) -> None:
    """Idle SSE tool execution emits comments, which cease before message and in chunked mode."""
    monkeypatch.setattr(agent_module, "KEEPALIVE_SECONDS", 0.01)
    gate = asyncio.Event()
    recorder = _Recorder(headers={})

    def factory(**kwargs: Any) -> _Recorder:
        recorder.headers = kwargs["headers"]
        return recorder

    task = asyncio.create_task(
        _stream(monkeypatch, _ToolBot(gate), response_factory=factory, sse=True, client_message_id="idle-turn")
    )

    await _wait_until(lambda: b": keep-alive\n\n" in recorder.writes)
    gate.set()
    recorder = await task

    message_write = next(index for index, write in enumerate(recorder.writes) if write.startswith(b"event: message"))
    assert all(write != b": keep-alive\n\n" for write in recorder.writes[message_write + 1 :])

    chunked_gate = asyncio.Event()
    chunked_gate.set()
    chunked = await _stream(monkeypatch, _ToolBot(chunked_gate), sse=False)
    assert b": keep-alive\n\n" not in chunked.writes


async def test_tool_event_subscriptions_released(monkeypatch: pytest.MonkeyPatch) -> None:
    """Success, failure, and cancellation remove all turn subscriptions and pump tasks."""
    real_registry = agent_module.get_global_registry()
    subscribed: list[str] = []
    unsubscribed: list[str] = []

    class _RegistrySpy:
        def subscribe(self, *args: Any, **kwargs: Any) -> str:
            subscription_id = real_registry.subscribe(*args, **kwargs)
            subscribed.append(subscription_id)
            return subscription_id

        def unsubscribe(self, subscription_id: str) -> bool:
            unsubscribed.append(subscription_id)
            return real_registry.unsubscribe(subscription_id)

    monkeypatch.setattr(agent_module, "get_global_registry", lambda: _RegistrySpy())

    success_gate = asyncio.Event()
    success_gate.set()
    await _stream(monkeypatch, _ToolBot(success_gate), sse=True, client_message_id="success-turn")

    failure_gate = asyncio.Event()
    failure_gate.set()
    await _stream(
        monkeypatch,
        _ToolBot(failure_gate, raises_after_tool=True),
        sse=True,
        client_message_id="failure-turn",
    )

    recorder = _Recorder(headers={})

    def factory(**kwargs: Any) -> _Recorder:
        recorder.headers = kwargs["headers"]
        return recorder

    cancellation_gate = asyncio.Event()
    cancellation = asyncio.create_task(
        _stream(
            monkeypatch,
            _ToolBot(cancellation_gate),
            response_factory=factory,
            sse=True,
            client_message_id="cancel-turn",
        )
    )
    await _wait_until(lambda: _has_tool_event(recorder, "started", turn_id="cancel-turn"))
    cancellation.cancel()
    await asyncio.wait_for(cancellation, timeout=2)

    assert len(subscribed) == 9
    assert set(unsubscribed) == set(subscribed)
    assert not any(
        "_sse_tool_events.<locals>._pump" in task.get_coro().__qualname__ and not task.done()
        for task in asyncio.all_tasks()
    )


class _StalledToolWriteRecorder(_Recorder):
    """Recorder whose ``tool_event`` writes never complete, like a client that stopped reading."""

    async def write(self, data: bytes) -> None:
        """Block forever on tool frames; record everything else."""
        if data.startswith(b"event: tool_event"):
            await asyncio.Event().wait()
        await super().write(data)


def _stream_helper_tasks() -> list[str]:
    """Name the still-running helper tasks of the tool-event stream."""
    names = (task.get_coro().__qualname__ for task in asyncio.all_tasks() if not task.done())
    return [name for name in names if name == "Queue.join" or "_sse_tool_events.<locals>" in name]


async def test_cancel_during_flush_leaves_no_helper_task(monkeypatch: pytest.MonkeyPatch) -> None:
    """Cancelling while the flush waits on queued events cancels the writer and the queue wait (AC14)."""
    gate = asyncio.Event()
    gate.set()
    task = asyncio.create_task(
        _stream(monkeypatch, _ToolBot(gate), response_factory=_StalledToolWriteRecorder, sse=True)
    )

    await _wait_until(lambda: "_sse_tool_events.<locals>._pump" in _stream_helper_tasks())
    await asyncio.sleep(0.02)
    task.cancel()
    await asyncio.wait_for(task, timeout=2)
    await asyncio.sleep(0)

    assert _stream_helper_tasks() == []


class _Records(logging.Handler):
    """Collect the records of one logger without depending on propagation."""

    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        """Keep the record."""
        self.records.append(record)


def _failing_tool_bot() -> _ToolBot:
    """Bot that runs one tool then fails, leaving a ``tool_event`` frame for the error path to flush."""
    gate = asyncio.Event()
    gate.set()
    return _ToolBot(gate, raises_after_tool=True)


async def test_flush_timeout_does_not_replace_stream_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """A stalled writer during error cleanup leaves the provider failure as the handled exception."""
    monkeypatch.setattr(agent_module, "_SSE_PUMP_STOP_TIMEOUT", 0.05)
    logger = MagicMock()

    recorder = await asyncio.wait_for(
        _stream(monkeypatch, _failing_tool_bot(), response_factory=_StalledToolWriteRecorder, logger=logger, sse=True),
        timeout=2,
    )

    logger.error.assert_called_once()
    assert str(logger.error.call_args.args[2]) == "tool stream failure"
    assert logger.error.call_args.kwargs["exc_info"] is True
    assert _frames(recorder)[-1][0] == "error"
    assert _stream_helper_tasks() == []


async def test_cancel_during_error_flush_logs_stream_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """A client cancel during error cleanup still records the provider failure with its traceback."""
    handler = _Records()
    module_logger = logging.getLogger(agent_module.__name__)
    monkeypatch.setattr(module_logger, "disabled", False)
    module_logger.addHandler(handler)
    try:
        task = asyncio.create_task(
            _stream(monkeypatch, _failing_tool_bot(), response_factory=_StalledToolWriteRecorder, sse=True)
        )
        await _wait_until(lambda: "_sse_tool_events.<locals>._pump" in _stream_helper_tasks())
        await asyncio.sleep(0.02)
        task.cancel()
        await asyncio.wait_for(task, timeout=2)
    finally:
        module_logger.removeHandler(handler)

    errors = [record for record in handler.records if record.levelno == logging.ERROR]
    assert [str(record.exc_info[1]) for record in errors] == ["tool stream failure"]
    assert _stream_helper_tasks() == []


async def test_pump_shutdown_timeout_releases_stalled_peer(monkeypatch: pytest.MonkeyPatch) -> None:
    """On timeout a real connection is released although its peer never drains the write buffer."""
    monkeypatch.setattr(agent_module, "KEEPALIVE_SECONDS", 0.001)
    monkeypatch.setattr(agent_module, "_SSE_PUMP_STOP_TIMEOUT", 0.01)
    loop = asyncio.get_running_loop()
    connected: asyncio.Future[asyncio.Transport] = loop.create_future()
    lost = asyncio.Event()

    class _Peer(asyncio.Protocol):
        def connection_made(self, transport: asyncio.BaseTransport) -> None:
            connected.set_result(transport)

        def connection_lost(self, exc: Exception | None) -> None:
            lost.set()

    server = await loop.create_server(_Peer, "127.0.0.1", 0)
    client = socket.create_connection(server.sockets[0].getsockname())
    try:
        transport = await asyncio.wait_for(connected, 1)
        transport.write(b"x" * 50_000_000)  # the client never reads, so this cannot drain
        recorder = _Recorder(headers={})

        async def write(data: bytes) -> None:
            await asyncio.Event().wait()

        recorder.write = write
        with pytest.raises(TimeoutError, match="shutdown"):
            async with agent_module._sse_tool_events(recorder, "t", transport=transport) as flush:
                await asyncio.sleep(0.02)
                await flush()
        await asyncio.wait_for(lost.wait(), 1)
    finally:
        client.close()
        server.close()
        await server.wait_closed()


@pytest.mark.parametrize("error_exit", [False, True])
async def test_shutdown_preserves_shared_aiohttp_drain_waiter(monkeypatch, error_exit: bool) -> None:
    """Flush/error cleanup waits for an in-flight keepalive without cancelling its waiter."""
    monkeypatch.setattr(agent_module, "KEEPALIVE_SECONDS", 0.001)
    protocol = BaseProtocol(asyncio.get_running_loop())
    protocol.transport = MagicMock()
    protocol.pause_writing()
    writing = asyncio.Event()
    release_body = asyncio.Event()
    recorder = _Recorder(headers={})

    async def write(data: bytes) -> None:
        writing.set()
        await protocol._drain_helper()
        recorder.writes.append(data)

    recorder.write = write

    async def run() -> None:
        async with agent_module._sse_tool_events(recorder, "t", transport=protocol.transport) as flush:
            await release_body.wait()
            if error_exit:
                raise ValueError("original")
            await flush()

    task = asyncio.create_task(run())
    await asyncio.wait_for(writing.wait(), 1)
    waiter = protocol._drain_waiter
    release_body.set()
    await asyncio.sleep(0.02)
    assert not task.done()
    assert waiter is not None and not waiter.cancelled()
    protocol.resume_writing()
    if error_exit:
        with pytest.raises(ValueError, match="original"):
            await task
    else:
        await task
    assert not waiter.cancelled()
    protocol.transport.close.assert_not_called()
    await recorder.write(b"terminal frame")
    assert recorder.writes[-1] == b"terminal frame"


async def test_pump_shutdown_timeout_retires_transport_before_cancellation(monkeypatch) -> None:
    """A stalled writer is bounded and cannot corrupt a connection used for later writes."""
    monkeypatch.setattr(agent_module, "KEEPALIVE_SECONDS", 0.001)
    monkeypatch.setattr(agent_module, "_SSE_PUMP_STOP_TIMEOUT", 0.01)
    transport = MagicMock()
    started = asyncio.Event()
    recorder = _Recorder(headers={})

    async def write(data: bytes) -> None:
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            transport.abort.assert_called_once()
            raise

    recorder.write = write
    with pytest.raises(TimeoutError, match="shutdown"):
        async with agent_module._sse_tool_events(recorder, "t", transport=transport) as flush:
            await asyncio.wait_for(started.wait(), 1)
            await flush()
    # The in-writer assertion above checks ordering, but the cleanup gather would swallow its failure.
    transport.abort.assert_called_once()
    transport.close.assert_not_called()
    assert _stream_helper_tasks() == []


class _SyncedToolBot(_ToolBot):
    """``_ToolBot`` that starts its tool only once the test opens ``go``."""

    def __init__(self, go: asyncio.Event) -> None:
        gate = asyncio.Event()
        gate.set()
        super().__init__(gate)
        self.go = go

    async def ask_stream(self, **kwargs: Any) -> AsyncIterator[str | AIMessage]:
        """Hold the stream open, subscribed, until every concurrent stream is subscribed too."""
        await self.go.wait()
        async for item in super().ask_stream(**kwargs):
            yield item


async def test_tool_events_isolated_with_same_message_id(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two streams reusing one client ``message_id`` never receive each other's tool events (AC11)."""
    recorders: list[_Recorder] = []

    def response_factory(**kwargs: Any) -> _Recorder:
        recorder = _Recorder(**kwargs)
        recorders.append(recorder)
        return recorder

    _share_global_registry()
    go = asyncio.Event()
    tasks = [
        asyncio.create_task(
            _stream(monkeypatch, _SyncedToolBot(go), response_factory=response_factory, sse=True, client_message_id="1")
        )
        for _ in range(2)
    ]
    # Both streams are subscribed once they exist and are parked on ``go``.
    await _wait_until(lambda: len(recorders) == 2)
    await asyncio.sleep(0.05)
    go.set()
    await asyncio.gather(*tasks)

    for recorder in recorders:
        tool_events = [data for event, data in _frames(recorder) if event == "tool_event"]
        assert [data["event"] for data in tool_events] == ["started", "finished"]
        assert [data["turn_id"] for data in tool_events] == ["1", "1"]


def _chunked_message(recorder: _Recorder) -> dict[str, Any]:
    """Parse the final envelope of a ``chunked-aimessage`` body."""
    return json.loads(recorder.body.split(b"\n\x00", maxsplit=1)[1])


def _final_message(recorder: _Recorder, sse: bool) -> dict[str, Any]:
    """Return the final envelope of a stream in either framing."""
    if sse:
        return next(data for event, data in _frames(recorder) if event == "message")
    return _chunked_message(recorder)


async def test_stream_message_carries_data(monkeypatch: pytest.MonkeyPatch) -> None:
    """A final message with data delivers it under ``data`` in the SSE message event (AC1)."""
    recorder = await _stream(monkeypatch, _Bot(_message({"rows": [1, 2]})), sse=True)
    message = next(data for event, data in _frames(recorder) if event == "message")
    assert message["data"] == {"rows": [1, 2]}
    assert "data_omitted" not in message


async def test_stream_data_parity_between_framings(monkeypatch: pytest.MonkeyPatch) -> None:
    """SSE and chunked envelopes are equal, data included (AC2)."""
    sse_recorder = await _stream(monkeypatch, _Bot(_message({"rows": [1, 2]})), sse=True)
    chunked_recorder = await _stream(monkeypatch, _Bot(_message({"rows": [1, 2]})), sse=False)
    sse_message = next(data for event, data in _frames(sse_recorder) if event == "message")
    chunked_message = _chunked_message(chunked_recorder)
    sse_message["metadata"].pop("response_time")
    chunked_message["metadata"].pop("response_time")
    assert chunked_message["data"] == {"rows": [1, 2]}
    assert sse_message == chunked_message


@pytest.mark.parametrize("sse", [True, False])
async def test_stream_data_dataframe_becomes_records(monkeypatch: pytest.MonkeyPatch, sse: bool) -> None:
    """A DataFrame arrives as a list of row dicts (AC3).

    Covers string labels, integer labels, and mixed-type labels that normalize
    to unique strings without collision.
    """
    import pandas as pd

    # String labels (original case)
    frame = pd.DataFrame({"a": [1, 2], "b": ["x", "y"]})
    recorder = await _stream(monkeypatch, _Bot(_message(frame)), sse=sse)
    message = _final_message(recorder, sse)
    assert message["data"] == [{"a": 1, "b": "x"}, {"a": 2, "b": "y"}]

    # Integer labels (normalized to strings)
    frame_int = pd.DataFrame({0: [1, 2], 1: ["x", "y"]})
    recorder_int = await _stream(monkeypatch, _Bot(_message(frame_int)), sse=sse)
    message_int = _final_message(recorder_int, sse)
    assert message_int["data"] == [{"0": 1, "1": "x"}, {"0": 2, "1": "y"}]

    # Mixed labels (normalized to unique strings)
    frame_mixed = pd.DataFrame({"a": [1, 2], 1: ["x", "y"]})
    recorder_mixed = await _stream(monkeypatch, _Bot(_message(frame_mixed)), sse=sse)
    message_mixed = _final_message(recorder_mixed, sse)
    assert message_mixed["data"] == [{"a": 1, "1": "x"}, {"a": 2, "1": "y"}]

    # Original frame immutability: verify original columns unchanged
    assert list(frame_int.columns) == [0, 1]
    assert list(frame_mixed.columns) == ["a", 1]


async def test_stream_data_model_becomes_json(monkeypatch: pytest.MonkeyPatch) -> None:
    """A Pydantic model arrives as its JSON dump; a date is a string (AC3)."""
    import datetime

    from pydantic import BaseModel

    class Result(BaseModel):
        name: str
        day: datetime.date

    recorder = await _stream(monkeypatch, _Bot(_message(Result(name="n", day=datetime.date(2026, 12, 4)))), sse=True)
    message = next(data for event, data in _frames(recorder) if event == "message")
    assert message["data"] == {"name": "n", "day": "2026-12-04"}


@pytest.mark.parametrize("sse", [True, False])
async def test_stream_without_data_has_no_data_key(monkeypatch: pytest.MonkeyPatch, sse: bool) -> None:
    """data=None yields neither ``data`` nor ``data_omitted`` (AC4)."""
    recorder = await _stream(monkeypatch, _Bot(_message()), sse=sse)
    if sse:
        message = next(data for event, data in _frames(recorder) if event == "message")
    else:
        message = _chunked_message(recorder)
    assert "data" not in message
    assert "data_omitted" not in message


async def test_stream_unserializable_data_is_omitted(monkeypatch: pytest.MonkeyPatch) -> None:
    """An unencodable value is omitted with a marker; the stream still completes (AC5, AC6).

    Covers unsupported values, colliding column labels (e.g., integer 1 and string "1"),
    and verifies original DataFrame immutability.
    """
    import pandas as pd

    class Secret:
        def __repr__(self) -> str:
            return "SECRET-VALUE"

    def _reject(value: Any) -> Any:
        if isinstance(value, dict) and any(isinstance(v, Secret) for v in value.values()):
            raise TypeError("cannot encode")
        return real_encoder(value)

    real_encoder = agent_module.json_encoder
    monkeypatch.setattr(agent_module, "json_encoder", _reject)
    logger = MagicMock()

    # Unsupported value case
    recorder = await _stream(monkeypatch, _Bot(_message({"k": Secret()})), sse=True, logger=logger)
    frames = _frames(recorder)
    assert [event for event, _ in frames] == ["chunk", "chunk", "message", "done"]
    message = frames[2][1]
    assert "data" not in message
    assert message["data_omitted"] == "not_serializable"
    assert logger.warning.call_count == 1
    logged = logger.warning.call_args.args[0] % logger.warning.call_args.args[1:]
    assert "dict" in logged
    assert "SECRET-VALUE" not in logged

    # Colliding column labels: integer 1 and string "1" both normalize to "1"
    frame_collision = pd.DataFrame({1: [1, 2], "1": ["x", "y"]})
    original_columns = list(frame_collision.columns)
    for sse in (True, False):
        recorder_collision = await _stream(monkeypatch, _Bot(_message(frame_collision)), sse=sse)
        message_collision = _final_message(recorder_collision, sse)
        assert "data" not in message_collision
        assert message_collision["data_omitted"] == "not_serializable"
    # Original frame must be unchanged
    assert list(frame_collision.columns) == original_columns


@pytest.mark.asyncio
@pytest.mark.parametrize("granted", [True, False])
async def test_agenttalk_turn_runs_a_tool_only_with_tool_execute(monkeypatch: pytest.MonkeyPatch, granted: bool):
    """The real route check admits the chat; the tool the model calls still needs its own grant."""
    from parrot.tools.manager import ToolManager

    ran: list[str] = []

    def lookup(city: str) -> str:
        """Look up a city."""
        ran.append(city)
        return city

    tools = ToolManager()
    tools.register_tool(name="lookup", description="Look up a city.", input_schema={"type": "object"}, function=lookup)
    handler, bot = _post_handler(monkeypatch, {"query": "q"})
    del handler._check_pbac_agent_access
    handler._request = _authorized_request(
        "offline", tools=("lookup",) if granted else (), headers={"Accept": ""}, match_info={"agent_id": "offline"}
    )

    async def _ask(**kwargs):
        try:
            await tools.execute_tool("lookup", {"city": "Lima"})
        except Exception:  # noqa: BLE001 - a model loop that swallows the refusal
            pass
        return bot.message

    bot.ask = _ask

    response = await handler.post()

    assert ran == (["Lima"] if granted else [])
    assert response.status == (200 if granted else 403)
