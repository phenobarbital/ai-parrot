"""``/ws/transcribe`` protocol tests (FEAT-941, AC8)."""

from __future__ import annotations

import asyncio
import json
import sys
import types
from enum import Enum
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from aiohttp import WSMsgType

from parrot.handlers.transcribe_ws import MIN_UTTERANCE_MS, TranscribeWSHandler
from parrot.handlers.voice_ws import VoiceWSContext


class _FakeTranscriberBackend(str, Enum):
    """Minimal backend enum required by the shared STT option resolver."""

    FASTER_WHISPER = "faster_whisper"
    OPENAI_WHISPER = "openai_whisper"
    MOONSHINE = "moonshine"
    GEMINI = "gemini"


class _FakeResult:
    """Minimal transcription result with the wire-visible text field."""

    def __init__(self, text: str) -> None:
        """Store returned transcript text.

        Args:
            text: Transcript returned by the fake backend.
        """
        self.text = text


def _inject_fake_voice_stack(transcript: str = "transcribed words", max_duration: int = 1) -> dict[str, Any]:
    """Install a controllable fake voice stack for lazy handler imports.

    Args:
        transcript: Text returned for every completed transcription.
        max_duration: Configured maximum utterance duration in seconds.

    Returns:
        Module restoration data and recorded fake-transcriber calls.
    """
    calls: list[dict[str, Any]] = []

    class _FakeVoiceTranscriber:
        def __init__(self, config: Any) -> None:
            self.config = config
            self.closed = False

        async def transcribe_file(self, path: Path, language: str | None = None) -> _FakeResult:
            calls.append(
                {
                    "path": path,
                    "language": language,
                    "wav": path.read_bytes(),
                }
            )
            return _FakeResult(transcript)

        async def close(self) -> None:
            self.closed = True

    class _FakeVoiceTranscriberConfig:
        def __init__(self, **kwargs: Any) -> None:
            self.backend = kwargs.get("backend", _FakeTranscriberBackend.FASTER_WHISPER)
            self.model = kwargs.get("model")
            self.max_audio_duration_seconds = max_duration

    transcriber_mod = types.ModuleType("parrot.voice.transcriber.transcriber")
    transcriber_mod.VoiceTranscriber = _FakeVoiceTranscriber  # type: ignore[attr-defined]
    models_mod = types.ModuleType("parrot.voice.transcriber.models")
    models_mod.TranscriberBackend = _FakeTranscriberBackend  # type: ignore[attr-defined]
    models_mod.VoiceTranscriberConfig = _FakeVoiceTranscriberConfig  # type: ignore[attr-defined]
    names = ("parrot.voice.transcriber.transcriber", "parrot.voice.transcriber.models")
    saved = {name: sys.modules.get(name) for name in names}
    sys.modules["parrot.voice.transcriber.transcriber"] = transcriber_mod
    sys.modules["parrot.voice.transcriber.models"] = models_mod
    return {"saved": saved, "calls": calls}


def _restore_modules(saved: dict[str, Any]) -> None:
    """Restore modules replaced by :func:`_inject_fake_voice_stack`.

    Args:
        saved: Original module bindings keyed by import name.
    """
    for name, module in saved.items():
        if module is None:
            sys.modules.pop(name, None)
        else:
            sys.modules[name] = module


@pytest.fixture
def voice_stack() -> Any:
    """Provide a factory for fake lazy imports and restore them afterwards."""
    saved: list[dict[str, Any]] = []

    def _make(**kwargs: Any) -> dict[str, Any]:
        stack = _inject_fake_voice_stack(**kwargs)
        saved.append(stack["saved"])
        return stack

    yield _make
    for modules in reversed(saved):
        _restore_modules(modules)


@pytest.fixture
def pcm_one_second() -> bytes:
    """Return one second of silent PCM16LE mono at the protocol sample rate."""
    return b"\x00\x00" * 16000


class _FakeWS:
    """In-memory async WebSocket used where the sandbox forbids TCP listeners."""

    def __init__(self) -> None:
        """Initialize client-to-server and server-to-client queues."""
        self.closed = False
        self._inbound: asyncio.Queue[Any] = asyncio.Queue()
        self._outbound: asyncio.Queue[dict[str, Any]] = asyncio.Queue()

    def __aiter__(self) -> "_FakeWS":
        """Return the asynchronous message iterator."""
        return self

    async def __anext__(self) -> Any:
        """Wait for the next client frame."""
        return await self._inbound.get()

    async def send_json(self, payload: dict[str, Any]) -> None:
        """Record one server JSON response frame."""
        await self._outbound.put(payload)

    async def send_client_json(self, payload: dict[str, Any]) -> None:
        """Queue one client JSON frame for the handler."""
        await self._inbound.put(SimpleNamespace(type=WSMsgType.TEXT, data=json.dumps(payload)))

    async def send_client_bytes(self, data: bytes) -> None:
        """Queue one client binary PCM frame for the handler."""
        await self._inbound.put(SimpleNamespace(type=WSMsgType.BINARY, data=data))

    async def close_client(self) -> None:
        """Queue the client-close signal for handlers that have not ended their session."""
        self.closed = True
        await self._inbound.put(SimpleNamespace(type=WSMsgType.CLOSE, data=None))

    async def receive_json(self) -> dict[str, Any]:
        """Receive one server response frame within the test timeout."""
        return await asyncio.wait_for(self._outbound.get(), timeout=1.0)


async def _connect() -> tuple[_FakeWS, asyncio.Task[None]]:
    """Start the handler against an in-memory authenticated context."""
    ws = _FakeWS()
    handler = TranscribeWSHandler(session_recheck_interval=0)
    context = VoiceWSContext(
        ws=ws,
        user=object(),
        agent=object(),
        agent_id="guide",
        session_id="session-1",
    )
    return ws, asyncio.create_task(handler.serve(context))


async def _start_session(ws: Any, **options: Any) -> dict[str, Any]:
    """Start a transcription session and return its response frame."""
    await ws.send_client_json({"type": "start_session", **options})
    return await ws.receive_json()


async def test_transcribe_ws_roundtrip(voice_stack: Any, pcm_one_second: bytes) -> None:
    """A started PCM utterance produces one final transcription frame."""
    stack = voice_stack()
    ws, serve_task = await _connect()

    started = await _start_session(ws, stt_backend="gemini")
    assert started == {
        "type": "session_started",
        "session_id": started["session_id"],
        "input_format": "audio/pcm;rate=16000",
        "stt_backend": "gemini",
        "stt_model": "gemini-3.6-flash",
        "language": None,
    }
    await ws.send_client_bytes(pcm_one_second)
    await ws.send_client_json({"type": "stop_recording"})

    transcription = await ws.receive_json()
    assert transcription["type"] == "transcription"
    assert transcription["utterance_id"] == 1
    assert transcription["text"] == "transcribed words"
    assert transcription["is_final"] is True
    assert transcription["duration_ms"] == 1000
    assert transcription["processing_ms"] >= 0
    assert stack["calls"][0]["wav"].startswith(b"RIFF")
    await ws.close_client()
    await serve_task


async def test_transcribe_ws_guards(voice_stack: Any, pcm_one_second: bytes) -> None:
    """Protocol guards report errors without closing the authenticated socket."""
    voice_stack(max_duration=1)
    ws, serve_task = await _connect()

    await ws.send_client_bytes(pcm_one_second)
    assert (await ws.receive_json())["code"] == "SESSION_NOT_STARTED"

    invalid = await _start_session(ws, stt_backend="gemini", stt_model="x")
    assert invalid["code"] == "BAD_REQUEST"
    assert invalid["field"] == "stt_model"
    assert "gemini-3.6-flash" in invalid["valid"]

    assert (await _start_session(ws, stt_backend="gemini"))["type"] == "session_started"
    short_pcm = b"\x00\x00" * ((MIN_UTTERANCE_MS - 1) * 16)
    await ws.send_client_bytes(short_pcm)
    await ws.send_client_json({"type": "stop_recording"})
    ignored = await ws.receive_json()
    assert ignored == {"type": "recording_ignored", "utterance_id": 1, "reason": "too_short"}

    await ws.send_client_bytes(pcm_one_second + b"\x00\x00")
    too_long = await ws.receive_json()
    assert too_long["code"] == "AUDIO_TOO_LONG"
    assert too_long["utterance_id"] == 2
    await ws.send_client_json({"type": "stop_recording"})
    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(ws._outbound.get(), timeout=0.05)
    await ws.send_client_json({"type": "ping"})
    assert await ws.receive_json() == {"type": "pong"}
    await ws.close_client()
    await serve_task


async def test_transcribe_ws_order_and_no_transcript_logs(
    caplog: pytest.LogCaptureFixture,
    voice_stack: Any,
    pcm_one_second: bytes,
) -> None:
    """Queued utterances preserve order, do not log text, and remove their temporary WAVs."""
    transcript = "secret transcript that must not be logged"
    stack = voice_stack(transcript=transcript)
    ws, serve_task = await _connect()
    assert (await _start_session(ws))["type"] == "session_started"

    await ws.send_client_bytes(pcm_one_second)
    await ws.send_client_json({"type": "stop_recording"})
    await ws.send_client_bytes(pcm_one_second)
    await ws.send_client_json({"type": "stop_recording"})
    first = await ws.receive_json()
    second = await ws.receive_json()

    assert [first["utterance_id"], second["utterance_id"]] == [1, 2]
    assert [first["text"], second["text"]] == [transcript, transcript]
    assert transcript not in caplog.text
    assert all(not call["path"].exists() for call in stack["calls"])
    await ws.close_client()
    await serve_task


async def test_transcribe_ws_survives_unexpected_backend_error(voice_stack: Any, pcm_one_second: bytes) -> None:
    """A provider-specific error fails one utterance; the worker keeps draining and the session still ends."""
    voice_stack()
    transcriber_cls = sys.modules["parrot.voice.transcriber.transcriber"].VoiceTranscriber
    original = transcriber_cls.transcribe_file
    attempts: list[Path] = []

    class _ProviderError(Exception):
        """Stand-in for an SDK error deriving only from ``Exception``."""

    async def _fail_once(self: Any, path: Path, language: str | None = None) -> _FakeResult:
        attempts.append(path)
        if len(attempts) == 1:
            raise _ProviderError("provider detail")
        return await original(self, path, language)

    transcriber_cls.transcribe_file = _fail_once
    ws, serve_task = await _connect()
    assert (await _start_session(ws))["type"] == "session_started"
    for _ in range(2):
        await ws.send_client_bytes(pcm_one_second)
        await ws.send_client_json({"type": "stop_recording"})
    await ws.send_client_json({"type": "end_session"})

    failed = await ws.receive_json()
    assert failed == {"type": "error", "code": "STT_FAILED", "message": "Transcription failed.", "utterance_id": 1}
    assert (await ws.receive_json())["utterance_id"] == 2
    assert await ws.receive_json() == {"type": "session_ended"}
    await serve_task
    assert not any(path.exists() for path in attempts)


async def test_ws_end_to_end(voice_stack: Any, pcm_one_second: bytes) -> None:
    """Ending a session waits for its last queued utterance before acknowledging completion."""
    voice_stack()
    ws, serve_task = await _connect()
    assert (await _start_session(ws))["type"] == "session_started"
    await ws.send_client_bytes(pcm_one_second)
    await ws.send_client_json({"type": "stop_recording"})
    await ws.send_client_json({"type": "end_session"})

    assert (await ws.receive_json())["type"] == "transcription"
    assert await ws.receive_json() == {"type": "session_ended"}
    await serve_task
