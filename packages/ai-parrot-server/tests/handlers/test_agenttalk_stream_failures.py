"""FEAT-973 — AgentTalk stream failure contract (public errors, terminal shapes, disconnects)."""

from __future__ import annotations

import json
from typing import Any, AsyncIterator

import pytest

from parrot.exceptions import PublicAgentError
from parrot.memory.hydration import SessionDeletedError
from parrot.models.responses import AIMessage

from .test_agenttalk_sse_stream import _Bot, _Recorder, _frames, _message, _stream, agent_module

_public_error = agent_module._public_error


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
