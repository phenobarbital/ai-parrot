"""Narration core and POST /api/v1/agents/speak/{agent_id} (FEAT-941, AC4-AC6)."""

from __future__ import annotations

import base64
import io
import random
import sys
import types
import wave
from dataclasses import dataclass
from typing import Any, Optional

import pytest
from aiohttp import web

from parrot.auth.agent_guard import AgentAccessDenied
from parrot.handlers.agent_speak import (
    MAX_PENDING_CHARS,
    MAX_SEGMENT_CHARS,
    MIN_STREAM_SEGMENT_CHARS,
    SpeakRequest,
    SpeechSegmenter,
    _speak,
    resolve_tts_config,
    split_speech_segments,
    stream_speech_segments,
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


def _chunkings(text: str) -> list[list[str]]:
    """Char-by-char, word-by-word, single chunk and fixed pseudo-random chunkings of ``text``."""
    rnd = random.Random(7)
    chunkings = [list(text), text.replace(" ", " \0").split("\0"), [text]]
    for _ in range(12):
        chunks, start = [], 0
        while start < len(text):
            step = rnd.randint(1, 30)
            chunks.append(text[start : start + step])
            start += step
        chunkings.append(chunks)
    return chunkings


def _feed_all(chunks: list[str]) -> list[str]:
    segmenter = SpeechSegmenter()
    out: list[str] = []
    for chunk in chunks:
        out += segmenter.feed(chunk)
    return out + segmenter.flush()


_PARITY_FIXTURES = [
    "Hello world this is a long sentence number one. Another quite long sentence follows here! Is it done? "
    "Yes... it is done now \u2026 really.\n\nNew paragraph with some text in it that is long enough. And more.",
    "- item one is here and it is long enough\n- item two is here\n* item three\n\nVisits rose 13.5 % today. "
    "A snake_case_name is fine in prose. " + "word " * 100 + "end. Next.",
    "See [Revenue. Growth](https://example.test/a_b) for the details about the numbers. **Total. Up** 5% over the "
    "year, said the report. Use `a. b` inline and more words to be long.",
    "Intro line of the table is long enough to stand alone.\n| a | b |\n|---|---|\n| 3.5 | x. y |\n\nAfter the "
    "table we continue with prose. Done and done now for this paragraph.",
    "```py\nprint('a. b')\n\nx = 1. 2\n```\nAfter the fence there is text. And more text after it for good measure.",
    ("word " * 120).strip() + ". Tail sentence that is long enough to be on its own segment.",
]


def test_segmenter_parity_any_chunking() -> None:
    """Every chunking of a mixed-markdown fixture equals ``stream_speech_segments(full)``."""
    for text in _PARITY_FIXTURES:
        reference = stream_speech_segments(text)
        assert reference and all(len(segment) <= MAX_SEGMENT_CHARS for segment in reference)
        for chunks in _chunkings(text):
            assert _feed_all(chunks) == reference


def test_segmenter_inline_spans_sentence_boundary() -> None:
    """A sentence end inside an inline construct is never a cut, at any chunk boundary."""
    fixtures = [
        "Intro that is long enough to stand. [Revenue. Growth](https://example.test) closes here. Then the tail.",
        "Intro that is long enough to stand. ![Chart. Q3](x.png) closes here and more. Then the tail.",
        "Intro that is long enough to stand. **Total. Up** 5% closes here and more. Then the tail.",
        "Intro that is long enough to stand. `a. b` closes here and more words. Then the tail.",
        "Intro that is long enough to stand. <span>A. B</span> closes here and more. Then the tail.",
        "Intro that is long enough to stand. _x. y_ closes here and more words. Then the tail.",
    ]
    for text in fixtures:
        reference = stream_speech_segments(text)
        assert _feed_all(list(text)) == reference
        for chunks in _chunkings(text):
            assert _feed_all(chunks) == reference
        for segment in reference:
            assert not any(marker in segment for marker in ("[", "](", "**", "`"))


def test_segmenter_reference_matches_legacy_flattening() -> None:
    """With sentences of 40+ chars and at most 60 pieces, streamed mode reads text like the legacy splitter."""
    text = (
        "# Heading of the answer that is quite long enough\n\nThe first sentence is long enough to count. "
        "The second sentence is also long enough! **Is the third one long enough to count as well?**\n\n"
        "A [link label](https://example.test) sits inside this fourth sentence of the text."
    )
    assert stream_speech_segments(text) == split_speech_segments(text)


def test_segmenter_no_count_packing() -> None:
    """More than 60 sentences stay separate segments, however they arrive."""
    sentence = "Alpha beta gamma delta epsilon zeta eta. "
    text = sentence * 70
    assert len(split_speech_segments(text)) < 70  # the legacy splitter packs
    assert len(stream_speech_segments(text)) == 70
    assert _feed_all([sentence] * 70) == stream_speech_segments(text)


def test_segmenter_joins_short_sentences() -> None:
    """Short sentences are joined up to the minimum segment length, whatever the chunking."""
    text = "a. " * 30
    reference = stream_speech_segments(text)
    assert all(len(segment) >= MIN_STREAM_SEGMENT_CHARS for segment in reference[:-1])
    assert " ".join(reference) == text.strip()
    for chunks in _chunkings(text):
        assert _feed_all(chunks) == reference


def test_segmenter_holds_incomplete_sentence() -> None:
    """A terminator needs the whitespace after it: ``13.`` + ``5`` is not a sentence end."""
    segmenter = SpeechSegmenter()
    assert segmenter.feed("Visits rose 13.") == []
    assert segmenter.feed("5 % today. Next") == []  # 25 chars: held by the joiner for a possible neighbour
    assert segmenter.flush() == ["Visits rose 13.5 % today. Next"]
    segmenter = SpeechSegmenter()
    long_head = "Visits rose 13.5 % today across every single region we track."
    assert segmenter.feed("Visits rose 13.") == []
    assert segmenter.feed("5 % today across every single region we track. Next") == [long_head]
    assert segmenter.flush() == ["Next"]


def test_segmenter_open_fence_not_cut() -> None:
    """Nothing is emitted from inside an unclosed fence until it closes."""
    segmenter = SpeechSegmenter()
    assert segmenter.feed("```\ncode one is here. code two is here. more code\n\nstill code. and more code.\n") == []
    emitted = segmenter.feed("```\nAfter the fence there is a sentence. More")
    assert emitted
    assert emitted + segmenter.flush() == stream_speech_segments(
        "```\ncode one is here. code two is here. more code\n\nstill code. and more code.\n```\n"
        "After the fence there is a sentence. More"
    )


def test_segmenter_bounds_long_buffer() -> None:
    """A buffer past ``MAX_PENDING_CHARS`` with no safe cut point is force-cut before ``flush``."""
    segmenter = SpeechSegmenter()
    out = segmenter.feed("x" * 2500)
    assert out and all(len(segment) <= MAX_SEGMENT_CHARS for segment in out)
    assert sum(len(segment) for segment in out) == MAX_PENDING_CHARS
    tail = segmenter.flush()
    assert sum(len(segment) for segment in out + tail) == 2500

    stray = "A stray *star starts this paragraph. " + "Some more words follow here. " * 90
    segmenter = SpeechSegmenter()
    out = segmenter.feed(stray)
    assert out and all(len(segment) <= MAX_SEGMENT_CHARS for segment in out)
    assert all(len(segment) <= MAX_SEGMENT_CHARS for segment in out + segmenter.flush())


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


def test_segmenter_sentence_cut_keeps_line_context() -> None:
    """A sentence boundary mid-line never turns the next chunk into a new Markdown line (``+ 50`` stays ``+ 50``)."""
    text = "The adjustment is applied to the current balance. + 50 points are added to the total."
    segments = stream_speech_segments(text)
    assert segments == split_speech_segments(text) or " ".join(segments) == " ".join(split_speech_segments(text))
    assert "+ 50 points are added to the total." in " ".join(segments)
    assert "- 50" not in " ".join(segments)


@pytest.mark.parametrize("starter", ["+ 50", "* 50", "- 50", "# 50", "> 50", "| a | b |", "_50_ and", "**50** and"])
def test_segmenter_mid_line_equivalence_with_legacy(starter: str) -> None:
    """Sentence cuts mid-line read the text as the legacy splitter does, for every chunking."""
    text = (
        "The adjustment is applied to the current balance. "
        f"{starter} points are added to the total of the account. Then the second paragraph follows in the text.\n"
        f"The next line is long enough to be a sentence. {starter} points again on this second line of the answer."
    )
    reference = stream_speech_segments(text)
    assert reference == split_speech_segments(text)
    for chunks in _chunkings(text):
        assert _feed_all(chunks) == reference
