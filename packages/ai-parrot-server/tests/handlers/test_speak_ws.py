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


# --------------------------------------------------------------------------- streamed narration (FEAT-997)


def _sent(name: str) -> str:
    """A sentence of 40+ characters (so the joiner keeps it alone) whose first word is ``name``."""
    return f"{name} sentence is written long enough to stand alone. "


@pytest.fixture
def synth(tts: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Controllable fake synthesizer: gates and errors keyed by the first word of the sentence."""
    state = SimpleNamespace(started=[], gates={}, errors={}, running=0, peak=0, cancelled=0)
    cls = sys.modules["parrot.voice.tts.synthesizer"].VoiceSynthesizer

    async def _synthesize(self: Any, text: str, *, language: str | None = None) -> SimpleNamespace:
        key = text.split()[0]
        state.started.append(key)
        state.running += 1
        state.peak = max(state.peak, state.running)
        try:
            if key in state.gates:
                await state.gates[key].wait()
            if key in state.errors:
                raise state.errors[key]
            return SimpleNamespace(audio=b"audio", mime_format="audio/ogg", duration_s=0.5)
        except asyncio.CancelledError:
            state.cancelled += 1
            raise
        finally:
            state.running -= 1

    monkeypatch.setattr(cls, "synthesize", _synthesize)
    return state


async def _until(socket: Any, *types: str) -> list[dict[str, Any]]:
    """Receive frames until one of ``types`` arrives; return all of them."""
    frames: list[dict[str, Any]] = []
    while True:
        frames.append(await _next(socket))
        if frames[-1]["type"] in types:
            return frames


async def _open(socket: Any, request_id: str, text: str = "", **extra: Any) -> None:
    await socket.send_json({"type": "speak", "stream": True, "request_id": request_id, "text": text, **extra})


async def test_speak_ws_stream_happy_path(synth: SimpleNamespace, ws: Any) -> None:
    """Open + appends + end → ordered segments ``0..n-1`` and ``speech_complete``."""
    await _open(ws, "s1", _sent("Alfa"))
    await ws.send_json({"type": "speak_append", "request_id": "s1", "text": _sent("Bravo")[:20]})
    await ws.send_json({"type": "speak_append", "request_id": "s1", "text": _sent("Bravo")[20:] + _sent("Charlie")})
    await ws.send_json({"type": "speak_end", "request_id": "s1"})
    frames = await _until(ws, "speech_complete", "error")
    assert [f["type"] for f in frames] == ["speech_segment"] * 3 + ["speech_complete"]
    assert [f["index"] for f in frames[:3]] == [0, 1, 2]
    assert [f["text"].split()[0] for f in frames[:3]] == ["Alfa", "Bravo", "Charlie"]
    assert frames[-1] == {"type": "speech_complete", "request_id": "s1", "segments": 3}


async def test_speak_ws_stream_first_segment_before_end(synth: SimpleNamespace, ws: Any) -> None:
    """The first sentence is narrated while the text is still arriving (before ``speak_end``)."""
    await _open(ws, "s1", _sent("Alfa") + "Bravo is still being writ")
    first = await _next(ws)
    assert (first["type"], first["index"], first["text"].split()[0]) == ("speech_segment", 0, "Alfa")
    await ws.send_json({"type": "speak_append", "request_id": "s1", "text": "ten out in full. "})
    await ws.send_json({"type": "speak_end", "request_id": "s1"})
    frames = await _until(ws, "speech_complete", "error")
    assert [f["type"] for f in frames] == ["speech_segment", "speech_complete"]


async def test_speak_ws_stream_lookahead_order(synth: SimpleNamespace, ws: Any) -> None:
    """With the head blocked at most two calls start, and frames still arrive in order."""
    synth.gates["Alfa"] = asyncio.Event()
    await _open(ws, "s1", _sent("Alfa") + _sent("Bravo") + _sent("Charlie"))
    await ws.send_json({"type": "speak_end", "request_id": "s1"})
    await asyncio.sleep(0.1)
    assert synth.started == ["Alfa", "Bravo"]
    synth.gates["Alfa"].set()
    frames = await _until(ws, "speech_complete", "error")
    assert [f.get("index") for f in frames[:3]] == [0, 1, 2]
    assert synth.peak <= 2


async def test_speak_ws_stream_window_counts_completed(synth: SimpleNamespace, ws: Any) -> None:
    """A blocked head holds exactly one completed successor: no third call until the head's frame is sent."""
    synth.gates["Alfa"] = asyncio.Event()
    names = [f"N{i}" for i in range(10)]
    await _open(ws, "s1", _sent("Alfa") + "".join(_sent(name) for name in names))
    await ws.send_json({"type": "speak_end", "request_id": "s1"})
    await asyncio.sleep(0.15)
    assert synth.started == ["Alfa", "N0"]  # N0 completed and is retained, nothing else started
    synth.gates["Alfa"].set()
    frames = await _until(ws, "speech_complete", "error")
    assert frames[-1]["segments"] == 11
    assert [f["index"] for f in frames[:-1]] == list(range(11))


async def test_speak_ws_stream_segment_budget(synth: SimpleNamespace, ws: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Segments past ``MAX_STREAM_SEGMENTS`` are dropped: no TTS call for them, ``truncated`` is reported."""
    monkeypatch.setattr(speak_ws, "MAX_STREAM_SEGMENTS", 3)
    await _open(ws, "s1", "".join(_sent(name) for name in ("A1", "B2", "C3", "D4", "E5", "F6")))
    await ws.send_json({"type": "speak_end", "request_id": "s1"})
    frames = await _until(ws, "speech_complete", "error")
    assert frames[-1] == {"type": "speech_complete", "request_id": "s1", "segments": 3, "truncated": True}
    assert synth.started == ["A1", "B2", "C3"]


async def test_speak_ws_stream_cancel_thread_backend(
    tts: SimpleNamespace, ws: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A thread-backed call keeps computing after ``cancel`` but nothing is delivered, and the socket stays usable."""
    import threading

    event = threading.Event()
    cls = sys.modules["parrot.voice.tts.synthesizer"].VoiceSynthesizer

    async def _synthesize(self: Any, text: str, *, language: str | None = None) -> SimpleNamespace:
        if text.startswith("Hilo"):
            await asyncio.to_thread(event.wait, 5)
        return SimpleNamespace(audio=b"audio", mime_format="audio/ogg", duration_s=0.5)

    monkeypatch.setattr(cls, "synthesize", _synthesize)
    try:
        await _open(ws, "s1", _sent("Hilo") + _sent("Dos"))
        await asyncio.sleep(0.05)
        await ws.send_json({"type": "cancel"})
        assert await _next(ws) == {"type": "speech_cancelled", "request_id": "s1"}
        event.set()
        await asyncio.sleep(0.05)
        await _assert_idle(ws)  # no late speech_segment
        await ws.send_json({"type": "speak", "request_id": "next", "text": "Hola mundo, esto es una prueba larga."})
        frames = await _until(ws, "speech_complete", "error")
        assert frames[-1]["type"] == "speech_complete"
    finally:
        event.set()


async def test_speak_ws_stream_false_is_legacy(tts: SimpleNamespace, ws: Any) -> None:
    """``stream: false`` is stripped and narrates exactly like an absent key; a non-boolean is rejected."""
    await ws.send_json({"type": "speak", "stream": False, "request_id": "a", "text": "Hola mundo. Adios."})
    with_false = await _until(ws, "speech_complete", "error")
    await ws.send_json({"type": "speak", "request_id": "a", "text": "Hola mundo. Adios."})
    without = await _until(ws, "speech_complete", "error")
    assert with_false == without and with_false[-1] == {"type": "speech_complete", "request_id": "a", "segments": 2}

    await ws.send_json({"type": "speak", "stream": "yes", "request_id": "b", "text": "Hola."})
    error = await _next(ws)
    assert (error["code"], error["field"], error["request_id"]) == ("BAD_REQUEST", "stream", "b")


async def test_speak_ws_stream_cancel_and_late_append(synth: SimpleNamespace, ws: Any) -> None:
    """``cancel`` cancels blocked TTS and emits one ``speech_cancelled``; late frames for the id are ignored."""
    synth.gates["Alfa"] = asyncio.Event()
    await _open(ws, "s1", _sent("Alfa") + _sent("Bravo"))
    await asyncio.sleep(0.05)
    await ws.send_json({"type": "cancel"})
    assert await _next(ws) == {"type": "speech_cancelled", "request_id": "s1"}
    assert synth.cancelled == 1 and synth.running == 0 and synth.started == ["Alfa", "Bravo"]
    await ws.send_json({"type": "speak_append", "request_id": "s1", "text": _sent("Charlie")})
    await ws.send_json({"type": "speak_end", "request_id": "s1"})
    await _assert_idle(ws)
    assert synth.started == ["Alfa", "Bravo"]


async def test_speak_ws_stream_superseded_by_speak(synth: SimpleNamespace, ws: Any) -> None:
    """A legacy ``speak`` during a streamed narration cancels it and narrates normally."""
    synth.gates["Alfa"] = asyncio.Event()
    await _open(ws, "s1", _sent("Alfa"))
    await asyncio.sleep(0.05)
    await ws.send_json({"type": "speak", "request_id": "n", "text": "Hola mundo, esto es una prueba larga."})
    assert await _next(ws) == {"type": "speech_cancelled", "request_id": "s1"}
    frames = await _until(ws, "speech_complete", "error")
    assert frames[-1] == {"type": "speech_complete", "request_id": "n", "segments": 1}


async def test_speak_ws_append_unknown_id(tts: SimpleNamespace, ws: Any) -> None:
    """Append/end for an unknown id, or for a running non-stream narration, is a ``BAD_REQUEST`` on request_id."""
    for frame_type in ("speak_append", "speak_end"):
        await ws.send_json({"type": frame_type, "request_id": "nope", "text": "x"})
        error = await _next(ws)
        assert (error["code"], error["field"], error["request_id"]) == ("BAD_REQUEST", "request_id", "nope")
    await ws.send_json({"type": "speak", "request_id": "legacy", "text": "Bloquea esta frase."})
    await asyncio.sleep(0.05)
    await ws.send_json({"type": "speak_append", "request_id": "legacy", "text": "more"})
    error = await _next(ws)
    assert (error["code"], error["field"]) == ("BAD_REQUEST", "request_id")
    tts.release.set()
    await _until(ws, "speech_complete", "error")


async def test_speak_ws_stream_requires_request_id(synth: SimpleNamespace, ws: Any) -> None:
    """A streamed open without ``request_id`` is rejected."""
    await ws.send_json({"type": "speak", "stream": True, "text": "Hola."})
    error = await _next(ws)
    assert (error["code"], error["field"]) == ("BAD_REQUEST", "request_id")
    await _assert_idle(ws)


async def test_speak_ws_append_validation_keeps_stream(synth: SimpleNamespace, ws: Any) -> None:
    """An invalid ``speak_append`` is reported without closing the narration."""
    await _open(ws, "s1", _sent("Alfa"))
    first = await _next(ws)
    assert first["type"] == "speech_segment"
    await ws.send_json({"type": "speak_append", "request_id": "s1", "text": "x" * (speak_ws.MAX_APPEND_CHARS + 1)})
    error = await _next(ws)
    assert (error["code"], error["field"], error["request_id"]) == ("BAD_REQUEST", "text", "s1")
    await ws.send_json({"type": "speak_append", "request_id": "s1", "text": _sent("Bravo")})
    await ws.send_json({"type": "speak_end", "request_id": "s1"})
    frames = await _until(ws, "speech_complete", "error")
    assert [f["type"] for f in frames] == ["speech_segment", "speech_complete"] and frames[0]["index"] == 1


async def test_speak_ws_stream_cap_truncates(synth: SimpleNamespace, ws: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Text beyond ``MAX_STREAM_CHARS`` is not narrated and ``speech_complete`` says so."""
    monkeypatch.setattr(speak_ws, "MAX_STREAM_CHARS", len(_sent("Alfa")))
    await _open(ws, "s1", _sent("Alfa"))
    await ws.send_json({"type": "speak_append", "request_id": "s1", "text": _sent("Bravo")})
    await ws.send_json({"type": "speak_end", "request_id": "s1"})
    frames = await _until(ws, "speech_complete", "error")
    assert frames[-1] == {"type": "speech_complete", "request_id": "s1", "segments": 1, "truncated": True}
    assert synth.started == ["Alfa"]


async def test_speak_ws_stream_tts_error(tts: SimpleNamespace, ws: Any) -> None:
    """A provider error on sentence 2 → fixed ``TTS_FAILED``, no later segments, later appends ignored."""
    await _open(ws, "s1", _sent("Alfa") + "Falla secreto sentence is written long enough to stand alone. ")
    await ws.send_json({"type": "speak_append", "request_id": "s1", "text": _sent("Charlie")})
    frames = await _until(ws, "speech_complete", "error")
    assert frames[0]["type"] == "speech_segment"
    assert frames[-1] == {"type": "error", "code": "TTS_FAILED", "message": "Narration failed.", "request_id": "s1"}
    await ws.send_json({"type": "speak_append", "request_id": "s1", "text": _sent("Delta")})
    await ws.send_json({"type": "speak_end", "request_id": "s1"})
    await _assert_idle(ws)


async def test_speak_ws_stream_error_sanitized(
    synth: SimpleNamespace, ws: Any, caplog: pytest.LogCaptureFixture
) -> None:
    """Provider-derived text reaches no frame and no log record of a streamed narration."""
    from parrot.handlers.agent_voice import VoiceBackendUnavailable

    caplog.set_level(0, logger="Parrot.SpeakWSHandler")
    cases = [
        (RuntimeError("Amazon Polly synthesis failed (X): SECRET"), "TTS_FAILED", "Narration failed."),
        (ValueError("SECRET"), "TTS_FAILED", "Narration failed."),
        (VoiceBackendUnavailable("SECRET"), "TTS_UNAVAILABLE", "Narration is not available."),
    ]
    for index, (exc, code, message) in enumerate(cases):
        synth.errors["Alfa"] = exc
        await _open(ws, f"s{index}", _sent("Alfa"))
        frame = (await _until(ws, "error", "speech_complete"))[-1]
        assert frame == {"type": "error", "code": code, "message": message, "request_id": f"s{index}"}
    assert "SECRET" not in caplog.text and "failed (RuntimeError)" in caplog.text


async def test_speak_ws_stream_idle_timeout(synth: SimpleNamespace, ws: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """With no ``speak_end`` the idle watchdog completes the narration."""
    monkeypatch.setattr(speak_ws, "STREAM_IDLE_TIMEOUT_S", 0.05)
    await _open(ws, "s1", _sent("Alfa") + "Bravo tail without terminator")
    frames = await _until(ws, "speech_complete", "error")
    assert [f["type"] for f in frames] == ["speech_segment", "speech_segment", "speech_complete"]


async def test_speak_ws_stream_idle_activity_without_sentence(
    synth: SimpleNamespace, ws: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Appends that complete no sentence are activity: they keep the narration open past the timeout."""
    monkeypatch.setattr(speak_ws, "STREAM_IDLE_TIMEOUT_S", 0.1)
    await _open(ws, "s1", "word ")
    for _ in range(16):  # 0.5 s of activity against a 0.1 s timeout
        await ws.send_json({"type": "speak_append", "request_id": "s1", "text": "word "})
        await asyncio.sleep(0.03)
    frames = await _until(ws, "speech_complete", "error")
    assert [f["type"] for f in frames] == ["speech_segment", "speech_complete"]
    assert len(frames[0]["text"].split()) == 17  # every append arrived before the (late) timeout


async def test_speak_ws_stream_idle_while_synth_blocked(
    synth: SimpleNamespace, ws: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The watchdog fires while synthesis is blocked; the received text is narrated after release, without error."""
    monkeypatch.setattr(speak_ws, "STREAM_IDLE_TIMEOUT_S", 0.1)
    synth.gates["Alfa"] = asyncio.Event()
    await _open(ws, "s1", _sent("Alfa") + _sent("Bravo"))
    await asyncio.sleep(0.3)  # well past the timeout, head still blocked
    synth.gates["Alfa"].set()
    frames = await _until(ws, "speech_complete", "error")
    assert [f["type"] for f in frames] == ["speech_segment", "speech_segment", "speech_complete"]


async def test_speak_ws_stream_empty(synth: SimpleNamespace, ws: Any) -> None:
    """A stream that ends with nothing speakable is a ``BAD_REQUEST`` on ``text``."""
    await _open(ws, "s1", "")
    await ws.send_json({"type": "speak_end", "request_id": "s1"})
    error = await _next(ws)
    assert (error["code"], error["field"], error["request_id"]) == ("BAD_REQUEST", "text", "s1")
