"""Narration core and POST /api/v1/agents/speak/{agent_id} (FEAT-941, AC4-AC6)."""

from __future__ import annotations

import base64
import io
import sys
import types
import wave
from dataclasses import dataclass
from typing import Any, Optional

import pytest
from aiohttp import web

from parrot.auth.agent_guard import AgentAccessDenied
from parrot.handlers.agent_speak import (
    MAX_SEGMENT_CHARS,
    SpeakRequest,
    _speak,
    resolve_tts_config,
    split_speech_segments,
    synthesize_segments,
)


def _wav_bytes(frames: int = 1600, rate: int = 16000) -> bytes:
    """Create a small mono WAV fixture."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(b"\x00\x00" * frames)
    return buffer.getvalue()


@dataclass
class _FakeResult:
    """Minimal synthesis result used by the lazy voice-stack imports."""

    audio: bytes
    mime_format: str = "audio/wav"
    duration_s: Optional[float] = None


def _inject_fake_voice_stack(exc: Optional[Exception] = None) -> dict[str, Any]:
    """Inject a fake lazy TTS stack and return its call records."""
    configs: list[Any] = []
    instances: list[Any] = []
    shared: list[Any] = []

    class _FakeTTSConfig:
        def __init__(self, **kwargs: Any) -> None:
            configs.append(kwargs)
            self.backend = kwargs.get("backend", "google")
            self.voice = kwargs.get("voice")
            self.language = kwargs.get("language")
            self.mime_format = kwargs.get("mime_format", "audio/ogg")

    class _FakeVoiceSynthesizer:
        def __init__(self, config: _FakeTTSConfig) -> None:
            self.config = config
            self.calls: list[dict[str, Any]] = []
            self.closed = False
            instances.append(self)

        async def synthesize(self, text: str, *, language: Optional[str] = None) -> _FakeResult:
            self.calls.append({"text": text, "language": language})
            if exc is not None:
                raise exc
            return _FakeResult(_wav_bytes())

        async def close(self) -> None:
            self.closed = True

    async def _get_shared_synthesizer(config: _FakeTTSConfig) -> _FakeVoiceSynthesizer:
        synthesizer = _FakeVoiceSynthesizer(config)
        shared.append(synthesizer)
        return synthesizer

    synthesizer_mod = types.ModuleType("parrot.voice.tts.synthesizer")
    synthesizer_mod.VoiceSynthesizer = _FakeVoiceSynthesizer  # type: ignore[attr-defined]
    synthesizer_mod.get_shared_synthesizer = _get_shared_synthesizer  # type: ignore[attr-defined]
    models_mod = types.ModuleType("parrot.voice.tts.models")
    models_mod.TTSConfig = _FakeTTSConfig  # type: ignore[attr-defined]
    saved = {
        "parrot.voice.tts.synthesizer": sys.modules.get("parrot.voice.tts.synthesizer"),
        "parrot.voice.tts.models": sys.modules.get("parrot.voice.tts.models"),
    }
    sys.modules["parrot.voice.tts.synthesizer"] = synthesizer_mod
    sys.modules["parrot.voice.tts.models"] = models_mod
    return {"saved": saved, "configs": configs, "instances": instances, "shared": shared}


def _restore_modules(saved: dict[str, Optional[types.ModuleType]]) -> None:
    """Restore modules replaced by ``_inject_fake_voice_stack``."""
    for name, module in saved.items():
        if module is None:
            sys.modules.pop(name, None)
        else:
            sys.modules[name] = module


@pytest.fixture
def voice_stack() -> Any:
    """Yield a factory for independent fake lazy voice stacks."""
    saved_modules: list[dict[str, Optional[types.ModuleType]]] = []

    def _make(exc: Optional[Exception] = None) -> dict[str, Any]:
        stack = _inject_fake_voice_stack(exc)
        saved_modules.append(stack["saved"])
        return stack

    yield _make
    for saved in reversed(saved_modules):
        _restore_modules(saved)


class _FakeAgent:
    """Agent voice defaults used for resolution tests."""

    def __init__(
        self,
        backend: str = "gemini",
        voice: Optional[str] = None,
        language: Optional[str] = None,
        audio_format: Optional[str] = None,
    ) -> None:
        self.speech_backend = backend
        self.speech_voice = voice
        self.speech_language = language
        self.speech_format = audio_format


class _FakeManager:
    """Bot manager with an injectable outcome."""

    def __init__(self, outcome: Any) -> None:
        self.outcome = outcome

    async def get_bot(self, name: str, *, request: web.Request) -> Any:
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


def _app(manager: Optional[_FakeManager] = None) -> web.Application:
    """Build an app that mounts the un-decorated handler for endpoint tests."""
    app = web.Application()
    if manager is not None:
        app["bot_manager"] = manager
    app.router.add_post("/speak/{agent_id}", _speak)
    return app


def test_split_speech_segments() -> None:
    """Markdown, sentence/paragraph boundaries, and long content produce bounded subtitles."""
    long_sentence = "word " * 180
    segments = split_speech_segments("# Heading\n\nFirst sentence. Second?\n\n**Third!**\n\n" + long_sentence)

    assert segments[:3] == ["Heading", "First sentence.", "Second?"]
    assert "Third!" in segments
    assert all(segment and len(segment) <= MAX_SEGMENT_CHARS for segment in segments)
    assert " ".join(segments).endswith("word")


def test_split_speech_segments_bounds_the_number_of_tts_calls() -> None:
    """Unspeakable pieces are dropped and a flood of tiny sentences is packed in order."""
    assert split_speech_segments("Hello. ... :) !!! Bye.") == ["Hello.", "Bye."]
    assert split_speech_segments("... !!!") == []

    flood = "a. " * 1666
    segments = split_speech_segments(flood)

    assert len(segments) <= 26
    assert all(len(segment) <= MAX_SEGMENT_CHARS for segment in segments)
    assert " ".join(segments) == flood.strip()
    assert split_speech_segments("a. " * 60) == ["a."] * 60


async def test_agent_speak_provider_error_is_502_and_not_echoed(
    voice_stack: Any, aiohttp_client: Any, caplog: pytest.LogCaptureFixture
) -> None:
    """An SDK error deriving only from ``Exception`` maps to 502 without repeating its message."""

    class _ProviderError(Exception):
        pass

    voice_stack(_ProviderError("secret narrated text"))
    client = await aiohttp_client(_app(_FakeManager(_FakeAgent())))
    response = await client.post("/speak/demo", json={"text": "Hello"})

    assert response.status == 502
    assert await response.json() == {"error": "Narration failed."}
    assert "secret narrated text" not in caplog.text


def test_resolve_tts_config_precedence(voice_stack: Any) -> None:
    """Request options take precedence and an agent voice applies only to the agent's own backend."""
    voice_stack()
    agent = _FakeAgent("gemini", voice="Kore", language="es-ES", audio_format="audio/wav")
    config, shared = resolve_tts_config(SpeakRequest(text="Hello"), agent)

    assert (config.backend, config.voice, config.language, config.mime_format, shared) == (
        "google",
        "Kore",
        "es-ES",
        "audio/wav",
        True,
    )

    config, shared = resolve_tts_config(
        SpeakRequest(
            text="Hello",
            tts_backend="supertonic",
            voice="F1",
            language="en-US",
            audio_format="audio/ogg",
        ),
        agent,
    )
    assert (config.backend, config.voice, config.language, config.mime_format, shared) == (
        "supertonic",
        "F1",
        "en-US",
        "audio/ogg",
        False,
    )

    config, _ = resolve_tts_config(SpeakRequest(text="Hello", tts_backend="supertonic"), agent)
    assert config.voice is None
    config, _ = resolve_tts_config(SpeakRequest(text="Hello"), _FakeAgent("unknown", voice="Kore"))
    assert config.voice is None

    polly_agent = _FakeAgent("aws_polly", voice="Joanna")
    config, shared = resolve_tts_config(SpeakRequest(text="Hello"), polly_agent)
    assert (config.backend, config.voice, shared) == ("polly", "Joanna", True)


async def test_synthesize_segments_shared_vs_ephemeral(voice_stack: Any) -> None:
    """Shared synthesizers are retained while ephemeral synthesizers always close, including after failure."""
    stack = voice_stack()
    config, _ = resolve_tts_config(SpeakRequest(text="Hello"), _FakeAgent())
    shared_segments = [segment async for segment in synthesize_segments(["One."], config, shared=True)]
    ephemeral_segments = [segment async for segment in synthesize_segments(["Two."], config, shared=False)]

    assert shared_segments[0].duration_ms == 100
    assert ephemeral_segments[0].duration_ms == 100
    assert stack["shared"][0].closed is False
    assert stack["instances"][-1].closed is True

    failing_stack = voice_stack(RuntimeError("backend failed"))
    config, _ = resolve_tts_config(SpeakRequest(text="Hello"), _FakeAgent())
    with pytest.raises(RuntimeError, match="backend failed"):
        _ = [segment async for segment in synthesize_segments(["Broken."], config, shared=False)]
    assert failing_stack["instances"][0].closed is True


async def test_agent_speak_status_map(voice_stack: Any, aiohttp_client: Any) -> None:
    """The HTTP handler emits the documented errors for invalid input, access, lookup, and voice failures."""
    client = await aiohttp_client(_app(_FakeManager(_FakeAgent())))
    for kwargs in (
        {"data": b"{", "headers": {"Content-Type": "application/json"}},
        {"json": []},
        {"json": {"text": "Hello", "unknown": True}},
        {"json": {"text": "Hello", "voice": "not allowed!"}},
        {"json": {"text": "Hello", "language": "not a tag"}},
    ):
        response = await client.post("/speak/demo", **kwargs)
        assert response.status == 400

    forbidden = await aiohttp_client(_app(_FakeManager(AgentAccessDenied("demo"))))
    assert (await forbidden.post("/speak/demo", json={"text": "Hello"})).status == 403

    missing = await aiohttp_client(_app(_FakeManager(None)))
    assert (await missing.post("/speak/demo", json={"text": "Hello"})).status == 404

    unavailable = await aiohttp_client(_app())
    assert (await unavailable.post("/speak/demo", json={"text": "Hello"})).status == 503

    voice_stack(RuntimeError("backend failed"))
    failed = await aiohttp_client(_app(_FakeManager(_FakeAgent())))
    assert (await failed.post("/speak/demo", json={"text": "Hello"})).status == 502

    voice_stack(ImportError("voice extra missing"))
    import_failed = await aiohttp_client(_app(_FakeManager(_FakeAgent())))
    assert (await import_failed.post("/speak/demo", json={"text": "Hello"})).status == 503


async def test_speak_end_to_end(voice_stack: Any, aiohttp_client: Any) -> None:
    """Successful narration preserves subtitle ordering and returns decodable audio for every segment."""
    voice_stack()
    text = "**First sentence.** Second sentence!\n\nThird sentence?"
    client = await aiohttp_client(_app(_FakeManager(_FakeAgent())))

    response = await client.post("/speak/demo", json={"text": text})

    assert response.status == 200
    body = await response.json()
    expected = split_speech_segments(text)
    assert [segment["text"] for segment in body["segments"]] == expected
    assert body["text"] == " ".join(expected)
    assert body["audio_format"] == "audio/wav"
    assert all(base64.b64decode(segment["audio_base64"]) == _wav_bytes() for segment in body["segments"])
