"""FEAT-952 — Server-Sent Events framing of the AgentTalk stream."""

from __future__ import annotations

import asyncio
import inspect
import json
import types
import uuid
from types import SimpleNamespace
from typing import Any, AsyncIterator
from unittest.mock import AsyncMock, MagicMock

import pytest

from parrot.models.basic import CompletionUsage
from parrot.models.responses import AIMessage

agent_module = pytest.importorskip("parrot.handlers.agent")
AgentTalk = agent_module.AgentTalk
_sse_frame = agent_module._sse_frame


class _Recorder:
    """Fake StreamResponse recording headers and every write."""

    last: "_Recorder | None" = None

    def __init__(self, **kwargs: Any) -> None:
        self.headers = kwargs["headers"]
        self.writes: list[bytes] = []
        self.eof = False
        _Recorder.last = self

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
        lines = frame.split(b"\n")
        assert len(lines) == 2
        assert lines[0].startswith(b"event: ")
        assert lines[1].startswith(b"data: ")
        parsed.append((lines[0][7:].decode("utf-8"), json.loads(lines[1][6:])))
    return parsed


def _message() -> AIMessage:
    """Build the final AI message used by the streaming fakes."""
    return AIMessage(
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


async def _stream(monkeypatch: pytest.MonkeyPatch, bot: Any, **kwargs: Any) -> _Recorder:
    """Drive AgentTalk._handle_stream_response on a minimal handler."""
    monkeypatch.setattr(agent_module.web, "StreamResponse", _Recorder)
    handler = SimpleNamespace(
        request=SimpleNamespace(app={}),
        logger=MagicMock(),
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
    await AgentTalk._handle_stream_response(handler, **params)
    assert _Recorder.last is not None
    return _Recorder.last


def test_sse_frame_shape() -> None:
    """A newline inside chunk text remains inside one JSON data line."""
    frame = _sse_frame("chunk", {"text": "a\nb"})
    lines = frame[:-2].split(b"\n")
    assert lines[0] == b"event: chunk"
    assert lines[1].startswith(b"data: ")
    assert json.loads(lines[1][6:]) == {"text": "a\nb"}
    assert frame.endswith(b"\n\n")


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
    ],
)
def test_resolve_stream_format(value: Any, accept: str | None, expected: str) -> None:
    """Body selection takes precedence over Accept-header negotiation."""
    assert _selector(accept)._resolve_stream_format(value) == expected


@pytest.mark.parametrize("value", ["ndjson", 1, ""])
def test_resolve_stream_format_rejects_unknown(value: Any) -> None:
    """Unknown request values are rejected before agent dispatch."""
    with pytest.raises(ValueError):
        _selector("text/event-stream")._resolve_stream_format(value)


def test_voice_endpoint_inherits_stream_path() -> None:
    """The voice endpoint delegates streaming dispatch to AgentTalk."""
    agent_voice = pytest.importorskip("parrot.handlers.agent_voice")
    assert agent_voice.AgentVoiceTalk._handle_stream_response is AgentTalk._handle_stream_response
    assert "_handle_stream_response" not in agent_voice.AgentVoiceTalk.__dict__
    assert "super().post()" in inspect.getsource(agent_voice.AgentVoiceTalk.post)
