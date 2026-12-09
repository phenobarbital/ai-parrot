"""``/ws/speak`` protocol tests (FEAT-941, AC9)."""

from __future__ import annotations

import asyncio
import logging
import sys
import types
from types import SimpleNamespace
from typing import Any

import pytest
from aiohttp import web

from parrot.core.ws_auth import TokenValidator
from parrot.handlers import voice_ws
from parrot.handlers import speak_ws
from parrot.handlers.agent_speak import stream_speech_segments
from parrot.handlers.speak_ws import SpeakWSHandler, _StreamedNarration


class _ProviderError(Exception):
    """Stand-in for a TTS SDK error deriving only from ``Exception``."""


@pytest.fixture
def tts(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Install a fake lazy TTS stack.

    Sentences starting with ``Bloquea`` wait on ``release``; ``Falla`` raises a provider error. ``closed``
    counts the ephemeral synthesizers that were closed.
    """
    state = SimpleNamespace(release=asyncio.Event(), closed=0)

    class _Config:
        def __init__(self, **kwargs: Any) -> None:
            self.kwargs = kwargs

    class _Synthesizer:
        def __init__(self, config: Any) -> None:
            self.config = config

        async def synthesize(self, text: str, *, language: str | None = None) -> SimpleNamespace:
            if text.startswith("Bloquea"):
                await state.release.wait()
            if text.startswith("Falla"):
                raise _ProviderError(text)
            return SimpleNamespace(audio=b"audio", mime_format="audio/ogg", duration_s=0.5)

        async def close(self) -> None:
            state.closed += 1

    async def _shared(config: Any) -> _Synthesizer:
        return _Synthesizer(config)

    synthesizer = types.ModuleType("parrot.voice.tts.synthesizer")
    synthesizer.VoiceSynthesizer = _Synthesizer  # type: ignore[attr-defined]
    synthesizer.get_shared_synthesizer = _shared  # type: ignore[attr-defined]
    models = types.ModuleType("parrot.voice.tts.models")
    models.TTSConfig = _Config  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "parrot.voice.tts.synthesizer", synthesizer)
    monkeypatch.setitem(sys.modules, "parrot.voice.tts.models", models)
    return state


@pytest.fixture
async def ws(aiohttp_client: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Return an authenticated client socket connected to ``/ws/speak``."""

    async def _session(request: web.Request, userdata: dict, new: bool = False) -> object:
        return object()

    class _Manager:
        async def get_bot(self, name: str, *, request: web.Request) -> SimpleNamespace:
            return SimpleNamespace(speech_backend="google_tts", speech_voice=None, speech_language=None)

    monkeypatch.setattr(voice_ws, "get_session", _session)
    app = web.Application()
    app["bot_manager"] = _Manager()
    handler = SpeakWSHandler(
        token_validator=TokenValidator(validator_func=lambda token: {"user_id": "u1", "username": "ana"}),
        session_recheck_interval=0,
    )
    app.router.add_get("/ws/speak/{agent_id}", handler.handle)
    client = await aiohttp_client(app)
    socket = await client.ws_connect("/ws/speak/guide", protocols=("jwt", "good"))
    assert (await socket.receive_json(timeout=1))["type"] == "connected"
    assert (await socket.receive_json(timeout=1))["type"] == "auth_success"
    yield socket
    await socket.close()


async def _next(socket: Any) -> dict[str, Any]:
    """Receive the next server frame."""
    return await socket.receive_json(timeout=1)


async def _assert_idle(socket: Any) -> None:
    """Assert that nothing is queued: the next frame answers a fresh ping."""
    await socket.send_json({"type": "ping"})
    assert await _next(socket) == {"type": "pong"}


async def test_speak_ws_streams_in_order(tts: SimpleNamespace, ws: Any) -> None:
    """Three sentences produce three ordered segments and one completion with the client's request id."""
    await ws.send_json({"type": "speak", "request_id": "step-1", "text": "Uno. Dos. Tres."})

    frames = [await _next(ws) for _ in range(4)]

    assert [frame["type"] for frame in frames] == ["speech_segment"] * 3 + ["speech_complete"]
    assert [(frame["index"], frame["text"]) for frame in frames[:3]] == [(0, "Uno."), (1, "Dos."), (2, "Tres.")]
    assert all(frame["audio_base64"] and frame["audio_format"] == "audio/ogg" for frame in frames[:3])
    assert {frame["request_id"] for frame in frames} == {"step-1"}
    assert frames[3]["segments"] == 3


async def test_speak_ws_supersede_and_cancel(tts: SimpleNamespace, ws: Any) -> None:
    """A new ``speak`` or a ``cancel`` ends the running narration, even when sent back to back."""
    options = {"voice": "other"}  # an override selects the ephemeral synthesizer, which must be closed
    await ws.send_json({"type": "speak", "request_id": "a", "text": "Bloquea uno.", **options})
    await ws.send_json({"type": "speak", "request_id": "b", "text": "Bloquea dos.", **options})
    assert await _next(ws) == {"type": "speech_cancelled", "request_id": "a"}

    await ws.send_json({"type": "cancel"})
    assert await _next(ws) == {"type": "speech_cancelled", "request_id": "b"}
    assert tts.closed == 2

    await ws.send_json({"type": "cancel"})
    await _assert_idle(ws)


async def test_speak_ws_stop_does_not_swallow_its_own_cancellation() -> None:
    """Cancelling the serving task while it waits for a narration to stop still cancels it."""
    release = asyncio.Event()

    async def _slow_to_stop() -> None:
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            await release.wait()
            raise

    narration = asyncio.create_task(_slow_to_stop())
    await asyncio.sleep(0)
    stopping = asyncio.create_task(SpeakWSHandler(session_recheck_interval=0)._stop(("a", narration)))
    await asyncio.sleep(0.01)
    stopping.cancel()
    await asyncio.sleep(0.01)
    release.set()

    with pytest.raises(asyncio.CancelledError):
        await stopping
    await asyncio.wait([narration])


async def test_ws_end_to_end(tts: SimpleNamespace, ws: Any) -> None:
    """Errors are per request and the socket stays usable."""
    await ws.send_json({"type": "speak", "request_id": "bad", "text": "Hola.", "voice": "not allowed!"})
    invalid = await _next(ws)
    assert (invalid["type"], invalid["code"]) == ("error", "BAD_REQUEST")
    assert (invalid["request_id"], invalid["field"]) == ("bad", "voice")

    await ws.send_str("[1]")
    assert (await _next(ws))["code"] == "BAD_REQUEST"

    await ws.send_json({"type": "speak", "request_id": "boom", "text": "Falla secreto."})
    failed = await _next(ws)
    assert failed == {"type": "error", "code": "TTS_FAILED", "message": "Narration failed.", "request_id": "boom"}
    await _assert_idle(ws)


async def test_speak_ws_legacy_error_sanitized(
    tts: SimpleNamespace, ws: Any, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Legacy ``speak``: provider-derived exception text reaches no frame and no log record (AC14)."""
    from parrot.handlers.agent_voice import VoiceBackendUnavailable, VoiceOptionError

    synthesizer = sys.modules["parrot.voice.tts.synthesizer"].VoiceSynthesizer
    raised: list[Exception] = []

    async def _boom(self: Any, text: str, *, language: str | None = None) -> SimpleNamespace:
        raise raised[0]

    monkeypatch.setattr(synthesizer, "synthesize", _boom)
    caplog.set_level(0, logger="Parrot.SpeakWSHandler")

    cases = [
        (RuntimeError("Amazon Polly synthesis failed (X): SECRET"), "TTS_FAILED", "Narration failed."),
        (ValueError("SECRET"), "TTS_FAILED", "Narration failed."),
        (VoiceBackendUnavailable("SECRET"), "TTS_UNAVAILABLE", "Narration is not available."),
        (ImportError("SECRET"), "TTS_UNAVAILABLE", "Narration is not available."),
    ]
    frames: list[dict[str, Any]] = []
    for index, (exc, code, message) in enumerate(cases):
        raised[:] = [exc]
        await ws.send_json({"type": "speak", "request_id": f"r{index}", "text": "Hola mundo."})
        frame = await _next(ws)
        frames.append(frame)
        assert frame == {"type": "error", "code": code, "message": message, "request_id": f"r{index}"}

    raised[:] = [VoiceOptionError("voice", "Unknown voice 'x'.", ["a", "b"])]
    await ws.send_json({"type": "speak", "request_id": "opt", "text": "Hola mundo."})
    option = await _next(ws)
    assert (option["code"], option["message"], option["field"], option["valid"]) == (
        "BAD_REQUEST",
        "Unknown voice 'x'.",
        "voice",
        ["a", "b"],
    )
    await _assert_idle(ws)

    assert "SECRET" not in caplog.text and all("SECRET" not in str(frame) for frame in frames)
    assert "failed (RuntimeError)" in caplog.text  # the log is captured, so the absence of SECRET is meaningful


async def _drain(intake: _StreamedNarration) -> list[str]:
    """Read segments until the intake reports it is ended and drained."""
    out: list[str] = []
    while (text := await asyncio.wait_for(intake.next_text(), timeout=1)) is not None:
        out.append(text)
    return out


async def test_intake_queues_segments_in_order() -> None:
    """Two appends plus ``end`` yield ``stream_speech_segments(full)`` and then ``None``."""
    full = "The first sentence is long enough to count. The second sentence is long enough to count too. Tail text."
    intake = _StreamedNarration("r", logging.getLogger("test"))
    intake.append(full[:30])
    intake.append(full[30:])
    intake.end()
    intake.end()  # idempotent
    assert await _drain(intake) == stream_speech_segments(full)
    assert intake.truncated is False
    intake.append("ignored after end. Really.")
    assert intake.ended and await intake.next_text() is None


async def test_intake_char_cap_truncates(monkeypatch: pytest.MonkeyPatch) -> None:
    """Text past ``MAX_STREAM_CHARS`` is not segmented and sets ``truncated``."""
    monkeypatch.setattr(speak_ws, "MAX_STREAM_CHARS", 40)
    intake = _StreamedNarration("r", logging.getLogger("test"))
    intake.append("The first sentence is long enough here. ")
    intake.append("Dropped sentence number two is also long. Dropped again.")
    intake.end()
    assert await _drain(intake) == ["The first sentence is long enough here."]
    assert intake.truncated is True


async def test_intake_segment_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    """Segments past ``MAX_STREAM_SEGMENTS`` are dropped and set ``truncated``."""
    monkeypatch.setattr(speak_ws, "MAX_STREAM_SEGMENTS", 3)
    intake = _StreamedNarration("r", logging.getLogger("test"))
    intake.append("Alpha beta gamma delta epsilon zeta eta. " * 6)
    intake.end()
    assert len(await _drain(intake)) == 3
    assert intake.truncated is True


async def test_intake_idle_watchdog(monkeypatch: pytest.MonkeyPatch) -> None:
    """The watchdog ends the intake like ``end``; appends without a sentence end keep it open."""
    monkeypatch.setattr(speak_ws, "STREAM_IDLE_TIMEOUT_S", 0.1)
    intake = _StreamedNarration("r", logging.getLogger("test"))
    for _ in range(12):  # 0.36 s of activity, well past the 0.1 s timeout, with no sentence ever completing
        intake.append("word ")
        await asyncio.sleep(0.03)
        assert not intake.ended
    assert await _drain(intake) == [("word " * 12).strip()]
    assert intake.ended
    intake.close()
